"""Unranked, post-terminal evidence reduction for bound market profile.

The independently anchored artifact manifest is a trust input, not a signature.
No live DB reads, no formal leaderboard, no ranking or composite score.
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any, Mapping

BOARD_VERSION = "marketworld-bound-evidence-board-v1"
BUNDLE_VERSION = "marketworld-bound-known-engineering-evidence-bundle-v1"
SOURCE_PROFILE = "bound-native-known-engineering-720-180-v1"
PRECOMMIT_SCHEMA = "marketworld-bound-integrated-one-known-engineering-precommit-v1"
SUMMARY_VERSION = "marketworld-bound-external-trace-evidence-v1"
QUALIFIED_SOURCE_COMMIT = "f6158007caf538964c08d5460d023205e730ce3a"
QUALIFIED_SOURCE_TREE = "faa3960c25491fb981dc41af1d69197c29ce1cb3"
SUMMARY_SCOPE = "known-engineering logical session; canonical trace/actual paid ledger; not blind rank or wall-clock market"
PRECOMMIT_SCOPE = "one-known-engineering-accelerated-720-market-180-decisions-no-blind-no-rank"
FILES = (
    "actual/safe-status.json",
    "safe-host-process-exit.json",
    "safe-verifier-process-exit.json",
    "safe-private-commitments.json",
    "safe-source-admission.json",
    "safe-preimport.json",
    "safe-external-preflight.json",
    "safe-independent-verifier-result.json",
    "external-precommit.json",
    "external-verifier-precommit.json",
)

class EvidenceAdmissionError(ValueError):
    """Refuse incomplete, incompatible, or inconsistent evidence."""

def require(ok: bool, detail: str) -> None:
    if not ok:
        raise EvidenceAdmissionError(detail)

def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def canonical(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result

def _bad_constant(value: str) -> None:
    raise EvidenceAdmissionError(f'invalid JSON constant: {value}')

def parse(raw: bytes, *, require_canonical: bool = False) -> dict[str, Any]:
    require(len(raw) <= 1_000_000, "oversized evidence object")
    try:
        result = json.loads(raw, object_pairs_hook=_object, parse_constant=_bad_constant)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise EvidenceAdmissionError("invalid evidence JSON") from exc
    require(type(result) is dict, "expected JSON object")
    require(not require_canonical or canonical(result) == raw, "noncanonical evidence bytes")
    return result

def exact_fields(d: Mapping[str, Any], fields: set[str], label: str) -> None:
    require(set(d) == fields, f"{label}: unsupported or missing fields")

def integer(value: Any, label: str, *, minimum: int | None = 0) -> int:
    require(type(value) is int and (minimum is None or value >= minimum), f"{label}: invalid integer")
    return value

def digest(value: Any, label: str, *, length: int = 64) -> str:
    require(type(value) is str and len(value) == length and all(c in "0123456789abcdef" for c in value), f"{label}: invalid digest")
    return value

def equal(left: Any, right: Any, label: str) -> None:
    # Strict type equality rather than Python's 0 == False.
    require(canonical(left) == canonical(right), label)

def _pct(numerator: int, denominator: int) -> dict[str, object]:
    require(denominator > 0, "ratio denominator must be positive")
    with localcontext() as ctx:
        ctx.prec = 50
        value = format(Decimal(numerator) * 100 / Decimal(denominator), ".12f").rstrip("0").rstrip(".")
    return {"numerator": numerator, "denominator": denominator, "percent_decimal": value}

def absent(reason: str) -> dict[str, object]:
    return {"value": None, "reason": reason}

def admit_known_row(
    *, manifest_bytes: bytes, expected_manifest_sha256: str, file_bytes: Mapping[str, bytes]
) -> dict[str, Any]:
    """Admit exactly one archived known-engineering scope, never a blind score.

    Expected manifest digest must be provided independently by an archive/operator
    trust anchor. Hash consistency does not authenticate an arbitrary manifest.
    No re-reading actual raw DB, re-running independent verifier, or invoking SDK.
    """
    digest(expected_manifest_sha256, "expected artifact manifest")
    require(sha(manifest_bytes) == expected_manifest_sha256, "artifact manifest digest mismatch")
    manifest = parse(manifest_bytes, require_canonical=True)
    exact_fields(manifest, {"schema", "artifact_archive_commit", "precommit_archive_commit", "workflow_run_id", "workflow_commit", "safe_zip_sha256", "files", "profile", "declared_initial_cash_minor"}, "artifact manifest")
    require(manifest["schema"] == BUNDLE_VERSION and manifest["profile"] == SOURCE_PROFILE, "unsupported evidence bundle/profile")
    for k in ("artifact_archive_commit", "precommit_archive_commit", "workflow_commit"):
        digest(manifest[k], k, length=40)
    integer(manifest["workflow_run_id"], "workflow run", minimum=1)
    digest(manifest["safe_zip_sha256"], "ZIP identity")
    declared_initial = integer(manifest["declared_initial_cash_minor"], "declared initial cash", minimum=1)
    require(declared_initial == 100_000_000, "known profile initial capital differs")
    require(set(manifest["files"]) == set(file_bytes) == set(FILES), "missing/unknown artifact files")
    for path in FILES:
        expect = digest(manifest["files"][path], path)
        require(sha(file_bytes[path]) == expect, f"artifact digest mismatch: {path}")
    d = {name: parse(file_bytes[name], require_canonical=name in {"external-precommit.json", "external-verifier-precommit.json"}) for name in FILES}
    status, host, verdict, commits, source, preimport, preflight, result, pc, vc = (d[name] for name in FILES)
    pc_hash = sha(file_bytes["external-precommit.json"])
    vc_hash = sha(file_bytes["external-verifier-precommit.json"])
    require(pc["schema"] == PRECOMMIT_SCHEMA and pc["scope"] == PRECOMMIT_SCOPE and pc["ranking_eligible"] is False, "precommit profile/scope is not known unranked")
    require(vc["version"] == "marketworld-bound-external-verifier-input-v1", "independent verifier input version mismatch")
    exact_fields(result, {"active_receipts", "actual_action_counts", "actual_decisions", "actual_financial_outcomes", "actual_market_windows", "actual_terminal_ack", "admission_commitment", "client_exit_code", "client_trace_sha256", "core_sha256", "full_hour_completed", "host_exit_code", "independently_verified_own_cuts", "own_paid_receipts_sha256", "passive_receipts", "positive_paid_receipts", "precommit_sha256", "ranking_eligible", "risk_coverage", "scope", "score_eligible", "sdk_sha256", "sealed_database_sha256", "source_lock_sha256", "status", "terminal_receipt_sha256", "transport_commitment", "verified_own_receipts", "verified_risk_paid_cuts", "verifier_sha256", "version"}, "actual result v1")
    require(result["version"] == SUMMARY_VERSION and result["scope"] == SUMMARY_SCOPE and result["status"] == "independent-external-trace-verified-unranked", "no independently verified final safe evidence")
    require(result["ranking_eligible"] is False and result["score_eligible"] is False and result["full_hour_completed"] is False and status["ranking_eligible"] is False, "incompatible score/ranking/timing scope")
    require(status["status"] == "host-client-complete-independent-verifier-pending", "missing actual host/client evidence")
    require(preflight["status"] == "independent-verifier-cli-and-input-preflight-only" and preflight["actual_process_exit_proof"] is False and preflight["database_created"] is False and preflight["market_started"] is False, "preflight must not claim actual run")
    for value in (status["host_exit_code"], status["sdk_exit_code"], host["host_process_exit_code"], verdict["verifier_process_exit_code"], result["client_exit_code"], result["host_exit_code"]):
        equal(value, 0, "nonzero actual process exit")
    for value in (status["precommit_sha256"], host["external_precommit_sha256"], preflight["external_precommit_sha256"]):
        equal(value, pc_hash, "host precommit identity differs")
    for value in (pc["external_verifier_precommit_sha256"], verdict["external_verifier_precommit_sha256"], preflight["external_verifier_precommit_sha256"], result["precommit_sha256"]):
        equal(value, vc_hash, "independent verifier precommit differs")
    equal(pc["private_commitments_sha256"], sha(file_bytes["safe-private-commitments.json"]), "private commitment digest differs")
    require(commits["schema"] == "marketworld-bound-native-known-engineering-private-commitments-v1", "private commitment schema differs")
    equal(commits["file_sha256"], pc["private_file_sha256"], "private commitment map differs")
    private = commits["file_sha256"]
    expected_private = {"admission-envelope.json", "fee-edition.json", "fee-manifest.json", "private-core.json", "public-contract-core.json", "stimulus.json", "transport-identity.json"}
    exact_fields(private, expected_private, "private commitment map")
    for k, value in private.items():
        digest(value, k)
    for field, key in {
        "admission_commitment": "admission-envelope.json",
        "core_sha256": "private-core.json",
        "edition_sha256": "fee-edition.json",
        "manifest_sha256": "fee-manifest.json",
        "public_contract_core_sha256": "public-contract-core.json",
        "stimulus_sha256": "stimulus.json",
        "transport_commitment": "transport-identity.json",
    }.items():
        equal(vc[field], private[key], f"private identity differs: {field}")
    for field in ("admission_commitment", "core_sha256", "transport_commitment", "source_lock_sha256", "sdk_sha256"):
        equal(result[field], vc[field], f"verified result identity differs: {field}")
    equal(result["client_trace_sha256"], status["sdk_trace_sha256"], "SDK actual transcript identity differs")
    equal(result["verifier_sha256"], vc["verifier_sha256"], "verifier identity differs")
    equal(pc["external_verifier_sha256"], vc["verifier_sha256"], "precommitted verifier differs")
    equal(preflight["external_verifier_sha256"], vc["verifier_sha256"], "verified preflight verifier differs")
    equal(preflight["sdk_sha256"], pc["sdk_sha256"], "preflight SDK identity differs")
    equal(vc["sdk_sha256"], pc["sdk_sha256"], "precommitted SDK differs")
    equal(preflight["launcher_sha256"], pc["launcher_sha256"], "preflight launcher differs")
    equal(preflight["verified_frozen_private_inputs"], 8, "incomplete private input preflight")
    for field in ("source_lock_sha256", "risk_execution_sha256"):
        equal(pc[field], vc[field], f"verifier source/risk identity differs: {field}")
        equal(pc[field], commits[field], f"commitment source/risk identity differs: {field}")
    equal(pc["nominal_baseline_ledger_sha256"], commits["nominal_baseline_ledger_sha256"], "baseline ledger commitment differs")
    exact_fields(pc["source_artifacts"], {"host_wheel_sha256", "runtime_hash_lock_sha256", "source_commit", "source_tree", "source_zip_sha256"}, "source artifact identity")
    equal(pc["source_artifacts"]["source_commit"], QUALIFIED_SOURCE_COMMIT, "incompatible qualified source commit")
    equal(pc["source_artifacts"]["source_tree"], QUALIFIED_SOURCE_TREE, "incompatible qualified source tree")
    for key in ("host_wheel_sha256", "runtime_hash_lock_sha256", "source_zip_sha256"):
        digest(pc["source_artifacts"][key], key)
    equal(pc["source_artifacts"], vc["source_artifacts"], "source artifact identity differs")
    equal(pc["source_artifacts"], commits["source_artifacts"], "source commitment differs")
    entry = source["admission"]
    equal(commits["verified_runtime"], entry, "native admission identity differs")
    for key, value in pc["source_artifacts"].items():
        equal(entry[key], value, "native exact source artifact differs")
    equal(entry["lock_sha256"], pc["source_lock_sha256"], "native source lock differs")
    equal(preimport["package_sha256"], entry["source_package_sha256"], "raw installed package digest differs")
    equal(preimport["package_files_checked"], entry["package_files_checked"], "raw package file count differs")
    require(preimport["all_raw_package_files_equal"] is True, "native raw package parity not proven")
    integer(entry["runtime_wheels_checked"], "locked wheels", minimum=1)
    seed = integer(pc["seed"], "known public seed")
    equal(seed, 314159265, "known B1 seed differs; use a separate evidence adapter")
    exact_fields(pc["resource_budgets"], {"decision_seconds", "host_wall_seconds", "participant_preterminal_wait_seconds", "rss_bytes", "terminal_ack_seconds", "workspace_bytes"}, "resource budget commitment")
    for k, value in pc["resource_budgets"].items():
        integer(value, k, minimum=1)
    for key in ("client_trace_sha256", "sealed_database_sha256", "terminal_receipt_sha256", "own_paid_receipts_sha256"):
        digest(result[key], key)
    digest(status["operator_result_sha256"], "operator result")
    digest(pc["reference_policy_sha256"], "reference policy")
    # No raw private plan or sealed DB is supplied; trust the already-independent
    # verifier result bound to this run/archive. Do not assert OS tamper-proofing.
    equal(result["actual_market_windows"], 720, "incomplete market window grid")
    equal(result["actual_decisions"], 180, "incomplete decisions")
    equal(result["independently_verified_own_cuts"], 181, "incomplete own cutoff reconciliation")
    equal(result["verified_risk_paid_cuts"], 721, "incomplete paid risk cutoff reconciliation")
    require(result["actual_terminal_ack"] is True, "terminal ACK not verified")
    actions = result["actual_action_counts"]
    exact_fields(actions, {"background_formal_actions", "entrant_accepted", "entrant_actions", "entrant_party_fills", "entrant_rejected"}, "actions")
    for k, v in actions.items():
        integer(v, k)
    total = actions["entrant_actions"]
    accepted = actions["entrant_accepted"]
    rejected = actions["entrant_rejected"]
    fills = actions["entrant_party_fills"]
    require(accepted + rejected == total, "action accounting mismatch")
    active = integer(result["active_receipts"], "active receipts")
    passive = integer(result["passive_receipts"], "passive receipts")
    verified = integer(result["verified_own_receipts"], "verified own receipts")
    positive = integer(result["positive_paid_receipts"], "positive fee receipts")
    require(active + passive == verified == fills and positive <= verified, "receipt and fill accounting mismatch")
    financial = result["actual_financial_outcomes"]
    exact_fields(financial, {"actual_cash_only_pnl_minor", "actual_last_trade_mark_equity_minor", "actual_paid_fee_minor", "actual_paid_turnover_minor", "actual_settled_cash_minor", "fully_flat", "holdings_flat", "hypothetical_exit_equity_minor", "orders_flat", "terminal_fully_immediately_executable", "terminal_quote_supported"}, "financial outcomes")
    for key in ("fully_flat", "holdings_flat", "orders_flat", "terminal_fully_immediately_executable", "terminal_quote_supported"):
        require(type(financial[key]) is bool, f"invalid financial flag: {key}")
    flat = financial["fully_flat"]
    require(flat == (financial["holdings_flat"] and financial["orders_flat"]), "flatness flags conflict")
    settled = integer(financial["actual_settled_cash_minor"], "settled cash")
    mark = integer(financial["actual_last_trade_mark_equity_minor"], "mark equity")
    fees = integer(financial["actual_paid_fee_minor"], "actual paid fees")
    turnover = integer(financial["actual_paid_turnover_minor"], "actual paid turnover")
    # B1's safe schema does not expose initial cash directly. It does expose
    # genuine cash-only P&L when fully flat; match against source declared capital.
    cash_pnl = financial["actual_cash_only_pnl_minor"]
    if flat:
        cash_pnl = integer(cash_pnl, "flat cash-only P&L", minimum=None)
        require(settled - cash_pnl == declared_initial and mark == settled, "flat cash-only capital/mark identity differs")
    else:
        require(cash_pnl is None, "non-flat cash-only return must be absent")
    exit_value = financial["hypothetical_exit_equity_minor"]
    if financial["terminal_fully_immediately_executable"]:
        exit_value = integer(exit_value, "hypothetical executable equity")
        if flat:
            equal(exit_value, settled, "flat hypothetical exit differs")
    else:
        require(exit_value is None, "incomplete hypothetical terminal exit mislabeled")
    coverage = result["risk_coverage"]
    exact_fields(coverage, {"expected_decision_points", "expected_market_points", "fully_executable_points", "supported_quote_decision_points", "supported_quote_points"}, "risk coverage")
    for k, v in coverage.items():
        integer(v, k)
    equal(coverage["expected_market_points"], 721, "market risk grid mismatch")
    equal(coverage["expected_decision_points"], 181, "decision risk grid mismatch")
    require(coverage["supported_quote_decision_points"] <= coverage["expected_decision_points"] and coverage["supported_quote_points"] <= coverage["expected_market_points"] and coverage["fully_executable_points"] <= coverage["expected_market_points"], "risk support overcount")
    reason = "not exposed by exact safe summary v1"
    def quote_risk(supported: int, expected: int) -> dict[str, object]:
        return absent("incomplete two-sided fresh independent quote support" if supported != expected else reason)
    return {
        "profile": SOURCE_PROFILE,
        "evidence_class": "known-public-engineering-verified-unranked",
        "seed": seed,
        "ranking_eligible": False,
        "score_eligible": False,
        "participant_reference_policy_sha256": pc["reference_policy_sha256"],
        "source_identity": {"source_artifacts": pc["source_artifacts"], "source_lock_sha256": pc["source_lock_sha256"], "risk_execution_sha256": pc["risk_execution_sha256"], "runtime_admission": entry},
        "provenance": {"external_artifact_manifest_sha256": expected_manifest_sha256, "artifact_archive_commit": manifest["artifact_archive_commit"], "precommit_archive_commit": manifest["precommit_archive_commit"], "workflow_run_id": manifest["workflow_run_id"], "workflow_commit": manifest["workflow_commit"], "safe_zip_sha256": manifest["safe_zip_sha256"], "file_sha256": manifest["files"], "precommit_sha256": pc_hash, "verifier_precommit_sha256": vc_hash, "client_trace_sha256": result["client_trace_sha256"], "sealed_database_sha256": result["sealed_database_sha256"], "terminal_receipt_sha256": result["terminal_receipt_sha256"], "paid_receipts_sha256": result["own_paid_receipts_sha256"], "scope": "archived independently verified outcome; trust anchor required; no raw DB/trace re-verification here"},
        "financial": {
            "initial_cash_minor": declared_initial,
            "initial_cash_basis": "source-declared known profile; flat settled cash minus independently verified actual cash-only P&L" if flat else "source-declared only; no independent cash-only check while not flat",
            "settled_cash_minor": settled,
            "flat_cash_only_pnl_minor": cash_pnl,
            "realized_flat_cash_return": _pct(cash_pnl, declared_initial) if flat else absent("holdings/orders not fully flat"),
            "last_trade_mark_equity_minor": mark,
            "last_trade_mark_return": _pct(mark-declared_initial, declared_initial),
            "hypothetical_exit_equity_minor": exit_value,
            "hypothetical_exit_return": _pct(exit_value-declared_initial, declared_initial) if exit_value is not None else absent("terminal immediate liquidation not fully executable"),
            "hypothetical_exit_is_realized": False,
            "holdings_flat": financial["holdings_flat"],
            "orders_flat": financial["orders_flat"],
            "paid_fee_minor": fees,
            "paid_fee_share_of_initial": _pct(fees, declared_initial),
            "paid_turnover_minor": turnover,
            "turnover_share_of_initial": _pct(turnover, declared_initial),
            "actual_system_fees_minor": absent(reason),
            "actual_final_fee_remainder": absent(reason),
        },
        "risk": {
            "quote_market_support": _pct(coverage["supported_quote_points"], 721),
            "quote_decision_support": _pct(coverage["supported_quote_decision_points"], 181),
            "fully_executable_counterfactual_support": _pct(coverage["fully_executable_points"], 721),
            "quote_market_drawdown": quote_risk(coverage["supported_quote_points"], 721),
            "quote_decision_drawdown": quote_risk(coverage["supported_quote_decision_points"], 181),
            "hypothetical_exit_drawdown": absent(reason),
            "volatility": absent(reason),
            "tail_loss": absent(reason),
            "quote_terminal_supported": financial["terminal_quote_supported"],
            "terminal_fully_immediately_executable": financial["terminal_fully_immediately_executable"],
        },
        "operations": {
            "actual_market_windows": 720, "actual_decisions": 180,
            "actual_background_actions": actions["background_formal_actions"],
            "actual_entrant_actions": total, "accepted": accepted, "rejected": rejected,
            "acceptance_fraction": _pct(accepted, total) if total else absent("no submissions; not a failure"),
            "fills": fills, "active_receipts": active, "passive_receipts": passive,
            "positive_fee_receipts": positive, "independently_verified_own_cuts": 181,
            "independently_verified_paid_risk_cuts": 721, "terminal_ack": True,
            "actual_host_exit": 0, "actual_sdk_exit": 0, "actual_verifier_exit": 0,
            "full_hour_completed": False,
            "resources_budget_commitment": pc["resource_budgets"],
            "observed_host_elapsed_seconds": absent(reason),
            "observed_peak_sampled_rss_bytes": absent(reason),
            "observed_peak_sampled_workspace_bytes": absent(reason),
            "observed_sealed_database_bytes": absent(reason),
        },
    }

def build_known_board(*, manifest_bytes: bytes, expected_manifest_sha256: str, file_bytes: Mapping[str, bytes]) -> dict[str, Any]:
    """One exact known engineering row only; cannot be mixed into cohort ranks."""
    row = admit_known_row(manifest_bytes=manifest_bytes, expected_manifest_sha256=expected_manifest_sha256, file_bytes=file_bytes)
    board: dict[str, Any] = {
        "version": BOARD_VERSION,
        "scope": "one known public engineering seed; descriptive evidence, not competition",
        "rows": [row],
        "row_count": 1,
        "ranking_eligible": False,
        "score_eligible": False,
        "official_ranking": None,
        "composite_score": None,
        "cross_seed_distribution": absent("one known engineering seed; no frozen multi-seed cohort or paired strategy results"),
        "baseline_excess_return": absent("no matched cash/hold or no-action control in exact safe result"),
        "formal_cohort_admission": "unsupported until independently verified versioned blind cohort and complete preregistered roster including failures",
    }
    return {**board, "board_sha256": sha(canonical(board))}

def read_bundle(root: Path) -> dict[str, bytes]:
    """Fixed allowlist; no traversal or arbitrary private files."""
    return {path: (root / path).read_bytes() for path in FILES}

FUTURE_COHORT_SCHEMA = "marketworld-bound-blind-research-cohort-plan-v1"

def validate_future_cohort_plan(*, raw: bytes, expected_sha256: str) -> dict[str, Any]:
    """Strict planned comparable roster shape only; NOT outcome admission.

    Future blinded operator must commit the canonical plan before any arm's
    outcome. Arm-specific core/stimulus/transport/manifest identities are not
    the common profile. Every entrant is crossed with every committed seed.
    A control is separately classified and cannot be ranked as an entrant.
    """
    require(sha(raw) == digest(expected_sha256, "expected cohort plan"), "cohort commitment mismatch")
    plan = parse(raw, require_canonical=True)
    exact_fields(plan, {"schema", "profile_scope", "common", "seed_commitments", "seed_set_sha256", "participants", "arms", "ranking_eligible"}, "cohort plan")
    require(plan["schema"] == FUTURE_COHORT_SCHEMA and plan["profile_scope"] == "blind-research-only" and plan["ranking_eligible"] is False, "unsupported cohort scope")
    common = plan["common"]
    exact_fields(common, {"source_artifact_sha256", "source_lock_sha256", "profile_sha256", "economic_plan_family_sha256", "entitlement_policy_sha256", "budget_sha256", "verifier_sha256", "evidence_schema_sha256", "evaluation_spec_sha256"}, "cohort common commitments")
    for k, v in common.items():
        digest(v, k)
    seeds = plan["seed_commitments"]
    require(type(seeds) is list and len(seeds) >= 2, "at least two precommitted seed identities for cross-seed evidence")
    for value in seeds:
        digest(value, "private seed commitment")
    require(seeds == sorted(set(seeds)), "seed list not canonical and unique")
    equal(plan["seed_set_sha256"], sha(canonical(seeds)), "committed seed set differs")
    participants = plan["participants"]
    require(type(participants) is dict and len(participants) >= 2, "at least two frozen entrants")
    for name, participant in participants.items():
        require(type(name) is str and bool(name), "invalid frozen entrant ID")
        exact_fields(participant, {"artifact_sha256", "invocation_sha256"}, "entrant")
        for k, v in participant.items():
            digest(v, k)
    require(len({(p["artifact_sha256"], p["invocation_sha256"]) for p in participants.values()}) == len(participants), "duplicate entrant invocation")
    arms = plan["arms"]
    require(type(arms) is list and bool(arms), "missing preregistered arms")
    seen: set[str] = set()
    expected = {(seed, pid) for seed in seeds for pid in participants}
    actual: set[tuple[str, str]] = set()
    control_pairs: set[tuple[str, str]] = set()
    control_types = {"no-action", "no-shock-no-action"}
    all_commitments: set[str] = set()
    for arm in arms:
        exact_fields(arm, {"arm_id", "arm_class", "seed_commitment", "participant_id", "common_sha256", "participant_artifact_sha256", "participant_invocation_sha256", "admission_commitment", "manifest_sha256", "core_sha256", "stimulus_sha256", "transport_commitment", "coupling_commitment"}, "arm")
        arm_id = arm["arm_id"]
        require(type(arm_id) is str and bool(arm_id) and arm_id not in seen, "duplicate arm ID")
        seen.add(arm_id)
        seed = arm["seed_commitment"]
        require(seed in seeds, "uncommitted arm seed")
        equal(arm["common_sha256"], sha(canonical(common)), "incompatible source/profile/entitlement/budget/verifier identity")
        for key in ("participant_artifact_sha256", "participant_invocation_sha256", "admission_commitment", "manifest_sha256", "core_sha256", "stimulus_sha256", "transport_commitment", "coupling_commitment"):
            digest(arm[key], key)
        require(arm["admission_commitment"] not in all_commitments, "duplicate per-arm admission")
        all_commitments.add(arm["admission_commitment"])
        arm_class = arm["arm_class"]
        pid = arm["participant_id"]
        if arm_class == "entrant":
            require(pid in participants and (seed, pid) not in actual, "missing/duplicate entrant-seed pairing")
            actual.add((seed, pid))
            p = participants[pid]
            equal(arm["participant_artifact_sha256"], p["artifact_sha256"], "entrant artifact changed")
            equal(arm["participant_invocation_sha256"], p["invocation_sha256"], "entrant invocation changed")
        else:
            require(arm_class in control_types and pid is None and (seed, arm_class) not in control_pairs, "control classification/pairing invalid")
            control_pairs.add((seed, arm_class))
    require(actual == expected, "incomplete planned entrant-seed census")
    return plan

def require_complete_future_terminal_census(*, plan_bytes: bytes, expected_plan_sha256: str, outcome_seals: Mapping[str, Mapping[str, Any]]) -> None:
    """Reject omissions/mixed arm commitments, but cannot admit a future board.

    Even a shape-complete census is insufficient without a version-specific
    independent sealed-success OR sealed-failure verifier, precommit/terminal
    reveal barrier and cross-arm isolation. Until those are integrated, this
    function deliberately fails closed. Never convert failure to a dropped row.
    """
    plan = validate_future_cohort_plan(raw=plan_bytes, expected_sha256=expected_plan_sha256)
    expected = {arm["arm_id"]: arm for arm in plan["arms"]}
    require(set(outcome_seals) == set(expected), "missing or unexpected terminal arms, including failures")
    for arm_id, seal in outcome_seals.items():
        exact_fields(seal, {"status", "arm_commitment_sha256", "independent_evidence_sha256"}, "terminal arm seal")
        require(seal["status"] in ("verified-success", "verified-sealed-failure"), "arm not independently terminal-sealed")
        equal(seal["arm_commitment_sha256"], sha(canonical(expected[arm_id])), "terminal arm identity differs")
        digest(seal["independent_evidence_sha256"], "independent arm evidence")
    raise EvidenceAdmissionError("future blind evidence adapter not implemented; no board/rank yet")
