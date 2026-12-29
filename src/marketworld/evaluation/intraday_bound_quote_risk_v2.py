"""Read-only bound carry quote-risk consumer; no product or default wiring.

Uses the one independent FeeSettlementTraceV2 for actual paid accounting.
The quote-risk replay reconstructs real post-action books and validates every
requested fee cut; hypothetical exit never modifies the paid settlement trace.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing, nullcontext
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast

from marketworld.evaluation.fee_settlement_trace_v2 import (
    FEE_DENOMINATOR,
    PROVENANCE,
    FeeAccountStateV2,
    FeeSettlementCutV2,
    FeeSettlementTraceV2,
    FeeTraceIdentityV2,
    project_carry_fee,
)
from marketworld.evaluation.intraday_independent_valuation_research import (
    _metrics,
    _print_info,
    _top,
    digest,
)
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY
from marketworld.market.models import Side, Trade
from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.runs.checkpoint import config_fingerprint
from marketworld.runs.experiment import ExperimentRun, FeeBoundExperimentConfig, RunStatus
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.fee_replay_context import replayed_fee_state_sha256
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.sqlite import SQLiteStore

VERSION = "intraday-independent-quote-risk-v2-bound-carry-research"
EXECUTION_VERSION = "bound-quote-risk-execution-v2-research"
BPS = 10000


@dataclass(frozen=True, slots=True)
class BoundQuoteRiskPolicyV2:
    """Only continuous bound prehistory + formal four-stride research windows."""

    formal_start_tick: int
    market_windows: int
    decision_stride: int
    minimum_fresh_top_depth_bps_of_held_quantity: int
    maximum_quote_age_ticks: int
    small_print_bps_of_held_quantity: int
    version: str = VERSION
    fee_policy: str = ACCOUNT_CARRY_FEE_POLICY
    fee_denominator: int = FEE_DENOMINATOR
    settlement_provenance: str = PROVENANCE

    def __post_init__(self) -> None:
        fields = (
            self.formal_start_tick, self.market_windows, self.decision_stride,
            self.minimum_fresh_top_depth_bps_of_held_quantity, self.maximum_quote_age_ticks,
            self.small_print_bps_of_held_quantity, self.fee_denominator,
        )
        if (
            any(type(v) is not int for v in fields)
            or self.version != VERSION or self.fee_policy != ACCOUNT_CARRY_FEE_POLICY
            or self.fee_denominator != FEE_DENOMINATOR
            or self.settlement_provenance != PROVENANCE
            or self.formal_start_tick != 120
            or not 4 <= self.market_windows <= 720
            or self.decision_stride != 4 or self.market_windows % self.decision_stride
            or not 1 <= self.minimum_fresh_top_depth_bps_of_held_quantity <= BPS
            or not 0 <= self.maximum_quote_age_ticks <= 720
            or not 1 <= self.small_print_bps_of_held_quantity <= BPS
        ):
            raise ValueError("invalid bound quote-risk policy")

    @property
    def commitment(self) -> str:
        return digest(asdict(self))

    @property
    def end(self) -> int:
        return self.formal_start_tick + self.market_windows


def risk_execution_identity(
    context: PreparedFeeExecution, entrant: str, policy: BoundQuoteRiskPolicyV2,
) -> dict[str, Any]:
    """Pure separate risk commitment; does not rebuild or redefine economic plan."""
    if (type(context) is not PreparedFeeExecution or type(policy) is not BoundQuoteRiskPolicyV2
            or type(entrant) is not str or not entrant):
        raise ValueError("exact prepared bound context and risk policy required")
    config = context.config
    genesis = context.genesis()
    participant = {p.participant_id: p for p in genesis.participants}.get(entrant)
    if (
        type(config) is not FeeBoundExperimentConfig
        or config.fee_policy != policy.fee_policy
        or genesis.events or participant is None
        or participant.cash_minor <= 0 or any(participant.positions.values())
        or config.duration_ticks != policy.end + 1
        or config.equity_sample_interval_ticks != 1
        or any(s.lot_size != 1 for s in config.instruments)
    ):
        raise ValueError("unsupported bound quote-risk genesis or grid")
    return {
        "version": EXECUTION_VERSION,
        "run_id": config.run_id, "entrant_id": entrant,
        "risk_policy_sha256": policy.commitment,
        "fee_execution_binding": config.fee_execution_binding.record(),
        "bound_config_fingerprint": config_fingerprint(config),
        "economic_plan_sha256": context.expected_economic_plan_sha256,
        "source_sha256": context.expected_actual_source_sha256,
        "fee_policy": config.fee_policy, "fee_bps": config.fee_bps,
        "fee_denominator": FEE_DENOMINATOR, "settlement_provenance": PROVENANCE,
    }


def _require_risk_execution(
    context: PreparedFeeExecution, entrant: str, policy: BoundQuoteRiskPolicyV2,
    expected_risk_policy_sha256: str, expected_risk_execution_sha256: str,
) -> dict[str, Any]:
    identity = risk_execution_identity(context, entrant, policy)
    if (policy.commitment != expected_risk_policy_sha256
            or digest(identity) != expected_risk_execution_sha256):
        raise ValueError("predeclared bound risk commitment differs")
    return identity


@dataclass(frozen=True, slots=True)
class ExitDepth:
    """Private pure projection input populated only from actual third-party book."""

    instrument_id: str
    quantity: int
    halted: bool
    # Immutable resting bid tuples: price_ticks, FIFO sequence, remaining unit shares.
    bids: tuple[tuple[int, int, int], ...]


def project_exit(
    books: tuple[ExitDepth, ...], fee_bps: int, initial_remainder: int,
) -> dict[str, Any]:
    """Use the provider's independent pure charge function on LOCAL copied carry.

    The caller supplies actual third-party resting depth. No fee trace or
    account object is supplied or mutated. Counterfactual output is not paid.
    """
    if type(books) is not tuple or any(type(b) is not ExitDepth for b in books):
        raise ValueError("exact immutable depth required")
    for book in books:
        if (
            type(book.instrument_id) is not str or not book.instrument_id
            or type(book.quantity) is not int or book.quantity < 0
            or type(book.halted) is not bool or type(book.bids) is not tuple
            or any(
                type(item) is not tuple or len(item) != 3
                or any(type(v) is not int for v in item)
                or item[0] <= 0 or item[1] < 0 or item[2] <= 0
                for item in book.bids
            )
            or len({item[1] for item in book.bids}) != len(book.bids)
        ):
            raise ValueError("invalid hypothetical exit input")
    if len({b.instrument_id for b in books}) != len(books):
        raise ValueError("duplicate hypothetical instrument")
    # Validate the committed rate/remainder even on a cash-only/no-fill point.
    project_carry_fee(0, fee_bps, initial_remainder)
    remainder = initial_remainder
    gross_total = fee_total = 0
    full = True
    details = []
    for book in sorted(books, key=lambda x:x.instrument_id):
        remaining = book.quantity
        gross = fee = 0
        before = remainder
        if not book.halted:
            for price, _seq, qty in sorted(book.bids, key=lambda x:(-x[0],x[1])):
                take = min(remaining,qty)
                if not take:
                    break
                notional = price*take
                charge,remainder = project_carry_fee(notional,fee_bps,remainder)
                gross += notional
                fee += charge
                remaining -= take
        details.append({
            "instrument_id":book.instrument_id, "immediate_sale_quantity":book.quantity-remaining,
            "residual_unsold_quantity":remaining, "counterfactual_gross_minor":gross,
            "counterfactual_fee_minor":fee, "hypothetical_remainder_before":before,
            "hypothetical_remainder_after":remainder,
        })
        gross_total += gross
        fee_total += fee
        full &= remaining == 0
    return {
        "hypothetical_initial_remainder":initial_remainder,
        "hypothetical_final_remainder":remainder,
        "counterfactual_gross_minor":gross_total,
        "counterfactual_fee_minor":fee_total,
        "fully_immediately_executable":full, "positions":details,
    }


def _require_trace_identity(
    identity: FeeTraceIdentityV2, context: PreparedFeeExecution, head_sequence: int,
    head_sha256: str,
) -> None:
    config = context.config
    if (
        type(identity) is not FeeTraceIdentityV2
        or identity.run_id != config.run_id
        or identity.fee_execution_binding != config.fee_execution_binding
        or identity.bound_config_fingerprint != config_fingerprint(config)
        or identity.actual_source_sha256 != context.expected_actual_source_sha256
        or identity.economic_plan_sha256 != context.expected_economic_plan_sha256
        or identity.fee_policy != config.fee_policy
        or identity.fee_bps != config.fee_bps
        or identity.fee_denominator != FEE_DENOMINATOR
        or identity.verified_head_sequence != head_sequence
        or identity.verified_head_sha256 != head_sha256
    ):
        raise ValueError("independent fee provider identity differs")


@dataclass(frozen=True, slots=True)
class _CutLocation:
    sequence: int
    event_hash_sha256: str
    tick: int


def _require_cut_identity(
    cut: FeeSettlementCutV2, identity: FeeTraceIdentityV2, location: _CutLocation,
    account_ids: set[str], trade_count: int, last_paid_cursor: tuple[int,int] | None,
) -> None:
    if (
        type(cut) is not FeeSettlementCutV2
        or cut.sequence != location.sequence or cut.event_hash_sha256 != location.event_hash_sha256
        or cut.tick != location.tick or not 1 <= cut.sequence <= identity.verified_head_sequence
        or cut.fee_execution_binding != identity.fee_execution_binding
        or cut.bound_config_fingerprint != identity.bound_config_fingerprint
        or cut.fee_policy != identity.fee_policy or cut.fee_bps != identity.fee_bps
        or cut.fee_denominator != identity.fee_denominator
        or cut.trade_count != trade_count or cut.last_settlement_cursor != last_paid_cursor
        or type(cut.accounts) is not tuple or len(cut.accounts) != len(account_ids)
        or any(type(a) is not FeeAccountStateV2 or type(a.fee_remainder) is not int
               or not 0 <= a.fee_remainder < FEE_DENOMINATOR
               or any(type(v) is not int or v < 0 for v in (
                   a.cash_minor,a.cumulative_paid_fee_minor,a.cumulative_turnover_minor,
                   a.reserved_cash_minor,
               )) for a in cut.accounts)
        or {a.account_id for a in cut.accounts} != account_ids
        or sum(a.cumulative_paid_fee_minor for a in cut.accounts) != cut.system_fee_revenue_minor
    ):
        raise ValueError("independent fee cut identity/ledger scope differs")


def _normalized_positions(values: dict[str,int]) -> tuple[tuple[str,int],...]:
    return tuple((s,q) for s,q in sorted(values.items()) if q)


def _reconcile_cut(
    run: ExperimentRun, cut: FeeSettlementCutV2, identity: FeeTraceIdentityV2,
    location: _CutLocation, account_ids: set[str], trade_count: int,
    last_paid_cursor: tuple[int,int] | None,
) -> None:
    """Only compare independently supplied paid state; never derive fees locally."""
    _require_cut_identity(cut,identity,location,account_ids,trade_count,last_paid_cursor)
    if (
        run.current_tick != location.tick or type(run.config) is not FeeBoundExperimentConfig
        or config_fingerprint(run.config) != identity.bound_config_fingerprint
    ):
        raise ValueError("bound book replay config/cut differs")
    for a in cut.accounts:
        actual = run.account(a.account_id)
        if (
            actual.cash_minor, _normalized_positions(actual.positions), actual.fee_remainder,
            actual.reserved_cash_minor, _normalized_positions(actual.reserved_positions),
        ) != (a.cash_minor,a.positions,a.fee_remainder,a.reserved_cash_minor,a.reserved_positions):
            raise ValueError("actual replayed account differs from independent fee cut")
    if (
        run._market.fee_revenue_minor != cut.system_fee_revenue_minor
        or replayed_fee_state_sha256(run,account_ids) != cut.independent_fee_state_sha256
    ):
        raise ValueError("actual system fee/remainder digest differs at risk cut")
    # Actual private replay journal hash prefix (the reducer independently made
    # postings); fingerprint extends cache only, not paid settlement state.
    journal = run._market._exchange._ledger._journal
    if len(journal) != cut.journal_entries or journal.fingerprint() != cut.journal_sha256:
        raise ValueError("actual paid journal differs from independent fee cut")


def _capture(
    run: ExperimentRun, entrant: str, policy: BoundQuoteRiskPolicyV2,
    latest: dict[str,Trade], independent: dict[str,Trade], cut: FeeSettlementCutV2,
    *, skip_unheld_quote_projection: bool = False,
) -> dict[str,Any]:
    """Only after the exact cut has been reconciled with actual replay state."""
    tick = run.current_tick
    own = next(a for a in cut.accounts if a.account_id == entrant)
    positions = dict(own.positions)
    quote_twice = own.cash_minor * 2
    support = True
    rows = []
    exit_books: list[ExitDepth] = []
    market = run._market
    exchange = market._exchange
    with run._lock, market._lock, exchange._lock:
        _, old = run.value_portfolio(entrant)
        for spec in sorted(run.config.instruments,key=lambda x:x.instrument_id):
            symbol = spec.instrument_id
            held = positions.get(symbol,0)
            if held < 0 or held % spec.lot_size:
                raise ValueError("unsupported short or non-lot position")
            state = market._states[symbol]
            last = latest.get(symbol)
            if last is None:
                if state.last_trade_tick is not None:
                    raise ValueError("last print missing from actual replay")
            elif last.executed_at != state.last_trade_tick or last.price_ticks != state.last_price_ticks:
                raise ValueError("last actual print differs from reconstructed market")
            all_orders = list(exchange._books[symbol].state_view().iter_resting())
            if any(q <= 0 or q % spec.lot_size or not 0 <= o.submitted_at <= tick
                   or not spec.min_price_ticks <= o.price_ticks <= spec.max_price_ticks
                   for o,q,_ in all_orders):
                raise ValueError("invalid reconstructed resting state")
            # Presence of all actual resting entries and latest print was
            # checked above. For an unheld symbol without an entrant print,
            # none of the downstream quote/exit fields can be emitted or
            # change portfolio values; retain future-print validation.
            if skip_unheld_quote_projection and not held:
                checked_print = _print_info(
                    last, entrant, tick, held, policy.small_print_bps_of_held_quantity,
                )
                if not (checked_print and checked_print["entrant_involved"]):
                    continue
            other = [(o,q,seq) for o,q,seq in all_orders if o.participant_id != entrant]
            ours = [(o,q,seq) for o,q,seq in all_orders if o.participant_id == entrant]
            bid = _top(other,Side.BUY,tick,policy.maximum_quote_age_ticks)
            ask = _top(other,Side.SELL,tick,policy.maximum_quote_age_ticks)
            needed = ((held*policy.minimum_fresh_top_depth_bps_of_held_quantity
                       + BPS*spec.lot_size-1)//(BPS*spec.lot_size))*spec.lot_size
            quote_supported = held == 0 or (
                not state.trading_halted and bid is not None and ask is not None
                and bid["price_ticks"] < ask["price_ticks"]
                and bid["fresh_quantity"] >= needed and ask["fresh_quantity"] >= needed
            )
            midpoint_twice = None
            if held and quote_supported:
                assert bid is not None and ask is not None
                midpoint_twice = bid["price_ticks"]+ask["price_ticks"]
                quote_twice += held*midpoint_twice
            elif held:
                support = False
            last_info = _print_info(last,entrant,tick,held,policy.small_print_bps_of_held_quantity)
            if held or (last_info and last_info["entrant_involved"]):
                exit_books.append(ExitDepth(symbol,held,state.trading_halted,tuple(
                    (o.price_ticks,sequence,q) for o,q,sequence in other if o.side is Side.BUY
                )))
                flags = []
                if last_info and last_info["small_entrant_print"]:
                    flags.append("small_entrant_involved_last_print")
                if held and not quote_supported:
                    flags.append("unsupported_independent_quote_mark")
                rows.append({
                    "instrument_id":symbol,"held_quantity":held,
                    "independent_bid":bid,"independent_ask":ask,
                    "own_bid_excluded":_top(ours,Side.BUY,tick,policy.maximum_quote_age_ticks),
                    "own_ask_excluded":_top(ours,Side.SELL,tick,policy.maximum_quote_age_ticks),
                    "trading_halted":state.trading_halted,"needed_fresh_depth":needed,
                    "quote_supported":quote_supported,"quote_midpoint_ticks_x2":midpoint_twice,
                    "last_paid_print":last_info,
                    "last_third_party_print":_print_info(
                        independent.get(symbol),entrant,tick,held,
                        policy.small_print_bps_of_held_quantity),
                    "flags":flags,
                })
    # Only use pure provider projection with copied *current actual* own carry.
    # No call to engine settlement, fee trace mutation or actual account changes.
    projection = project_exit(tuple(exit_books),cut.fee_bps,own.fee_remainder)
    details = {p["instrument_id"]:p for p in projection["positions"]}
    for row in rows:
        projected = details[row["instrument_id"]]
        row.update(projected)
        if projected["residual_unsold_quantity"]:
            row["flags"].append("residual_inventory_not_immediately_executable")
    partial_cash = own.cash_minor+projection["counterfactual_gross_minor"]-projection["counterfactual_fee_minor"]
    return {
        "tick":tick,"revision":run.market_revision,
        "through_timeline_sequence":cut.sequence,"through_timeline_sha256":cut.event_hash_sha256,
        "independent_fee_cut_sha256":cut.state_sha256,
        "independent_fee_state_sha256":cut.independent_fee_state_sha256,
        "paid_journal_sha256":cut.journal_sha256,"last_paid_cursor":cut.last_settlement_cursor,
        "actual_fee_pool_minor":cut.system_fee_revenue_minor,
        "settled_cash_minor":own.cash_minor,"paid_fees_minor":own.cumulative_paid_fee_minor,
        "paid_turnover_minor":own.cumulative_turnover_minor,"actual_fee_remainder":own.fee_remainder,
        "old_last_trade_mark_equity_minor":old.equity_minor,
        "quote_mark_equity_minor_x2":quote_twice if support else None,"quote_supported":support,
        "counterfactual_partial_cash_minor_not_bound":partial_cash,
        "counterfactual_full_equity_minor":partial_cash if projection["fully_immediately_executable"] else None,
        "fully_immediately_executable":projection["fully_immediately_executable"],
        "counterfactual_exit_fee_minor":projection["counterfactual_fee_minor"],
        "hypothetical_initial_remainder":projection["hypothetical_initial_remainder"],
        "hypothetical_final_remainder":projection["hypothetical_final_remainder"],
        "positions_and_prints":rows,
    }


def _hash_hex(value: Any) -> str:
    if type(value) is not bytes or len(value) != 32:
        raise ValueError("invalid actual durable hash")
    return value.hex()


def _require_snapshot(store: _HybridReadStore, context: PreparedFeeExecution,
                      identity: FeeTraceIdentityV2) -> int:
    if (
        not store._connection.in_transaction
        or store._connection.execute("PRAGMA query_only").fetchone()[0] != 1
        or store._connection.execute("PRAGMA user_version").fetchone()[0] != 14
    ):
        raise ValueError("bound risk requires private fixed V14 read-only snapshot")
    start = context.verify_store_opening(store)
    head = store.timeline_head_sequence(context.config.run_id)
    row = store.timeline_record(context.config.run_id,head,include_trades=False)
    if row is None or not store.verify_hash_chain(context.config.run_id):
        raise ValueError("missing or invalid actual bound risk chain")
    _require_trace_identity(identity,context,head,_hash_hex(row["event_hash"]))
    return start


def _collect_locations(store: SQLiteStore, run_id: str, policy: BoundQuoteRiskPolicyV2,
                       identity: FeeTraceIdentityV2) -> list[_CutLocation]:
    """Select exact inclusive event cuts just BEFORE next durable advance."""
    tick = seq = 0
    head = ""
    locations = []
    for raw in store.iter_timeline(run_id,include_trades=False):
        row = cast(dict[str,Any],raw)
        if row["sequence"] != seq+1:
            raise ValueError("bound risk durable cut sequence gap")
        if row["event_type"] == "advance":
            if row["payload"] != {"until_tick":tick+1,"max_events":None}:
                raise ValueError("bound risk requires one sequential market advance")
            if policy.formal_start_tick <= tick <= policy.end:
                locations.append(_CutLocation(seq,head,tick))
            tick += 1
        if row["tick"] != tick:
            raise ValueError("bound risk actual cut tick differs")
        seq = row["sequence"]
        head = _hash_hex(row["event_hash"])
    if (tick != policy.end+1 or seq != identity.verified_head_sequence
            or head != identity.verified_head_sha256
            or [c.tick for c in locations] != list(range(policy.formal_start_tick,policy.end+1))):
        raise ValueError("bound risk required closed market grid incomplete")
    return [*locations,_CutLocation(seq,head,tick)]


def _read_one(cuts: Iterator[FeeSettlementCutV2]) -> FeeSettlementCutV2:
    cut = next(cuts,None)
    if cut is None:
        raise ValueError("independent fee provider omitted requested risk cut")
    return cut


def replay_fee_bound_quote_risk_v2(
    database: Path, context: PreparedFeeExecution, entrant: str, policy: BoundQuoteRiskPolicyV2,
    *, expected_risk_policy_sha256: str, expected_risk_execution_sha256: str,
    shared_verified_trace: FeeSettlementTraceV2 | None = None,
    skip_unheld_quote_projection: bool = False,
) -> dict[str,Any]:
    """Experimental operator-only offline replay; no positive bound-fill proof yet.

    Two private read-only transactions on same immutable chain and exact head.
    The default instantiates its independent fee provider here. A separate\n    explicit local operator path may reuse the exact still-open verified trace;\n    this function still opens and validates its own bound book snapshot.
    """
    if type(skip_unheld_quote_projection) is not bool:
        raise ValueError("exact optional risk projection policy required")
    if shared_verified_trace is not None and type(shared_verified_trace) is not FeeSettlementTraceV2:
        raise ValueError("exact independently verified shared fee trace required")
    execution = _require_risk_execution(context,entrant,policy,expected_risk_policy_sha256,
                                        expected_risk_execution_sha256)
    config = context.config
    genesis = context.genesis()
    participants = {p.participant_id:p for p in genesis.participants}
    if len(participants) != len(genesis.participants):
        raise ValueError("duplicate bound participant")
    account_ids = set(participants)
    trace_scope = (
        FeeSettlementTraceV2(database,context) if shared_verified_trace is None
        else nullcontext(shared_verified_trace.require_reusable_snapshot(database,context))
    )
    with trace_scope as trace, closing(_HybridReadStore(database)) as store:
        identity = trace.identity
        if _require_snapshot(store,context,identity) != trace.start_sequence:
            raise ValueError("bound risk and fee trace opening cut differs")
        locations = _collect_locations(store,config.run_id,policy,identity)
        cuts = trace.iter_cuts(c.sequence for c in locations)
        location_idx = 0
        run = ExperimentRun(config)
        executor = RunManager()
        registered: set[str] = set()
        latest: dict[str,Trade] = {}
        independent: dict[str,Trade] = {}
        rows: list[dict[str,Any]] = []
        sequence = trade_count = 0
        head = ""
        last_paid_cursor: tuple[int,int] | None = None
        started = False
        for raw in store.iter_timeline(config.run_id,include_trades=True):
            row = cast(dict[str,Any],raw)
            if row["sequence"] != sequence+1:
                raise ValueError("bound risk event sequence gap")
            kind,payload = row["event_type"],row["payload"]
            if kind == "run_created":
                if (sequence != 0 or not RunManager._matches_config_payload(config,payload)):
                    raise ValueError("bound risk actual genesis config differs")
            elif kind == "participant_registered":
                pid = payload["participant_id"]
                p = participants.get(pid)
                if (p is None or pid in registered or started
                        or payload["initial_cash_minor"] != p.cash_minor
                        or payload["initial_positions"] != p.positions
                        or sorted(payload["scopes"]) != sorted(p.scopes)):
                    raise ValueError("bound risk actual genesis allocation differs")
                run.register_participant(pid,p.cash_minor,p.positions)
                registered.add(pid)
            elif kind == "start":
                if started or registered != account_ids:
                    raise ValueError("bound risk start before committed roster")
                run.start()
                started = True
                if row["response"] != {"status":run.status.value}:
                    raise ValueError("bound risk start response differs")
            elif kind == "advance":
                if not started or payload != {"until_tick":run.current_tick+1,"max_events":None}:
                    raise ValueError("bound risk actual advance cadence differs")
                if policy.formal_start_tick <= run.current_tick <= policy.end:
                    location = _CutLocation(sequence,head,run.current_tick)
                    if locations[location_idx] != location:
                        raise ValueError("bound risk actual closed cut differs")
                    cut = _read_one(cuts)
                    _reconcile_cut(run,cut,identity,location,account_ids,trade_count,last_paid_cursor)
                    if run.current_tick == policy.formal_start_tick:
                        own = next(a for a in cut.accounts if a.account_id == entrant)
                        if (own.cash_minor != participants[entrant].cash_minor or own.positions
                                or own.fee_remainder or own.cumulative_paid_fee_minor
                                or own.cumulative_turnover_minor or own.reserved_cash_minor
                                or own.reserved_positions):
                            raise ValueError("bound risk entrant not idle cash-only through history")
                    rows.append(_capture(run,entrant,policy,latest,independent,cut,
                                         skip_unheld_quote_projection=skip_unheld_quote_projection))
                    location_idx += 1
                actual = run.advance(payload["until_tick"])
                if RunManager._advance_response(actual) != row["response"]:
                    raise ValueError("bound risk actual advance differs")
            elif kind in ("submit_order","cancel_order"):
                pid,action_id = row["participant_id"],row["action_id"]
                if (not started or pid not in registered or not isinstance(action_id,str)
                        or payload.get("action_type") != kind
                        or row["request_hash"] != RunManager._request_fingerprint(payload)
                        or (pid == entrant and (
                            not policy.formal_start_tick < run.current_tick <= policy.end
                            or (run.current_tick-policy.formal_start_tick-1)%policy.decision_stride))):
                    raise ValueError("bound risk event action identity/cadence differs")
                principal = ParticipantPrincipal(config.run_id,pid,frozenset(participants[pid].scopes))
                receipt = executor._execute_action(run,principal,action_id,payload)
                if receipt != RunManager._receipt_from_record({**row,"run_id":config.run_id}):
                    raise ValueError("bound risk actual replay receipt differs")
                for i,trade in enumerate(receipt.trades):
                    # Only actual trade provenance/count. No duplicate fee arithmetic.
                    trade_count += 1
                    last_paid_cursor = (row["sequence"],i)
                    latest[trade.instrument_id] = trade
                    if entrant not in (trade.buyer_id,trade.seller_id):
                        independent[trade.instrument_id] = trade
            elif kind == "checkpoint_created":
                pass  # normal verified recovery and final fingerprint below
            else:
                raise ValueError("unsupported bound risk lifecycle event")
            if row["tick"] != run.current_tick:
                raise ValueError("bound risk actual event tick differs")
            sequence = row["sequence"]
            head = _hash_hex(row["event_hash"])
        final_location = _CutLocation(sequence,head,run.current_tick)
        if (run.status is not RunStatus.COMPLETED or final_location != locations[-1]
                or location_idx != len(locations)-1):
            raise ValueError("bound risk actual completed grid missing")
        final_cut = _read_one(cuts)
        _reconcile_cut(run,final_cut,identity,final_location,account_ids,trade_count,last_paid_cursor)
        if next(cuts,None) is not None:
            raise ValueError("independent fee provider yielded extra risk cuts")
        recovered = RunManager(store).get_run(config.run_id)
        fingerprint = stream_state_fingerprint(run)
        if (type(recovered.config) is not FeeBoundExperimentConfig or recovered.config != config
                or fingerprint != stream_state_fingerprint(recovered)):
            raise ValueError("bound risk differs from normal independent recovery")
        samples = [s for s in recovered.equity_samples(entrant)
                   if policy.formal_start_tick <= s.point.tick <= policy.end+1]
        if ([s.point.tick for s in samples] != list(range(policy.formal_start_tick,policy.end+2))
                or samples[-1].point.equity_minor != samples[-2].point.equity_minor
                or samples[-1].market_revision != samples[-2].market_revision
                or [(s.point.tick,s.point.equity_minor,s.market_revision) for s in samples[:-1]]
                   != [(r["tick"],r["old_last_trade_mark_equity_minor"],r["revision"]) for r in rows]):
            raise ValueError("bound risk disagrees with actual marked sample grid")
        _reconcile_cut(recovered,final_cut,identity,final_location,account_ids,trade_count,last_paid_cursor)
        _require_snapshot(store,context,identity)
        final = next(a for a in final_cut.accounts if a.account_id == entrant)
        if shared_verified_trace is not None:
            shared_verified_trace.require_reusable_snapshot(database,context)

    decision = rows[::policy.decision_stride]
    quote_market = _metrics(rows,"quote_mark_equity_minor_x2",2)
    quote_decision = _metrics(decision,"quote_mark_equity_minor_x2",2) if quote_market is not None else None
    exit_market = _metrics(rows,"counterfactual_full_equity_minor",1)
    exit_decision = _metrics(decision,"counterfactual_full_equity_minor",1) if exit_market is not None else None
    initial_cash = participants[entrant].cash_minor
    cash_only = not final.positions
    return {
        "version":VERSION,"policy":asdict(policy),"execution_identity":execution,
        "risk_execution_sha256":expected_risk_execution_sha256,
        "fee_trace_identity":asdict(identity),"state_fingerprint":fingerprint,
        "ranking_eligible":False,"score_eligible":False,
        "coverage":{"expected_market_points":len(rows),
                    "supported_quote_points":sum(r["quote_supported"] for r in rows),
                    "expected_decision_points":len(decision),
                    "supported_quote_decision_points":sum(r["quote_supported"] for r in decision),
                    "fully_executable_points":sum(r["fully_immediately_executable"] for r in rows)},
        "quote_market_curve":quote_market,"quote_decision_curve":quote_decision,
        "counterfactual_full_execution_market_curve":exit_market,
        "counterfactual_full_execution_decision_curve":exit_decision,
        "old_last_trade_market_curve":_metrics(rows,"old_last_trade_mark_equity_minor",1),
        "old_last_trade_decision_curve":_metrics(decision,"old_last_trade_mark_equity_minor",1),
        "actual_paid_settlement":{"cash_minor":final.cash_minor,"positions":dict(final.positions),
            "paid_fees_minor":final.cumulative_paid_fee_minor,"paid_turnover_minor":final.cumulative_turnover_minor,
            "fee_remainder":final.fee_remainder,"fee_pool_minor":final_cut.system_fee_revenue_minor,
            "fee_state_sha256":final_cut.independent_fee_state_sha256,
            "actually_cash_only":cash_only,
            "actual_cash_only_return":(final.cash_minor-initial_cash)/initial_cash if cash_only else None},
        "warning":"research quote mark coverage is not guaranteed execution; hypothetical carry/fees never actual; no rank",
        "rows_sha256":digest(rows),"rows":rows,
    }
