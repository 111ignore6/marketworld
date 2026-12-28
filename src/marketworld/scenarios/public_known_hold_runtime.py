"""Actual one public-known engineering hold pair, no network/LLM/ACK claim.

External source/fee/arm identities must be frozen first. This private runner
executes H0 then H once at a new pair output path. It retains both actual
markets or the actual partial failure; external independent causal proof is
mandatory before interpreting any result. No market is run by module import.
"""
from __future__ import annotations

import hashlib
import json
import time
from contextlib import closing, nullcontext
from dataclasses import asdict
from pathlib import Path
from typing import Any, cast

from marketworld.participants.bound_fee_live_projection import BoundFeeLiveProjection, BoundFeeWindowCutV2
from marketworld.participants.service import RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.bound_fee_history_writer import (
    execute_fee_bound_continuous_history, verify_fee_bound_continuous_history,
)
from marketworld.scenarios.bound_formal_engine import AppliedDecision
from marketworld.scenarios.bound_operator_runtime import (
    _pages, _private_branch_record, _require, _verify_live_fee_pages, _write, _write_record, _publish_record,
)
from marketworld.scenarios.bound_policy_core import HOST_WALL_BUDGET_SECONDS, canonical, digest
from marketworld.scenarios.carry_actor_refresh_evidence import verify_carry_actor_refresh_order
from marketworld.scenarios.economic_trial import TrialBudget, _check_budget
from marketworld.scenarios.economic_world import PublicSentiment
from marketworld.scenarios.fee_replay_context import replayed_fee_state_sha256
from marketworld.scenarios.public_known_hold_pair import (
    KNOWN_BASELINE_LEDGER_SHA256, KNOWN_SEED, PreparedPublicKnownHoldGenesisV1,
)
from marketworld.scenarios.public_known_hold_formal import PublicKnownHoldFormalEngineV1
from marketworld.scenarios.public_known_maker_center_ablation import (
    ARM_VERSION as MAKER_CENTER_VERSION, MakerCenterHoldFormalEngine, VerifiedMakerCenterPlan,
    verify_maker_center_plan,
)
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.fee_execution_init import initialize_fee_execution_v2
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.terminal_compaction import compact_completed_hybrid

VERSION = "marketworld-public-known-hold-pair-engine-runtime-v1"


def _sha(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def _run_arm(root: Path, prepared: PreparedPublicKnownHoldGenesisV1,
             maker_center_plan: VerifiedMakerCenterPlan | None = None) -> dict[str, Any]:
    _require(type(prepared) is PreparedPublicKnownHoldGenesisV1
             and prepared.arm.pair.config.seed == KNOWN_SEED
             and ((maker_center_plan is None and prepared.arm.pair.maker_center_plan_sha256 is None)
                  or (type(maker_center_plan) is VerifiedMakerCenterPlan and prepared.arm.kind == "H"
                      and prepared.arm.pair.maker_center_plan_sha256 == maker_center_plan.expected_sha256)),
             "actual exact prepared public-known hold arm required")
    started = time.perf_counter()
    budget = TrialBudget(wall_seconds=HOST_WALL_BUDGET_SECONDS)

    def check_budget() -> None:
        _check_budget(root, started, budget)

    root.mkdir(mode=0o700)
    phase = "frozen-prepared-known-arm"
    db = root / "full.sqlite3"
    fee, arm = prepared.fee, prepared.arm
    run_id = fee.config.run_id
    has_physical = arm.has_physical
    physical_path = root / "private-nominal-physical-ledger.jsonl" if has_physical else None
    names = ("public-market-tape.jsonl", "private-frozen-public-frames.jsonl",
             "private-known-background-windows.jsonl", "private-known-prior-close-maps.jsonl",
             "private-known-hold-decisions.jsonl", "private-known-own-fee-pages.jsonl",
             "private-known-frame-cuts.jsonl")
    diagnostic_names = ("private-known-maker-center-plan.json", "private-known-maker-center-windows.jsonl") if maker_center_plan is not None else ()
    try:
        if maker_center_plan is not None:
            _write(root / diagnostic_names[0], maker_center_plan.raw)
        for name, raw in (
            ("public-known-pair.json", arm.pair.raw),
            ("public-known-arm.json", canonical(arm.record())),
            ("known-stimulus.json", arm.pair.stimulus_bytes),
            ("source-lock.json", prepared.source_lock_bytes),
            ("market-manifest.json", fee.manifest_bytes),
            ("fee-edition.json", fee.edition_bytes),
        ):
            _write(root / name, raw)
        _require(prepared.write_baseline(root / "private-nominal-baseline-ledger.jsonl")
                 == KNOWN_BASELINE_LEDGER_SHA256, "actual known baseline ledger differs")
        world = prepared.economy.baseline()
        industry = {f.symbol: f.industry for f in world.firms}
        shares = {f.symbol: f.shares for f in world.firms}
        phase = "actual-bound-genesis"
        init = initialize_fee_execution_v2(
            db, manifest_bytes=fee.manifest_bytes, edition_bytes=fee.edition_bytes,
            expected_edition_sha256=fee.expected_edition_sha256,
            expected_economic_plan_sha256=fee.expected_economic_plan_sha256,
            expected_actual_source_sha256=fee.expected_actual_source_sha256, codec="zstd-19",
        )
        tokens = cast(dict[str, str], init["participant_tokens"])
        applications: list[AppliedDecision] = []
        live_page_groups: list[tuple[BoundFeeWindowCutV2, ...]] = []
        fee_cursor = (1, 0)
        actual_fact_sha: str | None = None
        with open_hybrid_manager(db) as manager:
            actors = {r.participant_id: manager.authenticate(run_id, tokens[r.participant_id])
                      for r in prepared.roster}
            entrant = manager.authenticate(run_id, tokens[ENTRANT])
            live_fee = BoundFeeLiveProjection(manager, fee, entrant)
            sentiment = PublicSentiment(24)
            phase = "actual-bound-history"
            bars, history_report = execute_fee_bound_continuous_history(
                manager, fee, ENTRANT, world.history, prepared.roster, actors,
                sentiment=sentiment, industries=industry, listed_shares=shares, check_budget=check_budget,
            )
            _write_record(root / "history-bars.json", bars)
            _write_record(root / "private-bound-history-report.json", history_report)
            if maker_center_plan is None:
                engine = PublicKnownHoldFormalEngineV1(manager, prepared, actors, entrant, sentiment,
                    history_report, physical_path, check_budget=check_budget)
            else:
                engine = MakerCenterHoldFormalEngine(manager, prepared, actors, entrant, sentiment,
                    history_report, physical_path, check_budget=check_budget, plan=maker_center_plan)
            phase = "actual-formal-hold-windows"
            with (
                (root / names[0]).open("xb") as tape,
                (root / names[1]).open("xb") as frames,
                (root / names[2]).open("xb") as background,
                (root / names[3]).open("xb") as anchors,
                (root / names[4]).open("xb") as decisions,
                (root / names[5]).open("xb") as pages_file,
                (root / names[6]).open("xb") as frame_cuts,
                ((root / diagnostic_names[1]).open("xb") if maker_center_plan is not None else nullcontext()) as maker_file,
            ):
                for w in range(1, 721):
                    frame = engine.advance_background()
                    _require(frame.market_window == w and digest(frame.public_bytes) == frame.public_sha256,
                             "actual known post-background frame differs")
                    if maker_file is not None:
                        _require(frame.maker_center_bytes is not None, "actual diagnostic frame evidence missing")
                        maker_file.write(cast(bytes, frame.maker_center_bytes) + b"\n")
                    else:
                        _require(frame.maker_center_bytes is None, "unexpected diagnostic frame evidence")
                    tape.write(frame.tape_bytes)
                    frames.write(frame.public_bytes + b"\n")
                    frame_cuts.write(canonical({"market_window": w, "cut": asdict(frame.cut),
                                                "public_sha256": frame.public_sha256}) + b"\n")
                    background.write(canonical({"market_window": w, "logical_tick": frame.cut.logical_tick,
                                                "actual_background": json.loads(frame.background_bytes)}) + b"\n")
                    if (w - 1) % 24 == 0:
                        anchors.write(frame.prior_close_bytes + b"\n")
                    # Exact actual in-process handoff only, NEVER an HTTP receipt.
                    engine.acknowledge_publication(frame.public_sha256)
                    if frame.decision_round is None:
                        engine.close_nondecision()
                        continue
                    pages = _pages(live_fee, entrant, frame.cut, fee_cursor)
                    live_page_groups.append(pages)
                    fee_cursor = pages[-1].next_cursor
                    pages_file.write(canonical({"decision_round": frame.decision_round,
                        "market_window": w, "pages": [asdict(p) for p in pages]}) + b"\n")
                    fact = engine.own_fact(entrant, frame.cut)
                    fact_sha = None if fact is None else digest(fact)
                    _require((fact is not None) == (has_physical and w == 145),
                             "actual conditional D6 own fact differs")
                    if fact is not None:
                        _require(actual_fact_sha is None, "unexpected repeat actual known fact")
                        _write(root / "private-known-own-fact.json", fact)
                        actual_fact_sha = fact_sha
                    # Frozen explicit hold policy, no LLM/HTTP. The source
                    # passes the actual canonical typed empty action packet;
                    # no fallback on a failed or missing decision.
                    raw = canonical({"protocol": "marketworld-economic-window-v1",
                                     "round": frame.decision_round,
                                     "observed_revision": frame.cut.revision, "actions": []})
                    applied = engine.apply_decision(raw)
                    _require(applied.decision_bytes == raw and not applied.receipts
                             and applied.apply_cut == applied.origin_cut == frame.cut,
                             "actual known hold altered durable exchange")
                    applications.append(applied)
                    decisions.write(canonical({"round": applied.decision_round, "market_window": w,
                        "origin_cut": asdict(applied.origin_cut), "apply_cut": asdict(applied.apply_cut),
                        "actual_explicit_decision": json.loads(applied.decision_bytes),
                        "decision_bytes_sha256": digest(applied.decision_bytes), "receipts": [],
                        "own_fact_sha256": fact_sha, "handoff_kind": "trusted-in-process-explicit-hold"}) + b"\n")
                final = engine.finalize_exchange()
                terminal_pages = _pages(live_fee, entrant, final.cut, fee_cursor)
                live_page_groups.append(terminal_pages)
                pages_file.write(canonical({"decision_round": None, "market_window": None,
                    "actual_final_tick": final.cut.logical_tick,
                    "pages": [asdict(p) for p in terminal_pages]}) + b"\n")
            _require(len(applications) == 180 and len(live_page_groups) == 181
                     and final.cut.logical_tick == 841
                     and (engine.physical_branch is not None) == has_physical
                     and (engine.null_control_boundary is not None) == (not has_physical)
                     and (actual_fact_sha is not None) == has_physical,
                     "actual known hold horizon/conditional branch or fact differs")
            if has_physical:
                branch = engine.physical_branch
                assert branch is not None
                _write_record(root / "private-known-physical-branch.json", _private_branch_record(branch))
            else:
                null = engine.null_control_boundary
                assert null is not None
                _write_record(root / "private-known-null-boundary.json", asdict(null))
            run = manager.get_run(run_id)
            account = run.account(ENTRANT)
            final_account = {"cash_minor": account.cash_minor, "reserved_cash_minor": account.reserved_cash_minor,
                             "positions": dict(account.positions), "reserved_positions": dict(account.reserved_positions),
                             "fee_remainder": account.fee_remainder}
            _require(final_account["cash_minor"] == world.config.initial_participant_cash_minor
                     and not final_account["reserved_cash_minor"] and not any(account.positions.values())
                     and not any(account.reserved_positions.values()) and not account.fee_remainder,
                     "actual terminal known control cash/position/carry differs")
        phase = "seal-and-independent-recovery"
        check_budget()
        seal_hybrid_hot(db, run_id, through_sequence=final.cut.head_sequence, codec="zstd-19")
        compact_completed_hybrid(db, run_id, expected_head=final.cut.head_sequence, check_budget=check_budget)
        db_sha = _sha(db)
        with closing(_HybridReadStore(db)) as store:
            _require(store.verify_hash_chain(run_id), "actual sealed known bound chain invalid")
            recovered = RunManager(store).get_run(run_id)
            _require(stream_state_fingerprint(recovered) == final.state_fingerprint
                     and recovered.current_tick == final.cut.logical_tick
                     and store.timeline_head_sequence(run_id) == final.cut.head_sequence,
                     "actual sealed known bound recovery differs")
            history = verify_fee_bound_continuous_history(
                store, fee, ENTRANT, world.history, prepared.roster, history_report,
                industries=industry, listed_shares=shares,
            )
            schedule = verify_carry_actor_refresh_order(store, run_id, prepared.roster,
                                         fee.config.seed, 840, prefix_only=False)
            _require(canonical(schedule) == final.actual_actor_schedule_bytes,
                     "actual independent known actor schedule differs")
            engine_fee_sha = replayed_fee_state_sha256(recovered,
                (p.participant_id for p in fee.genesis().participants))
        phase = "independent-actual-fee-proof"
        paid = _verify_live_fee_pages(db, cast(Any, prepared), tokens[ENTRANT], live_page_groups, final)
        _require(paid["independent_terminal_fee_state_sha256"] == engine_fee_sha
                 and paid["verified_own_receipts"] == paid["positive_paid_receipts"]
                 == paid["actual_entrant_paid_fee_minor"] == paid["actual_entrant_remainder"] == 0
                 and paid["verified_cut_count"] == 181 and _sha(db) == db_sha,
                 "actual sealed independent known explicit hold/zero-own-paid proof differs")
        _write_record(root / "private-known-actor-schedule.json", schedule)
        _write(root / "private-known-role-sizing-audit.json", final.role_sizing_audit_bytes)
        _write_record(root / "private-known-actual-paid-proof.json", paid)
        _require((physical_path is not None and physical_path.is_file()) == has_physical
                 and not (root / "public-result.json").exists(), "actual known arm scope differs")
        evidence = {
            "version": VERSION, "pair_sha256": arm.pair.expected_sha256, "arm_kind": arm.kind,
            "arm_commitment": arm.commitment, "public_known_seed": KNOWN_SEED,
            "source_lock_sha256": prepared.verified_runtime.lock_sha256,
            "actual_verified_runtime": asdict(prepared.verified_runtime),
            "manifest_sha256": fee.config.fee_execution_binding.manifest_sha256,
            "fee_edition_sha256": fee.config.fee_execution_binding.edition_sha256,
            "actual_market_windows": 720, "actual_explicit_hold_decisions": len(applications),
            "actual_in_process_fee_cut_groups": len(live_page_groups),
            "actual_final_tick": final.cut.logical_tick, "actual_final_head": asdict(final.cut),
            "actual_final_state_fingerprint": final.state_fingerprint,
            "actual_final_account": final_account, "actual_db_sha256": db_sha,
            "actual_db_bytes": db.stat().st_size, "verified_history_state_fingerprint": history.prefix.state_fingerprint,
            "actual_own_fact_sha256": actual_fact_sha, "actual_paid": paid,
            "actual_actor_schedule_sha256": digest(final.actual_actor_schedule_bytes),
            **({"maker_center_plan_sha256": maker_center_plan.expected_sha256}
                if maker_center_plan is not None else {}),
            "artifact_sha256": {name: _sha(root / name) for name in (*names, *diagnostic_names,
                "public-known-pair.json", "public-known-arm.json", "known-stimulus.json", "source-lock.json",
                "market-manifest.json", "fee-edition.json", "private-nominal-baseline-ledger.jsonl",
                "history-bars.json", "private-bound-history-report.json",
                "private-known-actor-schedule.json", "private-known-role-sizing-audit.json",
                "private-known-actual-paid-proof.json",
                *(("private-known-physical-branch.json", "private-known-own-fact.json",
                   "private-nominal-physical-ledger.jsonl") if has_physical else ("private-known-null-boundary.json",)))},
            "physical_ledger_sha256": _sha(physical_path) if physical_path is not None else None,
            "actual_engine_recovery_verified": True,
            "external_independent_causal_verification": "pending",
            "HTTP_session": False, "terminal_HTTP_ACK": None, "LLM_participant": False,
            "ranking_eligible": False, "score_eligible": False, "full_hour_completed": False,
            "wall_seconds": time.perf_counter() - started,
        }
        _publish_record(root / "private-known-arm-engine-evidence.json", evidence)
        return evidence
    except BaseException as exc:
        try:
            if not (root / "private-known-arm-failure.json").exists():
                _write_record(root / "private-known-arm-failure.json", {"version": VERSION,
                    "pair_sha256": arm.pair.expected_sha256, "arm_kind": arm.kind, "phase": phase,
                    "exception_type": type(exc).__name__, "ranking_eligible": False})
        except OSError:
            pass
        raise


def _prefix_equal(left: Path, right: Path, count: int) -> str:
    result = hashlib.sha256()
    with left.open("rb") as a, right.open("rb") as b:
        for _ in range(count):
            x, y = a.readline(), b.readline()
            _require(bool(x) and x == y, "known arm pre-effect semantic artifact prefix differs")
            result.update(x)
    return result.hexdigest()


def run_public_known_hold_pair(output: Path, prepared_H: PreparedPublicKnownHoldGenesisV1,
                               prepared_H0: PreparedPublicKnownHoldGenesisV1) -> dict[str, Any]:
    """One externally preregistered public-known pair, fixed H0 then H, no reroll."""
    _require(type(prepared_H) is type(prepared_H0) is PreparedPublicKnownHoldGenesisV1
             and prepared_H.arm.kind == "H" and prepared_H0.arm.kind == "H0"
             and prepared_H.arm.pair.maker_center_plan_sha256 is None
             and prepared_H0.arm.pair.maker_center_plan_sha256 is None
             and prepared_H.arm.pair.raw == prepared_H0.arm.pair.raw
             and prepared_H.verified_runtime == prepared_H0.verified_runtime
             and prepared_H.fee.manifest_bytes == prepared_H0.fee.manifest_bytes
             and prepared_H.fee.edition_bytes != prepared_H0.fee.edition_bytes
             and prepared_H.arm.commitment != prepared_H0.arm.commitment,
             "actual exact two matched known arms and distinct fee editions required")
    root = output.absolute()
    root.mkdir(mode=0o700)
    _write_record(root / "public-known-pair-attempt.json", {"version": VERSION,
        "pair_sha256": prepared_H.arm.pair.expected_sha256, "order": ["H0", "H"],
        "arm_commitments": {"H": prepared_H.arm.commitment, "H0": prepared_H0.arm.commitment},
        "no_reroll": True, "HTTP_session": False, "ranking_eligible": False})
    phase = "H0"
    try:
        h0 = _run_arm(root / "H0", prepared_H0)
        phase = "H"
        h = _run_arm(root / "H", prepared_H)
        phase = "pre-effect-artifact-gate"
        hashes = {name: _prefix_equal(root / "H0" / name, root / "H" / name, 192)
                  for name in ("public-market-tape.jsonl", "private-frozen-public-frames.jsonl",
                               "private-known-background-windows.jsonl")}
        _require(_sha(root / "H0" / "private-nominal-baseline-ledger.jsonl")
                 == _sha(root / "H" / "private-nominal-baseline-ledger.jsonl")
                 == KNOWN_BASELINE_LEDGER_SHA256, "actual matched baseline ledgers differ")
        result = {"version": VERSION, "pair_sha256": prepared_H.arm.pair.expected_sha256,
                  "actual_arm_engine_evidence": {"H0": h0, "H": h},
                  "pre_effect_public_actor_summary_prefix_market_windows": 192,
                  "pre_effect_prefix_artifact_sha256": hashes,
                  "external_independent_causal_verification": "pending",
                  "HTTP_session": False, "terminal_HTTP_ACK": None, "LLM_participant": False,
                  "ranking_eligible": False, "score_eligible": False, "full_hour_completed": False}
        _publish_record(root / "private-known-pair-engine-evidence.json", result)
        return result
    except BaseException as exc:
        try:
            _write_record(root / "private-known-pair-failure.json", {"version": VERSION,
                "pair_sha256": prepared_H.arm.pair.expected_sha256, "phase": phase,
                "exception_type": type(exc).__name__, "ranking_eligible": False})
        except OSError:
            pass
        raise

def run_public_known_maker_center_ablation(output: Path, prepared_H: PreparedPublicKnownHoldGenesisV1,
                                          plan_bytes: bytes, expected_plan_sha256: str) -> dict[str, Any]:
    """One H-only, externally precommitted diagnostic; no default/rank or H0 replay."""
    plan = verify_maker_center_plan(prepared_H, plan_bytes, expected_plan_sha256)
    root = output.absolute()
    root.mkdir(mode=0o700)
    attempt = {"version": MAKER_CENTER_VERSION, "pair_sha256": prepared_H.arm.pair.expected_sha256,
        "arm_kind": "H", "arm_commitment": prepared_H.arm.commitment,
        "maker_center_plan_sha256": plan.expected_sha256, "no_H0_actual_rerun": True,
        "no_reroll": True, "HTTP_session": False, "ranking_eligible": False}
    _write_record(root / "public-known-maker-center-attempt.json", attempt)
    try:
        result = _run_arm(root / "H", prepared_H, plan)
        evidence = {"version": MAKER_CENTER_VERSION, "attempt": attempt,
            "actual_arm_engine_evidence": result, "external_independent_causal_verification": "pending",
            "HTTP_session": False, "terminal_HTTP_ACK": None, "LLM_participant": False,
            "ranking_eligible": False, "score_eligible": False, "full_hour_completed": False}
        _publish_record(root / "private-known-maker-center-engine-evidence.json", evidence)
        return evidence
    except BaseException as exc:
        try:
            _write_record(root / "private-known-maker-center-failure.json", {
                "version": MAKER_CENTER_VERSION, "attempt": attempt,
                "exception_type": type(exc).__name__, "ranking_eligible": False})
        except OSError:
            pass
        raise
