"""Private immutable blind-study roster and externally sealed arm census.

No seed draws, market launch, official ranking or reveal from an unverified
flag. Exact qualified known host remains separate. Future independently
installed blind verifier is deliberately REQUIRED before verification/seal
release transitions can be accepted. A retained host result is NOT verified.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import os
import stat
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Final, Sequence

from marketworld.scenarios.blind_control_admission import PreparedBlindAdmissionV1
from marketworld.scenarios.blind_client_binding import policy_rng_commitment
from marketworld.scenarios.blind_control_plan import ARMS, SEED_BLOCKS, BlindPairedPlanV1, BlindStudyCommonV1
from marketworld.scenarios.bound_policy_core import canonical, digest

if TYPE_CHECKING:
    from marketworld.scenarios.blind_raw_material_burn import BlindRawMaterialBurnStoreV1

ROSTER_VERSION: Final = "marketworld-bound-blind-cohort-roster-v2-metric-plan"
BURN_VERSION: Final = "marketworld-bound-blind-burned-market-policy-seed-registry-v1"
BURN_RESERVATION_VERSION: Final = "marketworld-bound-blind-seed-burn-reservation-v2"
EVENT_VERSION: Final = "marketworld-bound-blind-census-event-v2-prelaunch"
ATTEMPT_VERSION: Final = "bound-blind-prelaunch-attempt-v1"
VERIFIER_VERSION: Final = "marketworld-bound-blind-independent-verifier-v1"
VERIFIER_MODULE: Final = "marketworld.evaluation.blind_cohort_independent_verify_v1"
ARM_RECEIPT_VERSION: Final = "marketworld-bound-blind-independent-arm-evidence-v2"
PAIR_RECEIPT_VERSION: Final = "marketworld-bound-blind-independent-pair-evidence-v1"
METRIC_RECEIPT_VERSION: Final = "marketworld-bound-blind-independent-block-metrics-v2"
METRIC_ENDPOINTS: Final = ("market_response", "decision_value")
METRIC_VALID_NON_SUCCESS: Final = ("non-success", "observed-support-unresolved")
METRIC_REASONS: Final = {
    "market_response": {
        "success": ("paid-vwap-material-concordance",),
        "non-success": ("paid-vwap-below-or-opposite-materiality", "nonbinding-reference-stimulus"),
        "observed-support-unresolved": ("missing-common-paid-target-day-support",),
        "infrastructure-unresolved": ("independent-metric-evidence-unresolved",),
    },
    "decision_value": {
        "success": ("cash-return-gap-at-least-10bp",),
        "non-success": ("cash-return-gap-below-10bp", "nonflat-or-unsupported-cash-endpoint"),
        "infrastructure-unresolved": ("independent-metric-evidence-unresolved",),
    },
}
MAX_ARMS: Final = 40
ZERO_HEAD: Final = "0" * 64


def _require(ok: object, detail: str) -> None:
    if not ok:
        raise ValueError(detail)


def _hash(v: object) -> bool:
    return type(v) is str and len(v) == 64 and all(c in "0123456789abcdef" for c in v)


def _int(v: object, minimum: int = 0) -> bool:
    return type(v) is int and v >= minimum


def _read(raw: bytes, expected_sha: str, maximum: int = 2 * 1024 * 1024) -> dict[str, Any]:
    _require(type(raw) is bytes and 0 < len(raw) <= maximum and _hash(expected_sha)
             and digest(raw) == expected_sha, "externally committed canonical record differs")
    value = json.loads(raw)
    _require(type(value) is dict and canonical(value) == raw, "noncanonical private census record")
    return value


def _file_sha(path: Path) -> str:
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and not path.is_symlink() and not path.is_junction(),
             "expected regular nonsymlink retained artifact")
    result = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def _artifact(root: Path, relative: str) -> Path:
    _require(type(relative) is str and relative and "\\" not in relative,
             "invalid private artifact relative path")
    p = PurePosixPath(relative)
    _require(not p.is_absolute() and p.as_posix() == relative
             and all(v not in ("", ".", "..") and ":" not in v for v in p.parts),
             "private artifact traversal rejected")
    current = root
    _require(not root.is_symlink() and not root.is_junction(), "private artifact root is link")
    for part in p.parts:
        current = current / part
        _require(not current.is_symlink() and not current.is_junction(), "private artifact link rejected")
    return current


@dataclass(frozen=True, slots=True)
class PriorBurnRegistryV1:
    """Externally anchored global prior STABLE private seed-reuse burn list."""
    raw: bytes = field(repr=False)
    expected_sha256: str

    def commitments(self) -> tuple[str, ...]:
        r = _read(self.raw, self.expected_sha256)
        values = r.get("burned_seed_commitments")
        _require(set(r) == {"version", "burned_seed_commitments"} and r["version"] == BURN_VERSION
                 and type(values) is list and all(_hash(v) for v in values)
                 and values == sorted(set(values)), "invalid exact prior seed burn registry")
        return tuple(values)


def build_burn_registry_bytes(commitments: Sequence[str]) -> bytes:
    """Owner freeze helper, never generates seed material."""
    _require(all(_hash(v) for v in commitments) and len(set(commitments)) == len(commitments),
             "duplicate or malformed burned seed commitment")
    return canonical({"version": BURN_VERSION, "burned_seed_commitments": sorted(commitments)})


@dataclass(frozen=True, slots=True)
class VerifierIdentityV1:
    source_sha256: str
    invocation_sha256: str
    runtime_identity_sha256: str

    def __post_init__(self) -> None:
        _require(all(_hash(v) for v in (self.source_sha256, self.invocation_sha256,
                                      self.runtime_identity_sha256)),
                 "exact external independent verifier artifact/invocation/runtime hashes required")

    def record(self) -> dict[str, Any]:
        return {
            "version": VERIFIER_VERSION, "source_sha256": self.source_sha256,
            "invocation_sha256": self.invocation_sha256,
            "runtime_identity_sha256": self.runtime_identity_sha256,
        }


def _arm_record(prepared: PreparedBlindAdmissionV1) -> dict[str, Any]:
    _require(type(prepared) is PreparedBlindAdmissionV1, "exact prepared blind arm admission required")
    arm = prepared.genesis.arm
    common = arm.pair.common
    fee = prepared.genesis.fee
    admission = prepared.admission_envelope()
    binding = fee.config.fee_execution_binding
    _require(admission["core_sha256"] == arm.commitment
             and admission["common_sha256"] == common.expected_sha256
             and admission["client_binding_sha256"] == prepared.client_binding.commitment
             and admission["manifest_sha256"] == binding.manifest_sha256
             and admission["fee_edition_sha256"] == binding.edition_sha256,
             "actual prepared per-arm commitment graph differs")
    return {
        "arm_id": arm.arm_id, "arm_kind": arm.kind, "seed_slot": arm.pair.seed_slot,
        "seed_commitment": arm.pair.seed_commitment, "pair_commitment": arm.pair.commitment,
        "execution_sha256": arm.commitment, "source_lock_sha256": common.expected_source_lock_sha256,
        "manifest_sha256": binding.manifest_sha256, "fee_edition_sha256": binding.edition_sha256,
        "bound_config_fingerprint": admission["bound_config_fingerprint"],
        "client_binding_sha256": prepared.client_binding.commitment,
        "sdk_artifact_sha256": prepared.client_binding.sdk_artifact_sha256,
        "participant_artifact_sha256": prepared.client_binding.participant_artifact_sha256,
        "invocation_sha256": prepared.client_binding.invocation_sha256,
        "private_policy_rng_commitment": prepared.client_binding.private_policy_rng_commitment,
        "transport_commitment": prepared.transport_commitment,
        "public_contract_core_sha256": prepared.public_contract_core_sha256,
        "admission_commitment": prepared.admission_commitment,
        "risk_execution_sha256": prepared.risk_execution_sha256,
    }


_ARM_KEYS = frozenset({
    "arm_id", "arm_kind", "seed_slot", "seed_commitment", "pair_commitment", "execution_sha256",
    "source_lock_sha256", "manifest_sha256", "fee_edition_sha256", "bound_config_fingerprint",
    "client_binding_sha256", "sdk_artifact_sha256", "participant_artifact_sha256", "invocation_sha256",
    "private_policy_rng_commitment", "transport_commitment", "public_contract_core_sha256", "admission_commitment", "risk_execution_sha256",
})
_ARM_HASH_KEYS = _ARM_KEYS - {"arm_id", "arm_kind", "seed_slot", "private_policy_rng_commitment"}


def _roster_record(
    common: BlindStudyCommonV1, prior: PriorBurnRegistryV1, verifier: VerifierIdentityV1,
    rows: list[dict[str, Any]], metric_plan_sha256_by_seed: Sequence[str],
) -> dict[str, Any]:
    _require(type(common) is BlindStudyCommonV1 and type(prior) is PriorBurnRegistryV1
             and type(verifier) is VerifierIdentityV1 and len(rows) == MAX_ARMS
             and len(metric_plan_sha256_by_seed) == SEED_BLOCKS
             and all(_hash(v) for v in metric_plan_sha256_by_seed)
             and len(set(metric_plan_sha256_by_seed)) == SEED_BLOCKS,
             "exact fixed eight-by-five private roster and ordered eight metric plans required")
    c = common.record()
    seeds = c["ordered_seed_commitments"]
    reuse = c["private_ordered_seed_reuse_commitments"]
    _require(not set(reuse).intersection(prior.commitments()),
             "previously burned raw seed reused, even with a new nonce")
    role_artifacts: dict[str, tuple[str, str, str]] = {}
    r_policy_commitments: list[str] = []
    for slot in range(SEED_BLOCKS):
        group = rows[slot * 5:(slot + 1) * 5]
        _require([r.get("arm_kind") for r in group] == list(ARMS),
                 "exact ordered A/B/R/H/H0 for every frozen seed slot")
        for r in group:
            _require(type(r) is dict and set(r) == _ARM_KEYS
                     and all(_hash(r[k]) for k in _ARM_HASH_KEYS)
                     and type(r["seed_slot"]) is int and r["seed_slot"] == slot
                     and r["arm_id"] == f"seed-{slot + 1:02d}:{r['arm_kind']}"
                     and r["seed_commitment"] == seeds[slot]
                     and r["source_lock_sha256"] == common.expected_source_lock_sha256,
                     "private roster arm identity differs from common source/seed")
            kind = r["arm_kind"]
            if kind == "R":
                _require(_hash(r["private_policy_rng_commitment"]), "R private policy RNG commitment required")
                r_policy_commitments.append(r["private_policy_rng_commitment"])
            else:
                _require(r["private_policy_rng_commitment"] is None, "non-R arm has private random policy seed")
            identity = (r["sdk_artifact_sha256"], r["participant_artifact_sha256"], r["invocation_sha256"])
            _require(role_artifacts.setdefault(kind, identity) == identity,
                     "strategy/SDK/invocation changed across frozen seed blocks")
        for key in ("pair_commitment", "manifest_sha256"):
            _require(len({r[key] for r in group}) == 1,
                     "same-seed coupled arms must share exact paired stimulus and genesis assets")
    _require(len(r_policy_commitments) == SEED_BLOCKS and len(set(r_policy_commitments)) == SEED_BLOCKS
             and not set(r_policy_commitments).intersection(set(prior.commitments()) | set(reuse)),
             "R policy RNG seed reused within/prior cohort or market-reuse digest collision")
    reserved_registry_sha = digest(build_burn_registry_bytes(tuple(sorted(
        set(prior.commitments()) | set(reuse) | set(r_policy_commitments)
    ))))
    _require(role_artifacts["H"] == role_artifacts["H0"],
             "H/H0 must use the exact same frozen explicit-hold client/invocation")
    for key in ("execution_sha256", "client_binding_sha256", "fee_edition_sha256",
                "bound_config_fingerprint", "transport_commitment", "public_contract_core_sha256",
                "admission_commitment", "risk_execution_sha256"):
        _require(len({r[key] for r in rows}) == MAX_ARMS, "distinct per-arm execution identity required")
    return {
        "version": ROSTER_VERSION, "common_sha256": common.expected_sha256,
        "source_lock_sha256": common.expected_source_lock_sha256, "seed_set_sha256": c["seed_set_sha256"],
        "entitlement_sha256": c["entitlement_sha256"], "budget_sha256": c["budget_sha256"],
        "metric_protocol_sha256": c["metric_protocol_sha256"],
        "metric_plan_sha256_by_seed": list(metric_plan_sha256_by_seed),
        "prior_burned_seed_reuse_registry_sha256": prior.expected_sha256,
        "reserved_burned_seed_reuse_registry_sha256": reserved_registry_sha,
        "independent_verifier": verifier.record(),
        "expected_arms": rows,
        "stopping_policy": {
            "maximum_seed_blocks": SEED_BLOCKS, "maximum_arms": MAX_ARMS,
            "minimum_successes_each_primary": 7, "futility_non_successes": 2,
            "matched_controls_before_active": True, "no_replacement": True,
            "all_launched_independently_settled_before_reveal": True,
        },
        "ranking_eligible": False, "score_eligible": False,
    }


@dataclass(frozen=True, slots=True)
class BlindCohortRosterV1:
    raw: bytes = field(repr=False)
    expected_sha256: str
    common: BlindStudyCommonV1
    prior_burn_registry: PriorBurnRegistryV1
    verifier: VerifierIdentityV1

    def __post_init__(self) -> None:
        self.record()

    def record(self) -> dict[str, Any]:
        value = _read(self.raw, self.expected_sha256)
        rows = value.get("expected_arms")
        _require(type(rows) is list, "missing external expected roster")
        plans = value.get("metric_plan_sha256_by_seed")
        _require(type(plans) is list, "missing actual ordered metric plan commitments")
        expected = _roster_record(self.common, self.prior_burn_registry, self.verifier, rows, plans)
        _require(canonical(expected) == self.raw, "external exact roster differs")
        return expected

    def row(self, arm_id: str) -> dict[str, Any]:
        matches = [r for r in self.record()["expected_arms"] if r["arm_id"] == arm_id]
        _require(len(matches) == 1, "unknown private roster arm")
        return matches[0]

    def public_commitment(self) -> dict[str, Any]:
        r = self.record()
        return {
            "version": ROSTER_VERSION, "cohort_commitment": self.expected_sha256,
            "common_commitment": self.common.expected_sha256,
            "seed_set_commitment": r["seed_set_sha256"], "maximum_arms": MAX_ARMS,
            "ranking_eligible": False, "score_eligible": False,
        }


def build_roster_bytes(
    common: BlindStudyCommonV1, prior: PriorBurnRegistryV1, verifier: VerifierIdentityV1,
    prepared_arms: Sequence[PreparedBlindAdmissionV1], *, metric_plan_bytes_by_seed: Sequence[bytes],
) -> bytes:
    """Exact paired metric plans frozen after per-arm admission, before burn/launch."""
    from marketworld.scenarios.blind_metric_prelaunch import validate_private_blind_metric_plan
    _require(len(prepared_arms) == MAX_ARMS and len(metric_plan_bytes_by_seed) == SEED_BLOCKS,
             "exact eight metric plan bytes and forty prepared arms required")
    expected = []
    for slot, raw in enumerate(metric_plan_bytes_by_seed):
        group = prepared_arms[slot * 5:(slot + 1) * 5]
        pair = group[0].genesis.arm.pair
        _require(pair.seed_slot == slot and all(a.genesis.arm.pair.commitment == pair.commitment for a in group),
                 "metric plans must bind exact coupled arm block")
        sha = digest(raw)
        validate_private_blind_metric_plan(pair, raw, sha, independently_regenerate=False)
        expected.append(sha)
    return canonical(_roster_record(common, prior, verifier, [_arm_record(a) for a in prepared_arms], expected))


def _trusted_verifier(roster: BlindCohortRosterV1) -> Any:
    """Fixed implementation only; no caller-supplied callback or verified flag.

    The new independent blind verifier module does not exist in this source
    increment. Verification/seal release therefore fail closed. A future
    installed source lock and external roster must bind its exact bytes.
    """
    try:
        spec = importlib.util.find_spec(VERIFIER_MODULE)
    except (ImportError, ModuleNotFoundError) as exc:
        raise RuntimeError("independent blind verifier unavailable; no verified seal/reveal") from exc
    if spec is None or spec.origin is None:
        raise RuntimeError("independent blind verifier unavailable; no verified seal/reveal")
    origin = Path(spec.origin)
    _require(_file_sha(origin) == roster.verifier.source_sha256,
             "actual independent blind verifier source differs from external roster")
    module = importlib.import_module(VERIFIER_MODULE)
    _require(Path(module.__file__) == origin and _file_sha(origin) == roster.verifier.source_sha256,
             "actual independent blind verifier import/source differs")
    return module


def _common_receipt(
    roster: BlindCohortRosterV1, value: dict[str, Any], version: str,
) -> None:
    _require(value.get("version") == version and value.get("roster_sha256") == roster.expected_sha256
             and value.get("verifier_identity") == roster.verifier.record(),
             "external independent verifier receipt scope differs")


def _attempt_record(roster: BlindCohortRosterV1, value: dict[str, Any]) -> str:
    _require(set(value) == {
        "version", "roster_sha256", "burn_reservation_sha256", "raw_material_reservation_sha256",
        "previous_census_head_sha256", "arm_id", "execution_sha256", "client_binding_sha256",
        "admission_commitment", "private_artifact_root_sha256", "supervisor_artifact_sha256",
    } and value["version"] == ATTEMPT_VERSION and value["roster_sha256"] == roster.expected_sha256,
             "exact external immutable prelaunch intent required")
    arm = value["arm_id"]
    row = roster.row(arm)
    _require(all(value[k] == row[k] for k in (
        "execution_sha256", "client_binding_sha256", "admission_commitment",
    )) and all(_hash(value[k]) for k in (
        "burn_reservation_sha256", "raw_material_reservation_sha256",
        "previous_census_head_sha256", "private_artifact_root_sha256", "supervisor_artifact_sha256",
    )), "prelaunch intent arm/source/root/reservation identity differs")
    return arm


def _launch_record(roster: BlindCohortRosterV1, value: dict[str, Any]) -> str:
    _require(set(value) == {"version", "roster_sha256", "arm_id", "execution_sha256",
                            "client_binding_sha256", "sdk_artifact_sha256", "participant_artifact_sha256",
                            "invocation_sha256", "private_policy_rng_commitment", "transport_commitment", "admission_commitment",
                            "actual_process_identity_sha256", "isolation_evidence_sha256", "launched_at_ns",
                            "attempt_intent_sha256"}
             and value["version"] == "bound-blind-actual-launch-retention-v1"
             and value["roster_sha256"] == roster.expected_sha256,
             "exact external retained launch receipt required")
    arm_id = value["arm_id"]
    row = roster.row(arm_id)
    _require(all(value[k] == row[k] for k in (
        "execution_sha256", "client_binding_sha256", "sdk_artifact_sha256",
        "participant_artifact_sha256", "invocation_sha256", "private_policy_rng_commitment", "transport_commitment", "admission_commitment",
    )) and all(_hash(value[k]) for k in ("actual_process_identity_sha256", "isolation_evidence_sha256", "attempt_intent_sha256"))
             and _int(value["launched_at_ns"], 1), "retained launch identity/actual process differs")
    return arm_id


def _retention_record(
    roster: BlindCohortRosterV1, value: dict[str, Any], launch: dict[str, Any], launch_sha: str,
) -> str:
    _require(set(value) == {
        "version", "roster_sha256", "arm_id", "launch_receipt_sha256",
        "actual_process_identity_sha256", "process_exit_code", "process_terminated",
        "outcome_kind", "outcome_evidence_file", "outcome_evidence_sha256", "artifact_inventory_sha256",
    } and value["version"] == "bound-blind-actual-outcome-retention-v1"
             and value["roster_sha256"] == roster.expected_sha256
             and value["arm_id"] == launch["arm_id"]
             and value["launch_receipt_sha256"] == launch_sha
             and value["actual_process_identity_sha256"] == launch["actual_process_identity_sha256"]
             and type(value["process_exit_code"]) is int and value["process_terminated"] is True
             and all(_hash(value[k]) for k in ("outcome_evidence_sha256", "artifact_inventory_sha256")),
             "retained actual terminated process/outcome identity differs")
    allowed = {
        "terminal-retained": {"private-blind-arm-sealed-evidence.json"},
        "failure-retained": {"private-operator-failure.json", "private-terminal-failure-evidence.json",
                             "private-supervisor-failure.json"},
    }
    _require(value["outcome_kind"] in allowed and value["outcome_evidence_file"] in allowed[value["outcome_kind"]],
             "retained arm must preserve exact actual success or failure evidence")
    return value["arm_id"]


def _external_supervisor_failure_record(root: Path, retention: dict[str, Any],
                                        launch: dict[str, Any]) -> None:
    """Neutral retained orchestration failure; not a fabricated host result."""
    name = "private-supervisor-failure.json"
    if retention["outcome_evidence_file"] != name:
        return
    raw = _artifact(root, name).read_bytes()
    value = _read(raw, retention["outcome_evidence_sha256"])
    _require(set(value) == {
        "version", "roster_sha256", "arm_id", "execution_sha256",
        "attempt_intent_sha256", "launch_scope_sha256", "observed_phase",
        "failure_class", "host_exit_code", "client_exit_code",
        "observed_host_process_terminated", "observed_client_process_terminated",
    } and value["version"] == "bound-blind-external-supervisor-failure-v1"
             and value["roster_sha256"] == launch["roster_sha256"] and value["arm_id"] == launch["arm_id"]
             and value["execution_sha256"] == launch["execution_sha256"]
             and value["attempt_intent_sha256"] == launch["attempt_intent_sha256"]
             and value["launch_scope_sha256"] == launch["actual_process_identity_sha256"]
             and value["observed_phase"] in (
                 "preparation", "host-start", "bridge-ready", "client-start", "formal",
                 "terminal", "process-settlement", "retention",
             ) and value["failure_class"] in (
                 "preflight", "process-start", "nonzero-exit", "deadline", "unexpected-exit",
                 "resource", "isolation", "artifact-retention", "supervisor-crash",
             ) and type(value["host_exit_code"]) is int
             and (value["client_exit_code"] is None or type(value["client_exit_code"]) is int)
             and value["observed_host_process_terminated"] is True
             and (value["observed_client_process_terminated"] is True if value["client_exit_code"] is not None
                  else value["observed_client_process_terminated"] is None),
             "external supervisor failure actual scope/phase differs")


def _artifact_inventory(root: Path, raw: bytes, expected: str, evidence_name: str, evidence_sha: str) -> None:
    value = _read(raw, expected, maximum=16 * 1024 * 1024)
    files = value.get("files")
    _require(set(value) == {"version", "files"}
             and value["version"] == "bound-blind-private-artifact-inventory-v1"
             and type(files) is list and bool(files), "invalid retained private artifact inventory")
    seen = set()
    for row in files:
        _require(type(row) is dict and set(row) == {"path", "sha256", "bytes"}
                 and type(row["path"]) is str and row["path"] not in seen
                 and _hash(row["sha256"]) and _int(row["bytes"]), "invalid retained inventory entry")
        seen.add(row["path"])
        actual = _artifact(root, row["path"])
        _require(actual.stat().st_size == row["bytes"] and _file_sha(actual) == row["sha256"],
                 "actual retained private artifact bytes differ")
    actual_paths = set()
    for parent, directories, filenames in os.walk(root, followlinks=False):
        for name in directories:
            directory = Path(parent) / name
            _require(not directory.is_symlink() and not directory.is_junction(),
                     "unexpected retained artifact directory link")
        for name in filenames:
            file = Path(parent) / name
            _require(file.is_file() and not file.is_symlink() and not file.is_junction(),
                     "unexpected retained artifact file/link")
            actual_paths.add(file.relative_to(root).as_posix())
    _require(actual_paths == seen and [r["path"] for r in files] == sorted(seen)
             and any(r["path"] == evidence_name and r["sha256"] == evidence_sha for r in files),
             "retained outcome evidence absent from exact artifact inventory")
    _require(not (root / "public-result.json").exists(), "blind arm published before cohort barrier")


def _arm_verified_record(
    roster: BlindCohortRosterV1, value: dict[str, Any], launch_sha: str, retained_sha: str,
    retained: dict[str, Any],
) -> str:
    _common_receipt(roster, value, ARM_RECEIPT_VERSION)
    _require(set(value) == {
        "version", "roster_sha256", "verifier_identity", "arm_id", "execution_sha256",
        "private_policy_rng_commitment", "launch_receipt_sha256", "retained_receipt_sha256", "artifact_inventory_sha256",
        "outcome_evidence_sha256", "verdict", "actual_process_terminated", "independent_process_scope_sha256",
        "independent_http_transcript_sha256", "actual_terminal_receipt_sha256",
        "actual_db_sha256", "actual_decisions", "actual_market_windows", "actual_entrant_actions",
        "actual_entrant_party_fills", "actual_entrant_paid_fee_minor", "positive_paid_receipts",
        "actual_fully_flat", "actual_cash_only_pnl_minor", "failure_evidence_sha256",
        "actual_execution_outcome", "actual_own_turnover_minor", "actual_own_fee_remainder",
        "actual_initial_cash_minor", "actual_settled_cash_minor", "actual_normalized_trade_count",
    }, "unsupported independent actual arm receipt schema")
    arm_id = value["arm_id"]
    row = roster.row(arm_id)
    _require(value["execution_sha256"] == row["execution_sha256"]
             and value["private_policy_rng_commitment"] == row["private_policy_rng_commitment"]
             and value["launch_receipt_sha256"] == launch_sha and value["retained_receipt_sha256"] == retained_sha
             and value["artifact_inventory_sha256"] == retained["artifact_inventory_sha256"]
             and value["outcome_evidence_sha256"] == retained["outcome_evidence_sha256"]
             and value["actual_process_terminated"] is True
             and _hash(value["independent_process_scope_sha256"]),
             "independent actual process/artifact/retention evidence differs")
    if value["verdict"] == "valid-terminal":
        _require(retained["outcome_kind"] == "terminal-retained"
                 and _hash(value["actual_terminal_receipt_sha256"])
                 and _hash(value["actual_db_sha256"]) and _hash(value["independent_http_transcript_sha256"])
                 and value["actual_decisions"] == 180 and type(value["actual_decisions"]) is int
                 and value["actual_market_windows"] == 720 and type(value["actual_market_windows"]) is int
                 and all(_int(value[k]) for k in ("actual_entrant_actions", "actual_entrant_party_fills",
                                                 "actual_entrant_paid_fee_minor", "positive_paid_receipts"))
                 and all(_int(value[k]) for k in ("actual_own_turnover_minor", "actual_own_fee_remainder",
                                                 "actual_initial_cash_minor", "actual_settled_cash_minor",
                                                 "actual_normalized_trade_count"))
                 and value["actual_initial_cash_minor"] == 100_000_000
                 and 0 <= value["actual_own_fee_remainder"] < 10000
                 and value["actual_own_turnover_minor"] * 5 == 10000 * value["actual_entrant_paid_fee_minor"]
                     + value["actual_own_fee_remainder"]
                 and type(value["actual_fully_flat"]) is bool
                 and (type(value["actual_cash_only_pnl_minor"]) is int
                      and value["actual_cash_only_pnl_minor"] == value["actual_settled_cash_minor"]
                          - value["actual_initial_cash_minor"] if value["actual_fully_flat"]
                      else value["actual_cash_only_pnl_minor"] is None)
                 and value["failure_evidence_sha256"] is None,
                 "independently verified actual successful arm scope differs")
        # Exact entrant genesis is cash-only; no participant cash/position
        # transfer exists outside actual matching. Mirror the independent
        # scientific terminal arithmetic before accepting a valid ARM receipt.
        # Passive fills can exceed own actions, so never require fills<=actions.
        actions, fills, fees = (value[k] for k in (
            "actual_entrant_actions", "actual_entrant_party_fills", "actual_entrant_paid_fee_minor",
        ))
        _require(abs(value["actual_settled_cash_minor"] - value["actual_initial_cash_minor"] + fees)
                 <= value["actual_own_turnover_minor"],
                 "actual ARM settled cash flow exceeds verified gross turnover")
        _require(actions > 0 or (fills == 0 and value["actual_fully_flat"] is True),
                 "zero-action ARM cannot have fills or nonflat holdings/orders/reserves")
        _require(not value["actual_fully_flat"] or fills != 1,
                 "one-fill fully-flat ARM contradicts cash-only genesis")
        # Ordered independent fee trace rejects self matches and counts each
        # normalized actual trade once across history+formal. One entrant can
        # occupy only one side of each such trade.
        _require(value["actual_normalized_trade_count"] >= fills,
                 "actual ARM own fills exceed full normalized trade count")
        if row["arm_kind"] in ("H", "H0"):
            _require(value["actual_entrant_actions"] == value["actual_entrant_party_fills"]
                     == value["actual_entrant_paid_fee_minor"] == value["positive_paid_receipts"] == 0
                     and value["actual_fully_flat"] is True and value["actual_cash_only_pnl_minor"] == 0
                     and value["actual_execution_outcome"] == "control-explicit-hold"
                     and value["actual_own_turnover_minor"] == value["actual_own_fee_remainder"] == 0
                     and value["actual_initial_cash_minor"] == value["actual_settled_cash_minor"],
                     "independent control zero-action/zero-paid/cash-only scope differs")
        else:
            outcome = value["actual_execution_outcome"]
            fills, fees, positives = (value[k] for k in (
                "actual_entrant_party_fills", "actual_entrant_paid_fee_minor", "positive_paid_receipts",
            ))
            _require(positives <= fills and (
                outcome == "active-no-own-fills" and fills == fees == positives == 0
                and value["actual_own_turnover_minor"] == value["actual_own_fee_remainder"] == 0
                and value["actual_initial_cash_minor"] == value["actual_settled_cash_minor"]
                and (not value["actual_fully_flat"] or value["actual_cash_only_pnl_minor"] == 0)
                or outcome == "active-own-fills-zero-paid-fee" and fills > 0 and fees == positives == 0
                and value["actual_own_turnover_minor"] > 0
                or outcome == "active-positive-paid-fee" and fills > 0 and fees > 0 and positives > 0
                and value["actual_own_turnover_minor"] > 0
            ), "independent actual active execution outcome/paid settlement differs")
    elif value["verdict"] == "verified-failure":
        _require(retained["outcome_kind"] == "failure-retained"
                 and value["failure_evidence_sha256"] == retained["outcome_evidence_sha256"]
                 and value["actual_execution_outcome"] is None
                 and all(value[k] is None for k in ("actual_own_turnover_minor", "actual_own_fee_remainder",
                                                     "actual_initial_cash_minor", "actual_settled_cash_minor",
                                                     "actual_normalized_trade_count"))
                 and all(value[k] is None or _hash(value[k]) for k in (
                     "independent_http_transcript_sha256", "actual_terminal_receipt_sha256", "actual_db_sha256",
                 )) and all(value[k] is None or _int(value[k]) for k in (
                     "actual_decisions", "actual_market_windows", "actual_entrant_actions",
                     "actual_entrant_party_fills", "actual_entrant_paid_fee_minor", "positive_paid_receipts",
                 )) and (value["actual_fully_flat"] is None or type(value["actual_fully_flat"]) is bool)
                 and (type(value["actual_cash_only_pnl_minor"]) is int if value["actual_fully_flat"] is True
                      else value["actual_cash_only_pnl_minor"] is None),
                 "independent failure must preserve exact actual failed evidence")
        # Partial counters/receipt are nullable, not invented success. The
        # independent real verifier decides the actual failed scope.
    else:
        raise ValueError("unknown independent arm verdict")
    return arm_id


def _pair_verified_record(roster: BlindCohortRosterV1, value: dict[str, Any],
                          valid_arms: dict[str, str]) -> int:
    _common_receipt(roster, value, PAIR_RECEIPT_VERSION)
    _require(set(value) == {
        "version", "roster_sha256", "verifier_identity", "seed_slot", "pair_commitment",
        "H_verifier_evidence_sha256", "H0_verifier_evidence_sha256",
        "semantic_pre_effect_equal", "actual_pre_effect_market_windows",
        "actual_pre_effect_logical_tick", "actual_semantic_prefix_sha256",
        "raw_per_arm_chain_identity_equivalence_claimed", "private_fact_receipt_equality_claimed",
    } and _int(value["seed_slot"]) and value["seed_slot"] < SEED_BLOCKS,
             "unsupported independent matched-control pair receipt")
    slot = value["seed_slot"]
    a, b = f"seed-{slot + 1:02d}:H", f"seed-{slot + 1:02d}:H0"
    _require(a in valid_arms and b in valid_arms and value["pair_commitment"] == roster.row(a)["pair_commitment"]
             and value["H_verifier_evidence_sha256"] == valid_arms[a]
             and value["H0_verifier_evidence_sha256"] == valid_arms[b]
             and type(value["semantic_pre_effect_equal"]) is bool
             and value["actual_pre_effect_market_windows"] == 192
             and value["actual_pre_effect_logical_tick"] == 312
             and _hash(value["actual_semantic_prefix_sha256"])
             and value["raw_per_arm_chain_identity_equivalence_claimed"] is False
             and value["private_fact_receipt_equality_claimed"] is False,
             "actual independent semantic H/H0 pair scope differs")
    return slot


def _metric_verified_record(roster: BlindCohortRosterV1, value: dict[str, Any],
                            valid_arms: dict[str, str], pairs: dict[int, str]) -> int:
    _common_receipt(roster, value, METRIC_RECEIPT_VERSION)
    _require(set(value) == {
        "version", "roster_sha256", "verifier_identity", "seed_slot", "seed_commitment",
        "metric_protocol_sha256", "metric_plan_sha256", "pair_verifier_evidence_sha256", "arm_verifier_evidence_sha256",
        "market_response_verdict", "decision_value_verdict", "actual_metric_evidence_sha256",
        "market_response_reason", "decision_value_reason",
    } and _int(value["seed_slot"]) and value["seed_slot"] < SEED_BLOCKS,
             "unsupported exact independently adjudicated block metric receipt")
    slot = value["seed_slot"]
    ids = {kind: f"seed-{slot + 1:02d}:{kind}" for kind in ARMS}
    _require(slot in pairs and all(a in valid_arms for a in ids.values())
             and value["arm_verifier_evidence_sha256"] == {k: valid_arms[a] for k, a in ids.items()}
             and value["pair_verifier_evidence_sha256"] == pairs[slot]
             and value["seed_commitment"] == roster.row(ids["H"])["seed_commitment"]
             and value["metric_protocol_sha256"] == roster.common.expected_metric_protocol_sha256
              and value["metric_plan_sha256"] == roster.record()["metric_plan_sha256_by_seed"][slot]
             and _hash(value["actual_metric_evidence_sha256"])
             and all(type(value[f"{e}_verdict"]) is str
                      and value[f"{e}_verdict"] in METRIC_REASONS[e]
                      and type(value[f"{e}_reason"]) is str
                      and value[f"{e}_reason"] in METRIC_REASONS[e][value[f"{e}_verdict"]]
                      for e in METRIC_ENDPOINTS),
             "independent actual metric/arm/pair identity differs")
    return slot


@dataclass
class _Census:
    attempts: dict[str, tuple[dict[str, Any], str]] = field(default_factory=dict)
    launches: dict[str, tuple[dict[str, Any], str]] = field(default_factory=dict)
    retained: dict[str, tuple[dict[str, Any], str]] = field(default_factory=dict)
    verified: dict[str, tuple[dict[str, Any], str]] = field(default_factory=dict)
    pairs: dict[int, tuple[dict[str, Any], str]] = field(default_factory=dict)
    metrics: dict[int, tuple[dict[str, Any], str]] = field(default_factory=dict)
    stop_reason: str | None = None
    sealed: dict[str, Any] | None = None

    @property
    def valid_arms(self) -> dict[str, str]:
        return {a: sha for a, (v, sha) in self.verified.items() if v["verdict"] == "valid-terminal"}

    @property
    def valid_pairs(self) -> dict[int, str]:
        return {slot: sha for slot, (v, sha) in self.pairs.items() if v["semantic_pre_effect_equal"] is True}

    def next_slot(self) -> int:
        return next((slot for slot in range(SEED_BLOCKS) if slot not in self.metrics), SEED_BLOCKS)


def _receipt_payload(p: dict[str, Any]) -> tuple[dict[str, Any], str]:
    _require(type(p) is dict and set(p) == {"receipt", "receipt_sha256"}
             and type(p["receipt"]) is dict and _hash(p["receipt_sha256"])
             and digest(canonical(p["receipt"])) == p["receipt_sha256"], "receipt event digest differs")
    return p["receipt"], p["receipt_sha256"]


def _metric_counts(metrics: dict[int, tuple[dict[str, Any], str]]) -> dict[str, dict[str, int]]:
    return {
        e: {status: sum(v[f"{e}_verdict"] == status for v, _ in metrics.values())
            for status in ("success", "non-success", "observed-support-unresolved",
                           "infrastructure-unresolved")}
        for e in METRIC_ENDPOINTS
    }


def _metric_stop_reason(metrics: dict[int, tuple[dict[str, Any], str]]) -> str | None:
    counts = _metric_counts(metrics)
    if any(counts[e]["infrastructure-unresolved"] for e in METRIC_ENDPOINTS):
        return "verified-metric-infrastructure-unresolved"
    if any(sum(counts[e][v] for v in METRIC_VALID_NON_SUCCESS) >= 2 for e in METRIC_ENDPOINTS):
        return "predeclared-futility-two-valid-non-success"
    return None


def _seal_record(roster: BlindCohortRosterV1, state: _Census) -> dict[str, Any]:
    _require(set(state.attempts) == set(state.launches) == set(state.retained) == set(state.verified),
             "cannot seal/reveal any still-active or unverified arm")
    all_ids = [r["arm_id"] for r in roster.record()["expected_arms"]]
    valid = state.valid_arms
    complete = len(valid) == MAX_ARMS and len(state.valid_pairs) == SEED_BLOCKS and len(state.metrics) == SEED_BLOCKS
    counts = _metric_counts(state.metrics)
    response, decision = (counts[e]["success"] for e in METRIC_ENDPOINTS)
    valid_metric_blocks = sum(all(v[f"{e}_verdict"] != "infrastructure-unresolved"
                                  for e in METRIC_ENDPOINTS) for v, _ in state.metrics.values())
    fully_resolved_metric_blocks = sum(all(v[f"{e}_verdict"] in ("success", "non-success")
                                           for e in METRIC_ENDPOINTS) for v, _ in state.metrics.values())
    valid_complete = complete and valid_metric_blocks == SEED_BLOCKS
    _require(complete or state.stop_reason is not None, "incomplete census requires predeclared stop/abort")
    abandoned = [a for a in all_ids if a not in state.launches]
    r_policy = [roster.row(f"seed-{i+1:02d}:R")["private_policy_rng_commitment"]
                for i in range(SEED_BLOCKS)]
    burned = tuple(sorted(set(roster.prior_burn_registry.commitments())
                          | set(roster.common.record()["private_ordered_seed_reuse_commitments"]) | set(r_policy)))
    burn_raw = build_burn_registry_bytes(burned)
    _require(digest(burn_raw) == roster.record()["reserved_burned_seed_reuse_registry_sha256"],
             "sealed census does not bind previously reserved immutable seed registry")
    positive = valid_complete and response >= 7 and decision >= 7 and state.stop_reason is None
    return {
        "version": "marketworld-bound-blind-census-seal-v1",
        "roster_sha256": roster.expected_sha256,
        "maximum_expected_arms": MAX_ARMS, "attempted_arms": len(state.attempts), "launched_arms": len(state.launches),
        "independently_verified_valid_arms": len(valid),
        "independently_verified_failure_arms": len(state.verified) - len(valid),
        "abandoned_arm_ids": abandoned, "stop_reason": state.stop_reason,
        "registered_metric_blocks": SEED_BLOCKS, "actual_metric_blocks": len(state.metrics),
        "valid_metric_blocks": valid_metric_blocks, "resolved_metric_blocks": fully_resolved_metric_blocks,
        "endpoint_status_counts": counts,
        "endpoint_reason_counts": {e: {r: sum(v[f"{e}_reason"] == r for v, _ in state.metrics.values())
                                         for reasons in METRIC_REASONS[e].values() for r in reasons}
                                   for e in METRIC_ENDPOINTS},
        "market_response_successes": response, "decision_value_successes": decision,
        "complete_all_40_and_8": valid_complete, "positive_scientific_research_gate": positive,
        "independent_arm_receipt_sha256": {a: sha for a, (_, sha) in sorted(state.verified.items())},
        "independent_pair_receipt_sha256": {str(i): sha for i, (_, sha) in sorted(state.pairs.items())},
        "independent_metric_receipt_sha256": {str(i): sha for i, (_, sha) in sorted(state.metrics.items())},
        "reserved_burned_seed_reuse_registry_sha256": digest(burn_raw),
        "burned_study_seed_commitments": roster.common.record()["ordered_seed_commitments"],
        "burned_study_private_seed_reuse_commitments": roster.common.record()["private_ordered_seed_reuse_commitments"],
        "burned_study_private_R_policy_rng_commitments": r_policy,
        "ranking_eligible": False, "score_eligible": False, "reveal_authorized": False,
    }


def _apply(roster: BlindCohortRosterV1, state: _Census, event_type: str, payload: dict[str, Any]) -> None:
    _require(state.sealed is None, "sealed census cannot resume/reuse/replace any arm")
    if event_type == "attempt-reserved":
        receipt, sha = _receipt_payload(payload)
        arm = _attempt_record(roster, receipt)
        row = roster.row(arm)
        slot = row["seed_slot"]
        _require(state.stop_reason is None and arm not in state.attempts and slot == state.next_slot()
                 and set(state.attempts) == set(state.verified),
                 "prelaunch after stop, repeat, outstanding attempted process or out-of-order block")
        if row["arm_kind"] not in ("H", "H0"):
            _require(slot in state.valid_pairs, "active entrant cannot reserve before actual control pair verified")
        state.attempts[arm] = (receipt, sha)
    elif event_type == "launched":
        receipt, sha = _receipt_payload(payload)
        arm = _launch_record(roster, receipt)
        row = roster.row(arm)
        slot = row["seed_slot"]
        _require(state.stop_reason is None and arm not in state.launches and slot == state.next_slot()
                 and arm in state.attempts and receipt["attempt_intent_sha256"] == state.attempts[arm][1],
                 "launch without exact outstanding prelaunch attempt, after stop, repeat/replacement or out-of-order block")
        if row["arm_kind"] not in ("H", "H0"):
            _require(slot in state.valid_pairs, "active entrant cannot launch before actual control pair verified")
        state.launches[arm] = (receipt, sha)
    elif event_type == "retained":
        receipt, sha = _receipt_payload(payload)
        arm = receipt.get("arm_id")
        _require(arm in state.launches and arm not in state.retained, "retention requires actual launched arm")
        launch, launch_sha = state.launches[arm]
        _require(_retention_record(roster, receipt, launch, launch_sha) == arm, "retention arm differs")
        state.retained[arm] = (receipt, sha)
        if receipt["outcome_kind"] == "failure-retained" and state.stop_reason is None:
            state.stop_reason = "retained-failure-pending-independent-verification"
    elif event_type == "independent-arm":
        _trusted_verifier(roster)  # current source cannot replay a forged verified event
        receipt, sha = _receipt_payload(payload)
        arm = receipt.get("arm_id")
        _require(arm in state.retained and arm not in state.verified, "independent arm requires retained outcome")
        retained, retained_sha = state.retained[arm]
        _require(_arm_verified_record(roster, receipt, state.launches[arm][1], retained_sha, retained) == arm,
                 "independent verified arm differs")
        state.verified[arm] = (receipt, sha)
        if receipt["verdict"] == "verified-failure" and state.stop_reason in (
            None, "retained-failure-pending-independent-verification",
        ):
            state.stop_reason = "verified-infrastructure-arm-failure"
    elif event_type == "independent-pair":
        _trusted_verifier(roster)
        receipt, sha = _receipt_payload(payload)
        slot = _pair_verified_record(roster, receipt, state.valid_arms)
        _require(slot == state.next_slot() and slot not in state.pairs and state.stop_reason is None,
                 "independent pair after stop or duplicate/out-of-order slot")
        state.pairs[slot] = (receipt, sha)
        if not receipt["semantic_pre_effect_equal"]:
            state.stop_reason = "verified-control-prefix-defect"
    elif event_type == "independent-metrics":
        _trusted_verifier(roster)
        receipt, sha = _receipt_payload(payload)
        slot = _metric_verified_record(roster, receipt, state.valid_arms, state.valid_pairs)
        _require(slot == state.next_slot() and slot not in state.metrics and state.stop_reason is None,
                 "metric adjudication after stop/duplicate/out-of-order block")
        state.metrics[slot] = (receipt, sha)
        state.stop_reason = _metric_stop_reason(state.metrics)
    elif event_type == "abort-requested":
        receipt, _ = _receipt_payload(payload)
        _require(state.stop_reason is None and set(receipt) == {
            "version", "roster_sha256", "previous_census_head_sha256", "reason", "burn_unlaunched",
        } and receipt["version"] == "bound-blind-owner-safe-abort-v1"
                 and receipt["roster_sha256"] == roster.expected_sha256
                 and receipt["reason"] in ("operator-abort", "operational-blocker")
                 and receipt["burn_unlaunched"] is True,
                 "explicit externally authorized safe abort required")
        state.stop_reason = receipt["reason"]
    elif event_type == "sealed":
        expected = _seal_record(roster, state)
        _require(payload == expected, "sealed census not exact derived outcome")
        state.sealed = expected
    else:
        raise ValueError("unknown private immutable census event")


def _event(roster: BlindCohortRosterV1, sequence: int, previous: str,
           kind: str, payload: dict[str, Any]) -> bytes:
    return canonical({
        "version": EVENT_VERSION, "roster_sha256": roster.expected_sha256,
        "sequence": sequence, "previous_sha256": previous, "event_type": kind, "payload": payload,
    })


def replay_census(
    roster: BlindCohortRosterV1, records: Sequence[bytes], expected_head_sha256: str,
) -> _Census:
    """Exact externally anchored immutable event replay; no launch/market."""
    _require(type(roster) is BlindCohortRosterV1 and _hash(expected_head_sha256), "exact roster/head required")
    state = _Census()
    head = ZERO_HEAD
    for n, raw in enumerate(records, 1):
        value = _read(raw, digest(raw))
        _require(raw == _event(roster, n, head, value.get("event_type"), value.get("payload")),
                 "private census sequence/hash-chain/canonical record differs")
        if value["event_type"] in ("abort-requested", "attempt-reserved"):
            _require(value["payload"]["receipt"]["previous_census_head_sha256"] == head,
                     "externally authorized abort/prelaunch intent is not bound to actual current census head")
        _apply(roster, state, value["event_type"], value["payload"])
        head = digest(raw)
    _require(head == expected_head_sha256, "external census head commitment differs")
    return state


def _exclusive(path: Path, raw: bytes) -> None:
    with path.open("xb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())


def _census_path_commitment(path: Path) -> str:
    # Private path commitment, never published to entrant. Exclusive creation
    # and the monotonic burned registry still carry actual one-use semantics.
    return digest(canonical({"domain": "bound-blind-private-census-path-v1",
                             "absolute_path": str(path.absolute())}))


class BlindSeedBurnStoreV1:
    """Global operator-private append-only stable seed burn reservation store.

    All eight seed materials are burned at roster admission, BEFORE any
    launch or even subsequent abandoned outcome. External latest-head custody
    and immutable operator directory are mandatory; new nonce cannot bypass
    stable fingerprint and a stale registry cannot issue a second reservation.
    """
    def __init__(self, root: Path, initial: PriorBurnRegistryV1) -> None:
        _require(type(initial) is PriorBurnRegistryV1 and not root.is_symlink() and not root.is_junction()
                 and (root / "initial-registry.json").read_bytes() == initial.raw,
                 "actual external initial burn registry differs")
        initial.commitments()
        self.root, self.initial = root, initial

    @classmethod
    def create(cls, root: Path, initial: PriorBurnRegistryV1) -> BlindSeedBurnStoreV1:
        _require(type(initial) is PriorBurnRegistryV1, "external initial private burn registry required")
        initial.commitments()
        root.mkdir(mode=0o700)
        (root / "reservations").mkdir(mode=0o700)
        _exclusive(root / "initial-registry.json", initial.raw)
        return cls(root, initial)

    def _replay(self) -> tuple[PriorBurnRegistryV1, str, tuple[bytes, ...]]:
        current = self.initial
        head = ZERO_HEAD
        records = []
        roster_ids = set()
        directory = self.root / "reservations"
        _require(not directory.is_symlink() and not directory.is_junction(), "burn reservation directory link")
        for n, path in enumerate(sorted(directory.iterdir()), 1):
            _require(path.name == f"{n:06d}.json" and path.is_file()
                     and not path.is_symlink() and not path.is_junction(),
                     "unexpected immutable burn reservation file")
            raw = path.read_bytes()
            value = _read(raw, digest(raw))
            _require(set(value) == {
                "version", "sequence", "previous_reservation_sha256", "prior_registry_sha256",
                "reserved_registry_sha256", "roster_sha256", "private_census_path_sha256",
                "reserved_private_seed_reuse_commitments", "reserved_private_R_policy_rng_commitments",
            } and value["version"] == BURN_RESERVATION_VERSION
                     and type(value["sequence"]) is int and value["sequence"] == n
                     and value["previous_reservation_sha256"] == head
                     and value["prior_registry_sha256"] == current.expected_sha256
                     and _hash(value["roster_sha256"]) and value["roster_sha256"] not in roster_ids
                     and _hash(value["private_census_path_sha256"]),
                     "burn reservation hash chain/roster identity differs")
            stable = value["reserved_private_seed_reuse_commitments"]
            random = value["reserved_private_R_policy_rng_commitments"]
            _require(type(stable) is list and type(random) is list
                     and len(stable) == len(random) == SEED_BLOCKS
                     and all(_hash(v) for v in (*stable, *random))
                     and len(set((*stable, *random))) == 2 * SEED_BLOCKS
                     and not set((*stable, *random)).intersection(current.commitments()),
                     "reused private market/R seed or invalid burn reservation")
            next_raw = build_burn_registry_bytes(tuple(sorted(set(current.commitments()) | set(stable) | set(random))))
            _require(digest(next_raw) == value["reserved_registry_sha256"], "burn registry union differs")
            current = PriorBurnRegistryV1(next_raw, digest(next_raw))
            head = digest(raw)
            roster_ids.add(value["roster_sha256"])
            records.append(raw)
        return current, head, tuple(records)

    def current(self, externally_anchored_head: str) -> PriorBurnRegistryV1:
        registry, actual_head, _ = self._replay()
        _require(_hash(externally_anchored_head) and actual_head == externally_anchored_head,
                 "external global burn reservation head differs")
        return registry

    def reserve_for_cohort(self, roster: BlindCohortRosterV1, census_root: Path,
                           externally_anchored_head: str) -> tuple[bytes, str]:
        current, head, records = self._replay()
        _require(type(roster) is BlindCohortRosterV1 and _hash(externally_anchored_head)
                 and head == externally_anchored_head
                 and current.raw == roster.prior_burn_registry.raw
                 and current.expected_sha256 == roster.prior_burn_registry.expected_sha256,
                 "stale external burn registry or already reserved cohort")
        stable = roster.common.record()["private_ordered_seed_reuse_commitments"]
        random = [roster.row(f"seed-{i+1:02d}:R")["private_policy_rng_commitment"] for i in range(SEED_BLOCKS)]
        _require(not set((*stable, *random)).intersection(current.commitments()),
                 "private market/R seed already burned, regardless of new nonce")
        next_raw = build_burn_registry_bytes(tuple(sorted(set(current.commitments()) | set(stable) | set(random))))
        _require(digest(next_raw) == roster.record()["reserved_burned_seed_reuse_registry_sha256"],
                 "actual reserved registry differs from external cohort roster")
        raw = canonical({
            "version": BURN_RESERVATION_VERSION, "sequence": len(records) + 1,
            "previous_reservation_sha256": head, "prior_registry_sha256": current.expected_sha256,
            "reserved_registry_sha256": digest(next_raw), "roster_sha256": roster.expected_sha256,
            "private_census_path_sha256": _census_path_commitment(census_root),
            "reserved_private_seed_reuse_commitments": stable,
            "reserved_private_R_policy_rng_commitments": random,
        })
        # The same exclusive next filename is a real lease against competing
        # reservations. Crash after this write burns all eight; never retry them.
        _exclusive(self.root / "reservations" / f"{len(records) + 1:06d}.json", raw)
        return raw, digest(raw)

    def require_reservation(self, roster: BlindCohortRosterV1, census_root: Path,
                            expected_reservation_sha256: str) -> bytes:
        _, _, records = self._replay()
        matches = [raw for raw in records if digest(raw) == expected_reservation_sha256]
        _require(len(matches) == 1, "actual external cohort burn reservation absent")
        raw = matches[0]
        value = _read(raw, expected_reservation_sha256)
        _require(value["roster_sha256"] == roster.expected_sha256
                 and value["private_census_path_sha256"] == _census_path_commitment(census_root)
                 and value["reserved_registry_sha256"] == roster.record()["reserved_burned_seed_reuse_registry_sha256"]
                 and value["reserved_private_seed_reuse_commitments"]
                 == roster.common.record()["private_ordered_seed_reuse_commitments"]
                 and value["reserved_private_R_policy_rng_commitments"]
                 == [roster.row(f"seed-{i+1:02d}:R")["private_policy_rng_commitment"]
                     for i in range(SEED_BLOCKS)],
                 "actual reservation does not bind this exact one-use private census")
        return raw


class BlindCohortJournalV1:
    """Operator-private exclusive append-only files + external head lease.

    Not a malicious-operator-proof filesystem or Windows ACL by itself.
    External operator custody and independently retained head receipts remain
    mandatory. There is no generic public append/verified flag/reveal path.
    """
    def __init__(self, root: Path, roster: BlindCohortRosterV1, burn_store: BlindSeedBurnStoreV1,
                 expected_reservation_sha256: str, *, raw_material_store: BlindRawMaterialBurnStoreV1,
                 expected_raw_material_reservation_sha256: str) -> None:
        from marketworld.scenarios.blind_raw_material_burn import BlindRawMaterialBurnStoreV1
        _require(type(raw_material_store) is BlindRawMaterialBurnStoreV1, "exact global raw-material burn store required")
        self.raw_material_reservation_sha256 = expected_raw_material_reservation_sha256
        self.raw_material_reservation = raw_material_store.require_reservation(
            roster, root, expected_raw_material_reservation_sha256,
        )
        _require((root / "raw-material-reservation.json").read_bytes() == self.raw_material_reservation,
                 "actual private shared raw-material reservation differs")
        self.root, self.roster = root, roster
        self.burn_store, self.reservation_sha256 = burn_store, expected_reservation_sha256
        _require(type(roster) is BlindCohortRosterV1 and not root.is_symlink() and not root.is_junction(),
                 "exact private immutable cohort root required")
        _require((root / "roster.json").read_bytes() == roster.raw, "retained external roster bytes differ")
        self.burn_reservation = burn_store.require_reservation(roster, root, expected_reservation_sha256)
        _require((root / "burn-reservation.json").read_bytes() == self.burn_reservation,
                 "private census actual burn reservation differs")

    @classmethod
    def create(cls, root: Path, roster: BlindCohortRosterV1, burn_store: BlindSeedBurnStoreV1,
               externally_anchored_burn_head: str, *, raw_material_store: BlindRawMaterialBurnStoreV1,
               expected_raw_material_reservation_sha256: str) -> BlindCohortJournalV1:
        from marketworld.scenarios.blind_raw_material_burn import BlindRawMaterialBurnStoreV1
        _require(type(raw_material_store) is BlindRawMaterialBurnStoreV1, "exact global raw-material burn store required")
        raw_material_reservation = raw_material_store.require_reservation(
            roster, root, expected_raw_material_reservation_sha256,
        )
        _require(type(roster) is BlindCohortRosterV1 and type(burn_store) is BlindSeedBurnStoreV1
                 and not root.exists(), "exact externally frozen roster and new private root required")
        reservation, reservation_sha = burn_store.reserve_for_cohort(roster, root, externally_anchored_burn_head)
        root.mkdir(mode=0o700)
        (root / "events").mkdir(mode=0o700)
        (root / "host-entry-claims").mkdir(mode=0o700)
        _exclusive(root / "raw-material-reservation.json", raw_material_reservation)
        _exclusive(root / "roster.json", roster.raw)
        _exclusive(root / "burn-reservation.json", reservation)
        return cls(root, roster, burn_store, reservation_sha, raw_material_store=raw_material_store,
                   expected_raw_material_reservation_sha256=expected_raw_material_reservation_sha256)

    def _records(self) -> tuple[bytes, ...]:
        directory = self.root / "events"
        _require(not directory.is_symlink() and not directory.is_junction(), "census event directory link")
        paths = sorted(directory.iterdir())
        result = []
        for n, path in enumerate(paths, 1):
            _require(path.name == f"{n:06d}.json" and path.is_file()
                     and not path.is_symlink() and not path.is_junction(),
                     "unexpected census event file/order")
            result.append(path.read_bytes())
        return tuple(result)

    def snapshot(self, expected_head: str) -> _Census:
        result = replay_census(self.roster, self._records(), expected_head)
        _require(all(row["burn_reservation_sha256"] == self.reservation_sha256
                     and row["raw_material_reservation_sha256"] == self.raw_material_reservation_sha256
                     for row, _ in result.attempts.values()),
                 "replayed attempt does not bind actual both immutable burn reservations")
        return result

    def _append(self, expected_head: str, event_type: str, payload: dict[str, Any]) -> str:
        records = self._records()
        state = replay_census(self.roster, records, expected_head)
        if event_type in ("abort-requested", "attempt-reserved"):
            _require(payload["receipt"]["previous_census_head_sha256"] == expected_head,
                     "abort/prelaunch intent authorization stale")
        _apply(self.roster, state, event_type, payload)
        raw = _event(self.roster, len(records) + 1, expected_head, event_type, payload)
        # Exact lease: concurrent writer to same exclusive filename fails, no
        # overwriting/resetting an existing attempted arm or previous outcome.
        _exclusive(self.root / "events" / f"{len(records) + 1:06d}.json", raw)
        return digest(raw)

    def check_launch_eligible(self, expected_head: str, arm_id: str) -> dict[str, Any]:
        """Preflight only; no process may start until reserve_attempt is externally anchored."""
        state = self.snapshot(expected_head)
        row = self.roster.row(arm_id)
        slot = row["seed_slot"]
        _require(state.sealed is None and state.stop_reason is None
                 and arm_id not in state.attempts and slot == state.next_slot()
                 and set(state.attempts) == set(state.verified),
                 "launch blocked by sealed/stopped/repeated/out-of-order census")
        if row["arm_kind"] not in ("H", "H0"):
            _require(slot in state.valid_pairs, "actual independently verified control pair required")
        return row

    def reserve_attempt(self, expected_head: str, intent_bytes: bytes,
                        externally_frozen_intent_sha256: str) -> str:
        """Durable no-retry reservation before creating any host/client processes."""
        receipt = _read(intent_bytes, externally_frozen_intent_sha256)
        arm = _attempt_record(self.roster, receipt)
        self.check_launch_eligible(expected_head, arm)
        _require(receipt["burn_reservation_sha256"] == self.reservation_sha256
                 and receipt["raw_material_reservation_sha256"] == self.raw_material_reservation_sha256,
                 "prelaunch intent does not bind both actual immutable burn reservations")
        return self._append(expected_head, "attempt-reserved", {
            "receipt": receipt, "receipt_sha256": externally_frozen_intent_sha256,
        })

    def claim_host_entry(self, externally_anchored_attempt_head: str, *, arm_id: str,
                         attempt_intent_sha256: str, output: Path) -> str:
        """Exclusive one-use actual host entry BEFORE preparation/DB; crash never retries."""
        state = self.snapshot(externally_anchored_attempt_head)
        _require(state.stop_reason is None and arm_id in state.attempts and arm_id not in state.launches,
                 "host must have exact externally anchored outstanding prelaunch intent")
        intent, actual = state.attempts[arm_id]
        _require(actual == attempt_intent_sha256
                 and intent["private_artifact_root_sha256"] == _census_path_commitment(output)
                 and intent["burn_reservation_sha256"] == self.reservation_sha256
                 and intent["raw_material_reservation_sha256"] == self.raw_material_reservation_sha256,
                 "actual host entry differs from frozen prelaunch intent/root")
        directory = self.root / "host-entry-claims"
        _require(not directory.is_symlink() and not directory.is_junction()
                 and directory.is_dir() and not output.exists(),
                 "protected exact new host entry scope required")
        raw = canonical({
            "version": "bound-blind-one-use-host-entry-claim-v1",
            "roster_sha256": self.roster.expected_sha256, "arm_id": arm_id,
            "attempt_intent_sha256": actual, "externally_anchored_attempt_head": externally_anchored_attempt_head,
            "private_artifact_root_sha256": intent["private_artifact_root_sha256"],
            "host_pid": os.getpid(),
        })
        _exclusive(directory / (arm_id.replace(":", "-") + ".json"), raw)
        return digest(raw)

    def record_launch(self, expected_head: str, launch_bytes: bytes, external_launch_sha256: str) -> str:
        receipt = _read(launch_bytes, external_launch_sha256)
        arm = _launch_record(self.roster, receipt)
        path = self.root / "host-entry-claims" / (arm.replace(":", "-") + ".json")
        claim_raw = path.read_bytes()
        claim = _read(claim_raw, digest(claim_raw))
        state = self.snapshot(expected_head)
        _require(arm in state.attempts and set(claim) == {
            "version", "roster_sha256", "arm_id", "attempt_intent_sha256",
            "externally_anchored_attempt_head", "private_artifact_root_sha256", "host_pid",
        } and claim["version"] == "bound-blind-one-use-host-entry-claim-v1"
                 and claim["roster_sha256"] == self.roster.expected_sha256 and claim["arm_id"] == arm
                 and claim["attempt_intent_sha256"] == receipt["attempt_intent_sha256"]
                 and claim["externally_anchored_attempt_head"] == expected_head
                 and claim["private_artifact_root_sha256"] == state.attempts[arm][0]["private_artifact_root_sha256"]
                 and _int(claim["host_pid"], 1),
                 "actual one-use host entry claim absent or mismatched")
        return self._append(expected_head, "launched", {
            "receipt": _read(launch_bytes, external_launch_sha256), "receipt_sha256": external_launch_sha256,
        })

    def record_retained(
        self, expected_head: str, retention_bytes: bytes, external_retention_sha256: str,
        artifact_root: Path, inventory_bytes: bytes,
    ) -> str:
        value = _read(retention_bytes, external_retention_sha256)
        state = self.snapshot(expected_head)
        arm = value.get("arm_id")
        _require(arm in state.launches, "actual retained outcome not previously launched")
        launch, launch_sha = state.launches[arm]
        _retention_record(self.roster, value, launch, launch_sha)
        _external_supervisor_failure_record(artifact_root, value, launch)
        _artifact_inventory(artifact_root, inventory_bytes, value["artifact_inventory_sha256"],
                            value["outcome_evidence_file"], value["outcome_evidence_sha256"])
        return self._append(expected_head, "retained", {"receipt": value, "receipt_sha256": external_retention_sha256})

    def independently_verify_arm(
        self, expected_head: str, arm_id: str, artifact_root: Path,
        verifier_evidence_bytes: bytes, external_verifier_evidence_sha256: str,
    ) -> str:
        state = self.snapshot(expected_head)
        _require(arm_id in state.retained and arm_id not in state.verified, "no unverified retained arm")
        module = _trusted_verifier(self.roster)  # deliberately fails closed until actual independent verifier
        supplied = _read(verifier_evidence_bytes, external_verifier_evidence_sha256)
        launch, launch_sha = state.launches[arm_id]
        retained, retained_sha = state.retained[arm_id]
        # Exact trusted implementation must independently verify actual
        # retained DB/receipt/process/isolation evidence and return canonical
        # evidence bytes matching separately anchored external verifier output.
        actual = module.verify_arm_evidence(
            roster_bytes=self.roster.raw, roster_sha256=self.roster.expected_sha256,
            arm_entry=self.roster.row(arm_id), launch_receipt=launch, retained_receipt=retained,
            artifact_root=artifact_root, independent_verifier=self.roster.verifier.record(),
        )
        _require(type(actual) is bytes and actual == verifier_evidence_bytes,
                 "actual independent arm verifier output differs")
        _arm_verified_record(self.roster, supplied, launch_sha, retained_sha, retained)
        return self._append(expected_head, "independent-arm", {
            "receipt": supplied, "receipt_sha256": external_verifier_evidence_sha256,
        })

    def independently_verify_pair(
        self, expected_head: str, seed_slot: int, shocked_root: Path, baseline_root: Path,
        verifier_evidence_bytes: bytes, external_verifier_evidence_sha256: str,
    ) -> str:
        state = self.snapshot(expected_head)
        module = _trusted_verifier(self.roster)
        supplied = _read(verifier_evidence_bytes, external_verifier_evidence_sha256)
        _require(_pair_verified_record(self.roster, supplied, state.valid_arms) == seed_slot,
                 "actual independent control pair slot differs")
        actual = module.verify_pair_evidence(
            roster_bytes=self.roster.raw, roster_sha256=self.roster.expected_sha256,
            seed_slot=seed_slot, shocked_root=shocked_root, baseline_root=baseline_root,
            verified_arms={k: state.verified[k][0] for k in (
                f"seed-{seed_slot + 1:02d}:H", f"seed-{seed_slot + 1:02d}:H0",
            )}, independent_verifier=self.roster.verifier.record(),
        )
        _require(type(actual) is bytes and actual == verifier_evidence_bytes,
                 "actual independent pair verifier output differs")
        return self._append(expected_head, "independent-pair", {
            "receipt": supplied, "receipt_sha256": external_verifier_evidence_sha256,
        })

    def independently_adjudicate_block(
        self, expected_head: str, seed_slot: int, artifact_roots: dict[str, Path],
        verifier_evidence_bytes: bytes, external_verifier_evidence_sha256: str,
    ) -> str:
        state = self.snapshot(expected_head)
        module = _trusted_verifier(self.roster)
        supplied = _read(verifier_evidence_bytes, external_verifier_evidence_sha256)
        _require(_metric_verified_record(self.roster, supplied, state.valid_arms, state.valid_pairs) == seed_slot,
                 "actual independent metric block slot differs")
        ids = {f"seed-{seed_slot + 1:02d}:{kind}" for kind in ARMS}
        _require(set(artifact_roots) == ids, "actual complete five-arm metric artifact roots required")
        actual = module.verify_block_metrics(
            roster_bytes=self.roster.raw, roster_sha256=self.roster.expected_sha256,
            seed_slot=seed_slot, artifact_roots=artifact_roots,
            verified_arms={k: state.verified[k][0] for k in sorted(ids)},
            verified_pair=state.pairs[seed_slot][0], independent_verifier=self.roster.verifier.record(),
        )
        _require(type(actual) is bytes and actual == verifier_evidence_bytes,
                 "actual independent preregistered metric output differs")
        return self._append(expected_head, "independent-metrics", {
            "receipt": supplied, "receipt_sha256": external_verifier_evidence_sha256,
        })

    def request_abort(self, expected_head: str, authorization_bytes: bytes, external_authorization_sha256: str) -> str:
        return self._append(expected_head, "abort-requested", {
            "receipt": _read(authorization_bytes, external_authorization_sha256),
            "receipt_sha256": external_authorization_sha256,
        })

    def seal(self, expected_head: str) -> str:
        # Even a no-launch safe abort remains sealed only as a census; no
        # reveal/verified cohort until the real blind verifier exists.
        state = self.snapshot(expected_head)
        return self._append(expected_head, "sealed", _seal_record(self.roster, state))

    def reveal(
        self, expected_sealed_head: str, *, paired_private_records: Sequence[bytes],
        private_r_policy_seed_reveals: Sequence[bytes],
        reveal_authorization_bytes: bytes, external_reveal_authorization_sha256: str,
        independently_verified_seal_bytes: bytes, external_seal_verification_sha256: str,
    ) -> bytes:
        """Return canonical study reveal only after all attempted arms settled.

        The future independent verifier implementation is mandatory, including
        safe-abort release. No caller-supplied verified boolean or early single
        arm reveal is accepted; no actual reveal is possible in this increment.
        """
        state = self.snapshot(expected_sealed_head)
        _require(state.sealed is not None and set(state.attempts) == set(state.launches) == set(state.verified),
                 "cannot reveal active/unverified/unsealed cohort")
        module = _trusted_verifier(self.roster)
        authorization = _read(reveal_authorization_bytes, external_reveal_authorization_sha256)
        expected_auth = {
            "version": "bound-blind-external-reveal-authorization-v1",
            "roster_sha256": self.roster.expected_sha256,
            "sealed_census_head_sha256": expected_sealed_head,
            "burn_reservation_sha256": self.reservation_sha256,
            "raw_material_reservation_sha256": self.raw_material_reservation_sha256,
            "mode": "complete" if state.sealed["complete_all_40_and_8"] and state.stop_reason is None
                    else "explicit-safe-abort-or-futility",
            "burn_all_seed_commitments": True, "open_all_committed_R_policy_rng_seeds": True,
        }
        _require(authorization == expected_auth, "explicit exact safe reveal authorization differs")
        seal_receipt = _read(independently_verified_seal_bytes, external_seal_verification_sha256)
        _common_receipt(self.roster, seal_receipt, "bound-blind-independent-cohort-seal-v1")
        _require(set(seal_receipt) == {
            "version", "roster_sha256", "verifier_identity", "sealed_census_head_sha256",
            "sealed_census_sha256", "burn_reservation_sha256", "raw_material_reservation_sha256",
             "independent_arm_receipt_sha256",
            "independent_pair_receipt_sha256", "independent_metric_receipt_sha256",
        } and seal_receipt.get("sealed_census_head_sha256") == expected_sealed_head
                 and seal_receipt.get("sealed_census_sha256") == digest(canonical(state.sealed))
                 and seal_receipt.get("burn_reservation_sha256") == self.reservation_sha256
                 and seal_receipt.get("raw_material_reservation_sha256") == self.raw_material_reservation_sha256
                 and all(seal_receipt[k] == state.sealed[k] for k in (
                     "independent_arm_receipt_sha256", "independent_pair_receipt_sha256",
                     "independent_metric_receipt_sha256",
                 )),
                 "external independent cohort seal does not bind actual census")
        actual = module.verify_cohort_seal(
            roster_bytes=self.roster.raw, roster_sha256=self.roster.expected_sha256,
            event_records=self._records(), sealed_head_sha256=expected_sealed_head,
            sealed_census=state.sealed, burn_reservation_bytes=self.burn_reservation,
            burn_reservation_sha256=self.reservation_sha256,
            raw_material_reservation_bytes=self.raw_material_reservation,
            raw_material_reservation_sha256=self.raw_material_reservation_sha256,
            independent_verifier=self.roster.verifier.record(),
        )
        _require(type(actual) is bytes and actual == independently_verified_seal_bytes,
                 "actual independently verified cohort seal differs")
        _require(len(paired_private_records) == len(private_r_policy_seed_reveals) == SEED_BLOCKS,
                 "reveal requires all frozen paired market and R policy seeds, including abandoned")
        from marketworld.scenarios.blind_raw_material_burn import collect_raw_material_fingerprints
        actual_materials = collect_raw_material_fingerprints(self.roster, paired_private_records,
                                                             private_r_policy_seed_reveals)
        _require(list(actual_materials) == _read(self.raw_material_reservation,
                     self.raw_material_reservation_sha256)["private_reserved_material_fingerprints"],
                 "revealed raw materials differ from actual shared-domain reservation")
        pairs, revealed_random = [], []
        for slot, raw in enumerate(paired_private_records):
            expected = self.roster.row(f"seed-{slot + 1:02d}:H")["pair_commitment"]
            pair = BlindPairedPlanV1.from_bytes(raw, expected, self.roster.common)
            _require(pair.seed_slot == slot, "revealed pair does not match frozen slot")
            random_seed = private_r_policy_seed_reveals[slot]
            expected_random = self.roster.row(f"seed-{slot+1:02d}:R")["private_policy_rng_commitment"]
            _require(type(random_seed) is bytes and policy_rng_commitment(random_seed) == expected_random
                     and random_seed != pair.seed.to_bytes(32, "big")
                     and random_seed != bytes.fromhex(pair.nonce_hex),
                     "R policy seed reveal differs or reused market secret")
            pairs.append(pair.record())
            revealed_random.append({"seed_slot": slot, "policy_rng_seed_hex": random_seed.hex()})
        return canonical({
            "version": "marketworld-bound-blind-cohort-reveal-v1",
            "roster_sha256": self.roster.expected_sha256, "sealed_census_head_sha256": expected_sealed_head,
            "independent_seal_evidence_sha256": external_seal_verification_sha256,
            "burn_reservation_sha256": self.reservation_sha256,
            "raw_material_reservation_sha256": self.raw_material_reservation_sha256,
            "sealed_census": state.sealed, "revealed_private_pairs": pairs,
            "revealed_R_policy_seeds": revealed_random,
            "ranking_eligible": False, "score_eligible": False,
        })
