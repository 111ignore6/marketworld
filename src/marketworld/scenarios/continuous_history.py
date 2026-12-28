"""Continuous economic prehistory on the formal exchange, no account reset.

Exactly 120 negative daily sessions map to durable logical ticks 1..120;
formal first action window is tick 121. The entrant stays cash-only until
that boundary. Bars are extracted from actual committed trade evidence.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from hashlib import sha256
from time import perf_counter
from typing import Any, Final, cast

from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.runs.checkpoint import config_fingerprint
from marketworld.runs.experiment import (
    ExperimentConfig, ExperimentRun, FeeBoundExperimentConfig, FeeExecutionBinding, RunStatus,
)
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.background_market import (
    DEFAULT_BACKGROUND_ROLE_ALLOCATION,
    DEFAULT_MAKER_QUOTE_ANCHOR,
    DEFAULT_WILLINGNESS_POLICY,
    BackgroundRoleAllocationPolicy,
    BackgroundTrader,
    MakerPolicy,
    MakerQuoteAnchorPolicy,
    WillingnessPolicy,
    execute_background_window,
)
from marketworld.scenarios.economic_world import PublicSentiment, PublicWindow
from marketworld.scenarios.fee_replay_context import (
    replayed_fee_state_sha256, require_legacy_replay_config,
)
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.fee_policy_manifest import manifest_to_config
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.v10_init import InitManifest

HISTORY_TICKS: Final = 120
HISTORY_MODE: Final = "continuous-v1"
COUNTER_KEYS: Final = (
    "submitted", "accepted", "cancelled", "cancelled_accepted", "rejected", "fills_on_actions",
)


def _digest(value: object) -> str:
    return sha256(json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()


def _config(manifest: InitManifest) -> ExperimentConfig:
    if type(manifest) is not InitManifest:
        raise ValueError("legacy history requires legacy manifest")
    return manifest_to_config(manifest)


def _boundary_entrant(run: ExperimentRun, entrant_id: str, initial_cash: int) -> None:
    account = run.account(entrant_id)
    if (
        account.cash_minor != initial_cash or account.reserved_cash_minor != 0
        or any(account.positions.values()) or any(account.reserved_positions.values())
    ):
        raise ValueError("entrant was not cash-only at formal opening")


@dataclass(frozen=True, slots=True)
class PrefixAudit:
    bars: list[dict[str, Any]]
    counts: dict[str, int]
    head_sequence: int
    head_sha256: str
    state_fingerprint: str | None

    @property
    def bars_sha256(self) -> str:
        return _digest(self.bars)


@dataclass(frozen=True, slots=True)
class BoundPrefixAudit:
    prefix: PrefixAudit
    fee_execution_binding: FeeExecutionBinding
    bound_config_fingerprint: str
    replayed_fee_state_sha256: str


def _validate_history_manifest(manifest: InitManifest, entrant_id: str) -> None:
    if (
        manifest.duration_ticks <= HISTORY_TICKS or manifest.events
        or manifest.equity_sample_interval_ticks != 1
    ):
        raise ValueError("invalid continuous history manifest")
    participants = {item.participant_id: item for item in manifest.participants}
    if (
        len(participants) != len(manifest.participants) or entrant_id not in participants
        or any(participants[entrant_id].positions.values())
    ):
        raise ValueError("continuous history requires a cash-only entrant")


def audit_continuous_prefix(
    store: SQLiteStore, manifest: InitManifest, entrant_id: str, *, replay: bool = True,
) -> PrefixAudit:
    """Legacy prehistory audit; refuse carry before constructing a replay run."""
    if type(manifest) is not InitManifest:
        raise ValueError("legacy history requires legacy manifest")
    _validate_history_manifest(manifest, entrant_id)
    config = require_legacy_replay_config(store, manifest)
    prefix, _ = _audit_continuous_prefix_worker(store, manifest, config, entrant_id, replay=replay)
    return prefix


def audit_fee_bound_continuous_prefix(
    store: SQLiteStore, context: PreparedFeeExecution, entrant_id: str,
) -> BoundPrefixAudit:
    """Actual bound history replay; no naked manifest or override config accepted."""
    if type(context) is not PreparedFeeExecution:
        raise ValueError("bound history requires verified immutable execution context")
    manifest = context.genesis()
    _validate_history_manifest(manifest, entrant_id)
    formal_windows = manifest.duration_ticks - HISTORY_TICKS - 1
    if formal_windows < 1 or formal_windows % 4 != 0:
        raise ValueError("bound history requires complete stride-four formal windows")
    # Exact config, initial participant records and ordered opening event prefix
    # are checked before worker creates any replay market. Events-empty and
    # cash-only constraints are intentionally not broadened for carry.
    context.verify_store_opening(store)
    prefix, fee_digest = _audit_continuous_prefix_worker(
        store, manifest, context.config, entrant_id, replay=True,
    )
    if prefix.state_fingerprint is None or fee_digest is None:
        raise ValueError("bound history incomplete fee/state replay")
    return BoundPrefixAudit(
        prefix, context.config.fee_execution_binding,
        config_fingerprint(context.config), fee_digest,
    )


def _audit_continuous_prefix_worker(
    store: SQLiteStore, manifest: InitManifest, config: ExperimentConfig,
    entrant_id: str, *, replay: bool,
) -> tuple[PrefixAudit, str | None]:
    """Shared old replay algorithm, with config supplied only by guarded wrappers."""
    _validate_history_manifest(manifest, entrant_id)
    run_id = manifest.run_id
    if not store.verify_hash_chain(run_id):
        raise ValueError("continuous prehistory chain failed verification")
    participants = {item.participant_id: item for item in manifest.participants}
    background = set(participants) - {entrant_id}
    run = ExperimentRun(config) if replay else None
    executor = RunManager() if replay else None
    symbols = sorted(item.instrument_id for item in manifest.instruments)
    bars: list[dict[str, Any]] = [{
        "day": day, "symbol": symbol, "open_ticks": None, "high_ticks": None,
        "low_ticks": None, "close_ticks": None, "volume": 0, "trade_count": 0,
    } for day in range(-HISTORY_TICKS, 0) for symbol in symbols]
    lookup = {(row["day"], row["symbol"]): row for row in bars}
    counts = dict.fromkeys(COUNTER_KEYS, 0)
    registrations: set[str] = set()
    current = 0
    sequence = 0
    head_hash = ""
    started = False
    for raw in store.iter_timeline(run_id, include_trades=True):
        event = cast(dict[str, Any], raw)
        tick = event["tick"]
        if type(tick) is not int or tick < current:
            raise ValueError("invalid continuous history tick")
        if tick > HISTORY_TICKS:
            break
        if event["sequence"] != sequence + 1:
            raise ValueError("continuous prehistory sequence differs")
        sequence += 1
        head_hash = bytes(event["event_hash"]).hex()
        kind, payload = event["event_type"], event["payload"]
        if kind == "run_created":
            if sequence != 1 or not RunManager._matches_config_payload(config, payload):
                raise ValueError("continuous prehistory genesis differs")
        elif kind == "participant_registered":
            if started or tick != 0:
                raise ValueError("late prehistory participant registration")
            pid = payload["participant_id"]
            expected = participants.get(pid)
            if (
                expected is None or pid in registrations
                or payload["initial_cash_minor"] != expected.cash_minor
                or payload["initial_positions"] != expected.positions
                or sorted(payload["scopes"]) != sorted(expected.scopes)
            ):
                raise ValueError("continuous prehistory participant genesis differs")
            registrations.add(pid)
            if run is not None:
                run.register_participant(pid, expected.cash_minor, expected.positions)
        elif kind == "start":
            if tick != 0 or started or registrations != set(participants):
                raise ValueError("continuous history started without its exact roster")
            if event["response"] != {"status": "running"}:
                raise ValueError("continuous prehistory start evidence differs")
            started = True
            if run is not None:
                run.start()
        elif kind == "advance":
            if not started or tick != current + 1 or payload != {
                "until_tick": tick, "max_events": None,
            }:
                raise ValueError("continuous history requires one committed advance per day")
            current = tick
            if run is not None:
                actual = run.advance(tick)
                if RunManager._advance_response(actual) != event["response"]:
                    raise ValueError("continuous advance replay differs")
        elif kind in ("submit_order", "cancel_order"):
            pid, action_id = event["participant_id"], event["action_id"]
            accepted, trades = event["accepted"], event["trades"]
            if (
                not started or tick != current or not 1 <= current <= HISTORY_TICKS
                or pid not in background or type(accepted) is not bool
                or not isinstance(action_id, str) or not action_id
                or not isinstance(trades, (tuple, list))
                or payload.get("action_type") != kind
                or event["request_hash"] != RunManager._request_fingerprint(payload)
                or (not accepted and trades)
            ):
                raise ValueError("invalid or entrant prehistory action")
            if run is not None and executor is not None:
                principal = ParticipantPrincipal(
                    run_id, pid, frozenset(participants[pid].scopes),
                )
                recorded = RunManager._receipt_from_record({**event, "run_id": run_id})
                actual_receipt = executor._execute_action(run, principal, action_id, payload)
                if actual_receipt != recorded:
                    raise ValueError("continuous historical action replay differs")
            if kind == "submit_order":
                counts["submitted"] += 1
                counts["accepted"] += int(accepted)
            else:
                counts["cancelled"] += 1
                counts["cancelled_accepted"] += int(accepted)
            counts["rejected"] += int(not accepted)
            counts["fills_on_actions"] += len(trades)
            for trade in trades:
                symbol, price, qty = (
                    trade["instrument_id"], trade["price_ticks"], trade["quantity"],
                )
                if (
                    trade["buyer_id"] not in background or trade["seller_id"] not in background
                    or trade["buyer_id"] == trade["seller_id"] or trade["executed_at"] != tick
                    or symbol not in symbols or type(price) is not int or price <= 0
                    or type(qty) is not int or qty <= 0
                ):
                    raise ValueError("invalid or entrant prehistory trade")
                bar = lookup[(tick - HISTORY_TICKS - 1, symbol)]
                if bar["open_ticks"] is None:
                    bar["open_ticks"] = bar["high_ticks"] = bar["low_ticks"] = price
                else:
                    bar["high_ticks"] = max(bar["high_ticks"], price)
                    bar["low_ticks"] = min(bar["low_ticks"], price)
                bar["close_ticks"] = price
                bar["volume"] += qty
                bar["trade_count"] += 1
        elif kind == "checkpoint_created":
            if tick != current or payload.get("base_sequence") != sequence - 1:
                raise ValueError("continuous history checkpoint boundary differs")
            # Checkpoints do not mutate the semantic exchange. The normal full
            # recovery independently validates the retained checkpoint chain.
        else:
            raise ValueError("unexpected continuous historical lifecycle event")
        if tick != current or (run is not None and run.current_tick != tick):
            raise ValueError("continuous historical replay clock differs")
    if not started or current != HISTORY_TICKS or not head_hash:
        raise ValueError("continuous history did not reach all 120 sessions")
    fingerprint = None
    fee_digest = None
    if run is not None:
        if run.status is not RunStatus.RUNNING:
            raise ValueError("continuous history must leave exchange running")
        _boundary_entrant(run, entrant_id, participants[entrant_id].cash_minor)
        fingerprint = stream_state_fingerprint(run)
        if type(config) is FeeBoundExperimentConfig:
            if run.account(entrant_id).fee_remainder != 0:
                raise ValueError("cash-only history entrant has unexpected carry")
            fee_digest = replayed_fee_state_sha256(run, participants)
    return PrefixAudit(bars, counts, sequence, head_hash, fingerprint), fee_digest


def execute_continuous_history(
    manager: RunManager, manifest: InitManifest, entrant_id: str,
    history: Sequence[PublicWindow], roster: Sequence[BackgroundTrader],
    principals: Mapping[str, ParticipantPrincipal], *,
    maker_policy: MakerPolicy, group_traders: int,
    sentiment: PublicSentiment, industries: Mapping[str, str], enable_public_sentiment: bool,
    check_budget: Callable[[], None],
    on_committed_session: Callable[[int], None] | None = None,
    maker_quote_anchor_policy: MakerQuoteAnchorPolicy = DEFAULT_MAKER_QUOTE_ANCHOR,
    willingness_policy: WillingnessPolicy = DEFAULT_WILLINGNESS_POLICY,
    background_role_allocation_policy: BackgroundRoleAllocationPolicy = (
        DEFAULT_BACKGROUND_ROLE_ALLOCATION
    ),
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Legacy 120 actual historical sessions; carry cannot use this writer."""
    if type(manifest) is not InitManifest:
        raise ValueError("legacy history writer requires legacy manifest")
    _validate_history_manifest(manifest, entrant_id)
    if (
        [view.day for view in history] != list(range(-HISTORY_TICKS, 0))
        or any(view.window != 0 for view in history)
    ):
        raise ValueError("continuous history needs 120 negative-day public views")
    run_id = manifest.run_id
    run = manager.get_run(run_id)
    store = manager._store
    if (
        run.status is not RunStatus.RUNNING or run.current_tick != 0 or store is None
        or set(principals) != {item.participant_id for item in roster}
        or entrant_id in principals
    ):
        raise ValueError("continuous history requires a fresh formal exchange and background only")
    if run.config != _config(manifest):
        raise ValueError("legacy history writer refuses mixed/nonlegacy actual config")
    require_legacy_replay_config(store, manifest)
    started = perf_counter()
    counts = dict.fromkeys(COUNTER_KEYS, 0)
    for tick, public in enumerate(history, 1):
        check_budget()
        manager.advance_run(run_id, tick)
        public_sentiment = dict(sentiment.update(public))
        signals = {
            symbol: public_sentiment[industry] if enable_public_sentiment else 0
            for symbol, industry in industries.items()
        }
        result = execute_background_window(
            manager, run_id, roster, principals, dict(public.reference_ticks),
            manifest.seed, tick, group_traders=group_traders, sentiments=signals,
            maker_policy=maker_policy, maker_quote_anchor_policy=maker_quote_anchor_policy,
            willingness_policy=willingness_policy,
        )
        for key, value in asdict(result).items():
            counts[key] += value
        if on_committed_session is not None and not store._connection.in_transaction:
            on_committed_session(tick)
    check_budget()
    initial = next(p.cash_minor for p in manifest.participants if p.participant_id == entrant_id)
    _boundary_entrant(run, entrant_id, initial)
    fingerprint = stream_state_fingerprint(run)
    prefix = audit_continuous_prefix(store, manifest, entrant_id, replay=False)
    if (
        prefix.counts != counts or prefix.head_sequence != store.timeline_head_sequence(run_id)
        or run.current_tick != HISTORY_TICKS
    ):
        raise ValueError("live continuous prehistory differs from committed history")
    check_budget()
    return prefix.bars, {
        "mode": HISTORY_MODE, "continuous_with_formal_exchange": True,
        "maker_quote_anchor_policy": maker_quote_anchor_policy,
        "willingness_policy": willingness_policy,
        "background_role_allocation_policy": background_role_allocation_policy,
        "sessions_per_day": 1, "history_days": HISTORY_TICKS, "formal_tick_offset": HISTORY_TICKS,
        "missing_bars_are_null": True, "volume_unit": "shares",
        "formal_genesis_basis": "same exchange, retained accounts, orders and traded marks",
        "market_snapshot_price_counters": "run-lifetime including prehistory",
        "boundary_state_fingerprint": fingerprint, "boundary_head_sequence": prefix.head_sequence,
        "boundary_head_sha256": prefix.head_sha256, "background_counts": counts,
        "actions": counts["submitted"] + counts["cancelled"],
        "trade_count": counts["fills_on_actions"],
        "bars_without_trades": sum(row["trade_count"] == 0 for row in prefix.bars),
        "public_bars_sha256": prefix.bars_sha256,
        "boundary_entrant_cash_minor": initial,
        "wall_seconds": perf_counter() - started, "recovery_verified": False,
    }


def verify_continuous_history(
    store: SQLiteStore, manifest: InitManifest, entrant_id: str, expected: Mapping[str, Any],
) -> None:
    """Verify the originally emitted bars and exact retained boundary after final seal."""
    prefix = audit_continuous_prefix(store, manifest, entrant_id, replay=True)
    if (
        expected.get("mode") != HISTORY_MODE
        or expected.get("continuous_with_formal_exchange") is not True
        or expected.get("formal_tick_offset") != HISTORY_TICKS
        or expected.get("boundary_state_fingerprint") != prefix.state_fingerprint
        or expected.get("boundary_head_sequence") != prefix.head_sequence
        or expected.get("boundary_head_sha256") != prefix.head_sha256
        or expected.get("background_counts") != prefix.counts
        or expected.get("actions") != prefix.counts["submitted"] + prefix.counts["cancelled"]
        or expected.get("trade_count") != prefix.counts["fills_on_actions"]
        or expected.get("bars_without_trades") != sum(
            bar["trade_count"] == 0 for bar in prefix.bars
        )
        or expected.get("public_bars_sha256") != prefix.bars_sha256
        or expected.get("boundary_entrant_cash_minor") != next(
            item.cash_minor for item in manifest.participants if item.participant_id == entrant_id
        )
    ):
        raise ValueError("independently replayed continuous history differs")
