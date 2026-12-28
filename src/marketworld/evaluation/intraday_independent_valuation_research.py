"""Opt-in research-only risk observations reconstructed from actual durable commands.

No endpoint, admission, participant scoring, default metric or matching changes.
Quote support and executable depth sensitivity are deliberately separate.
This prototype supports the PR63 no-typed-events, legacy per-fill-floor genesis
only; do not silently use it for the account-wide carry-fee policy.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from typing import Any, cast

from marketworld.evaluation.audit import audit_metrics
from marketworld.evaluation.metrics import EquityPoint, EvaluationInputError, evaluate_equity_curve
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Order, Side, Trade
from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun, RunStatus
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.v10_init import InitManifest

VERSION = "intraday-independent-quote-risk-v1-research"
FEE_POLICY = "legacy-per-fill-floor-bps-v1"
BPS = 10000


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value: Any) -> str:
    return sha256(_canonical(value)).hexdigest()


@dataclass(frozen=True, slots=True)
class RiskPolicy:
    formal_start_tick: int
    market_windows: int
    decision_stride: int
    minimum_fresh_top_depth_bps_of_held_quantity: int
    maximum_quote_age_ticks: int
    small_print_bps_of_held_quantity: int
    version: str = VERSION
    fee_policy: str = FEE_POLICY

    def __post_init__(self) -> None:
        ints = (
            self.formal_start_tick, self.market_windows, self.decision_stride,
            self.minimum_fresh_top_depth_bps_of_held_quantity, self.maximum_quote_age_ticks,
            self.small_print_bps_of_held_quantity,
        )
        if (any(type(v) is not int for v in ints) or self.version != VERSION
                or self.fee_policy != FEE_POLICY or self.formal_start_tick < 0
                or not 1 <= self.market_windows <= 720
                or not 1 <= self.decision_stride <= self.market_windows
                or self.market_windows % self.decision_stride != 0
                or not 1 <= self.minimum_fresh_top_depth_bps_of_held_quantity <= BPS
                or not 0 <= self.maximum_quote_age_ticks <= 720
                or not 1 <= self.small_print_bps_of_held_quantity <= BPS):
            raise ValueError("invalid exact risk research policy")

    @property
    def commitment(self) -> str:
        return digest(asdict(self))

    @property
    def end(self) -> int:
        return self.formal_start_tick + self.market_windows


def _top(orders: list[tuple[Order, int, int]], side: Side, tick: int,
         max_age: int) -> dict[str, int] | None:
    pool = [(o, qty) for o, qty, _ in orders if o.side is side]
    if not pool:
        return None
    px = (max if side is Side.BUY else min)(o.price_ticks for o, _ in pool)
    at_price = [(o, qty) for o, qty in pool if o.price_ticks == px]
    return {
        "price_ticks": px,
        "quantity": sum(qty for _, qty in at_price),
        "fresh_quantity": sum(qty for o, qty in at_price if tick - o.submitted_at <= max_age),
        "oldest_age_ticks": max(tick - o.submitted_at for o, _ in at_price),
        "newest_age_ticks": min(tick - o.submitted_at for o, _ in at_price),
    }


def _print_info(trade: Trade | None, entrant: str, tick: int,
                held: int, small_bps: int) -> dict[str, Any] | None:
    if trade is None:
        return None
    if not 0 <= trade.executed_at <= tick:
        raise ValueError("future print in risk observation")
    involved = entrant in (trade.buyer_id, trade.seller_id)
    small = held > 0 and trade.quantity * BPS <= held * small_bps
    return {
        "trade_id": trade.trade_id, "tick": trade.executed_at,
        "age_ticks": tick - trade.executed_at, "quantity": trade.quantity,
        "price_ticks": trade.price_ticks, "entrant_involved": involved,
        "small_relative_to_holding": small,
        "small_entrant_print": involved and small,
    }


def _capture(run: ExperimentRun, entrant: str, policy: RiskPolicy,
             latest: dict[str, Trade], independent: dict[str, Trade],
             ledger_cash: int, ledger_positions: dict[str, int],
             paid_fees: int, paid_turnover: int, sequence: int, head_sha: str) -> dict[str, Any]:
    """Read exact post-all-actions book of replayed state; no live observations supplied."""
    tick = run.current_tick
    account = run.account(entrant)
    positions = {s: q for s, q in account.positions.items() if q}
    if account.cash_minor != ledger_cash or positions != {s:q for s,q in ledger_positions.items() if q}:
        raise ValueError("paid trade accounting differs from actual account at risk cut")
    _, old = run.value_portfolio(entrant)
    quote_twice = account.cash_minor * 2
    partial_cash = account.cash_minor
    support = True
    full_execution = True
    rows = []
    market = run._market
    exchange = market._exchange
    with run._lock, market._lock, exchange._lock:
        for spec in sorted(run.config.instruments, key=lambda x: x.instrument_id):
            symbol = spec.instrument_id
            held = positions.get(symbol, 0)
            if held < 0 or held % spec.lot_size:
                raise ValueError("unsupported short or non-lot position")
            state = market._states[symbol]
            last = latest.get(symbol)
            if last is None:
                if state.last_trade_tick is not None:
                    raise ValueError("last print missing from replay provenance")
            elif last.executed_at != state.last_trade_tick or last.price_ticks != state.last_price_ticks:
                raise ValueError("last actual print differs from replayed market")
            # The fair risk mark must not use participant orders, even if best.
            all_orders = list(exchange._books[symbol].state_view().iter_resting())
            if any(q <= 0 or q % spec.lot_size or not 0 <= o.submitted_at <= tick
                   or not spec.min_price_ticks <= o.price_ticks <= spec.max_price_ticks
                   for o, q, _ in all_orders):
                raise ValueError("invalid resting order state")
            other = [(o,q,seq) for o,q,seq in all_orders if o.participant_id != entrant]
            bid = _top(other, Side.BUY, tick, policy.maximum_quote_age_ticks)
            ask = _top(other, Side.SELL, tick, policy.maximum_quote_age_ticks)
            own_bid = _top([(o,q,seq) for o,q,seq in all_orders if o.participant_id == entrant],
                           Side.BUY, tick, policy.maximum_quote_age_ticks)
            own_ask = _top([(o,q,seq) for o,q,seq in all_orders if o.participant_id == entrant],
                           Side.SELL, tick, policy.maximum_quote_age_ticks)
            needed = ((held * policy.minimum_fresh_top_depth_bps_of_held_quantity
                       + BPS * spec.lot_size - 1) // (BPS * spec.lot_size)) * spec.lot_size
            quote_supported = held == 0 or (
                not state.trading_halted and bid is not None and ask is not None
                and bid["price_ticks"] < ask["price_ticks"]
                and bid["fresh_quantity"] >= needed and ask["fresh_quantity"] >= needed
            )
            midpoint_twice = None
            if held and quote_supported:
                assert bid is not None and ask is not None
                midpoint_twice = bid["price_ticks"] + ask["price_ticks"]
                quote_twice += held * midpoint_twice
            elif held:
                support = False
            # Actual available third-party bids, INCLUDING old still-live quotes.
            # These are counterfactual immediate sales, not performed or guarantees.
            remaining, proceeds, fees = held, 0, 0
            if not state.trading_halted:
                for order, qty, sequence_id in sorted(
                    (item for item in other if item[0].side is Side.BUY),
                    key=lambda item: (-item[0].price_ticks, item[2]),
                ):
                    take = min(remaining, qty)
                    if not take:
                        break
                    n = order.price_ticks * take
                    proceeds += n
                    fees += n * run.config.fee_bps // BPS
                    remaining -= take
            partial_cash += proceeds - fees
            full_execution &= remaining == 0
            flags = []
            last_info = _print_info(last, entrant, tick, held, policy.small_print_bps_of_held_quantity)
            if last_info and last_info["small_entrant_print"]:
                flags.append("small_entrant_involved_last_print")
            if held and not quote_supported:
                flags.append("unsupported_independent_quote_mark")
            if remaining:
                flags.append("residual_inventory_not_immediately_executable")
            # Held positions and print provenance matter at every close, even if
            # later actual liquidation leaves no position in terminal report.
            if held or (last_info and last_info["entrant_involved"]):
                rows.append({
                    "instrument_id": symbol, "held_quantity": held,
                    "independent_bid": bid, "independent_ask": ask,
                    "own_bid_excluded": own_bid, "own_ask_excluded": own_ask,
                    "trading_halted": state.trading_halted, "needed_fresh_depth": needed,
                    "quote_supported": quote_supported, "quote_midpoint_ticks_x2": midpoint_twice,
                    "last_paid_print": last_info,
                    "last_third_party_print": _print_info(
                        independent.get(symbol), entrant, tick, held,
                        policy.small_print_bps_of_held_quantity),
                    "immediate_sale_quantity": held - remaining,
                    "residual_unsold_quantity": remaining,
                    "counterfactual_gross_minor": proceeds,
                    "counterfactual_fee_minor": fees,
                    "flags": flags,
                })
    return {
        "tick": tick, "revision": run.market_revision,
        "through_timeline_sequence": sequence, "through_timeline_sha256": head_sha,
        "settled_cash_minor": account.cash_minor, "paid_fees_minor": paid_fees,
        "paid_turnover_minor": paid_turnover,
        "old_last_trade_mark_equity_minor": old.equity_minor,
        "quote_mark_equity_minor_x2": quote_twice if support else None,
        "quote_supported": support,
        "counterfactual_partial_cash_minor_not_bound": partial_cash,
        "counterfactual_full_equity_minor": partial_cash if full_execution else None,
        "fully_immediately_executable": full_execution,
        "positions_and_prints": rows,
    }


def _metrics(rows: list[dict[str, Any]], field: str, scale: int) -> dict[str, Any] | None:
    if not rows or any(r[field] is None for r in rows):
        return None
    # Midpoints can be half a minor unit; use exact twice-minor integers and
    # report the scale explicitly. Ratio metrics are invariant to scaling.
    points = [EquityPoint(r["tick"], int(r[field])) for r in rows]
    try:
        result = evaluate_equity_curve(points)
        audit_metrics(points, result)
    except EvaluationInputError:
        return None
    values = asdict(result)
    return {
        "metric_version": values.pop("metric_version"),
        "value_scale": scale,
        "initial_equity_scaled_minor": values.pop("initial_equity_minor"),
        "final_equity_scaled_minor": values.pop("final_equity_minor"),
        **values,
    }


def replay_risk_observations(
    store: SQLiteStore, manifest: InitManifest, entrant: str, policy: RiskPolicy,
    *, expected_policy_sha256: str, expected_manifest_sha256: str,
) -> dict[str, Any]:
    """Genesis replay independent of live quote capture; fixed grid/identity, fail closed.

    Caller must freeze commitments before the run; checking their hashes is not
    independent proof of precommitment time. Intended for private operator
    research, not a public score or admission API. No typed scenario lifecycle
    events, no history entrant actions, PR63 legacy lot/fee contract only.
    """
    if (type(policy) is not RiskPolicy or policy.commitment != expected_policy_sha256
            or type(manifest) is not InitManifest
            or digest(manifest.model_dump(mode="json")) != expected_manifest_sha256
            or manifest.events or manifest.equity_sample_interval_ticks != 1
            or manifest.duration_ticks != policy.end + 1
            or any(s.lot_size != 1 for s in manifest.instruments)):
        raise ValueError("risk grid/manifest/policy commitment or supported genesis differs")
    config = ExperimentConfig(
        run_id=manifest.run_id, seed=manifest.seed,
        duration_ticks=manifest.duration_ticks, fee_bps=manifest.fee_bps,
        equity_sample_interval_ticks=manifest.equity_sample_interval_ticks,
        instruments=tuple(InstrumentSpec(**x.model_dump()) for x in manifest.instruments),
    )
    participants = {p.participant_id: p for p in manifest.participants}
    if (len(participants) != len(manifest.participants) or entrant not in participants
            or any(participants[entrant].positions.values()) or participants[entrant].cash_minor <= 0
            or len(config.instruments) != len({s.instrument_id for s in config.instruments})
            or len(store.list_runs()) != 1 or not store.verify_hash_chain(config.run_id)):
        raise ValueError("risk requires exact cash-only entrant genesis and verified one-run chain")
    run = ExperimentRun(config)
    executor = RunManager()
    registered: set[str] = set()
    latest: dict[str, Trade] = {}
    independent: dict[str, Trade] = {}
    paid_cash = participants[entrant].cash_minor
    paid_positions: dict[str, int] = {}
    paid_fees = paid_turnover = 0
    sequence = 0
    head_sha = ""
    rows: list[dict[str, Any]] = []
    started = False
    for raw in store.iter_timeline(config.run_id, include_trades=True):
        row = cast(dict[str, Any], raw)
        if row["sequence"] != sequence + 1:
            raise ValueError("durable risk replay gap")
        kind, payload = row["event_type"], row["payload"]
        if kind == "run_created":
            if row["sequence"] != 1 or payload != RunManager._config_payload(config):
                raise ValueError("risk genesis configuration differs")
        elif kind == "participant_registered":
            pid = payload["participant_id"]
            p = participants.get(pid)
            if (p is None or pid in registered or started
                    or payload["initial_cash_minor"] != p.cash_minor
                    or payload["initial_positions"] != p.positions
                    or sorted(payload["scopes"]) != sorted(p.scopes)):
                raise ValueError("risk genesis participant differs")
            run.register_participant(pid, p.cash_minor, p.positions)
            registered.add(pid)
        elif kind == "start":
            if started or registered != set(participants):
                raise ValueError("risk start before exact genesis")
            run.start()
            started = True
            if row["response"] != {"status":run.status.value}:
                raise ValueError("risk start response differs")
        elif kind == "advance":
            if not started or payload != {"until_tick":run.current_tick+1,"max_events":None}:
                raise ValueError("risk needs exact sequential market grid")
            if policy.formal_start_tick <= run.current_tick <= policy.end:
                rows.append(_capture(run, entrant, policy, latest, independent,
                                     paid_cash, paid_positions, paid_fees, paid_turnover,
                                     sequence, head_sha))
            result = run.advance(payload["until_tick"])
            if RunManager._advance_response(result) != row["response"]:
                raise ValueError("risk actual advance differs")
        elif kind in ("submit_order", "cancel_order"):
            pid, action_id = row["participant_id"], row["action_id"]
            if (not started or pid not in registered or not isinstance(action_id,str)
                    or payload.get("action_type") != kind
                    or row["request_hash"] != RunManager._request_fingerprint(payload)
                    or (pid == entrant and (
                        not policy.formal_start_tick < run.current_tick <= policy.end
                        or (run.current_tick-policy.formal_start_tick-1)%policy.decision_stride))):
                raise ValueError("risk actual order identity/cadence differs")
            p = participants[pid]
            principal = ParticipantPrincipal(config.run_id,pid,frozenset(p.scopes))
            receipt = executor._execute_action(run,principal,action_id,payload)
            if receipt != RunManager._receipt_from_record({**row,"run_id":config.run_id}):
                raise ValueError("risk actual paid receipt differs")
            for trade in receipt.trades:
                latest[trade.instrument_id] = trade
                if entrant not in (trade.buyer_id,trade.seller_id):
                    independent[trade.instrument_id] = trade
                    continue
                n = trade.price_ticks * trade.quantity
                fee = n * config.fee_bps // BPS
                sign = 1 if trade.buyer_id == entrant else -1
                paid_cash += -sign * n - fee
                paid_positions[trade.instrument_id] = paid_positions.get(trade.instrument_id,0) + sign * trade.quantity
                paid_fees += fee
                paid_turnover += n
        elif kind == "checkpoint_created":
            # Full independent recovery below authenticates any checkpoint too.
            pass
        else:
            raise ValueError("unsupported risk replay event")
        if row["tick"] != run.current_tick:
            raise ValueError("risk replay tick differs")
        sequence = row["sequence"]
        head_sha = bytes(row["event_hash"]).hex()
    if (run.status is not RunStatus.COMPLETED or run.current_tick != policy.end + 1
            or [r["tick"] for r in rows] != list(range(policy.formal_start_tick,policy.end+1))):
        raise ValueError("risk closing tick coverage incomplete")
    recovered = RunManager(store).get_run(config.run_id)
    fingerprint = stream_state_fingerprint(run)
    if fingerprint != stream_state_fingerprint(recovered):
        raise ValueError("risk replay differs from independent normal recovery")
    samples = [s for s in recovered.equity_samples(entrant)
               if policy.formal_start_tick <= s.point.tick <= policy.end + 1]
    if ([s.point.tick for s in samples] != list(range(policy.formal_start_tick, policy.end+2))
            or samples[-1].point.equity_minor != samples[-2].point.equity_minor
            or samples[-1].market_revision != samples[-2].market_revision
            or [(s.point.tick,s.point.equity_minor,s.market_revision) for s in samples[:-1]]
                != [(r["tick"],r["old_last_trade_mark_equity_minor"],r["revision"]) for r in rows]):
        raise ValueError("risk replay disagrees with immutable original mark samples")
    final = recovered.account(entrant)
    if final.cash_minor != paid_cash or {s:q for s,q in final.positions.items() if q} != {s:q for s,q in paid_positions.items() if q}:
        raise ValueError("risk terminal paid settlement differs")
    if not store.verify_hash_chain(config.run_id):
        raise ValueError("risk evidence changed")
    decision = rows[::policy.decision_stride]
    quote_count = sum(r["quote_supported"] for r in rows)
    executable_count = sum(r["fully_immediately_executable"] for r in rows)
    quote_market = _metrics(rows,"quote_mark_equity_minor_x2",2)
    # No use of a better-covered sub-grid to hide an unsupported market tick.
    quote_decision = _metrics(decision,"quote_mark_equity_minor_x2",2) if quote_market is not None else None
    exe_market = _metrics(rows,"counterfactual_full_equity_minor",1)
    exe_decision = _metrics(decision,"counterfactual_full_equity_minor",1) if exe_market is not None else None
    initial_cash = participants[entrant].cash_minor
    cash_only = not any(final.positions.values())
    return {
        "version": VERSION, "policy":asdict(policy), "policy_sha256":policy.commitment,
        "manifest_sha256":expected_manifest_sha256, "run_id":config.run_id,
        "entrant":entrant, "state_fingerprint":fingerprint, "verified_head_sha256":head_sha,
        "ranking_eligible":False, "score_eligible":False,
        "coverage":{"expected_market_points":len(rows),"supported_quote_points":quote_count,
                    "expected_decision_points":len(decision),
                    "supported_quote_decision_points":sum(r["quote_supported"] for r in decision),
                    "fully_executable_points":executable_count},
        "quote_market_curve":quote_market, "quote_decision_curve":quote_decision,
        "counterfactual_full_execution_market_curve":exe_market,
        "counterfactual_full_execution_decision_curve":exe_decision,
        "old_last_trade_market_curve":_metrics(rows,"old_last_trade_mark_equity_minor",1),
        "old_last_trade_decision_curve":_metrics(decision,"old_last_trade_mark_equity_minor",1),
        "actual_paid_settlement":{"cash_minor":paid_cash,"positions":{s:q for s,q in sorted(paid_positions.items()) if q},
            "paid_fees_minor":paid_fees,"paid_turnover_minor":paid_turnover,
            "actually_cash_only":cash_only,"actual_cash_only_return":(paid_cash-initial_cash)/initial_cash if cash_only else None},
        "warning":"quote support is not guaranteed execution; partial counterfactual cash not a liquidation bound; no imputed risk or rank",
        "rows_sha256":digest(rows), "rows":rows,
    }
