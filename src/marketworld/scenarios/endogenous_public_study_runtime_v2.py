"""Actual Endogenous Public Study v2 matched H0/H hold runner.

No default dispatch, no CLI, no seed selection, no network/LLM/ACK claim.
External source/cohort/slot/arm/fee identities and a new canonical slot
directory are mandatory. A failed arm is retained; no replacement or retry
within the admitted output tree. Independent external paid/causal/actor gates
are required before any research outcome. Import never executes a market.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any, cast

from marketworld.control.resources import sample_process, workspace_size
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
from marketworld.scenarios.economic_trial import TrialBudget, TrialBudgetExceeded
from marketworld.scenarios.economic_world import PublicSentiment
from marketworld.scenarios.fee_replay_context import replayed_fee_state_sha256
from marketworld.scenarios.endogenous_policy import EndogenousPolicy
from marketworld.scenarios.endogenous_public_study_formal_v2 import EndogenousPublicStudyFormalEngineV2
from marketworld.scenarios.public_study_cohort_v2 import (
    PreparedPublicStudyGenesisV2, PublicStudyCohortV2, prepare_study_genesis,
)
from marketworld.scenarios.runtime_source_lock_v1 import RuntimeArtifactsV1
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.fee_execution_init import initialize_fee_execution_v2
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.terminal_compaction import compact_completed_hybrid

VERSION = "endogenous-public-study-hold-slot-runtime-v2"


def _sha(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def _run_arm(root: Path, prepared: PreparedPublicStudyGenesisV2) -> dict[str, Any]:
    _require(type(prepared) is PreparedPublicStudyGenesisV2
             and prepared.arm.kind in ("H0", "H")
             and prepared.cohort.arm(prepared.arm.nominal.material.slot, prepared.arm.kind)
             == prepared.arm,
             "actual exact prepared endogenous study arm required")
    started = time.perf_counter()
    budget = TrialBudget(wall_seconds=HOST_WALL_BUDGET_SECONDS)
    peak_rss = peak_workspace = 0

    def check_budget() -> None:
        nonlocal peak_rss, peak_workspace
        elapsed = time.perf_counter() - started
        if elapsed > budget.wall_seconds:
            raise TrialBudgetExceeded("wall_seconds", elapsed, budget.wall_seconds)
        measured = sample_process(os.getpid())
        _require(measured is not None, "actual process RSS sample missing")
        assert measured is not None
        disk = workspace_size(root)
        if measured.rss_bytes > budget.rss_bytes:
            raise TrialBudgetExceeded("rss_bytes", measured.rss_bytes, budget.rss_bytes)
        if disk > budget.workspace_bytes:
            raise TrialBudgetExceeded("workspace_bytes", disk, budget.workspace_bytes)
        peak_rss = max(peak_rss, measured.rss_bytes)
        peak_workspace = max(peak_workspace, disk)

    root.mkdir(mode=0o700)
    phase = "frozen-prepared-endogenous-study-arm"
    db = root / "full.sqlite3"
    fee, arm = prepared.fee, prepared.arm
    run_id = fee.config.run_id
    has_physical = arm.has_physical
    physical_path = root / "private-nominal-physical-ledger.jsonl" if has_physical else None
    names = ("public-market-tape.jsonl", "private-frozen-public-frames.jsonl",
             "private-known-background-windows.jsonl", "private-known-prior-close-maps.jsonl",
             "private-known-hold-decisions.jsonl", "private-known-own-fee-pages.jsonl",
             "private-known-frame-cuts.jsonl")
    try:
        for name, raw in (
            ("public-study-cohort.json", prepared.cohort.raw),
            ("public-study-design.json", prepared.cohort.design.raw),
            ("public-study-template.json", prepared.cohort.template),
            ("public-study-arm.json", canonical(arm.record())),
            # Common commitment material retained privately for both arms.
            # H0 execution uses only authored common events and no physical command;
            # the arm record has explicit null physical_command/fact_grant.
            ("study-stimulus.json", arm.stimulus_plan().canonical_bytes()),
            ("source-lock.json", prepared.source_lock_bytes),
            ("market-manifest.json", fee.manifest_bytes),
            ("fee-edition.json", fee.edition_bytes),
        ):
            _write(root / name, raw)
        _require(prepared.write_baseline(root / "private-nominal-baseline-ledger.jsonl")
                 == arm.nominal.baseline_ledger_sha256, "actual study baseline ledger differs")
        world = prepared.economy.baseline()
        industry = {f.symbol: f.industry for f in world.firms}
        shares = {f.symbol: f.shares for f in world.firms}
        endogenous = EndogenousPolicy(shares)
        _require(len(prepared.roster) == 100 and len(shares) == 20
                 and fee.config.seed == arm.nominal.material.seed,
                 "actual exact study roster/config differs")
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
                sentiment=sentiment, industries=industry, listed_shares=shares,
                check_budget=check_budget, endogenous=endogenous,
            )
            _write_record(root / "history-bars.json", bars)
            _write_record(root / "private-bound-history-report.json", history_report)
            engine = EndogenousPublicStudyFormalEngineV2(
                manager, prepared, actors, entrant, sentiment, history_report,
                physical_path, check_budget=check_budget, endogenous=endogenous,
            )
            phase = "actual-formal-hold-windows"
            with (
                (root / names[0]).open("xb") as tape,
                (root / names[1]).open("xb") as frames,
                (root / names[2]).open("xb") as background,
                (root / names[3]).open("xb") as anchors,
                (root / names[4]).open("xb") as decisions,
                (root / names[5]).open("xb") as pages_file,
                (root / names[6]).open("xb") as frame_cuts,
            ):
                for w in range(1, 721):
                    frame = engine.advance_background()
                    _require(frame.market_window == w and digest(frame.public_bytes) == frame.public_sha256,
                             "actual known post-background frame differs")
                    _require(frame.maker_center_bytes is None, "unexpected normative maker-mask evidence")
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
                             "actual study hold altered durable exchange")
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
                for stream in (tape, frames, background, anchors, decisions, pages_file, frame_cuts):
                    stream.flush()
                    os.fsync(stream.fileno())
            _require(len(applications) == 180 and len(live_page_groups) == 181
                     and final.cut.logical_tick == 841
                     and (engine.physical_branch is not None) == has_physical
                     and (engine.null_control_boundary is not None) == (not has_physical)
                     and (actual_fact_sha is not None) == has_physical,
                     "actual study hold horizon/conditional branch or fact differs")
            if has_physical:
                branch = engine.physical_branch
                assert branch is not None
                _require(branch.candidate_ledger_sha256 == arm.nominal.shocked_ledger_sha256,
                         "actual H physical branch digest differs from preregistered ledger")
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
                     "actual terminal study control cash/position/carry differs")
        actor_audit = endogenous.audit_record()
        _require(actor_audit["logical_tick"] == actor_audit["market_tick"] == 840
                 and sum(role.get("generations", 0) for role in actor_audit["roles"].values())
                 == 84_000,
                 "actual endogenous complete actor generation coverage differs")
        _write_record(root / "private-endogenous-actor-audit.json", actor_audit)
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
                industries=industry, listed_shares=shares, endogenous_profile=True,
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
                 "actual sealed independent study explicit hold/zero-own-paid proof differs")
        _write_record(root / "private-known-actor-schedule.json", schedule)
        _write(root / "private-known-role-sizing-audit.json", final.role_sizing_audit_bytes)
        _write_record(root / "private-known-actual-paid-proof.json", paid)
        _require((physical_path is not None and physical_path.is_file()) == has_physical
                 and not (root / "public-result.json").exists(), "actual study arm scope differs")
        check_budget()
        evidence = {
            "version": VERSION, "cohort_sha256": prepared.cohort.expected_sha256,
            "slot": arm.nominal.material.slot, "arm_kind": arm.kind,
            "arm_commitment": arm.commitment, "public_study_seed": arm.nominal.material.seed,
            "actor_profile": "endogenous-public-value-v1",
            "peak_sampled_process_rss_bytes": peak_rss,
            "peak_sampled_arm_workspace_bytes": peak_workspace,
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
            "endogenous_actor_audit_sha256": _sha(root / "private-endogenous-actor-audit.json"),
            "external_endogenous_actor_intent_replay": "pending",
            "common_stimulus_is_private_commitment_material_not_H0_action": True,
            "artifact_sha256": {name: _sha(root / name) for name in (*names,
                "public-study-cohort.json", "public-study-design.json", "public-study-template.json",
                "public-study-arm.json", "study-stimulus.json", "source-lock.json",
                "market-manifest.json", "fee-edition.json", "private-nominal-baseline-ledger.jsonl",
                "history-bars.json", "private-bound-history-report.json",
                "private-known-actor-schedule.json", "private-known-role-sizing-audit.json",
                "private-known-actual-paid-proof.json", "private-endogenous-actor-audit.json",
                *(("private-known-physical-branch.json", "private-known-own-fact.json",
                   "private-nominal-physical-ledger.jsonl") if has_physical else ("private-known-null-boundary.json",)))},
            "physical_ledger_sha256": _sha(physical_path) if physical_path is not None else None,
            "actual_engine_recovery_verified": True,
            "external_independent_causal_verification": "pending",
            "HTTP_session": False, "terminal_HTTP_ACK": None, "LLM_participant": False,
            "ranking_eligible": False, "score_eligible": False, "full_hour_completed": False,
            "wall_seconds": time.perf_counter() - started,
        }
        _publish_record(root / "private-endogenous-arm-engine-evidence.json", evidence)
        return evidence
    except BaseException as exc:
        try:
            if not (root / "private-endogenous-arm-failure.json").exists():
                _write_record(root / "private-endogenous-arm-failure.json", {"version": VERSION,
                    "cohort_sha256": prepared.cohort.expected_sha256,
                    "slot": arm.nominal.material.slot, "arm_kind": arm.kind, "phase": phase,
                    "exception_type": type(exc).__name__, "ranking_eligible": False})
        except OSError:
            pass
        raise


def _prefix_equal(left: Path, right: Path, count: int) -> str:
    result = hashlib.sha256()
    with left.open("rb") as a, right.open("rb") as b:
        for _ in range(count):
            x, y = a.readline(), b.readline()
            _require(bool(x) and x == y, "study arm pre-effect semantic artifact prefix differs")
            result.update(x)
    return result.hexdigest()

def run_endogenous_public_study_slot(
    output_root: Path,
    cohort: PublicStudyCohortV2,
    slot: int,
    *,
    expected_cohort_sha256: str,
    expected_h0_arm_sha256: str,
    expected_h_arm_sha256: str,
    source_lock_bytes: bytes,
    source_artifacts: RuntimeArtifactsV1,
    common_manifest_bytes: bytes,
    h0_edition_bytes: bytes,
    h_edition_bytes: bytes,
) -> dict[str, Any]:
    """One externally admitted slot, exact H0 then H once in a trusted output tree.

    No single-arm public launch, selection, retry, or automatic gate override.
    External operator custody must ensure the same cohort is never rerun in a
    different output tree. A failed/aborted slot remains in its canonical
    directory; this runner cannot resume or replace it. An external controller
    alone decides when a later preregistered slot may be attempted.
    """
    _require(type(cohort) is PublicStudyCohortV2
             and type(slot) is int and slot in (1, 2, 3, 4)
             and cohort.expected_sha256 == expected_cohort_sha256,
             "exact external cohort commitment and slot required")
    # Reconstruct exact canonical external bytes, rather than trusting a
    # hand-built Prepared dataclass or a caller-provided economy callback.
    cohort = PublicStudyCohortV2.from_bytes(
        cohort.raw, expected_cohort_sha256, design=cohort.design, template=cohort.template,
    )
    a0, a1 = cohort.arm(slot, "H0"), cohort.arm(slot, "H")
    _require(a0.commitment == expected_h0_arm_sha256
             and a1.commitment == expected_h_arm_sha256
             and a0.commitment != a1.commitment
             and not a0.has_physical and a1.has_physical
             and a0.nominal == a1.nominal,
             "exact external matched H0/H arm commitments required")

    # Validate both source-attested fee/genesis bundles BEFORE any exchange or
    # output-tree mutation. No fallback reused legacy or malformed fee edition.
    prepared0 = prepare_study_genesis(
        cohort, slot, "H0", source_lock_bytes=source_lock_bytes,
        source_artifacts=source_artifacts, manifest_bytes=common_manifest_bytes,
        edition_bytes=h0_edition_bytes,
    )
    prepared1 = prepare_study_genesis(
        cohort, slot, "H", source_lock_bytes=source_lock_bytes,
        source_artifacts=source_artifacts, manifest_bytes=common_manifest_bytes,
        edition_bytes=h_edition_bytes,
    )
    _require(type(prepared0) is type(prepared1) is PreparedPublicStudyGenesisV2
             and prepared0.arm == a0 and prepared1.arm == a1
             and prepared0.cohort == prepared1.cohort == cohort
             and prepared0.verified_runtime == prepared1.verified_runtime
             and prepared0.roster == prepared1.roster
             and prepared0.fee.manifest_bytes == prepared1.fee.manifest_bytes
             and prepared0.fee.edition_bytes != prepared1.fee.edition_bytes,
             "actual precommitted matched genesis and distinct arm fee editions required")

    trusted = output_root.absolute()
    _require(trusted.is_dir() and not trusted.is_symlink() and not trusted.is_junction(),
             "existing trusted parent output directory required")
    cohort_root = trusted / f"cohort-{expected_cohort_sha256}"
    cohort_root.mkdir(mode=0o700, exist_ok=True)
    _require(cohort_root.is_dir() and not cohort_root.is_symlink() and not cohort_root.is_junction(),
             "canonical cohort output path is not a real directory")
    root = cohort_root / f"slot-{slot:02d}"
    root.mkdir(mode=0o700)  # atomic no-overwrite claim; no retries or deletion
    _write_record(root / "public-study-slot-attempt.json", {
        "version": VERSION, "cohort_sha256": expected_cohort_sha256, "slot": slot,
        "order": ["H0", "H"],
        "arm_commitments": {"H0": expected_h0_arm_sha256, "H": expected_h_arm_sha256},
        "no_reroll": True, "HTTP_session": False, "ranking_eligible": False,
    })

    phase = "H0"
    completed: dict[str, dict[str, Any]] = {}
    try:
        completed["H0"] = _run_arm(root / "H0", prepared0)
        phase = "H"
        completed["H"] = _run_arm(root / "H", prepared1)
        phase = "pre-effect-artifact-gate"
        hashes = {
            name: _prefix_equal(root / "H0" / name, root / "H" / name, 192)
            for name in ("public-market-tape.jsonl", "private-frozen-public-frames.jsonl",
                         "private-known-background-windows.jsonl")
        }
        _require(_sha(root / "H0" / "private-nominal-baseline-ledger.jsonl")
                 == _sha(root / "H" / "private-nominal-baseline-ledger.jsonl")
                 == a0.nominal.baseline_ledger_sha256,
                 "actual matched baseline ledger differs")
        _require(_sha(root / "H0" / "history-bars.json")
                 == _sha(root / "H" / "history-bars.json"),
                 "actual historical matched bars differ")
        histories = [
            json.loads((root / kind / "private-bound-history-report.json").read_bytes())
            for kind in ("H0", "H")
        ]
        _require(histories[0]["endogenous_actor_audit"]
                 == histories[1]["endogenous_actor_audit"],
                 "actual matched historical endogenous state/order audit differs")
        result: dict[str, Any] = {
            "version": VERSION, "cohort_sha256": expected_cohort_sha256, "slot": slot,
            "arm_commitments": {"H0": expected_h0_arm_sha256, "H": expected_h_arm_sha256},
            "actual_arm_engine_evidence": completed,
            "pre_effect_public_actor_summary_prefix_market_windows": 192,
            "pre_effect_prefix_artifact_sha256": hashes,
            "matched_history_actor_audit_verified": True,
            "external_independent_causal_verification": "pending",
            "external_endogenous_actor_intent_replay": "pending",
            "HTTP_session": False, "terminal_HTTP_ACK": None, "LLM_participant": False,
            "ranking_eligible": False, "score_eligible": False, "full_hour_completed": False,
        }
        _publish_record(root / "private-endogenous-slot-engine-evidence.json", result)
        # Safe host-only aggregate: no raw rows, tokens, private ledgers or
        # held-out price/score interpretation. Independent verifier owns the
        # final scientific result and can reject this engineering completion.
        safe = {
            "version": VERSION, "cohort_sha256": expected_cohort_sha256, "slot": slot,
            "host_status": "completed-engineering-only",
            "actual_completed_arms": ["H0", "H"],
            "actual_market_windows": {k: v["actual_market_windows"] for k, v in completed.items()},
            "actual_explicit_hold_decisions": {
                k: v["actual_explicit_hold_decisions"] for k, v in completed.items()
            },
            "actual_db_bytes": {k: v["actual_db_bytes"] for k, v in completed.items()},
            "peak_sampled_process_rss_bytes": {
                k: v["peak_sampled_process_rss_bytes"] for k, v in completed.items()
            },
            "peak_sampled_arm_workspace_bytes": {
                k: v["peak_sampled_arm_workspace_bytes"] for k, v in completed.items()
            },
            "external_independent_causal_verification": "pending",
            "external_endogenous_actor_intent_replay": "pending",
            "ranking_eligible": False, "score_eligible": False, "full_hour_completed": False,
        }
        _publish_record(root / "safe-endogenous-slot-engine-status.json", safe)
        return result
    except BaseException as exc:
        failure = {
            "version": VERSION, "cohort_sha256": expected_cohort_sha256, "slot": slot,
            "phase": phase, "exception_type": type(exc).__name__,
            "completed_arms": list(completed),
            "unattempted_arms": [kind for kind in ("H0", "H") if not (root / kind).exists()],
            "status": "failed-host-attempt-retained-no-retry",
            "ranking_eligible": False, "score_eligible": False,
        }
        try:
            _write_record(root / "private-endogenous-slot-failure.json", failure)
            _write_record(root / "safe-endogenous-slot-engine-status.json", failure)
        except OSError:
            pass
        raise
