"""Register and supervise trusted independent batch runs through the control plane."""

from __future__ import annotations

import re
import sqlite3
import sys
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.control.evaluation import EvaluationUnavailable
from marketworld.control.registry import InvalidRequest, RunRecord, RunRegistry, RunState
from marketworld.control.resources import ResourceLimits
from marketworld.control.worker import WorkerError, WorkerSpec
from marketworld.evaluation.comparison import compare_trials
from marketworld.participants.service import GatewayError
from marketworld.scenarios.batch import (
    MAX_TRIALS,
    _allowlisted_environment,
    _validate_saved_trial,
    load_batch,
    prepare_catalog,
    summarize_trials,
)
from marketworld.scenarios.batch_state import canonical, read_control
from marketworld.scenarios.batch_status import inspect_batch
from marketworld.scenarios.information import load_information
from marketworld.scenarios.reference import load_manifest
from marketworld.scenarios.windows import replay_scores
from marketworld.storage.sqlite import StorageError

BATCH_KIND = "independent-batch-v1"
BATCH_DIRECTORY = "batch"


@dataclass(frozen=True, slots=True)
class BatchTrialView:
    trial: int
    case_id: str
    entrant_id: str
    status: str


@dataclass(frozen=True, slots=True)
class BatchProgress:
    run_id: str
    control_state: str
    batch_state: str
    plan_fingerprint: str
    planned_trials: int
    terminal_trials: int
    counts: dict[str, int]
    report_present: bool
    trials: list[BatchTrialView]


def register_batch(
    registry: RunRegistry, *, request_id: str, plan_path: Path, label: str | None = None,
) -> RunRecord:
    """Preflight a private operator plan and bind its commitment before queueing."""
    try:
        path = plan_path.expanduser().resolve(strict=True)
        plan = load_batch(path)
        _, identity = prepare_catalog(plan, path.parent)
    except (OSError, ValueError) as exc:
        raise InvalidRequest("invalid or changed batch plan inputs") from exc
    config = {
        "kind": BATCH_KIND,
        "plan_path": str(path),
        "plan_fingerprint": identity["plan_fingerprint"],
        "planned_trials": len(identity["trials"]),
        "catalog_sha256": sha256(canonical(identity).encode("utf-8")).hexdigest(),
    }
    # Draft registrations created before catalog hashing retain their existing
    # idempotency key; independent evaluation verifies their original plan instead.
    existing = registry.get_by_request(request_id)
    if (existing is not None and existing.config.get("kind") == BATCH_KIND
            and "catalog_sha256" not in existing.config):
        config.pop("catalog_sha256")
    return registry.create(request_id=request_id, label=label, config=config)


def _details(record: RunRecord) -> tuple[Path, str, int, Path]:
    config = record.config
    if config.get("kind") != BATCH_KIND:
        raise InvalidRequest("run is not an independent batch")
    plan, fingerprint, count = (config.get(k) for k in (
        "plan_path", "plan_fingerprint", "planned_trials",
    ))
    if (
        not isinstance(plan, str) or not Path(plan).is_absolute()
        or not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint)
        or type(count) is not int or not 1 <= count <= MAX_TRIALS
    ):
        raise InvalidRequest("invalid registered batch configuration")
    workspace = Path(record.workspace).resolve()
    batch = workspace / BATCH_DIRECTORY
    # A typed run owns exactly one fixed output directory; never follow a link
    # to a different workspace. Operator paths are otherwise trusted local inputs.
    if batch.is_symlink() or (batch.exists() and batch.resolve() != batch):
        raise InvalidRequest("batch directory must remain inside the run workspace")
    return Path(plan), fingerprint, count, batch


def batch_worker_spec(record: RunRecord) -> WorkerSpec:
    """Build the command from typed registration, never from caller argv."""
    path, fingerprint, count, batch = _details(record)
    try:
        plan = load_batch(path)
        _, identity = prepare_catalog(plan, path.parent)
        catalog_hash = record.config.get("catalog_sha256")
        if (
            identity["plan_fingerprint"] != fingerprint or len(identity["trials"]) != count
            or (catalog_hash is not None
                and sha256(canonical(identity).encode("utf-8")).hexdigest() != catalog_hash)
        ):
            raise ValueError("plan commitment differs")
        # Forward only variables explicitly declared for entrants; the batch
        # subprocess applies the narrower per-entrant allowlist again.
        environment = {}
        for entrant in plan.entrants:
            environment.update(_allowlisted_environment(entrant))
        command = [
            sys.executable, "-m", "marketworld.scenarios.batch", "--plan", str(path),
            "--workdir", str(batch), "--expected-fingerprint", fingerprint,
        ]
        if batch.exists():
            # The supervised runner never removes a stale operator lock or
            # overwrites incomplete inputs. Resume itself checks all saved data.
            if not (batch / "batch-identity.json").is_file():
                raise ValueError("batch has no committed identity")
            command.append("--resume")
        return WorkerSpec(command=tuple(command), environment=environment, limits=ResourceLimits())
    except (OSError, ValueError) as exc:
        raise WorkerError("registered batch inputs no longer match or are unavailable") from exc


def batch_progress(registry: RunRegistry, run_id: str) -> BatchProgress:
    """Read safe progress metadata for the operator UI without exposing seeds."""
    record = registry.get(run_id)
    _, fingerprint, count, batch = _details(record)
    if not (batch / "batch-identity.json").is_file():
        state = {
            RunState.QUEUED: "pending", RunState.RUNNING: "starting", RunState.PAUSED: "starting",
        }.get(record.state, "unavailable")
        return BatchProgress(run_id, record.state.value, state, fingerprint, count, 0,
                             {"pending": count}, False, [])
    try:
        if record.config.get("catalog_sha256") is not None:
            _checked_catalog(record, batch, fingerprint, count)
        view = inspect_batch(batch)
        if view["plan_fingerprint"] != fingerprint or view["trial_count"] != count:
            raise ValueError("batch catalog does not match registration")
        state = view["status"]
        # A hard interruption may leave a stale lock. The registry is authority
        # for worker lifecycle, not the batch lock's best-effort observation.
        if record.state in (RunState.INTERRUPTED, RunState.FAILED, RunState.CANCELLED):
            if state in ("running", "cancelling"):
                state = "interrupted"
        if record.state is RunState.PAUSED and state in ("running", "cancelling"):
            state = "paused"
        return BatchProgress(
            run_id, record.state.value, state, fingerprint, count, view["terminal_trials"],
            view["counts"], view["report_present"], [BatchTrialView(
                row["trial"], row["case_id"], row["entrant_id"], row["status"],
            ) for row in view["trials"]],
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise InvalidRequest("batch status evidence is unavailable or inconsistent") from exc


@dataclass(frozen=True, slots=True)
class MetricSummary:
    direction: str
    n: int
    mean: float | None
    median: float | None
    min: float | None
    max: float | None
    sample_stddev: float | None


@dataclass(frozen=True, slots=True)
class EntrantSummary:
    case_id: str
    entrant_id: str
    planned_trials: int
    scored_trials: int
    failed_trials: int
    unscored_completed_trials: int
    metrics: dict[str, MetricSummary]


@dataclass(frozen=True, slots=True)
class EntrantCoverage:
    entrant_id: str
    planned: int
    scored: int


@dataclass(frozen=True, slots=True)
class MetricRank:
    entrant_id: str
    rank: int
    mean: float


@dataclass(frozen=True, slots=True)
class PairedComparison:
    entrant_a: str
    entrant_b: str
    planned_pairs: int
    scored_pairs: int
    mean_advantage_a: float | None
    median_advantage_a: float | None
    wins_a: int
    ties: int
    wins_b: int


@dataclass(frozen=True, slots=True)
class DimensionComparison:
    metric_id: str
    version: int
    direction: str
    ranking: list[MetricRank]
    paired_comparisons: list[PairedComparison]


@dataclass(frozen=True, slots=True)
class CaseComparison:
    case_id: str
    planned_seeds: int
    ranking_eligible: bool
    ranking_policy: str
    coverage: list[EntrantCoverage]
    dimensions: list[DimensionComparison]


@dataclass(frozen=True, slots=True)
class BatchEvaluation:
    run_id: str
    control_state: str
    plan_fingerprint: str
    metric_version: str
    planned_trials: int
    independently_replayed_trials: int
    scored_trials: int
    failed_trials: int
    timeout_trials: int
    interrupted_trials: int
    unscored_trials: int
    summaries: list[EntrantSummary]
    case_comparisons: list[CaseComparison]


def _workspace_file(root: Path, relative: str) -> Path:
    path = root / relative
    # No operator-controlled path names from result JSON; fixed filenames only.
    resolved = path.resolve(strict=True)
    if resolved != path or not resolved.is_relative_to(root) or not resolved.is_file():
        raise ValueError("batch evidence file is not a regular workspace file")
    return resolved


def _checked_catalog(
    record: RunRecord, batch: Path, fingerprint: str, count: int,
) -> dict[str, Any]:
    catalog = read_control(_workspace_file(batch, "batch-identity.json"))
    if (
        catalog.get("catalog_version") != 1 or catalog.get("plan_fingerprint") != fingerprint
        or not isinstance(catalog.get("trials"), list) or len(catalog["trials"]) != count
    ):
        raise ValueError("batch catalog identity differs")
    actual_digest = sha256(canonical(catalog).encode("utf-8")).hexdigest()
    expected_digest = record.config.get("catalog_sha256")
    if expected_digest is None:
        # Older draft batch registration: source inputs must still verify.
        path, _, _, _ = _details(record)
        _, prepared = prepare_catalog(load_batch(path), path.parent)
        if prepared != catalog:
            raise ValueError("legacy batch catalog is not backed by original plan")
    elif actual_digest != expected_digest:
        raise ValueError("batch catalog digest differs from registration")
    return catalog


def _summary_views(rows: list[dict[str, Any]]) -> list[EntrantSummary]:
    result = []
    for summary in summarize_trials(rows):
        summary = {**summary, "metrics": {
            key: MetricSummary(**value) for key, value in summary["metrics"].items()
        }}
        result.append(EntrantSummary(**summary))
    return result


def _comparison_views(rows: list[dict[str, Any]]) -> list[CaseComparison]:
    result = []
    for case in compare_trials(rows):
        case = {**case, "coverage": [EntrantCoverage(**row) for row in case["coverage"]],
                "dimensions": [DimensionComparison(**{
                    **dimension,
                    "ranking": [MetricRank(**rank) for rank in dimension["ranking"]],
                    "paired_comparisons": [PairedComparison(**pair)
                                           for pair in dimension["paired_comparisons"]],
                }) for dimension in case["dimensions"]]}
        result.append(CaseComparison(**case))
    return result


def evaluate_batch(registry: RunRegistry, run_id: str) -> BatchEvaluation:
    """Verify each terminal record, replay scored worlds and derive rankings read-only."""
    record = registry.get(run_id)
    _, fingerprint, count, batch = _details(record)
    if record.state not in (RunState.COMPLETED, RunState.FAILED):
        raise EvaluationUnavailable("batch evaluation requires a terminal completed matrix")
    try:
        catalog = _checked_catalog(record, batch, fingerprint, count)
        report = read_control(_workspace_file(batch, "batch-report.json"))
        if (
            report.get("report_version") != 1 or report.get("status") != "completed"
            or report.get("plan_fingerprint") != fingerprint
            or report.get("planned_trial_count") != count
            or report.get("pending_trial_count") != 0
        ):
            raise ValueError("batch report is incomplete or does not match registration")
        rows = []
        verified = 0
        for number, descriptor in enumerate(catalog["trials"], 1):
            if not isinstance(descriptor, dict) or descriptor.get("trial") != number:
                raise ValueError("invalid trial identity")
            relative = f"trial-{number:04d}"
            world = f"{relative}/world"
            row = read_control(_workspace_file(batch, f"{relative}/result.json"))
            _validate_saved_trial(row, descriptor, world)
            if row["status"] in ("scored", "unscored"):
                manifest = load_manifest(_workspace_file(batch, f"{world}/manifest.json"))
                manifest_hash = sha256(canonical(manifest.model_dump(mode="json")).encode(
                    "utf-8",
                )).hexdigest()
                if manifest_hash != descriptor["manifest_sha256"]:
                    raise ValueError("saved trial manifest differs")
                information_hash = descriptor["information_sha256"]
                if information_hash is not None:
                    information = load_information(
                        _workspace_file(batch, f"{world}/information.json"),
                    )
                    saved_information_hash = sha256(
                        information.canonical().encode("utf-8"),
                    ).hexdigest()
                    if saved_information_hash != information_hash:
                        raise ValueError("saved trial information differs")
                elif (batch / world / "information.json").exists():
                    raise ValueError("unexpected information sidecar")
                world_report = read_control(_workspace_file(batch, f"{world}/report.json"))
                if (
                    world_report.get("protocol") != descriptor["decision_protocol"]
                    or world_report.get("state_fingerprint") != row.get("state_fingerprint")
                    or world_report.get("independent_metrics") != row.get("metrics")
                    or world_report.get("manifest_sha256") != manifest_hash
                    or world_report.get("information_sha256") != information_hash
                    or world_report.get("storage_engine", "v8") != descriptor.get(
                        "storage_engine", "v8",
                    )
                    or world_report.get("recovery_verified") is not True
                ):
                    raise ValueError("saved world report differs from trial record")
                database = _workspace_file(batch, f"{world}/market.sqlite3")
                state, metrics, error = replay_scores(
                    database, manifest, storage_engine=descriptor.get("storage_engine", "v8"),
                )
                if (
                    state != row.get("state_fingerprint")
                    or canonical(metrics) != canonical(row["metrics"])
                    or error != row.get("evaluation_error")
                ):
                    raise ValueError("trial score differs from independent replay")
                verified += 1
            rows.append(row)
        if report.get("trials") != rows:
            raise ValueError("derived report differs from terminal trial records")
        return BatchEvaluation(
            run_id, record.state.value, fingerprint, "marketworld-equity-v1", count, verified,
            sum(row["status"] == "scored" for row in rows),
            sum(row["status"] == "failed" for row in rows),
            sum(row["status"] == "timeout" for row in rows),
            sum(row["status"] == "interrupted" for row in rows),
            sum(row["status"] == "unscored" for row in rows),
            _summary_views(rows), _comparison_views(rows),
        )
    except (
        OSError, ValueError, KeyError, TypeError, sqlite3.Error, StorageError, GatewayError,
    ) as exc:
        raise EvaluationUnavailable("cannot verify completed batch scoring evidence") from exc
