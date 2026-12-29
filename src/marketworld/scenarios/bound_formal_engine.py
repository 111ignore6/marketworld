"""Private composed formal-window engine, not a public launcher or admission.

Reuses the actual prepared V14 account-carry exchange and the historical
boundary; the caller must first authenticate the committed operator core.
A public transport must still enforce scoped visibility, receipt deadlines,
own-paid fee pages, private fact grants and terminal ACK. No such transport,
score or authorization is conferred by this module.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from time import perf_counter_ns
from typing import Any

from marketworld.market.models import Side
from marketworld.participants.service import ActionReceipt, ParticipantPrincipal, RunManager
from marketworld.runs.experiment import FeeBoundExperimentConfig, RunStatus
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios import background_market_carry_actor_research as actor
from marketworld.scenarios.bound_fee_history_writer import (
    ACTOR_POLICY, GROUP_TRADERS, verify_fee_bound_continuous_history,
)
from marketworld.scenarios.carry_actor_refresh_evidence import verify_carry_actor_refresh_order
from marketworld.scenarios.economic_trial import EconomicDecision, _specs
from marketworld.scenarios.economic_world import PublicSentiment
from marketworld.scenarios.endogenous_policy import EndogenousPolicy
from marketworld.scenarios.nominal_physical_adapter import (
    AcceptedPhysicalBoundary, NominalPhysicalAdapterV1, NominalPhysicalBranchV1,
)
from marketworld.scenarios.stimulus_projection import StimulusOrigin, StimulusProjectionV1
from marketworld.scenarios.windows import ENTRANT, Submit
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.hybrid_writer import _HybridWriteStore


VERSION = "bound-formal-private-engine-v1"
OFFSET = 120
WINDOWS = 720
DECISIONS = 180


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


@dataclass(frozen=True, slots=True)
class DurableCut:
    logical_tick: int
    head_sequence: int
    head_sha256: str
    revision: int


@dataclass(frozen=True, slots=True)
class FormalWindow:
    market_window: int
    decision_round: int | None
    cut: DurableCut
    public_bytes: bytes
    public_sha256: str
    tape_bytes: bytes
    background_bytes: bytes
    prior_close_bytes: bytes
    depth_capture_elapsed_ns: int
    maker_center_bytes: bytes | None = None


@dataclass(frozen=True, slots=True)
class AppliedDecision:
    """Operator-private actual receipts; do NOT send this object to an entrant."""
    decision_round: int
    origin_market_window: int
    origin_cut: DurableCut
    apply_cut: DurableCut
    decision_bytes: bytes
    receipts: tuple[ActionReceipt, ...]


@dataclass(frozen=True, slots=True)
class FormalFinal:
    cut: DurableCut
    state_fingerprint: str
    actual_actor_schedule_bytes: bytes
    role_sizing_audit_bytes: bytes


class BoundFormalEngine:
    """Actual integrated window state machine. Single trusted writer only.

    The exact historical report and same live sentiment must be supplied.
    The adapter is restricted to its committed nominal physical scenario;
    the fee edition must bind its core digest. The new public admission
    layer is intentionally absent; this does not enable any legacy Plan.
    """

    # Frozen public-known H/H0 subclasses manually initialize the legacy base.
    # They intentionally inherit the absent/default profile, without any new state.
    _endogenous: EndogenousPolicy | None = None
    _group_entrant_actions: bool = False
    _formal_group_traders: int = GROUP_TRADERS

    def __init__(
        self, manager: RunManager, context: PreparedFeeExecution,
        adapter: NominalPhysicalAdapterV1, roster: Sequence[actor.BackgroundTrader],
        principals: Mapping[str, ParticipantPrincipal], entrant: ParticipantPrincipal,
        sentiment: PublicSentiment, history_report: Mapping[str, Any],
        private_physical_path: Path, *, stimulus: StimulusProjectionV1,
        expected_stimulus_sha256: str, check_budget: Callable[[], None],
        endogenous: EndogenousPolicy | None = None,
        group_entrant_actions: bool = False,
        formal_group_traders: int = GROUP_TRADERS,
    ) -> None:
        if type(group_entrant_actions) is not bool:
            raise ValueError("exact optional entrant action group policy required")
        self._group_entrant_actions = group_entrant_actions
        if (type(formal_group_traders) is not int or formal_group_traders not in (GROUP_TRADERS, 128)
                or (formal_group_traders == 128 and (endogenous is None or not group_entrant_actions))):
            raise ValueError("formal group128 requires explicitly trusted local endogenous policy")
        self._formal_group_traders = formal_group_traders
        if (type(context) is not PreparedFeeExecution
                or type(adapter) is not NominalPhysicalAdapterV1
                or context.expected_economic_plan_sha256 != adapter.core_sha256
                or type(stimulus) is not StimulusProjectionV1
                or stimulus.core_sha256 != adapter.core_sha256
                or stimulus.authored_stimulus_sha256 != expected_stimulus_sha256
                or stimulus._adapter is not adapter or stimulus._last != 0
                or stimulus._branch is not None or stimulus._fact_origin is not None):
            raise ValueError("formal engine requires one core-bound fee and economic plan")
        manifest = context.genesis()
        world = adapter.baseline()
        config = context.config
        run_id = config.run_id
        run = manager.get_run(run_id)
        store = manager._store
        if (type(config) is not FeeBoundExperimentConfig or config != run.config
                or not isinstance(store, _HybridWriteStore)
                or store._connection.in_transaction
                or store._connection.execute("PRAGMA user_version").fetchone()[0] != 14
                or run.status is not RunStatus.RUNNING or run.current_tick != OFFSET
                or config.duration_ticks != OFFSET + WINDOWS + 1
                or config.seed != world.config.seed or config.fee_bps != world.config.fee_bps
                or config.instruments != _specs(world, "continuous-v1")
                or type(entrant) is not ParticipantPrincipal
                or entrant.participant_id != ENTRANT or entrant.run_id != run_id
                or stimulus._run_id != run_id):
            raise ValueError("formal engine requires exact live historical boundary and committed world")
        declared = {p.participant_id: p for p in manifest.participants}
        if (declared[ENTRANT].cash_minor != world.config.initial_participant_cash_minor
                or entrant.scopes != frozenset(declared[ENTRANT].scopes)):
            raise ValueError("formal entrant differs from committed genesis")
        roster, principals = tuple(roster), dict(principals)
        industries = {f.symbol: f.industry for f in world.firms}
        listed_shares = {f.symbol: f.shares for f in world.firms}
        if endogenous is not None and (
            type(endogenous) is not EndogenousPolicy or endogenous._reports_only
            or endogenous._shares != listed_shares
            or endogenous.audit_record() != history_report.get("endogenous_actor_audit")
            or endogenous.report_digest
            != history_report.get("actor_history", {}).get("as_of_report_digest")
        ):
            raise ValueError("endogenous formal continuation requires exact live historical audit")
        if (set(principals) != {a.participant_id for a in roster}
                or any(type(p) is not ParticipantPrincipal or p.run_id != run_id
                       or p.participant_id != pid or p.scopes != frozenset(declared[pid].scopes)
                       for pid, p in principals.items())):
            raise ValueError("formal background principals differ from committed genesis")
        check_budget()
        verified = verify_fee_bound_continuous_history(
            store, context, ENTRANT, world.history, roster, history_report,
            industries=industries, listed_shares=listed_shares,
            endogenous_profile=endogenous is not None,
        )
        if (verified.prefix.head_sequence != store.timeline_head_sequence(run_id)
                or verified.prefix.state_fingerprint != stream_state_fingerprint(run)):
            raise ValueError("live historical state differs from verified actual boundary")
        # Reconstruct only historical public sentiment, never future private truth.
        independent_sentiment = PublicSentiment(24)
        for public in world.history:
            independent_sentiment.update(public)
        if (type(sentiment) is not PublicSentiment or sentiment.windows_per_day != 24
                or any(getattr(sentiment, field) != getattr(independent_sentiment, field)
                       for field in ("_position", "_signals", "_seen", "_corrected"))):
            raise ValueError("formal sentiment differs from exact history")
        if private_physical_path.exists():
            raise ValueError("private physical branch must not overwrite prior evidence")
        self._manager, self._store = manager, store
        self._context, self._adapter = context, adapter
        self._stimulus = stimulus
        self._run_id = run_id
        self._roster, self._principals = roster, principals
        self._entrant, self._sentiment = entrant, sentiment
        self._endogenous = endogenous
        self._industries = industries
        self._private_physical_path = private_physical_path
        self._check_budget = check_budget
        self._completed_windows = 0
        self._completed_decisions = 0
        self._pending: FormalWindow | None = None
        self._published = False
        self._poisoned = False
        self._finished = False
        self._used_orders: set[str] = set()
        self._prior_closes: dict[str, actor.PriorTradedClose] = {}
        self._prior_close_bytes = b""
        self._role_sizing_audit: dict[str, dict[str, int]] = {}
        self._branch: NominalPhysicalBranchV1 | None = None
        self._last_cut = self._cut()

    @property
    def formal_group_traders(self) -> int:
        return self._formal_group_traders

    def _cut(self) -> DurableCut:
        if self._store._connection.in_transaction:
            raise RuntimeError("formal cut cannot hold a write transaction")
        run = self._manager.get_run(self._run_id)
        if run.config != self._context.config:
            raise RuntimeError("actual bound formal config changed")
        seq = self._store.timeline_head_sequence(self._run_id)
        row = self._store.timeline_record(self._run_id, seq, include_trades=False)
        if (row is None or row["tick"] != run.current_tick
                or type(row["event_hash"]) is not bytes or len(row["event_hash"]) != 32):
            raise RuntimeError("actual formal durable cut differs")
        return DurableCut(run.current_tick, seq, row["event_hash"].hex(), run.market_revision)

    def _require_cut(self, expected: DurableCut) -> None:
        if self._poisoned or self._finished or self._cut() != expected:
            raise RuntimeError("formal engine failed, ended, or durable cut changed")

    def _maker_center_references(self, market_window: int, logical_tick: int,
                                 true_references: Mapping[str, int]) -> Mapping[str, int] | None:
        return None

    def _maker_center_evidence(self, market_window: int, logical_tick: int,
                               shadow: Mapping[str, int] | None,
                               makers: list[dict[str, Any]] | None) -> bytes | None:
        return None

    def advance_background(self) -> FormalWindow:
        """Advance exactly one real window and freeze actual post-background cut.

        No entrant actions or network publication are performed. New public
        windows come only from the exact sequential stimulus projection bound
        to the same committed core, including due authored public events.
        Own fact is separately scoped to authenticated actual decision cut.
        """
        self._require_cut(self._last_cut)
        if self._pending is not None or self._completed_windows >= WINDOWS:
            raise RuntimeError("previous formal window not closed or horizon reached")
        self._check_budget()
        self._poisoned = True
        w = self._completed_windows + 1
        tick = OFFSET + w
        if (w - 1) % 24 == 0:
            self._prior_closes = actor.capture_prior_traded_closes(
                self._manager, self._run_id, tick - 1,
            )
            mapping = {symbol: asdict(value) for symbol, value in self._prior_closes.items()}
            self._prior_close_bytes = canonical({
                "market_window": w, "boundary": tick - 1, "mapping": mapping,
                "sha256": digest(canonical(mapping)),
            })
        public = self._stimulus.next_public(w, tick)
        if (public.day, public.window) != ((w - 1) // 24, (w - 1) % 24):
            raise RuntimeError("actual committed public row chronology differs")
        if self._endogenous is None:
            shadow = self._maker_center_references(w, tick, dict(public.reference_ticks))
        else:
            # This profile never uses the diagnostic counterfactual maker-center input.
            self._endogenous.advance_public(public)
            shadow = None
        maker_audit: list[dict[str, Any]] | None = [] if shadow is not None else None
        self._manager.advance_run(self._run_id, tick)
        sent = dict(self._sentiment.update(public))
        bg = actor.execute_background_window(
            self._manager, self._run_id, self._roster, self._principals,
            {} if self._endogenous is not None else dict(public.reference_ticks),
            self._context.config.seed, tick,
            group_traders=self._formal_group_traders,
            experimental_large_groups=self._formal_group_traders == 128,
            sentiments={symbol: sent[industry] for symbol, industry in self._industries.items()},
            maker_policy="inventory-v1", maker_quote_anchor_policy="reference-on-untraded-v1",
            willingness_policy="bounded-willingness-v1", role_sizing_policy="role-notional-sizing-v1",
            role_sizing_audit=self._role_sizing_audit, momentum_anchor_policy="prior-traded-close-v1",
            momentum_anchors=self._prior_closes, formal_tick_offset=OFFSET,
            windows_per_day=24, actor_refresh_policy=ACTOR_POLICY,
            maker_center_references=shadow, maker_center_audit=maker_audit,
            endogenous=self._endogenous,
        )
        cut = self._cut()
        run = self._manager.get_run(self._run_id)
        obs = self._manager.observation(self._entrant)
        if (cut.logical_tick != tick or obs.current_tick != tick
                or obs.market_revision != cut.revision or run.status is not RunStatus.RUNNING):
            raise RuntimeError("post-background actual observation differs")
        quotes = [asdict(q) for q in obs.instruments]
        depth_started = perf_counter_ns()
        depth = []
        for q in obs.instruments:
            bid = run.top_price_depth(q.instrument_id, Side.BUY)
            ask = run.top_price_depth(q.instrument_id, Side.SELL)
            depth.append({
                "instrument_id": q.instrument_id, "trading_halted": q.trading_halted,
                "bid": asdict(bid) if bid is not None else None,
                "ask": asdict(ask) if ask is not None else None,
            })
        depth_capture_elapsed_ns = perf_counter_ns() - depth_started
        tape = {
            "market_window": w, "logical_tick": tick, "market_revision": cut.revision,
            "quotes": quotes,
        }
        payload = canonical({
            **tape, "world": asdict(public), "aggregate_top_depth": depth,
            "prior_traded_close": json.loads(self._prior_close_bytes),
        })
        if self._cut() != cut:
            raise RuntimeError("public projection changed actual durable window")
        decision_round = (w - 1) // 4 + 1 if (w - 1) % 4 == 0 else None
        self._pending = FormalWindow(
            w, decision_round, cut, payload, digest(payload), canonical(tape) + b"\n",
            canonical(asdict(bg)), self._prior_close_bytes, depth_capture_elapsed_ns,
            self._maker_center_evidence(w, tick, shadow, maker_audit),
        )
        self._published = False
        self._last_cut = cut
        self._check_budget()
        self._poisoned = False
        return self._pending

    def own_fact(self, principal: ParticipantPrincipal, expected_cut: DurableCut) -> bytes | None:
        """Own private fact at the exact pending actual authorized origin.

        The bridge must authenticate the bearer and use the actual same principal
        instance (not an externally supplied participant identity or tick).
        Returned canonical bytes are never part of the public payload.
        """
        pending = self._pending
        if (principal is not self._entrant or pending is None
                or pending.decision_round is None or expected_cut != pending.cut):
            raise PermissionError("own fact requires authenticated same pending decision cut")
        self._require_cut(pending.cut)
        return self._stimulus.own_fact(principal, StimulusOrigin(
            pending.market_window, pending.cut.logical_tick,
            pending.decision_round, pending.cut.revision,
        ))

    def acknowledge_publication(self, public_sha256: str) -> None:
        """Record trusted in-process transport handoff, not a network receipt."""
        pending = self._pending
        if pending is None or self._published or public_sha256 != pending.public_sha256:
            raise ValueError("formal publication does not match exact frozen public bytes")
        self._require_cut(pending.cut)
        self._published = True

    def close_nondecision(self) -> None:
        pending = self._pending
        if pending is None or not self._published or pending.decision_round is not None:
            raise RuntimeError("not an acknowledged nondesignated window")
        self._require_cut(pending.cut)
        self._close_window()

    def apply_decision(self, decision_bytes: bytes) -> AppliedDecision:
        """Apply actual typed entrant actions only at the exact published stride-four cut.

        The outer trusted transport must verify identity, own-paid paging,
        origin/deadline and atomic decision handoff before calling. No fallback
        invalid/empty decision or auto-ACK is manufactured here.
        """
        pending = self._pending
        if pending is None or not self._published or pending.decision_round is None:
            raise RuntimeError("not an acknowledged designated decision window")
        self._require_cut(pending.cut)
        if type(decision_bytes) is not bytes:
            raise ValueError("formal decision requires actual immutable bytes")
        decision = EconomicDecision.model_validate_json(decision_bytes)
        n = pending.decision_round
        if (n != self._completed_decisions + 1 or decision.round != n
                or decision.observed_revision != pending.cut.revision):
            raise ValueError("formal decision round/origin revision differs")
        # Prevalidate all IDs before durable mutation; keep actual rejection
        # semantics (invalid funds/positions etc.) with the exchange itself.
        next_ids = self._used_orders.copy()
        for action in decision.actions:
            if isinstance(action, Submit):
                if action.order_id in next_ids:
                    raise ValueError("formal entrant submit order ID reused")
                next_ids.add(action.order_id)
        self._check_budget()
        self._poisoned = True
        receipts = self._apply_entrant_actions(decision)
        after = self._cut()
        if after.logical_tick != pending.cut.logical_tick:
            raise RuntimeError("actual decision applied outside designated logical tick")
        self._used_orders = next_ids
        self._completed_decisions += 1
        self._last_cut = after
        result = AppliedDecision(
            n, pending.market_window, pending.cut, after,
            canonical(decision.model_dump(mode="json")), tuple(receipts),
        )
        self._close_window()
        return result

    def _apply_entrant_actions(self, decision: EconomicDecision) -> list[ActionReceipt]:
        """Apply validated actions in original order; only the new local host opts in.

        A bounded FULL transaction encloses already-received action bytes only.
        No HTTP, entrant code or budget wait is inside. Ordinary market rejection
        remains a durable receipt. On exception never expose speculative state.
        """
        n = decision.round

        def execute() -> list[ActionReceipt]:
            receipts: list[ActionReceipt] = []
            for i, action in enumerate(decision.actions):
                aid = f"paced-http-full:{n}:{i}"
                oid = "entrant:" + action.order_id
                if isinstance(action, Submit):
                    rr = self._manager.submit_order(
                        self._entrant, aid, oid, action.instrument_id, Side(action.side),
                        action.price_ticks, action.quantity,
                    )
                else:
                    rr = self._manager.cancel_order(self._entrant, aid, oid)
                receipts.append(rr)
            return receipts

        if not self._group_entrant_actions or len(decision.actions) < 2:
            return execute()
        run = self._manager.get_run(self._run_id)
        try:
            with self._store.action_group():
                self._store.prefetch_absent_actions(self._run_id, tuple(
                    (self._entrant.participant_id, f"paced-http-full:{n}:{i}")
                    for i in range(len(decision.actions))
                ))
                receipts = execute()
            return receipts
        except BaseException:
            # The durable prefix is the only recoverable state after a
            # failed or uncertain group; do not reuse this manager.
            self._manager._quarantine(run, RuntimeError("entrant action group failed"))
            raise

    def _close_window(self) -> None:
        pending = self._pending
        assert pending is not None
        self._poisoned = True
        self._completed_windows = pending.market_window
        if self._completed_windows == 144:
            if self._completed_decisions != 36:
                raise RuntimeError("nominal physical branch requires 36 actual decisions")
            before = self._cut()
            state = stream_state_fingerprint(self._manager.get_run(self._run_id))
            obs = self._manager.observation(self._entrant)
            boundary = AcceptedPhysicalBoundary(
                before.logical_tick, self._completed_windows, self._completed_decisions,
                before.head_sequence, before.head_sha256, state, before.revision,
            )
            branch = self._adapter.branch(boundary)
            self._adapter.write_branch(branch, self._private_physical_path)
            after = self._cut()
            if (after != before or stream_state_fingerprint(self._manager.get_run(self._run_id)) != state
                    or self._manager.observation(self._entrant) != obs):
                raise RuntimeError("nominal physical branch mutated actual exchange")
            self._stimulus.bind_accepted_branch(branch)
            if self._cut() != before:
                raise RuntimeError("stimulus branch binding changed durable cut")
            self._branch = branch
        self._pending = None
        self._published = False
        self._last_cut = self._cut()
        self._check_budget()
        self._poisoned = False

    @property
    def physical_branch(self) -> NominalPhysicalBranchV1 | None:
        """Operator-private, never participant-visible."""
        return self._branch

    def finalize_exchange(self) -> FormalFinal:
        """Actual terminal advance only, no seal, scoring, ACK or publication."""
        self._require_cut(self._last_cut)
        if (self._pending is not None or self._completed_windows != WINDOWS
                or self._completed_decisions != DECISIONS or self._branch is None):
            raise RuntimeError("incomplete actual formal horizon")
        self._check_budget()
        self._poisoned = True
        self._manager.advance_run(self._run_id, OFFSET + WINDOWS + 1)
        cut = self._cut()
        run = self._manager.get_run(self._run_id)
        if cut.logical_tick != OFFSET + WINDOWS + 1 or run.status is not RunStatus.COMPLETED:
            raise RuntimeError("actual formal terminal state differs")
        schedule = verify_carry_actor_refresh_order(
            self._store, self._run_id, self._roster, self._context.config.seed,
            OFFSET + WINDOWS, prefix_only=False,
        )
        result = FormalFinal(
            cut, stream_state_fingerprint(run), canonical(schedule),
            canonical(self._role_sizing_audit),
        )
        if self._cut() != cut:
            raise RuntimeError("terminal schedule evidence changed durable cut")
        self._finished = True
        self._last_cut = cut
        self._check_budget()
        self._poisoned = False
        return result
