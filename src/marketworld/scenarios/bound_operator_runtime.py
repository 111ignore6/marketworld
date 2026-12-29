"""Actual private integrated accelerated bound-carry operator.

No module CLI, no public admission, no default route, no official rank. A
trusted external launcher must freeze exact source/core/manifest/edition/
transport/contract/admission/risk inputs and independently authorize the
single qualification. No entrant program runs inside this operator.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, closing, nullcontext
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast

from marketworld.control.resources import sample_process, workspace_size
from marketworld.evaluation.endogenous_local_fee_pages import iter_local_fee_cuts_with_receipts
from marketworld.evaluation.fee_settlement_trace_v2 import (
    FeeReceiptV2, FeeSettlementCutV2, FeeSettlementTraceV2,
)
from marketworld.evaluation.intraday_bound_quote_risk_v2 import replay_fee_bound_quote_risk_v2
from marketworld.evaluation.intraday_research_scoring import _match_action
from marketworld.participants.bound_fee_live_projection import BoundFeeLiveProjection, BoundFeeWindowCutV2
from marketworld.participants.service import OpenOrderNotFoundError, ParticipantPrincipal, RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.bound_admission_bridge import (
    BoundAdmissionSessionBridge, PreparedBoundAdmission, prepare_bound_admission,
)
from marketworld.scenarios.bound_fee_history_writer import (
    execute_fee_bound_continuous_history, verify_fee_bound_continuous_history,
)
from marketworld.scenarios.bound_formal_engine import (
    AppliedDecision, BoundFormalEngine, DurableCut, FormalFinal,
)
from marketworld.scenarios.bound_policy_core import (
    ENDOGENOUS_PROFILE, HOST_WALL_BUDGET_SECONDS, PreparedPolicyGenesis,
    canonical, digest, prepare_policy_genesis,
)
from marketworld.scenarios.bound_public_projection_audit import audit_bound_full_projection_tape
from marketworld.scenarios.carry_actor_refresh_evidence import verify_carry_actor_refresh_order
from marketworld.scenarios.economic_trial import TrialBudget, _check_budget, _check_terminal_ack_budget
from marketworld.scenarios.economic_world import PublicSentiment
from marketworld.scenarios.endogenous_local_participant import (
    COMPLETED as LOCAL_COMPLETED,
    COMPLETION_PROFILE as LOCAL_COMPLETION_PROFILE,
    PROFILE as LOCAL_PROFILE,
    RESULT_VERSION as LOCAL_RESULT_VERSION,
    TERMINAL_RECORD_BINDING as LOCAL_TERMINAL_RECORD_BINDING,
    EndogenousLocalParticipantBridge,
    FrozenEndogenousLocalAdmission,
    derive_actual_local_outcome,
    prepare_endogenous_local_admission,
    validate_prepared_local_terminal,
    verify_local_actual_ack,
)
from marketworld.scenarios.endogenous_policy import EndogenousPolicy
from marketworld.scenarios.fee_replay_context import replayed_fee_state_sha256
from marketworld.scenarios.http_decider import HTTPTerminalAckTimeout
from marketworld.scenarios.local_operator_diagnostics import LocalOperatorProgress
from marketworld.scenarios.network_world import write_nominal_physical_ledger
from marketworld.scenarios.nominal_physical_adapter import NominalPhysicalBranchV1
from marketworld.scenarios.paced_http_full_runtime import finish_with_retention, retain_terminal_failure
from marketworld.scenarios.runtime_source_lock_v1 import ExpectedRuntimeArtifactsV1, RuntimeArtifactsV1
from marketworld.scenarios.windows import ENTRANT, MAX_ACTIONS, _public_receipt
from marketworld.storage.fee_execution_init import initialize_fee_execution_v2
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.terminal_compaction import compact_completed_hybrid

VERSION = "marketworld-bound-integrated-private-operator-v1"
WINDOWS = 720
DECISIONS = 180


@dataclass(frozen=True, slots=True)
class FrozenOperatorInputs:
    """External trusted precommit. Never construct these from entrant input."""
    core_bytes: bytes
    core_sha256: str
    source_lock_bytes: bytes
    source_lock_sha256: str
    source_artifacts: RuntimeArtifactsV1
    expected_source_artifacts: ExpectedRuntimeArtifactsV1
    stimulus_bytes: bytes
    manifest_bytes: bytes
    manifest_sha256: str
    edition_bytes: bytes
    edition_sha256: str
    transport_identity_bytes: bytes
    transport_commitment: str
    public_contract_core_bytes: bytes
    public_contract_core_sha256: str
    admission_envelope_bytes: bytes
    admission_commitment: str
    risk_execution_sha256: str


def _require(condition: object, detail: str) -> None:
    if not condition:
        raise RuntimeError(detail)


def _write(path: Path, raw: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def _write_record(path: Path, record: object) -> None:
    _write(path, canonical(record) + b"\n")


def _publish_record(path: Path, record: object) -> None:
    """Atomic publication only after every actual qualification gate."""
    if path.exists():
        raise FileExistsError(path)
    temporary = path.with_name(path.name + ".tmp")
    _write_record(temporary, record)
    os.replace(temporary, path)


LOCAL_ACTOR_AUDIT_FILES = (
    "private-local-background-windows.jsonl",
    "private-local-role-sizing-audit.json",
    "private-endogenous-actor-audit.json",
)
LOCAL_PROTECTED_FILES = (
    "private-policy-core.json", "private-source-lock.json", "private-stimulus.json",
    "private-market-manifest.json", "private-fee-edition.json", "private-transport-identity.json",
    "private-public-contract-core.json", "private-admission-envelope.json",
    "private-endogenous-local-contract-core.json", "private-endogenous-local-admission-envelope.json",
    "private-nominal-baseline-ledger.jsonl", "private-nominal-physical-ledger.jsonl",
    "private-nominal-physical-receipt.json", "history-bars.json", "private-bound-history-report.json",
    "public-market-tape.jsonl", "private-frozen-public-frames.jsonl",
    "private-actual-decision-applications.jsonl", "private-actual-own-fee-pages.jsonl",
    "private-actual-readiness-evidence.json", "private-bound-risk-evidence.json",
    "private-actual-transport-evidence.json", "private-actual-fill-coverage-evidence.json",
    "private-bound-projection-audit.json", "private-actual-live-paid-audit.json",
    "private-actual-wrapped-terminal.json", "private-replayed-before-terminal-ack.json",
    "private-terminal-receipt-evidence.json", "private-full-local-participant-evidence.json",
    "full.sqlite3", *LOCAL_ACTOR_AUDIT_FILES,
)
LOCAL_RETENTION_SCOPE = (
    "owner-protected-local-files-owner-managed; hosted-ephemeral-until-runner-cleanup;"
    "no-raw-public-upload-or-durable-hosted-retention-claim"
)


def _protected_file_record(root: Path, name: str) -> dict[str, Any]:
    p = root / name
    _require(p.is_file() and not p.is_symlink(), "required protected local evidence file missing")
    with p.open("rb") as source:
        sha = hashlib.file_digest(source, "sha256").hexdigest()
    size = p.stat().st_size
    _require(size > 0, "empty required protected local evidence file")
    return {"name": name, "bytes": size, "sha256": sha}


def _local_final_inventory(root: Path, audit_files: list[dict[str, Any]]) -> dict[str, Any]:
    """Complete fixed local replay input inventory, after actual terminal ACK.

    The surrounding launcher is responsible for protected output DACL and
    verification before host expiry. No recursive scan or private raw upload.
    This fixed replay input set excludes its own record and later public result;
    a separate native supervisor checks any additional process files.
    """
    files = [_protected_file_record(root, name) for name in LOCAL_PROTECTED_FILES]
    by_name = {row["name"]: row for row in files}
    _require(len(by_name) == len(files)
             and tuple(row["name"] for row in audit_files) == LOCAL_ACTOR_AUDIT_FILES
             and all(by_name.get(row["name"]) == row for row in audit_files),
             "protected final actor evidence differs from recorded actual bytes")
    inventory = {
        "version": "marketworld-endogenous-local-protected-inventory-v1",
        "scope": LOCAL_RETENTION_SCOPE,
        "actual_market_windows": WINDOWS,
        "actual_terminal_ack": True,
        "files": files,
        "excluded_generated": ["private-local-protected-inventory.json", "public-result.json"],
        "raw_public_upload": False,
    }
    _write_record(root / "private-local-protected-inventory.json", inventory)
    item = _protected_file_record(root, "private-local-protected-inventory.json")
    return {"inventory_sha256": item["sha256"], "inventory_bytes": item["bytes"],
            "protected_file_count": len(files), "retention_scope": LOCAL_RETENTION_SCOPE,
            "raw_public_upload": False}


def _pages(
    projector: BoundFeeLiveProjection, principal: ParticipantPrincipal, cut: DurableCut,
    cursor: tuple[int, int],
) -> tuple[BoundFeeWindowCutV2, ...]:
    """Actual own pages at ONE immutable live cut, never an offline trace."""
    pages = []
    for _ in range(64):
        page = projector.freeze_own_cut(
            principal, cursor_sequence=cursor[0], cursor_trade_index=cursor[1],
            expected_tick=cut.logical_tick, expected_head_sequence=cut.head_sequence,
            expected_head_sha256=cut.head_sha256, expected_market_revision=cut.revision,
            limit=256,
        )
        _require(page.verify() and page.request_cursor == cursor
                 and (page.current_tick, page.head_sequence, page.head_sha256, page.market_revision)
                 == (cut.logical_tick, cut.head_sequence, cut.head_sha256, cut.revision),
                 "actual live own fee page/cut differs")
        if pages:
            _require(page.cut_identity_sha256 == pages[0].cut_identity_sha256,
                     "actual live own fee pages changed cut identity")
        pages.append(page)
        cursor = page.next_cursor
        if not page.has_more:
            _require(cursor == (cut.head_sequence + 1, 0), "own fee terminal cursor differs at cut")
            return tuple(pages)
    raise RuntimeError("actual own fee page budget exhausted")


def _actual_own_orders(manager: RunManager, principal: ParticipantPrincipal,
                       used_orders: set[str], *,
                       prune_inactive: bool = False) -> list[dict[str, Any]]:
    """Read the actual scoped active orders, optionally shrinking query candidates.

    The opt-in local participant transport and formal engine permanently
    consume every submitted order ID, including rejected ones. A trusted
    scoped lookup that actually returns OpenOrderNotFoundError proves that
    candidate is no longer live and cannot become live in a future cut.
    Keep live/partially filled/unresolved-cancel IDs; this set is NOT either
    consumed-ID registry. Preserve the original default historical lookup.
    """
    if type(prune_inactive) is not bool:
        raise ValueError("exact optional local own-order candidate policy required")
    result = []
    inactive: set[str] = set()
    for oid in sorted(used_orders):
        try:
            found = asdict(manager.own_order(principal, "entrant:" + oid))
        except OpenOrderNotFoundError:
            if prune_inactive:
                inactive.add(oid)
            continue
        found["order_id"] = oid
        result.append(found)
    # Mutate candidate set only after the whole scoped observation succeeds;
    # stale run, wrong authorization or other lookup failure propagates.
    if prune_inactive:
        used_orders.difference_update(inactive)
    return result


def _verify_applied_actions(
    store: _HybridReadStore, run_id: str, applications: Sequence[AppliedDecision],
    decision_proofs: Sequence[dict[str, Any]],
) -> dict[str, int]:
    _require(len(applications) == len(decision_proofs) == DECISIONS, "actual decision coverage differs")
    expected: dict[str, tuple[dict[str, Any], int, Any]] = {}
    for i, (app, proof) in enumerate(zip(applications, decision_proofs, strict=True), 1):
        decision = json.loads(app.decision_bytes)
        _require(app.decision_round == i and app.origin_market_window == 1 + 4 * (i - 1)
                 and proof["round"] == i and proof["origin_market_window"] == app.origin_market_window
                 and proof["origin_tick"] == app.origin_cut.logical_tick
                 and proof["origin_revision"] == app.origin_cut.revision
                 and proof["decision_sha256"] == digest(app.decision_bytes)
                 and app.apply_cut.logical_tick == app.origin_cut.logical_tick
                 and len(decision["actions"]) == len(app.receipts),
                 "actual transport/decision/application identity differs")
        for j, (action, receipt) in enumerate(zip(decision["actions"], app.receipts, strict=True)):
            aid = f"paced-http-full:{i}:{j}"
            expected[aid] = (action, app.origin_cut.logical_tick, receipt)
    counts = {"entrant_actions": 0, "entrant_accepted": 0, "entrant_rejected": 0,
              "entrant_party_fills": 0, "background_formal_actions": 0}
    for row in store.iter_timeline(run_id, include_trades=True):
        if row["event_type"] not in ("submit_order", "cancel_order"):
            continue
        if row["tick"] > 120:
            counts["entrant_party_fills"] += sum(
                ENTRANT in (t["buyer_id"], t["seller_id"]) for t in row["trades"]
            )
        if row["participant_id"] == ENTRANT:
            aid = row["action_id"]
            if aid not in expected:
                raise ValueError("unexpected actual durable entrant action")
            action, tick, actual = expected.pop(aid)
            _match_action(row, [action, {"tick": tick}])
            _require(RunManager._receipt_from_record({**row, "run_id": run_id}) == actual,
                     "actual durable entrant receipt differs from recorded application")
            counts["entrant_actions"] += 1
            counts["entrant_accepted" if row["accepted"] else "entrant_rejected"] += 1
        elif row["tick"] > 120:
            counts["background_formal_actions"] += 1
    _require(not expected, "recorded entrant application missing actual durable action")
    return counts


def _verify_live_fee_pages(
    db: Path, prepared: PreparedPolicyGenesis, token: str,
    page_groups: Sequence[tuple[BoundFeeWindowCutV2, ...]], final: FormalFinal,
    *, local_stream: bool = False, shared_verified_trace: FeeSettlementTraceV2 | None = None,
) -> dict[str, Any]:
    """Independent sealed account/fee replay compares every live emitted cut.

    The independent all-account reducer is absent from the live path. Exact
    actual emitted own receipts are compared once in original durable order.
    """
    _require(type(local_stream) is bool, "exact optional local fee replay policy required")
    _require(shared_verified_trace is None or (local_stream and type(shared_verified_trace) is FeeSettlementTraceV2),
             "shared independent paid trace is local-only")
    _require(len(page_groups) == DECISIONS + 1 and all(page_groups), "missing actual live own fee cuts")
    originals: list[FeeReceiptV2] = []
    cursor = (1, 0)
    for pages in page_groups:
        for page in pages:
            _require(page.verify() and page.request_cursor == cursor, "live own receipt chain differs")
            originals.extend(page.receipts)
            cursor = page.next_cursor
        _require(not pages[-1].has_more, "live own receipt chain incomplete")
    heads = tuple(pages[0].head_sequence for pages in page_groups)
    _require(heads == tuple(sorted(set(heads))) and heads[-1] == final.cut.head_sequence,
             "actual live own cut chronology differs")
    trace_scope = (
        FeeSettlementTraceV2(db, prepared.fee) if shared_verified_trace is None
        else nullcontext(shared_verified_trace.require_reusable_snapshot(db, prepared.fee))
    )
    with trace_scope as trace:
        _require(trace.identity.verified_head_sequence == final.cut.head_sequence
                 and trace.identity.verified_head_sha256 == final.cut.head_sha256,
                 "sealed independent trace head differs from actual terminal")
        def verify_cut(pages: tuple[BoundFeeWindowCutV2, ...], cut: FeeSettlementCutV2) -> None:
            page = pages[0]
            own = next(a for a in cut.accounts if a.account_id == ENTRANT)
            _require(cut.sequence == page.head_sequence and cut.event_hash_sha256 == page.head_sha256
                     and cut.tick == page.current_tick
                     and own.cash_minor == page.own_cash_minor
                     and own.reserved_cash_minor == page.reserved_cash_minor
                     and own.cash_minor - own.reserved_cash_minor == page.available_cash_minor
                     and own.fee_remainder == page.own_fee_remainder
                     and own.cumulative_paid_fee_minor == page.own_cumulative_paid_fee_minor,
                     "independent ordered paid settlement differs from actual live fee cut")

        terminal = None
        independent: list[FeeReceiptV2] = []
        request_cursor = (1, 0)
        if local_stream:
            # Reconstruct both ordered cuts and actual own receipts using ONE
            # independent full scan of this already verified sealed snapshot.
            # Exhaust the normal reducer (including its normalized row tail)
            # and exact terminal check before relying on any returned result.
            cut_index = 0
            for cut, receipts in iter_local_fee_cuts_with_receipts(
                trace, token, heads, expected_snapshot_head_sha256=final.cut.head_sha256,
            ):
                independent.extend(receipts)
                if cut is not None:
                    _require(cut_index < len(page_groups), "extra independent local paid cut")
                    verify_cut(page_groups[cut_index], cut)
                    terminal = cut
                    cut_index += 1
            _require(cut_index == len(page_groups), "independent local paid cut coverage incomplete")
            # An exhausted exact terminal snapshot has no remaining receipt;
            # the legacy final page's exclusive-next cursor is this same head.
            request_cursor = (trace.head_sequence + 1, 0)
        else:
            for pages, cut in zip(page_groups, trace.iter_cuts(heads), strict=True):
                verify_cut(pages, cut)
                terminal = cut
            for _ in range(len(originals) // 256 + 2):
                page = trace.private_fee_receipts(
                    token, sequence=request_cursor[0], trade_index=request_cursor[1], limit=256,
                    through_sequence=final.cut.head_sequence,
                    expected_snapshot_head_sha256=final.cut.head_sha256,
                )
                independent.extend(page.receipts)
                request_cursor = (page.next_sequence, page.next_trade_index)
                if not page.has_more:
                    break
            else:
                raise RuntimeError("independent own receipt reconstruction incomplete")
        _require(independent == originals and cursor == request_cursor,
                 "live emitted own paid receipts differ from independent actual durable sequence")
        _require(terminal is not None and terminal.sequence == final.cut.head_sequence,
                 "independent actual terminal cut missing")
        assert terminal is not None
        own = next(a for a in terminal.accounts if a.account_id == ENTRANT)
        if shared_verified_trace is not None:
            shared_verified_trace.require_reusable_snapshot(db, prepared.fee)
        return {
            "verified_cut_count": len(page_groups),
            "verified_own_receipts": len(independent),
            "positive_paid_receipts": sum(r.paid_fee_minor > 0 for r in independent),
            "passive_own_receipts": sum(r.passive for r in independent),
            "active_own_receipts": sum(not r.passive for r in independent),
            "actual_entrant_paid_fee_minor": own.cumulative_paid_fee_minor,
            "actual_entrant_remainder": own.fee_remainder,
            "actual_system_fee_minor": terminal.system_fee_revenue_minor,
            "independent_terminal_fee_state_sha256": terminal.independent_fee_state_sha256,
            "own_receipts_sha256": digest(canonical([asdict(r) for r in independent])),
        }


def _private_branch_record(branch: NominalPhysicalBranchV1) -> dict[str, Any]:
    return {
        "core_sha256": branch.core_sha256, "boundary": asdict(branch.boundary),
        "command_sha256": branch.command_sha256, "baseline_ledger_sha256": branch.baseline_ledger_sha256,
        "candidate_ledger_sha256": branch.candidate_ledger_sha256,
        "prefix_truth_sha256": branch.prefix_truth_sha256, "prefix_public_sha256": branch.prefix_public_sha256,
        "pre_effective_truth_sha256": branch.pre_effective_truth_sha256,
        "pre_effective_public_sha256": branch.pre_effective_public_sha256,
    }


def _actual_terminal_financials(
    prepared: PreparedPolicyGenesis, account: dict[str, Any],
    open_orders: Sequence[dict[str, Any]], actual_mark: dict[str, Any],
    risk: dict[str, Any], final: FormalFinal,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Actual paid cash/flatness vs marked and explicitly hypothetical risk."""
    initial = next(p.cash_minor for p in prepared.fee.genesis().participants if p.participant_id == ENTRANT)
    positions = {p["instrument_id"]: p["quantity"] for p in account["positions"] if p["quantity"]}
    settled = risk["actual_paid_settlement"]
    row = risk["rows"][-1]
    has_reservations = bool(account["reserved_cash_minor"]) or any(
        p["reserved_quantity"] for p in account["positions"]
    )
    _require(initial > 0 and positions == settled["positions"]
             and account["cash_minor"] == settled["cash_minor"] == row["settled_cash_minor"]
             and row["tick"] == final.cut.logical_tick - 1
             and row["revision"] == final.cut.revision
             and row["old_last_trade_mark_equity_minor"] == actual_mark["equity_minor"]
             and settled["paid_fees_minor"] == row["paid_fees_minor"]
             and settled["fee_remainder"] == row["actual_fee_remainder"]
             and bool(open_orders) == bool(has_reservations),
             "actual terminal finance/position/order/mark reconciliation differs")
    holdings_flat = not positions
    orders_flat = not open_orders
    fully_flat = holdings_flat and orders_flat
    cash = account["cash_minor"]
    cash_change = cash - initial
    mark = actual_mark["equity_minor"]
    residual = {
        p["instrument_id"]: p["residual_unsold_quantity"]
        for p in row["positions_and_prints"] if p["residual_unsold_quantity"]
    }
    executable = row["fully_immediately_executable"]
    _require(type(executable) is bool and executable == (not residual)
             and (row["counterfactual_full_equity_minor"] is None) == (not executable)
             and (row["quote_mark_equity_minor_x2"] is None) == (not row["quote_supported"]),
             "terminal hypothetical exit/support semantics differ")
    settlement = {
        "initial_cash_minor": initial, "settled_cash_minor": cash,
        "settled_cash_change_minor_not_pnl": cash_change,
        "positions": positions, "holdings_flat": holdings_flat,
        "orders_flat": orders_flat, "fully_flat": fully_flat,
        "forced_liquidation_performed": False,
        "actual_cash_only_pnl_minor": cash_change if fully_flat else None,
        "actual_cash_only_return": cash_change / initial if fully_flat else None,
        "paid_fee_minor": settled["paid_fees_minor"], "fee_remainder": settled["fee_remainder"],
    }
    valuation = {
        "last_trade_mark_equity_minor": mark, "last_trade_mark_pnl_minor": mark - initial,
        "last_trade_mark_return": (mark - initial) / initial,
        "quote_mark_equity_minor_x2": row["quote_mark_equity_minor_x2"],
        "quote_supported": row["quote_supported"],
        "counterfactual_full_equity_minor": row["counterfactual_full_equity_minor"],
        "counterfactual_partial_cash_minor_not_bound": row["counterfactual_partial_cash_minor_not_bound"],
        "fully_immediately_executable": executable,
        "counterfactual_exit_fee_minor": row["counterfactual_exit_fee_minor"],
        "residual_unsold_by_instrument": residual,
        "hypothetical_projection_not_actual": True,
    }
    return settlement, valuation


def _prepare(inputs: FrozenOperatorInputs) -> PreparedBoundAdmission:
    if type(inputs) is not FrozenOperatorInputs:
        raise ValueError("exact external frozen operator inputs required")
    genesis = prepare_policy_genesis(
        core_bytes=inputs.core_bytes, expected_core_sha256=inputs.core_sha256,
        expected_source_lock_sha256=inputs.source_lock_sha256,
        source_lock_bytes=inputs.source_lock_bytes, source_artifacts=inputs.source_artifacts,
        expected_source_artifacts=inputs.expected_source_artifacts,
        stimulus_bytes=inputs.stimulus_bytes, manifest_bytes=inputs.manifest_bytes,
        expected_manifest_sha256=inputs.manifest_sha256, edition_bytes=inputs.edition_bytes,
        expected_edition_sha256=inputs.edition_sha256,
    )
    return prepare_bound_admission(
        genesis, expected_transport_identity_bytes=inputs.transport_identity_bytes,
        expected_transport_commitment=inputs.transport_commitment,
        expected_public_contract_core_bytes=inputs.public_contract_core_bytes,
        expected_public_contract_core_sha256=inputs.public_contract_core_sha256,
        expected_admission_envelope_bytes=inputs.admission_envelope_bytes,
        expected_admission_commitment=inputs.admission_commitment,
        expected_risk_execution_sha256=inputs.risk_execution_sha256,
    )


def run_bound_operator(
    output: Path, inputs: FrozenOperatorInputs, *,
    trusted_announce: Callable[[dict[str, Any]], None],
) -> dict[str, Any]:
    """Actual private one-shot qualification; no caller-supplied market callbacks.

    Only the external trusted launch callback receives the one-use HTTP bearer.
    It must not publish the credential or execute entrant code in this process.
    Validation of all external commitments and the installed runtime precedes
    any DB/output creation; there is no auto-approval or fallback old Plan.
    """
    return _run_bound_operator(output, inputs, trusted_announce=trusted_announce, local_inputs=None)


def run_endogenous_local_participant(
    output: Path, inputs: FrozenOperatorInputs, *,
    local_inputs: FrozenEndogenousLocalAdmission,
    trusted_announce: Callable[[dict[str, Any]], None],
    trusted_prepare_output: Callable[[Path], None] | None = None,
    trusted_progress: Callable[[dict[str, Any]], None] | None = None,
    shared_paid_risk_replay: bool = False,
) -> dict[str, Any]:
    """Actual trusted-local H participant workflow, opt-in and always unranked.

    A trusted launcher must protect bearer and output paths and precommit the
    actual source, economic, fee, transport and separate local admission bytes.
    No entrant code is loaded in the operator. No hidden seed/security claim.
    """
    if type(local_inputs) is not FrozenEndogenousLocalAdmission:
        raise ValueError("exact externally frozen local participant inputs required")
    return _run_bound_operator(output, inputs, trusted_announce=trusted_announce,
                               local_inputs=local_inputs, trusted_prepare_output=trusted_prepare_output,
                               trusted_progress=trusted_progress,
                               shared_paid_risk_replay=shared_paid_risk_replay)


def _run_bound_operator(
    output: Path, inputs: FrozenOperatorInputs, *,
    trusted_announce: Callable[[dict[str, Any]], None],
    local_inputs: FrozenEndogenousLocalAdmission | None,
    trusted_prepare_output: Callable[[Path], None] | None = None,
    trusted_progress: Callable[[dict[str, Any]], None] | None = None,
    shared_paid_risk_replay: bool = False,
) -> dict[str, Any]:
    if type(shared_paid_risk_replay) is not bool or (shared_paid_risk_replay and local_inputs is None):
        raise ValueError("exact optional shared paid/risk replay is local-only")
    started = time.perf_counter()
    admission = _prepare(inputs)
    local = (prepare_endogenous_local_admission(admission, local_inputs)
             if local_inputs is not None else None)
    # Local-only faster, lossless V14 encoding. Storage bytes and file SHA
    # may change; the chain, decoded rows, fees and economic contract do not.
    storage_codec = "zstd-9" if local is not None else "zstd-19"
    wire_admission = (local.frozen.admission_commitment
                      if local is not None else admission.admission_commitment)
    wire_core = (local.frozen.public_contract_core_sha256
                 if local is not None else admission.public_contract_core_sha256)
    local_outcome: dict[str, Any] | None = None
    local_terminal_sha: str | None = None
    local_background_count = 0
    local_background_sha = hashlib.sha256()
    local_audit_files: list[dict[str, Any]] = []
    local_inventory: dict[str, Any] | None = None
    prepared = admission.genesis
    fee = prepared.fee
    run_id = fee.config.run_id
    root = output.absolute()
    # Windows mkdir mode is not an ACL-based malicious-process sandbox.
    # This known-engineering trusted host requires externally isolated operator
    # paths; competitive untrusted participant isolation is a separate gate.
    if trusted_prepare_output is not None:
        _require(local is not None and not root.exists() and not root.is_symlink(),
                 "trusted local preparation requires a fresh output path")
        trusted_prepare_output(root)
        _require(root.is_dir() and not root.is_symlink() and not any(root.iterdir()),
                 "trusted local preparation must return an empty protected directory")
    else:
        root.mkdir(mode=0o700)
    db = root / "full.sqlite3"
    budget = TrialBudget(wall_seconds=HOST_WALL_BUDGET_SECONDS)
    phase = "verified-operator-input"
    recovered_ok = False
    evidence: dict[str, Any] = {}
    ack = False
    peak_rss_bytes = 0
    peak_workspace_bytes = 0
    progress = (LocalOperatorProgress(started=started, admission=wire_admission, budget=budget,
                                      notify=trusted_progress)
                if local is not None and trusted_progress is not None else None)

    def enter_phase(next_phase: str) -> None:
        nonlocal phase
        phase = next_phase
        if progress is not None:
            progress.recovered = recovered_ok
            progress.ack = ack
            progress.enter(next_phase)

    def formal_step(category: str) -> AbstractContextManager[None]:
        if progress is not None and phase == "actual-formal-windows":
            return progress.measure_formal_step(category)
        return nullcontext()

    def check_budget() -> None:
        nonlocal peak_rss_bytes, peak_workspace_bytes
        with formal_step("budget_resource_sample"):
            _check_budget(root, started, budget)
            measured = sample_process(os.getpid())
            _require(measured is not None, "actual process resource sample missing")
            assert measured is not None
            peak_rss_bytes = max(peak_rss_bytes, measured.rss_bytes)
            peak_workspace_bytes = max(peak_workspace_bytes, workspace_size(root))

    try:
        for name, raw in (
            ("private-policy-core.json", inputs.core_bytes),
            ("private-source-lock.json", inputs.source_lock_bytes),
            ("private-stimulus.json", inputs.stimulus_bytes),
            ("private-market-manifest.json", inputs.manifest_bytes),
            ("private-fee-edition.json", inputs.edition_bytes),
            ("private-transport-identity.json", inputs.transport_identity_bytes),
            ("private-public-contract-core.json", inputs.public_contract_core_bytes),
            ("private-admission-envelope.json", inputs.admission_envelope_bytes),
        ):
            _write(root / name, raw)
        if local is not None:
            _write(root / "private-endogenous-local-contract-core.json",
                   local.frozen.public_contract_core_bytes)
            _write(root / "private-endogenous-local-admission-envelope.json",
                   local.frozen.admission_envelope_bytes)
        world = prepared.economy.baseline()
        _require(write_nominal_physical_ledger(
            world, root / "private-nominal-baseline-ledger.jsonl",
        ) == prepared.economy.expected_baseline_ledger_sha256,
                 "actual nominal baseline ledger differs from committed private plan")
        enter_phase("bound-genesis")
        init = initialize_fee_execution_v2(
            db, manifest_bytes=fee.manifest_bytes, edition_bytes=fee.edition_bytes,
            expected_edition_sha256=fee.expected_edition_sha256,
            expected_economic_plan_sha256=fee.expected_economic_plan_sha256,
            expected_actual_source_sha256=fee.expected_actual_source_sha256, codec=storage_codec,
        )
        tokens = cast(dict[str, str], init["participant_tokens"])
        bridge = (EndogenousLocalParticipantBridge(root, local) if local is not None
                  else BoundAdmissionSessionBridge(root, admission))
        _require(bridge.wire_admission_commitment == wire_admission
                 and bridge.wire_contract_core_sha256 == wire_core,
                 "actual served admission identity differs")
        bridge.company_profiles = [
            {"symbol": f.symbol, "industry": f.industry, "shares": f.shares} for f in world.firms
        ]
        industry = {f.symbol: f.industry for f in world.firms}
        shares = {f.symbol: f.shares for f in world.firms}
        endogenous = (
            EndogenousPolicy(shares)
            if prepared.core.record()["profile"] == ENDOGENOUS_PROFILE else None
        )
        applications: list[AppliedDecision] = []
        live_page_groups: list[tuple[BoundFeeWindowCutV2, ...]] = []
        prior: list[dict[str, Any]] = []
        used_orders: set[str] = set()
        quote_digest, frame_digest = hashlib.sha256(), hashlib.sha256()
        fact_sha: str | None = None
        fee_cursor = (1, 0)
        with bridge:
            _require(bridge.url is not None, "actual authenticated bridge failed start")
            trusted_announce({
                "url": bridge.url, "entrant_token": bridge.token,
                "plan_commitment": prepared.core.expected_core_sha256,
                "transport_commitment": admission.transport_commitment,
                "admission_commitment": wire_admission,
                "public_contract_core_sha256": wire_core,
                "ranking_eligible": False,
                **({"participant_profile": LOCAL_PROFILE, "qualification_only": False}
                   if local is not None else {}),
            })
            with open_hybrid_manager(db, checkpoint_zstd_buffered=local is not None) as manager:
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
                enter_phase("actual-bound-history")
                bridge.set_operator_phase("history")
                bars, history_report = execute_fee_bound_continuous_history(
                    manager, fee, ENTRANT, world.history, prepared.roster, actors,
                    sentiment=sentiment, industries=industry, listed_shares=shares,
                    check_budget=check_budget, endogenous=endogenous,
                )
                _write_record(root / "private-bound-history-report.json", history_report)
                _write_record(root / "history-bars.json", bars)
                engine = BoundFormalEngine(
                    manager, fee, prepared.economy, prepared.roster, actors, entrant,
                    sentiment, history_report, root / "private-nominal-physical-ledger.jsonl",
                    stimulus=prepared.stimulus(),
                    expected_stimulus_sha256=prepared.core.record()["stimulus_manifest_sha256"],
                    check_budget=check_budget, endogenous=endogenous,
                    group_entrant_actions=local is not None,
                    formal_group_traders=local.formal_group_traders if local is not None else 16,
                )
                bridge.publish_history(
                    [{"day": p.day, "reference_ticks": p.reference_ticks, "index_levels": p.index_levels}
                     for p in world.history], bars,
                )
                enter_phase("actual-authenticated-readiness")
                bridge.set_operator_phase("waiting_ready")
                bridge.wait_ready(180)
                bridge.clock_anchor_ns = time.perf_counter_ns()
                enter_phase("actual-formal-windows")
                bridge.set_operator_phase("formal_windows")
                with (
                    (root / "public-market-tape.jsonl").open("xb") as quote_file,
                    (root / "private-frozen-public-frames.jsonl").open("xb") as frame_file,
                    (root / "private-actual-decision-applications.jsonl").open("xb") as decision_file,
                    (root / "private-actual-own-fee-pages.jsonl").open("xb") as fee_file,
                    ((root / "private-local-background-windows.jsonl").open("xb")
                     if local is not None else nullcontext()) as local_bg,
                ):
                    for w in range(1, WINDOWS + 1):
                        check_budget()
                        with formal_step("background_market"):
                            frame = engine.advance_background()
                        _require(frame.market_window == w, "actual formal market cursor differs")
                        with formal_step("audit_trace_io"):
                            if local_bg is not None:
                                background = json.loads(frame.background_bytes)
                                _require(canonical(background) == frame.background_bytes,
                                         "actual local background frame canonical bytes differ")
                                raw_bg = canonical({"market_window": w, "logical_tick": frame.cut.logical_tick,
                                                    "actual_background": background}) + b"\n"
                                local_bg.write(raw_bg)
                                local_bg.flush()
                                local_background_sha.update(raw_bg)
                                local_background_count += 1
                        with formal_step("public_feed_observation"):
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
                        with formal_step("audit_trace_io"):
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
                        with formal_step("action_application"):
                            engine.acknowledge_publication(frame.public_sha256)
                        n = frame.decision_round
                        if n is None:
                            with formal_step("action_application"):
                                engine.close_nondecision()
                            if w == 144:
                                branch = engine.physical_branch
                                _require(branch is not None, "actual accepted D5 physical receipt missing")
                                assert branch is not None
                                _write_record(root / "private-nominal-physical-receipt.json",
                                              _private_branch_record(branch))
                            if progress is not None:
                                progress.completed_window(decision=False)
                            continue
                        with formal_step("fee_cuts"):
                            pages = _pages(live_fee, entrant, frame.cut, fee_cursor)
                            pending = bridge.freeze_bound_fee_pages(n, pages)
                        with formal_step("public_feed_observation"):
                            obs = asdict(manager.observation(entrant))
                            _require(obs["market_revision"] == frame.cut.revision
                                     and obs["current_tick"] == frame.cut.logical_tick,
                                     "actual own observation differs from published origin")
                            request = {
                                "protocol": "marketworld-economic-window-v1",
                                "round": n, "tick": frame.cut.logical_tick, "market_window": w,
                                "observation": obs, "world": public["world"],
                                "previous_receipts": prior,
                                "own_orders": _actual_own_orders(
                                    manager, entrant, used_orders,
                                    prune_inactive=local is not None,
                                ),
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
                                "plan_commitment": prepared.core.expected_core_sha256,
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
                        with formal_step("participant_wait"):
                            decision = bridge.decide_with_timeout(request, 2.0)
                        with formal_step("action_application"):
                            actual = engine.apply_decision(decision.encode())
                        with formal_step("audit_trace_io"):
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
                        if progress is not None:
                            progress.completed_window(decision=True)
                    _require(fact_sha is not None and len(applications) == DECISIONS,
                             "actual complete decision/fact coverage differs")
                    enter_phase("actual-terminal-cut")
                    final = engine.finalize_exchange()
                    if local_bg is not None:
                        _require(local_background_count == WINDOWS,
                                 "actual local full background frame coverage differs")
                        local_bg.flush()
                        os.fsync(local_bg.fileno())
                        _write(root / "private-local-role-sizing-audit.json",
                               final.role_sizing_audit_bytes)
                    final_pages = _pages(live_fee, entrant, final.cut, fee_cursor)
                    bridge.prepare_bound_terminal(final_pages)
                    live_page_groups.append(final_pages)
                    fee_file.write(canonical({"terminal": True, "pages": [p.own_wire() for p in final_pages]}) + b"\n")
                    fee_file.flush()
                    for stream in (quote_file, frame_file, fee_file, decision_file):
                        os.fsync(stream.fileno())
                actual_branch = engine.physical_branch
                _require(actual_branch is not None, "actual nominal branch missing")
                assert actual_branch is not None
                _require((root / "private-nominal-physical-receipt.json").read_bytes()
                         == canonical(_private_branch_record(actual_branch)) + b"\n",
                         "actual persisted D5 physical branch receipt differs")
                final_obs = asdict(manager.observation(entrant))
                _, final_mark = manager.get_run(run_id).value_portfolio(ENTRANT)
                final_orders = _actual_own_orders(
                    manager, entrant, used_orders, prune_inactive=local is not None,
                )
                _require(final_obs["current_tick"] == final.cut.logical_tick
                         and final_obs["market_revision"] == final.cut.revision,
                         "actual final observation differs")
            enter_phase("seal-actual-bound-database")
            bridge.set_operator_phase("sealing")
            _write_record(root / "private-actual-readiness-evidence.json", bridge.actual_ready_evidence())
            check_budget()
            seal_hybrid_hot(db, run_id, through_sequence=final.cut.head_sequence, codec=storage_codec)
            raw_db_bytes = db.stat().st_size
            compact_completed_hybrid(db, run_id, expected_head=final.cut.head_sequence, check_budget=check_budget)
            db_sha = hashlib.sha256(db.read_bytes()).hexdigest()
            enter_phase("independent-engine-public-projection-replay")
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
                    endogenous_profile=endogenous is not None,
                )
                _require(actual_branch is not None and fact_sha is not None, "actual branch/fact missing")
                projection = audit_bound_full_projection_tape(
                    store, prepared, quote_path=root / "public-market-tape.jsonl",
                    expected_quote_sha256=quote_digest.hexdigest(),
                    frame_path=root / "private-frozen-public-frames.jsonl",
                    expected_frame_sha256=frame_digest.hexdigest(),
                    physical_ledger_path=root / "private-nominal-physical-ledger.jsonl",
                    actual_branch=actual_branch, expected_own_fact_sha256=fact_sha,
                    expected_endogenous_report_digest=(
                        endogenous.report_digest if endogenous is not None else None
                    ),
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
            enter_phase("independent-live-paid-and-quote-risk-replay")
            bridge.set_operator_phase("independent_paid_risk_replay")
            check_budget()
            # Separate opt-in: reuse only a live exact immutable verified fee
            # provider; both paid and risk consumers still perform their
            # independent ordered cut scans and full reconciliation.
            shared_scope = (
                FeeSettlementTraceV2(db, fee, reusable_snapshot=True)
                if shared_paid_risk_replay else nullcontext(None)
            )
            with shared_scope as shared_trace:
                paid = _verify_live_fee_pages(
                    db, prepared, tokens[ENTRANT], live_page_groups, final,
                    local_stream=local is not None, shared_verified_trace=shared_trace,
                )
                _require(paid["independent_terminal_fee_state_sha256"] == engine_fee_sha,
                         "independent actual settled fee state differs")
                risk = replay_fee_bound_quote_risk_v2(
                    db, fee, ENTRANT, prepared.risk,
                    expected_risk_policy_sha256=prepared.risk.commitment,
                    expected_risk_execution_sha256=admission.risk_execution_sha256,
                    shared_verified_trace=shared_trace,
                    skip_unheld_quote_projection=shared_paid_risk_replay,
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
            enter_phase("terminal-receipt")
            settlement, valuation = _actual_terminal_financials(
                prepared, final_obs["account"], final_orders, asdict(final_mark), risk, final,
            )
            terminal_fields = bridge.terminal_transport_fields()
            if local is not None:
                # _verify_live_fee_pages independently reconstituted all actual
                # receipts and compared them to these exact emitted 181 cuts.
                local_outcome = derive_actual_local_outcome(
                    local,
                    verified_receipts=(r for group in live_page_groups for page in group
                                       for r in page.receipts),
                    paid_audit=paid, account=final_obs["account"],
                    own_orders=final_orders, terminal_fee_state=terminal_fields["execution_fee_state"],
                )
            bridge.set_actual_terminal({
                **terminal_fields,
                "status": ("bound-local-preview-independently-replayed" if local is not None
                           else "bound-full-accelerated-independently-replayed"),
                **({"participant_profile": LOCAL_PROFILE,
                    "terminal_completion_profile": LOCAL_COMPLETION_PROFILE,
                    "terminal_record_binding": LOCAL_TERMINAL_RECORD_BINDING,
                    "execution_outcome": local_outcome}
                   if local is not None else {}),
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
            if local is not None:
                assert local_outcome is not None and bridge.terminal_view is not None
                local_terminal_sha = validate_prepared_local_terminal(
                    local, bridge.terminal_view, local_outcome,
                )
            bridge.set_operator_phase("terminal_ready")
            _write_record(root / "private-actual-wrapped-terminal.json", bridge.terminal_view)
            evidence = {
                "version": LOCAL_RESULT_VERSION if local is not None else VERSION,
                "admission_commitment": wire_admission,
                "public_contract_core_sha256": wire_core,
                **({"participant_profile": LOCAL_PROFILE, "qualification_only": False,
                    "terminal_completion_profile": LOCAL_COMPLETION_PROFILE,
                    "terminal_record_binding": LOCAL_TERMINAL_RECORD_BINDING,
                    "execution_outcome": local_outcome,
                    "internal_base_admission_commitment": admission.admission_commitment,
                    "internal_base_contract_core_sha256": admission.public_contract_core_sha256}
                   if local is not None else {}),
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
                "private_storage_scope": "trusted-operator-directory-not-process-isolation",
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
            if local is not None and local.operational_policy_sha256 is not None:
                history_group = history_report["actor_history"]["group_traders"]
                _require(history_group == 16 and engine.formal_group_traders == local.formal_group_traders == 128,
                         "actual local formal group differs from committed operational policy")
                evidence.update(local_operational_policy_sha256=local.operational_policy_sha256,
                                actual_history_group_traders=history_group,
                                actual_formal_group_traders=engine.formal_group_traders)
            actor_audit: dict[str, Any] | None = None
            if endogenous is not None:
                actor_audit = endogenous.audit_record()
                _require(actor_audit["logical_tick"] == actor_audit["market_tick"] == 840,
                         "actual endogenous actor audit coverage incomplete")
                _write_record(root / "private-endogenous-actor-audit.json", actor_audit)
                evidence["endogenous_public_report_replay_verified"] = True
                evidence["endogenous_actor_audit"] = actor_audit
                evidence["endogenous_actor_intent_independently_replayed"] = False
            if local is not None:
                _require(endogenous is not None and actor_audit is not None
                         and local_background_count == WINDOWS,
                         "local actual endogenous audit incomplete")
                assert actor_audit is not None
                local_audit_files = [_protected_file_record(root, n) for n in LOCAL_ACTOR_AUDIT_FILES]
                _require(local_audit_files[0]["sha256"] == local_background_sha.hexdigest()
                         and local_audit_files[1]["sha256"] == digest(final.role_sizing_audit_bytes)
                         and local_audit_files[2]["sha256"] == digest(canonical(actor_audit) + b"\n"),
                         "actual persisted local actor audit identities differ")
                evidence["local_actor_audit_artifacts"] = local_audit_files
                evidence["local_actor_audit_market_windows"] = local_background_count
                evidence["local_raw_artifact_retention_scope"] = LOCAL_RETENTION_SCOPE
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
            if local is None:
                _write_record(root / "private-terminal-receipt-evidence.json", evidence)
                # Preserve the qualification-only positive paid gate unchanged.
                _require(paid["positive_paid_receipts"] > 0
                         and isinstance(bridge.terminal_served_sha256, str)
                         and evidence["actual_server_terminal_ack"]["actual_terminal_acknowledged"] is True,
                         "positive actual entrant paid settlement or exact terminal receipt missing")
            else:
                assert local_outcome is not None and bridge.terminal_view is not None
                served = bridge.terminal_served_sha256
                _require(isinstance(served, str) and served == local_terminal_sha,
                         "actual local terminal receipt missing or different")
                assert served is not None
                verify_local_actual_ack(local, bridge.terminal_view, local_outcome, served,
                                        evidence["actual_server_terminal_ack"])
                evidence["status"] = LOCAL_COMPLETED
                _write_record(root / "private-terminal-receipt-evidence.json", evidence)
            bridge.set_operator_phase("completed")
        enter_phase("complete-unranked-evidence")
        _write_record(root / ("private-full-local-participant-evidence.json" if local is not None
                              else "private-full-qualified-research-evidence.json"), evidence)
        if local is not None:
            local_inventory = _local_final_inventory(root, local_audit_files)
            check_budget()
        _publish_record(root / "public-result.json", {
            "version": LOCAL_RESULT_VERSION if local is not None else VERSION,
            "status": LOCAL_COMPLETED if local is not None else "qualified-accelerated-research-unranked",
            **({"participant_profile": LOCAL_PROFILE, "qualification_only": False,
                "execution_category": local_outcome["category"],
                "local_actor_audit_artifacts": local_audit_files,
                "local_protected_inventory": local_inventory}
               if local is not None and local_outcome is not None else {}),
            "admission_commitment": evidence["admission_commitment"],
            "public_contract_core_sha256": evidence["public_contract_core_sha256"],
            "transport_commitment": evidence["transport_commitment"],
            "actual_market_windows": evidence["actual_market_windows"],
            "actual_decisions": evidence["actual_decisions"],
            "actual_final_tick": evidence["actual_final_tick"],
            "recovery_verified": True, "terminal_ack": True,
            "terminal_receipt_sha256": evidence["terminal_receipt_sha256"],
            "actual_db_bytes": evidence["actual_db_bytes"],
            "verified_own_receipts": paid["verified_own_receipts"],
            "positive_paid_receipts": paid["positive_paid_receipts"],
            "ranking_eligible": False, "score_eligible": False,
            "full_hour_completed": False,
            **({k: evidence[k] for k in ("local_operational_policy_sha256",
                                        "actual_history_group_traders", "actual_formal_group_traders")}
               if local is not None and local.operational_policy_sha256 is not None else {}),
        })
        if progress is not None:
            progress.report(complete=True, recovered=recovered_ok, ack=ack)
        return evidence
    except BaseException as exc:
        if progress is not None:
            progress.report(exc=exc, recovered=recovered_ok, ack=ack)
        # Never turn a partial/failed run into success. Keep all actual
        # artifacts. Error class and phase only: no token/private data from
        # arbitrary exception messages in a diagnostic record.
        try:
            if not (root / "private-operator-failure.json").exists():
                _write_record(root / "private-operator-failure.json", {
                    "phase": phase, "exception_type": type(exc).__name__,
                    "admission_commitment": wire_admission,
                    "recovery_verified": recovered_ok, "terminal_ack": ack,
                    "ranking_eligible": False, "score_eligible": False,
                })
        except OSError:
            # A full disk or denied output must not mask the original failure.
            pass
        raise
