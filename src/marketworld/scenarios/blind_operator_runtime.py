"""Actual private blind/control operator, separate from qualified known host.

External trusted controller freezes common/pair/arm, actual source and exact
client/invocation/admission identities and independently verified operator/
participant isolation before any launch. No seed generation, public admission,
single-arm reveal, published result or rank. This module has no CLI.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, cast

from marketworld.control.resources import sample_process, workspace_size
from marketworld.evaluation.intraday_bound_quote_risk_v2 import replay_fee_bound_quote_risk_v2
from marketworld.participants.bound_fee_live_projection import BoundFeeLiveProjection, BoundFeeWindowCutV2
from marketworld.participants.service import RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.blind_client_binding import verify_retained_blind_client_binding
from marketworld.scenarios.blind_control_admission import (
    BlindBoundAdmissionSessionBridge, PreparedBlindAdmissionV1, prepare_blind_admission,
)
from marketworld.scenarios.blind_control_evidence import (
    ControlArtifacts, _sha as _file_sha, verify_actual_control_hold,
)
from marketworld.scenarios.blind_control_formal import BlindBoundFormalEngineV1
from marketworld.scenarios.blind_cohort_census import BlindCohortJournalV1
from marketworld.scenarios.blind_control_plan import prepare_blind_arm_genesis
from marketworld.scenarios.blind_control_projection_audit import audit_blind_full_projection_tape
from marketworld.scenarios.blind_control_terminal_gate import classify_verified_blind_active_execution
from marketworld.scenarios.blind_metric_prelaunch import validate_private_blind_metric_plan
from marketworld.scenarios.bound_fee_history_writer import (
    execute_fee_bound_continuous_history, verify_fee_bound_continuous_history,
)
from marketworld.scenarios.bound_formal_engine import AppliedDecision
from marketworld.scenarios.bound_operator_runtime import (
    _actual_own_orders, _actual_terminal_financials, _pages, _private_branch_record,
    _publish_record, _require, _verify_applied_actions, _verify_live_fee_pages, _write, _write_record,
)
from marketworld.scenarios.bound_policy_core import HOST_WALL_BUDGET_SECONDS, canonical, digest
from marketworld.scenarios.carry_actor_refresh_evidence import verify_carry_actor_refresh_order
from marketworld.scenarios.economic_trial import TrialBudget, _check_budget, _check_terminal_ack_budget
from marketworld.scenarios.economic_world import PublicSentiment
from marketworld.scenarios.fee_replay_context import replayed_fee_state_sha256
from marketworld.scenarios.http_decider import HTTPTerminalAckTimeout
from marketworld.scenarios.paced_http_full_runtime import finish_with_retention, retain_terminal_failure
from marketworld.scenarios.runtime_source_lock_v1 import ExpectedRuntimeArtifactsV1, RuntimeArtifactsV1
from marketworld.scenarios.windows import ENTRANT, MAX_ACTIONS, _public_receipt
from marketworld.storage.fee_execution_init import initialize_fee_execution_v2
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.terminal_compaction import compact_completed_hybrid

VERSION = "marketworld-bound-blind-private-operator-v1"
WINDOWS = 720
DECISIONS = 180


@dataclass(frozen=True, slots=True)
class FrozenBlindOperatorInputs:
    """Actual externally precommitted PRIVATE arm inputs, never network data."""
    common_bytes: bytes = field(repr=False)
    common_sha256: str
    source_lock_bytes: bytes
    source_lock_sha256: str
    source_artifacts: RuntimeArtifactsV1
    expected_source_artifacts: ExpectedRuntimeArtifactsV1
    metric_protocol_sha256: str
    metric_plan_bytes: bytes = field(repr=False)
    metric_plan_sha256: str
    paired_bytes: bytes = field(repr=False)
    paired_sha256: str
    arm_bytes: bytes = field(repr=False)
    arm_sha256: str
    manifest_bytes: bytes = field(repr=False)
    manifest_sha256: str
    edition_bytes: bytes
    edition_sha256: str
    sdk_path: Path
    participant_artifact_path: Path
    invocation_bytes: bytes
    expected_sdk_sha256: str
    expected_participant_sha256: str
    expected_invocation_sha256: str
    expected_client_binding_bytes: bytes
    expected_client_binding_sha256: str
    transport_identity_bytes: bytes
    transport_commitment: str
    public_contract_core_bytes: bytes
    public_contract_core_sha256: str
    admission_envelope_bytes: bytes
    admission_commitment: str
    risk_execution_sha256: str
    expected_private_policy_rng_commitment: str | None = None
    private_policy_rng_seed: bytes | None = field(default=None, repr=False)


def _prepare(inputs: FrozenBlindOperatorInputs) -> PreparedBlindAdmissionV1:
    """Actual installed source and retained client files before any run I/O."""
    if type(inputs) is not FrozenBlindOperatorInputs:
        raise ValueError("exact externally frozen private blind operator inputs required")
    prepared = prepare_blind_arm_genesis(
        common_bytes=inputs.common_bytes, common_sha256=inputs.common_sha256,
        source_lock_bytes=inputs.source_lock_bytes, source_lock_sha256=inputs.source_lock_sha256,
        source_artifacts=inputs.source_artifacts, expected_artifacts=inputs.expected_source_artifacts,
        metric_protocol_sha256=inputs.metric_protocol_sha256,
        paired_bytes=inputs.paired_bytes, paired_sha256=inputs.paired_sha256,
        arm_bytes=inputs.arm_bytes, arm_sha256=inputs.arm_sha256,
        manifest_bytes=inputs.manifest_bytes, manifest_sha256=inputs.manifest_sha256,
        edition_bytes=inputs.edition_bytes, edition_sha256=inputs.edition_sha256,
    )
    client = verify_retained_blind_client_binding(
        prepared, sdk_path=inputs.sdk_path, participant_path=inputs.participant_artifact_path,
        invocation_bytes=inputs.invocation_bytes, expected_sdk_sha256=inputs.expected_sdk_sha256,
        expected_participant_sha256=inputs.expected_participant_sha256,
        expected_invocation_sha256=inputs.expected_invocation_sha256,
        expected_binding_bytes=inputs.expected_client_binding_bytes,
        expected_binding_sha256=inputs.expected_client_binding_sha256,
        expected_private_policy_rng_commitment=inputs.expected_private_policy_rng_commitment,
        private_policy_rng_seed=inputs.private_policy_rng_seed,
    )
    return prepare_blind_admission(
        prepared, client,
        expected_transport_identity_bytes=inputs.transport_identity_bytes,
        expected_transport_commitment=inputs.transport_commitment,
        expected_public_contract_core_bytes=inputs.public_contract_core_bytes,
        expected_public_contract_core_sha256=inputs.public_contract_core_sha256,
        expected_admission_envelope_bytes=inputs.admission_envelope_bytes,
        expected_admission_commitment=inputs.admission_commitment,
        expected_risk_execution_sha256=inputs.risk_execution_sha256,
    )


def run_blind_bound_operator(
    output: Path, inputs: FrozenBlindOperatorInputs, *,
    journal: BlindCohortJournalV1, arm_id: str, externally_anchored_attempt_head: str,
    attempt_intent_sha256: str,
    trusted_announce: Callable[[dict[str, Any]], str],
) -> dict[str, Any]:
    """Actual one private blind/control arm; no launch/reveal or rank API.

    Only the external trusted launch callback receives the one-use HTTP bearer.
    It must not publish the credential or execute entrant code in this process.
    Validation of all external commitments and the installed runtime precedes
    any DB/output creation; there is no auto-approval or fallback old Plan.
    """
    started = time.perf_counter()
    _require(type(journal) is BlindCohortJournalV1 and type(inputs) is FrozenBlindOperatorInputs,
             "actual externally anchored private census and frozen input required")
    row = journal.roster.row(arm_id)
    _require(inputs.common_sha256 == journal.roster.common.expected_sha256
             and inputs.arm_sha256 == row["execution_sha256"]
             and inputs.paired_sha256 == row["pair_commitment"]
             and inputs.metric_plan_sha256 == journal.roster.record()["metric_plan_sha256_by_seed"][row["seed_slot"]]
             and digest(inputs.metric_plan_bytes) == inputs.metric_plan_sha256
             and inputs.source_lock_sha256 == row["source_lock_sha256"]
             and inputs.manifest_sha256 == row["manifest_sha256"]
             and inputs.edition_sha256 == row["fee_edition_sha256"]
             and inputs.expected_sdk_sha256 == row["sdk_artifact_sha256"]
             and inputs.expected_participant_sha256 == row["participant_artifact_sha256"]
             and inputs.expected_invocation_sha256 == row["invocation_sha256"]
             and inputs.expected_client_binding_sha256 == row["client_binding_sha256"]
             and inputs.expected_private_policy_rng_commitment == row["private_policy_rng_commitment"]
             and inputs.transport_commitment == row["transport_commitment"]
             and inputs.public_contract_core_sha256 == row["public_contract_core_sha256"]
             and inputs.admission_commitment == row["admission_commitment"]
             and inputs.risk_execution_sha256 == row["risk_execution_sha256"],
             "actual host inputs differ from precommitted roster")
    host_entry_sha = journal.claim_host_entry(
        externally_anchored_attempt_head, arm_id=arm_id,
        attempt_intent_sha256=attempt_intent_sha256, output=output,
    )
    admission = _prepare(inputs)
    _require(admission.genesis.arm.arm_id == arm_id, "prepared actual host arm differs from attempt")
    validate_private_blind_metric_plan(admission.genesis.arm.pair, inputs.metric_plan_bytes,
                                       inputs.metric_plan_sha256, independently_regenerate=False)
    prepared = admission.genesis
    fee = prepared.fee
    run_id = fee.config.run_id
    root = output.absolute()
    # Windows mkdir mode is not an ACL-based malicious-process sandbox.
    # The external independently verified operator/participant isolation gate
    # is mandatory before calling this source. No local mode-bit claim.
    root.mkdir(mode=0o700)
    db = root / "full.sqlite3"
    budget = TrialBudget(wall_seconds=HOST_WALL_BUDGET_SECONDS)
    phase = "verified-operator-input"
    recovered_ok = False
    evidence: dict[str, Any] = {}
    ack = False
    peak_rss_bytes = 0
    peak_workspace_bytes = 0

    def check_budget() -> None:
        nonlocal peak_rss_bytes, peak_workspace_bytes
        _check_budget(root, started, budget)
        measured = sample_process(os.getpid())
        _require(measured is not None, "actual process resource sample missing")
        assert measured is not None
        peak_rss_bytes = max(peak_rss_bytes, measured.rss_bytes)
        peak_workspace_bytes = max(peak_workspace_bytes, workspace_size(root))

    try:
        _write_record(root / "private-attempt-host-entry.json", {
            "version": "bound-blind-actual-host-entry-v1", "roster_sha256": journal.roster.expected_sha256,
            "arm_id": arm_id, "attempt_intent_sha256": attempt_intent_sha256,
            "externally_anchored_attempt_head": externally_anchored_attempt_head,
            "host_entry_claim_sha256": host_entry_sha,
        })
        for name, raw in (
            ("private-blind-common.json", inputs.common_bytes),
            ("private-blind-paired-plan.json", inputs.paired_bytes),
            ("private-metric-plan.json", inputs.metric_plan_bytes),
            ("private-blind-arm-plan.json", inputs.arm_bytes),
            ("private-source-lock.json", inputs.source_lock_bytes),
            ("private-client-binding.json", inputs.expected_client_binding_bytes),
            ("private-client-invocation.json", inputs.invocation_bytes),
            ("private-market-manifest.json", inputs.manifest_bytes),
            ("private-fee-edition.json", inputs.edition_bytes),
            ("private-transport-identity.json", inputs.transport_identity_bytes),
            ("private-public-contract-core.json", inputs.public_contract_core_bytes),
            ("private-admission-envelope.json", inputs.admission_envelope_bytes),
        ):
            _write(root / name, raw)
        world = prepared.economy.baseline()
        _require(prepared.economy.write_baseline(root / "private-nominal-baseline-ledger.jsonl")
                 == prepared.arm.pair.baseline_ledger_sha256,
                 "actual nominal baseline ledger differs from committed private pair")
        physical_path = (root / "private-nominal-physical-ledger.jsonl"
                         if prepared.economy.has_physical else None)
        phase = "bound-genesis"
        init = initialize_fee_execution_v2(
            db, manifest_bytes=fee.manifest_bytes, edition_bytes=fee.edition_bytes,
            expected_edition_sha256=fee.expected_edition_sha256,
            expected_economic_plan_sha256=fee.expected_economic_plan_sha256,
            expected_actual_source_sha256=fee.expected_actual_source_sha256, codec="zstd-19",
        )
        tokens = cast(dict[str, str], init["participant_tokens"])
        bridge = BlindBoundAdmissionSessionBridge(root, admission)
        bridge.company_profiles = [
            {"symbol": f.symbol, "industry": f.industry, "shares": f.shares} for f in world.firms
        ]
        industry = {f.symbol: f.industry for f in world.firms}
        shares = {f.symbol: f.shares for f in world.firms}
        applications: list[AppliedDecision] = []
        live_page_groups: list[tuple[BoundFeeWindowCutV2, ...]] = []
        prior: list[dict[str, Any]] = []
        used_orders: set[str] = set()
        quote_digest, frame_digest = hashlib.sha256(), hashlib.sha256()
        fact_sha: str | None = None
        fee_cursor = (1, 0)
        with bridge:
            _require(bridge.url is not None, "actual authenticated bridge failed start")
            anchored_launch_head = trusted_announce({
                "url": bridge.url, "entrant_token": bridge.token,
                "plan_commitment": prepared.arm.commitment,
                "transport_commitment": admission.transport_commitment,
                "admission_commitment": admission.admission_commitment,
                "public_contract_core_sha256": admission.public_contract_core_sha256,
                "common_commitment": prepared.arm.pair.common.expected_sha256,
                "client_binding_commitment": admission.client_binding.commitment,
                "ranking_eligible": False,
                "attempt_intent_sha256": attempt_intent_sha256,
                "host_entry_claim_sha256": host_entry_sha,
            })
            launch_state = journal.snapshot(anchored_launch_head)
            _require(arm_id in launch_state.launches
                     and launch_state.launches[arm_id][0]["attempt_intent_sha256"] == attempt_intent_sha256,
                     "actual externally anchored process launch receipt missing; no formal market")
            with open_hybrid_manager(db) as manager:
                _require(manager._store is not None, "actual bound writer unavailable")
                actors = {
                    r.participant_id: manager.authenticate(run_id, tokens[r.participant_id])
                    for r in prepared.roster
                }
                entrant = manager.authenticate(run_id, tokens[ENTRANT])
                # Must be at committed tick0, BEFORE history. No offline trace
                # and no later unverified reconstitution of the live projector.
                live_fee = BoundFeeLiveProjection(manager, fee, entrant)
                sentiment = PublicSentiment(24)
                phase = "actual-bound-history"
                bridge.set_operator_phase("history")
                bars, history_report = execute_fee_bound_continuous_history(
                    manager, fee, ENTRANT, world.history, prepared.roster, actors,
                    sentiment=sentiment, industries=industry, listed_shares=shares,
                    check_budget=check_budget,
                )
                _write_record(root / "private-bound-history-report.json", history_report)
                _write_record(root / "history-bars.json", bars)
                engine = BlindBoundFormalEngineV1(
                    manager, prepared, actors, entrant, sentiment, history_report,
                    physical_path, check_budget=check_budget,
                )
                bridge.publish_history(
                    [{"day": p.day, "reference_ticks": p.reference_ticks, "index_levels": p.index_levels}
                     for p in world.history], bars,
                )
                phase = "actual-authenticated-readiness"
                bridge.set_operator_phase("waiting_ready")
                bridge.wait_ready(180)
                bridge.clock_anchor_ns = time.perf_counter_ns()
                phase = "actual-formal-windows"
                bridge.set_operator_phase("formal_windows")
                with (
                    (root / "public-market-tape.jsonl").open("xb") as quote_file,
                    (root / "private-frozen-public-frames.jsonl").open("xb") as frame_file,
                    (root / "private-actual-decision-applications.jsonl").open("xb") as decision_file,
                    (root / "private-actual-own-fee-pages.jsonl").open("xb") as fee_file,
                ):
                    for w in range(1, WINDOWS + 1):
                        check_budget()
                        frame = engine.advance_background()
                        _require(frame.market_window == w, "actual formal market cursor differs")
                        public = json.loads(frame.public_bytes)
                        _require(digest(frame.public_bytes) == frame.public_sha256,
                                 "actual frozen public frame hash differs")
                        feed = bridge.publish_market_with_depth(
                            w, frame.cut.logical_tick, frame.cut.revision, public["world"],
                            public["quotes"], public["aggregate_top_depth"], frame.depth_capture_elapsed_ns,
                        )
                        expected_projection = {
                            "market_window": w, "logical_tick": frame.cut.logical_tick,
                            "market_revision": frame.cut.revision, "world": public["world"],
                            "quotes": public["quotes"], "issuers": bridge.company_profiles,
                        }
                        _require(feed["projection_sha256"] == digest(canonical(expected_projection))
                                 and canonical(bridge.depth_feed[-1]["instruments"])
                                 == canonical(public["aggregate_top_depth"]),
                                 "actual published feed/depth differs from frozen actual cut")
                        quote_file.write(frame.tape_bytes)
                        quote_file.flush()
                        quote_digest.update(frame.tape_bytes)
                        frame_raw = canonical({
                            "cut": asdict(frame.cut), "payload": public,
                            "public_sha256": frame.public_sha256,
                            "bridge_public_projection_sha256": feed["projection_sha256"],
                        }) + b"\n"
                        frame_file.write(frame_raw)
                        frame_file.flush()
                        frame_digest.update(frame_raw)
                        engine.acknowledge_publication(frame.public_sha256)
                        n = frame.decision_round
                        if n is None:
                            engine.close_nondecision()
                            if w == 144:
                                if prepared.economy.has_physical:
                                    branch = engine.physical_branch
                                    _require(branch is not None and engine.null_control_boundary is None,
                                             "actual accepted D5 physical receipt missing")
                                    assert branch is not None
                                    _write_record(root / "private-nominal-physical-receipt.json",
                                                  _private_branch_record(branch))
                                else:
                                    boundary = engine.null_control_boundary
                                    _require(boundary is not None and engine.physical_branch is None,
                                             "actual H0 matched null-control D5 receipt missing")
                                    assert boundary is not None
                                    _write_record(root / "private-null-control-boundary.json", asdict(boundary))
                            continue
                        pages = _pages(live_fee, entrant, frame.cut, fee_cursor)
                        pending = bridge.freeze_bound_fee_pages(n, pages)
                        obs = asdict(manager.observation(entrant))
                        _require(obs["market_revision"] == frame.cut.revision
                                 and obs["current_tick"] == frame.cut.logical_tick,
                                 "actual own observation differs from published origin")
                        request = {
                            "protocol": "marketworld-economic-window-v1",
                            "round": n, "tick": frame.cut.logical_tick, "market_window": w,
                            "observation": obs, "world": public["world"],
                            "previous_receipts": prior,
                            "own_orders": _actual_own_orders(manager, entrant, used_orders),
                            "public_company_profiles": bridge.company_profiles, "max_actions": MAX_ACTIONS,
                            "trading_rules": {
                                "fee_bps": fee.config.fee_bps,
                                "fee_policy": fee.config.fee_policy,
                                "lot_sizes": {s.instrument_id: s.lot_size for s in fee.config.instruments},
                            },
                            "timing": {
                                "mode": "accelerated-no-real-window-wait", "decision_budget_seconds": 2,
                                "nominal_market_period_seconds": 5, "nominal_decision_period_seconds": 20,
                            },
                            "plan_commitment": prepared.arm.commitment,
                            "prior_traded_closes": public["prior_traded_close"], **pending,
                        }
                        if n == 1:
                            _require(bridge.history_view is not None, "actual history publication missing")
                            request["public_history"] = {
                                "route": "/history", "history_sha256": bridge.history_view["history_sha256"],
                                "sessions": 120,
                            }
                        fact = engine.own_fact(entrant, frame.cut)
                        if fact is not None:
                            _require(n == 37 and fact_sha is None, "own private fact escaped exact origin")
                            fact_sha = digest(fact)
                            request["private_physical_fact"] = json.loads(fact)
                        expected_request = bridge.wrap_actual_payload(request)
                        decision = bridge.decide_with_timeout(request, 2.0)
                        actual = engine.apply_decision(decision.encode())
                        applications.append(actual)
                        proof = bridge.decision_evidence[-1]
                        _require(proof["frozen_request_sha256"] == digest(canonical(expected_request))
                                 and proof["decision_sha256"] == digest(actual.decision_bytes),
                                 "actual bound transport request or decision digest differs")
                        coverage = bridge.fill_coverage_trace[-1]
                        expected_coverage = {
                            **pending["execution_updates"]["snapshot"],
                            "first_page_served": True, "continuation_pages_served": len(pages) - 1,
                            "final_cursor": list(pages[-1].next_cursor),
                        }
                        _require(canonical(coverage) == canonical(expected_coverage),
                                 "actual ASGI accepted own fee page coverage differs")
                        prior = [_public_receipt(rr) for rr in actual.receipts]
                        for action in json.loads(actual.decision_bytes)["actions"]:
                            if action["kind"] == "submit":
                                used_orders.add(action["order_id"])
                        live_page_groups.append(pages)
                        fee_cursor = pages[-1].next_cursor
                        fee_file.write(canonical({"round": n, "pages": [p.own_wire() for p in pages]}) + b"\n")
                        fee_file.flush()
                        decision_file.write(canonical({
                            "request": expected_request, "decision": json.loads(actual.decision_bytes),
                            "origin": asdict(actual.origin_cut), "apply": asdict(actual.apply_cut),
                            "receipts": [asdict(rr) for rr in actual.receipts], "proof": proof,
                        }) + b"\n")
                        decision_file.flush()
                    _require((fact_sha is not None) == prepared.economy.has_physical
                             and len(applications) == DECISIONS,
                             "actual complete conditional decision/fact coverage differs")
                    phase = "actual-terminal-cut"
                    final = engine.finalize_exchange()
                    final_pages = _pages(live_fee, entrant, final.cut, fee_cursor)
                    bridge.prepare_bound_terminal(final_pages)
                    live_page_groups.append(final_pages)
                    fee_file.write(canonical({"terminal": True, "pages": [p.own_wire() for p in final_pages]}) + b"\n")
                    fee_file.flush()
                    for stream in (quote_file, frame_file, fee_file, decision_file):
                        os.fsync(stream.fileno())
                actual_branch = engine.physical_branch
                actual_null_boundary = engine.null_control_boundary
                if prepared.economy.has_physical:
                    _require(actual_branch is not None and actual_null_boundary is None,
                             "actual nominal branch missing")
                    assert actual_branch is not None
                    _require((root / "private-nominal-physical-receipt.json").read_bytes()
                             == canonical(_private_branch_record(actual_branch)) + b"\n",
                             "actual persisted D5 physical branch receipt differs")
                else:
                    _require(actual_branch is None and actual_null_boundary is not None
                             and physical_path is None and fact_sha is None
                             and not (root / "private-nominal-physical-ledger.jsonl").exists()
                             and not (root / "private-nominal-physical-receipt.json").exists(),
                             "H0 unexpectedly created physical ledger/branch/fact")
                    assert actual_null_boundary is not None
                    _require((root / "private-null-control-boundary.json").read_bytes()
                             == canonical(asdict(actual_null_boundary)) + b"\n",
                             "actual H0 persisted matched boundary differs")
                final_obs = asdict(manager.observation(entrant))
                _, final_mark = manager.get_run(run_id).value_portfolio(ENTRANT)
                final_orders = _actual_own_orders(manager, entrant, used_orders)
                _require(final_obs["current_tick"] == final.cut.logical_tick
                         and final_obs["market_revision"] == final.cut.revision,
                         "actual final observation differs")
            phase = "seal-actual-bound-database"
            bridge.set_operator_phase("sealing")
            _write_record(root / "private-actual-readiness-evidence.json", bridge.actual_ready_evidence())
            check_budget()
            seal_hybrid_hot(db, run_id, through_sequence=final.cut.head_sequence, codec="zstd-19")
            raw_db_bytes = db.stat().st_size
            compact_completed_hybrid(db, run_id, expected_head=final.cut.head_sequence, check_budget=check_budget)
            db_sha = hashlib.sha256(db.read_bytes()).hexdigest()
            phase = "independent-engine-public-projection-replay"
            bridge.set_operator_phase("independent_engine_replay")
            with closing(_HybridReadStore(db)) as store:
                _require(store.verify_hash_chain(run_id), "actual sealed bound chain invalid")
                recovered = RunManager(store).get_run(run_id)
                _require(stream_state_fingerprint(recovered) == final.state_fingerprint
                         and recovered.current_tick == final.cut.logical_tick
                         and store.timeline_head_sequence(run_id) == final.cut.head_sequence,
                         "actual sealed bound recovery differs")
                history = verify_fee_bound_continuous_history(
                    store, fee, ENTRANT, world.history, prepared.roster, history_report,
                    industries=industry, listed_shares=shares,
                )
                projection = audit_blind_full_projection_tape(
                    store, prepared, quote_path=root / "public-market-tape.jsonl",
                    expected_quote_sha256=quote_digest.hexdigest(),
                    frame_path=root / "private-frozen-public-frames.jsonl",
                    expected_frame_sha256=frame_digest.hexdigest(),
                    baseline_ledger_path=root / "private-nominal-baseline-ledger.jsonl",
                    physical_ledger_path=physical_path, actual_branch=actual_branch,
                    actual_null_control_boundary=actual_null_boundary, expected_own_fact_sha256=fact_sha,
                )
                _require(projection.quote_tape.terminal_state_fingerprint == final.state_fingerprint,
                         "independent full projection terminal replay differs")
                schedule = verify_carry_actor_refresh_order(
                    store, run_id, prepared.roster, fee.config.seed, 840, prefix_only=False,
                )
                _require(canonical(schedule) == final.actual_actor_schedule_bytes,
                         "independent actual actor schedule differs")
                counts = _verify_applied_actions(store, run_id, applications, bridge.decision_evidence)
                engine_fee_sha = replayed_fee_state_sha256(
                    recovered, (p.participant_id for p in fee.genesis().participants),
                )
                _require(engine_fee_sha == projection.quote_tape.terminal_replayed_fee_state_sha256,
                         "actual engine and public tape fee-state differ")
            phase = "independent-live-paid-and-quote-risk-replay"
            bridge.set_operator_phase("independent_paid_risk_replay")
            check_budget()
            paid = _verify_live_fee_pages(db, cast(Any, prepared), tokens[ENTRANT], live_page_groups, final)
            _require(paid["independent_terminal_fee_state_sha256"] == engine_fee_sha,
                     "independent actual settled fee state differs")
            risk = replay_fee_bound_quote_risk_v2(
                db, fee, ENTRANT, prepared.risk,
                expected_risk_policy_sha256=prepared.risk.commitment,
                expected_risk_execution_sha256=admission.risk_execution_sha256,
            )
            _require(risk["state_fingerprint"] == final.state_fingerprint
                     and risk["actual_paid_settlement"]["fee_state_sha256"] == engine_fee_sha
                     and risk["actual_paid_settlement"]["paid_fees_minor"] == paid["actual_entrant_paid_fee_minor"]
                     and risk["coverage"]["expected_market_points"] == 721
                     and risk["coverage"]["expected_decision_points"] == 181
                     and risk["ranking_eligible"] is False and risk["score_eligible"] is False,
                     "independent quote risk and actual paid settlement differ")
            _require(hashlib.sha256(db.read_bytes()).hexdigest() == db_sha,
                     "independent actual replay modified sealed database")
            _require(len(bridge.market_feed) == len(bridge.depth_feed) == 720,
                     "actual released feed/depth coverage differs")
            recovered_ok = True
            _write_record(root / "private-bound-risk-evidence.json", risk)
            _write_record(root / "private-actual-transport-evidence.json", bridge.decision_evidence)
            _require(len(bridge.fill_coverage_trace) == DECISIONS, "actual ASGI own page coverage incomplete")
            _write_record(root / "private-actual-fill-coverage-evidence.json", bridge.fill_coverage_trace)
            _write_record(root / "private-bound-projection-audit.json", asdict(projection))
            _write_record(root / "private-actual-live-paid-audit.json", paid)
            phase = "terminal-receipt"
            settlement, valuation = _actual_terminal_financials(
                cast(Any, prepared), final_obs["account"], final_orders, asdict(final_mark), risk, final,
            )
            bridge.set_actual_terminal({
                **bridge.terminal_transport_fields(),
                "status": "blind-bound-full-accelerated-independently-replayed",
                "completed_rounds": DECISIONS, "market_windows": WINDOWS,
                "actual_final_tick": final.cut.logical_tick,
                "actual_account": final_obs["account"],
                "actual_mark_valuation": asdict(final_mark),
                "actual_terminal_settlement": settlement,
                "actual_terminal_valuation": valuation,
                "final_receipts": prior, "own_orders": final_orders,
                "ranking_eligible": False, "score_eligible": False,
                "full_hour_completed": False, "full_logical_session_completed": True,
                "recovery_verified": True,
            })
            bridge.set_operator_phase("terminal_ready")
            _write_record(root / "private-actual-wrapped-terminal.json", bridge.terminal_view)
            evidence = {
                "version": VERSION, "admission_commitment": admission.admission_commitment,
                "attempt_intent_sha256": attempt_intent_sha256, "host_entry_claim_sha256": host_entry_sha,
                "execution_commitment": prepared.arm.commitment,
                "common_commitment": prepared.arm.pair.common.expected_sha256,
                "pair_commitment": prepared.arm.pair.commitment,
                "metric_plan_sha256": inputs.metric_plan_sha256,
                "private_arm_id": prepared.arm.arm_id, "private_arm_kind": prepared.arm.kind,
                "seed_commitment": prepared.arm.pair.seed_commitment,
                "client_binding_commitment": admission.client_binding.commitment,
                "public_contract_core_sha256": admission.public_contract_core_sha256,
                "transport_commitment": admission.transport_commitment,
                "actual_market_windows": len(bridge.market_feed), "actual_decisions": len(applications),
                "full_logical_session_completed": True, "full_hour_completed": False,
                "actual_final_tick": final.cut.logical_tick, "actual_final_head": asdict(final.cut),
                "recovery_verified": recovered_ok, "actual_db_sha256": db_sha,
                "actual_db_bytes": db.stat().st_size, "pre_compaction_db_bytes": raw_db_bytes,
                "actual_action_counts": counts, "verified_history_boundary": history.prefix.state_fingerprint,
                "verified_actor_schedule": schedule, "verified_bound_projection": asdict(projection),
                "actual_paid": paid, "actual_terminal_settlement": settlement,
                "actual_terminal_valuation": valuation,
                "private_storage_scope": "externally-verified-isolation-required-not-proved-by-directory-mode",
                "cohort_reveal_authorized": False,
                "risk_policy_sha256": prepared.risk.commitment,
                "risk_execution_sha256": admission.risk_execution_sha256,
                "risk_coverage": risk["coverage"], "risk_rows_sha256": risk["rows_sha256"],
                "source_lock_sha256": prepared.verified_runtime.lock_sha256,
                "actual_verified_runtime": asdict(prepared.verified_runtime),
                "terminal_ack": False, "terminal_receipt_sha256": None,
                "peak_sampled_rss_bytes": peak_rss_bytes,
                "peak_sampled_workspace_bytes": peak_workspace_bytes,
                "ranking_eligible": False, "score_eligible": False,
                "wall_seconds": time.perf_counter() - started,
            }
            _write_record(root / "private-replayed-before-terminal-ack.json", evidence)
            try:
                ack = finish_with_retention(
                    bridge, lambda required: _check_terminal_ack_budget(root, started, budget, required),
                    True,
                )
            except Exception:
                # Actual independent replay is already complete, but the terminal
                # receipt could not be verified. Preserve the full private result.
                evidence["actual_server_terminal_ack"] = bridge.actual_terminal_ack_evidence()
                retain_terminal_failure(root, evidence)
                raise
            evidence["terminal_ack"] = ack
            evidence["terminal_receipt_sha256"] = bridge.terminal_served_sha256
            evidence["actual_server_terminal_ack"] = bridge.actual_terminal_ack_evidence()
            evidence["wall_seconds"] = time.perf_counter() - started
            if not ack:
                retain_terminal_failure(root, evidence)
                raise HTTPTerminalAckTimeout("missing actual bound admission terminal ACK; private replay retained")
            _write_record(root / "private-terminal-receipt-evidence.json", evidence)
            _require(isinstance(bridge.terminal_served_sha256, str)
                     and evidence["actual_server_terminal_ack"]["actual_terminal_acknowledged"] is True,
                     "actual authenticated terminal receipt missing")
            # No duplicated complete live-page replay: paid above is the
            # exact qualified independent verifier over actual 181 cuts.
            # For controls ALSO enforce actual accepted 180 explicit holds,
            # zero actions/fills/fee/carry on sealed DB and own D6 fact scope.
            if prepared.arm.is_control:
                artifacts = ControlArtifacts(
                    db, db_sha,
                    root / "private-actual-decision-applications.jsonl",
                    _file_sha(root / "private-actual-decision-applications.jsonl"),
                    root / "private-terminal-receipt-evidence.json",
                    _file_sha(root / "private-terminal-receipt-evidence.json"),
                    root / "private-frozen-public-frames.jsonl", frame_digest.hexdigest(),
                )
                hold = verify_actual_control_hold(prepared, artifacts)
                _require(paid["positive_paid_receipts"] == paid["verified_own_receipts"] == 0
                         and paid["actual_entrant_paid_fee_minor"] == paid["actual_entrant_remainder"] == 0
                         and hold.explicit_hold_decisions == 180 and hold.entrant_actions == 0
                         and hold.entrant_party_fills == hold.entrant_paid_fee_minor == 0
                         and settlement["fully_flat"] is True and settlement["actual_cash_only_pnl_minor"] == 0,
                         "actual control explicit hold/zero-paid/cash-only gate differs")
                evidence["actual_control_hold_proof"] = asdict(hold)
                _write_record(root / "private-actual-control-hold-proof.json", asdict(hold))
            else:
                # Actual observed active no-fill or carry-only outcome must not
                # be silently excluded from the frozen blind denominator.
                evidence["actual_execution_outcome"] = classify_verified_blind_active_execution(
                    prepared, paid, actual_live_page_groups=live_page_groups,
                    independent_risk=risk, actual_terminal_settlement=settlement,
                )
            if prepared.arm.is_control:
                evidence["actual_execution_outcome"] = "control-explicit-hold"
            bridge.set_operator_phase("completed")
        phase = "private-sealed-arm-evidence"
        # No public-result.json, no cross-arm outcome visibility and no
        # single-arm reveal. Future external cohort gate owns that barrier.
        _require(not (root / "public-result.json").exists(), "blind arm must remain private")
        evidence["cohort_reveal_authorized"] = False
        evidence["ranking_eligible"] = False
        evidence["score_eligible"] = False
        _publish_record(root / "private-blind-arm-sealed-evidence.json", evidence)
        return evidence
    except BaseException as exc:
        # Never turn a partial/failed run into success. Keep all actual
        # artifacts. Error class and phase only: no token/private data from
        # arbitrary exception messages in a diagnostic record.
        try:
            if not (root / "private-operator-failure.json").exists():
                _write_record(root / "private-operator-failure.json", {
                    "phase": phase, "exception_type": type(exc).__name__,
                    "admission_commitment": admission.admission_commitment,
                    "recovery_verified": recovered_ok, "terminal_ack": ack,
                    "ranking_eligible": False, "score_eligible": False,
                })
        except OSError:
            # A full disk or denied output must not mask the original failure.
            pass
        raise
