"""Bound account-carry continuous history writer; isolated research stage.

The actual PreparedFeeExecution supplies the immutable fee/genesis identity.
There is no naked legacy manifest override or optional carry return path.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from hashlib import sha256
from time import perf_counter
from typing import Any

from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY
from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.runs.experiment import FeeBoundExperimentConfig, RunStatus
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios import background_market_carry_actor_research as actor
from marketworld.scenarios.carry_actor_refresh_evidence import verify_carry_actor_refresh_order
from marketworld.scenarios.continuous_history import (
    HISTORY_TICKS, COUNTER_KEYS, BoundPrefixAudit, _boundary_entrant,
    _validate_history_manifest, audit_fee_bound_continuous_prefix,
)
from marketworld.scenarios.economic_world import INDUSTRIES, PublicSentiment, PublicWindow
from marketworld.scenarios.endogenous_policy import EndogenousPolicy
from marketworld.scenarios.fee_replay_context import replayed_fee_state_sha256
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.hybrid_writer import _HybridWriteStore
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.v10_init import InitManifest


MODE = "fee-bound-continuous-v2"
ACTOR_POLICY = "seeded-phase-permutation-v1"
GROUP_TRADERS = 16
ENDOGENOUS_PROFILE = "endogenous-public-value-v1"


def _digest(value: object) -> str:
    return sha256(json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()


def _validate_inputs(
    context: PreparedFeeExecution, entrant_id: str, history: tuple[PublicWindow, ...],
    roster: tuple[actor.BackgroundTrader, ...], industries: Mapping[str, str],
    listed_shares: Mapping[str, int], *, endogenous_profile: bool = False,
) -> tuple[InitManifest, str]:
    if type(endogenous_profile) is not bool:
        raise ValueError("exact actor profile flag required")
    if type(context) is not PreparedFeeExecution or type(context.config) is not FeeBoundExperimentConfig:
        raise ValueError("bound history writer requires exact immutable prepared fee execution")
    if context.config.fee_policy != ACCOUNT_CARRY_FEE_POLICY:
        raise ValueError("bound history writer requires account carry")
    manifest = context.genesis()
    _validate_history_manifest(manifest, entrant_id)
    formal_windows = manifest.duration_ticks - HISTORY_TICKS - 1
    if formal_windows < 1 or formal_windows % 4:
        raise ValueError("bound history requires stride-four formal windows")
    if (any(type(view) is not PublicWindow or view.window != 0 for view in history)
            or [view.day for view in history] != list(range(-HISTORY_TICKS, 0))):
        raise ValueError("bound history requires exactly 120 ordered negative-day public views")
    specs = context.config.instruments
    symbols = {spec.instrument_id for spec in specs}
    if (any(spec.lot_size != 1 for spec in specs) or set(industries) != symbols
            or any(i not in INDUSTRIES for i in industries.values()) or set(listed_shares) != symbols
            or any(type(v) is not int or v <= 0 for v in listed_shares.values())
            or any(len(view.reference_ticks) != len(symbols) or set(dict(view.reference_ticks)) != symbols
                   or any(type(v) is not int or v <= 0 for _, v in view.reference_ticks)
                   for view in history)):
        raise ValueError("bound historical public/schema universe differs")
    # The admitted economy supplies listed shares; independently rebuild the
    # canonical actor roster with the exact declared bound instrument genesis.
    # The manifest binds participant assets; the actor policies/order/roles
    # cannot be silently supplied independently of that deterministic roster.
    regenerated = actor.build_roster(
        specs, len(manifest.participants) - 1, context.config.seed,
        liquidity_profile="notional-v1", listed_shares=listed_shares,
        background_role_allocation_policy=(
            "seeded-value-coverage-v1" if endogenous_profile else "seeded-stratified-v1"
        ),
    )
    if tuple(roster) != regenerated or any(type(item) is not actor.BackgroundTrader for item in roster):
        raise ValueError("bound historical roster differs from canonical actor allocation")
    if tuple(p.participant_id for p in manifest.participants) != (
        *(item.participant_id for item in roster), entrant_id
    ):
        raise ValueError("bound historical roster differs from exact manifest ordering")
    declared = {p.participant_id: p for p in manifest.participants}
    if any(item.participant().model_dump(mode="json") != declared[item.participant_id].model_dump(mode="json")
           for item in roster):
        raise ValueError("bound historical actor assets differ from committed genesis")
    inputs: dict[str, Any] = {
        "history": [asdict(view) for view in history],
        "industries": dict(industries),
        "listed_shares": dict(listed_shares),
        "roster": [asdict(item) for item in roster],
    }
    if endogenous_profile:
        inputs["actor_profile"] = ENDOGENOUS_PROFILE
    return manifest, _digest(inputs)


def _report_core(
    manifest: InitManifest, entrant_id: str, bound: BoundPrefixAudit,
    actor_evidence: Mapping[str, Any], input_sha: str, *,
    endogenous_report_digest: str | None = None,
) -> dict[str, Any]:
    prefix = bound.prefix
    result: dict[str, Any] = {
        "mode": MODE, "continuous_with_formal_exchange": True,
        "sessions_per_day": 1, "history_days": HISTORY_TICKS, "formal_tick_offset": HISTORY_TICKS,
        "missing_bars_are_null": True, "volume_unit": "shares",
        "formal_genesis_basis": "same bound exchange; retained accounts, orders, traded marks and fee carry",
        "market_snapshot_price_counters": "run-lifetime including prehistory",
        "fee_execution_binding": bound.fee_execution_binding.record(),
        "bound_config_fingerprint": bound.bound_config_fingerprint,
        "replayed_fee_state_sha256": bound.replayed_fee_state_sha256,
        "bound_prefix_replayed": True,
        "actor_history": {
            "refresh_policy": ACTOR_POLICY, "activation_logical_tick": 1,
            "role_sizing_policy": "fixed-lots-v1", "momentum_anchor_policy": "genesis-open-v1",
            "maker_policy": "inventory-v1", "maker_quote_anchor_policy": "reference-on-untraded-v1",
            "willingness_policy": "bounded-willingness-v1",
            "background_role_allocation_policy": "seeded-stratified-v1",
            "liquidity_profile": "notional-v1", "group_traders": GROUP_TRADERS,
            "history_input_sha256": input_sha,
            "durable_actor_order": dict(actor_evidence),
        },
        "boundary_state_fingerprint": prefix.state_fingerprint,
        "boundary_head_sequence": prefix.head_sequence,
        "boundary_head_sha256": prefix.head_sha256, "background_counts": prefix.counts,
        "actions": prefix.counts["submitted"] + prefix.counts["cancelled"],
        "trade_count": prefix.counts["fills_on_actions"],
        "bars_without_trades": sum(row["trade_count"] == 0 for row in prefix.bars),
        "public_bars_sha256": prefix.bars_sha256,
        "boundary_entrant_cash_minor": next(p.cash_minor for p in manifest.participants if p.participant_id == entrant_id),
        "ranking_eligible": False, "score_eligible": False,
    }
    if endogenous_report_digest is not None:
        result["actor_history"].update({
            "behavior_profile": ENDOGENOUS_PROFILE,
            "maker_quote_anchor_policy": "observed-market-v1",
            "willingness_policy": "personal-reservation-or-observed-market-v1",
            "background_role_allocation_policy": "seeded-value-coverage-v1",
            "as_of_report_digest": endogenous_report_digest,
        })
    return result


def replay_endogenous_reports(
    history: Sequence[PublicWindow], listed_shares: Mapping[str, int],
) -> EndogenousPolicy:
    """Independent public-only reconstruction. Does not re-execute actor orders."""
    replay = EndogenousPolicy(listed_shares, reports_only=True)
    for row in history:
        replay.advance_public(row)
    return replay


def execute_fee_bound_continuous_history(
    manager: RunManager, context: PreparedFeeExecution, entrant_id: str,
    history: Sequence[PublicWindow], roster: Sequence[actor.BackgroundTrader],
    principals: Mapping[str, ParticipantPrincipal], *,
    sentiment: PublicSentiment, industries: Mapping[str, str], listed_shares: Mapping[str, int],
    check_budget: Callable[[], None], endogenous: EndogenousPolicy | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Actual 120-day bound carry + seeded actor history, no generic legacy fallback.

    The admitted operator must supply public inputs regenerated from its trusted
    economic profile; this writer records the actual input digest and validates
    its shape/roster, not arbitrary economic-plan approval or future disclosures.
    The SAME sentiment instance and existing bound exchange continue into formal.
    """
    history, roster = tuple(history), tuple(roster)
    industries, listed_shares, principals = dict(industries), dict(listed_shares), dict(principals)
    if endogenous is not None and (
        type(endogenous) is not EndogenousPolicy
        or endogenous._reports_only
        or endogenous._shares != listed_shares
        or endogenous.audit_record() != EndogenousPolicy(listed_shares).audit_record()
    ):
        raise ValueError("historical endogenous policy must start from exact empty public cache")
    manifest, input_sha = _validate_inputs(
        context, entrant_id, history, roster, industries, listed_shares,
        endogenous_profile=endogenous is not None,
    )
    run_id = manifest.run_id
    run = manager.get_run(run_id)
    store = manager._store
    if (not isinstance(store, _HybridWriteStore) or type(run.config) is not FeeBoundExperimentConfig
            or run.config != context.config or run.status is not RunStatus.RUNNING or run.current_tick != 0
            or store._connection.in_transaction or store._connection.execute("PRAGMA user_version").fetchone()[0] != 14):
        raise ValueError("bound history requires fresh actual V14 Lab writer and exact prepared config")
    if (type(sentiment) is not PublicSentiment or sentiment.windows_per_day != 24
            or sentiment._position is not None or sentiment._signals or sentiment._seen or sentiment._corrected):
        raise ValueError("bound history requires unused 24-grid public sentiment")
    declared = {p.participant_id: p for p in manifest.participants}
    if (set(principals) != {item.participant_id for item in roster} or entrant_id in principals
            or any(type(p) is not ParticipantPrincipal or p.run_id != run_id or p.participant_id != pid
                   or p.scopes != frozenset(declared[pid].scopes) for pid, p in principals.items())):
        raise ValueError("bound history requires exact background principals only")
    # Verify actual immutable opening records before any advance/order. A genesis
    # checkpoint is permitted, but previous tick-zero orders/cancels are not.
    start_sequence = context.verify_store_opening(store)
    for event in store.iter_timeline(run_id, include_trades=False, after_sequence=start_sequence):
        if event["tick"] != 0 or event["event_type"] != "checkpoint_created":
            raise ValueError("bound history opening already mutated")
    for pid, p in declared.items():
        account = run.account(pid)
        if (account.cash_minor != p.cash_minor or account.positions != p.positions
                or account.reserved_cash_minor or account.reserved_positions or account.fee_remainder):
            raise ValueError("actual bound history opening account differs")
    started = perf_counter()
    counts = dict.fromkeys(COUNTER_KEYS, 0)
    for tick, public in enumerate(history, 1):
        check_budget()
        if store._connection.in_transaction:
            raise RuntimeError("bound historical tick begins in a held transaction")
        if endogenous is not None:
            endogenous.advance_public(public)
        manager.advance_run(run_id, tick)
        published = dict(sentiment.update(public))
        signals = {symbol: published[industry] for symbol, industry in industries.items()}
        receipt = actor.execute_background_window(
            manager, run_id, roster, principals,
            {} if endogenous is not None else dict(public.reference_ticks),
            context.config.seed, tick, group_traders=GROUP_TRADERS, sentiments=signals,
            maker_policy="inventory-v1", maker_quote_anchor_policy="reference-on-untraded-v1",
            willingness_policy="bounded-willingness-v1", role_sizing_policy="fixed-lots-v1",
            momentum_anchor_policy="genesis-open-v1", actor_refresh_policy=ACTOR_POLICY,
            formal_tick_offset=HISTORY_TICKS, windows_per_day=24,
            endogenous=endogenous,
        )
        for key, value in asdict(receipt).items():
            counts[key] += value
    check_budget()
    if store._connection.in_transaction:
        raise RuntimeError("bound history left transaction open")
    _boundary_entrant(run, entrant_id, declared[entrant_id].cash_minor)
    if run.account(entrant_id).fee_remainder:
        raise ValueError("cash-only entrant unexpectedly accrued carry")
    bound = audit_fee_bound_continuous_prefix(store, context, entrant_id)
    prefix = bound.prefix
    if (run.current_tick != HISTORY_TICKS or prefix.counts != counts
            or prefix.head_sequence != store.timeline_head_sequence(run_id)
            or prefix.state_fingerprint != stream_state_fingerprint(run)
            or bound.replayed_fee_state_sha256 != replayed_fee_state_sha256(run, declared)):
        raise ValueError("live bound history differs from independently replayed carry prefix")
    actor_evidence = verify_carry_actor_refresh_order(
        store, run_id, roster, context.config.seed, HISTORY_TICKS, prefix_only=True,
    )
    if actor_evidence["durable_background_submissions"] != counts["submitted"]:
        raise ValueError("bound historical actor submission evidence differs")
    check_budget()
    # No extra marker at tick120 after the exact recorded boundary head.
    as_of_digest = None
    live_audit: dict[str, Any] = {}
    if endogenous is not None:
        as_of_digest = replay_endogenous_reports(history, listed_shares).report_digest
        if as_of_digest != endogenous.report_digest:
            raise ValueError("actual historical as-of public report digest differs")
        live_audit["endogenous_actor_audit"] = endogenous.audit_record()
    return prefix.bars, {
        **_report_core(manifest, entrant_id, bound, actor_evidence, input_sha,
                       endogenous_report_digest=as_of_digest),
        **live_audit,
        "wall_seconds": perf_counter() - started,
        "recovery_verified": False,
    }


def verify_fee_bound_continuous_history(
    store: SQLiteStore, context: PreparedFeeExecution, entrant_id: str,
    history: Sequence[PublicWindow], roster: Sequence[actor.BackgroundTrader],
    expected: Mapping[str, Any], *, industries: Mapping[str, str], listed_shares: Mapping[str, int],
    endogenous_profile: bool = False,
) -> BoundPrefixAudit:
    """Verify bound history and actual schedule prefix after independent seal/recovery.

    This is an actual replay/fee-state digest, not a future independent paid
    settlement reducer or complete policy intent-generation certification.
    """
    history, roster = tuple(history), tuple(roster)
    manifest, input_sha = _validate_inputs(
        context, entrant_id, history, roster, dict(industries), dict(listed_shares),
        endogenous_profile=endogenous_profile,
    )
    bound = audit_fee_bound_continuous_prefix(store, context, entrant_id)
    actor_evidence = verify_carry_actor_refresh_order(
        store, manifest.run_id, roster, context.config.seed, HISTORY_TICKS, prefix_only=True
    )
    if actor_evidence["durable_background_submissions"] != bound.prefix.counts["submitted"]:
        raise ValueError("replayed bound historical actor submission evidence differs")
    as_of_digest = (
        replay_endogenous_reports(history, listed_shares).report_digest
        if endogenous_profile else None
    )
    if ("endogenous_actor_audit" in expected) != endogenous_profile:
        raise ValueError("historical actor audit does not match selected profile")
    actual = _report_core(manifest, entrant_id, bound, actor_evidence, input_sha,
                          endogenous_report_digest=as_of_digest)
    if any(expected.get(key) != value for key, value in actual.items()):
        raise ValueError("independently replayed bound history report differs")
    return bound
