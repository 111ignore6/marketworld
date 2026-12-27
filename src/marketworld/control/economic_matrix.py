"""Supervise bounded groups of an explicitly committed private economic matrix."""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from marketworld.control.registry import InvalidRequest, RunRecord, RunRegistry, RunState
from marketworld.control.resources import ResourceLimits
from marketworld.control.worker import WorkerError, WorkerSpec

if TYPE_CHECKING:
    from marketworld.scenarios.economic_matrix_dispatch import MatrixPlan

# Keep dispatch imports lazy: economic_trial imports control.resources, and
# control's package initializer imports the API router.
MAX_DISPATCH_TRIALS = 14

MIB = 1024 * 1024
ECONOMIC_MATRIX_KIND = "economic-matrix-v1"
MATRIX_DIR = "economic-matrix"
PLAN_SNAPSHOT = "economic-matrix-plan.private.json"
MAX_GROUPS = 160


@dataclass(frozen=True, slots=True)
class EconomicMatrixProgress:
    run_id: str
    control_state: str
    plan_sha256: str
    planned_trials: int
    selected_trials: int
    worker_reported_counts: dict[str, int]
    trials: list[dict[str, str]]
    public_report_present: bool


MatrixStatus = Literal["scored", "unscored", "failed", "missing", "invalid_evidence"]


@dataclass(frozen=True, slots=True)
class MatrixStatusCounts:
    scored: int
    unscored: int
    failed: int
    missing: int
    invalid_evidence: int


@dataclass(frozen=True, slots=True)
class MatrixTrialView:
    trial_id: str
    status: MatrixStatus


@dataclass(frozen=True, slots=True)
class MatrixSampleSummary:
    mean: float
    median: float
    sample_sd: float
    min: float
    max: float


@dataclass(frozen=True, slots=True)
class MatrixContrastMetric:
    defined_pairs: int
    undefined_or_missing_pairs: int
    cross_seed_summary: MatrixSampleSummary | None


@dataclass(frozen=True, slots=True)
class MatrixPairView:
    pair_id: str
    strategy_minus_reference: dict[str, float | None]


@dataclass(frozen=True, slots=True)
class MatrixContrastView:
    scenario: str
    strategy: str
    reference: str
    expected_pairs: int
    matched_scored_pairs: int
    pair_coverage_complete: bool
    pairs: list[MatrixPairView]
    metrics: dict[str, MatrixContrastMetric]


@dataclass(frozen=True, slots=True)
class MatrixDimensionMetric:
    defined_count: int
    missing_or_undefined_count: int
    single_observation: float | None
    sample_summary: MatrixSampleSummary | None


@dataclass(frozen=True, slots=True)
class MatrixDimensionGroup:
    scenario: str
    strategy: str
    planned: int
    metrics: dict[str, MatrixDimensionMetric]


@dataclass(frozen=True, slots=True)
class MatrixReliability:
    scenario: str
    strategy: str
    planned: int
    all_planned_status_counts: MatrixStatusCounts
    claimed_status_counts: MatrixStatusCounts
    claimed: int
    scored_fraction_of_claimed: float | None
    scored_fraction_of_planned: float | None


@dataclass(frozen=True, slots=True)
class MatrixRobustnessScenario:
    scenario: str
    expected_pairs: int
    defined_pairs: int
    complete_coverage: bool
    median_book_return_delta: float | None


@dataclass(frozen=True, slots=True)
class MatrixRobustness:
    strategy: str
    reference: str
    complete_all_scenarios: bool
    scenarios: list[MatrixRobustnessScenario]
    mean_of_scenario_median_deltas: float | None
    worst_scenario_median_delta: float | None
    positive_scenario_fraction: float | None


@dataclass(frozen=True, slots=True)
class MatrixDimensions:
    version: Literal["economic-dimensions-v1"]
    independent_metrics_not_composite: bool
    economic_return: list[MatrixDimensionGroup]
    risk: list[MatrixDimensionGroup]
    liquidity: list[MatrixDimensionGroup]
    operational_reliability: list[MatrixReliability]
    cross_scenario_robustness: list[MatrixRobustness]


@dataclass(frozen=True, slots=True)
class EconomicMatrixEvaluation:
    report_version: Literal[1]
    plan_sha256: str
    history_mode: Literal["reference", "continuous-v1"]
    scope: str
    planned_trials: int
    claimed_trials: int
    counts: MatrixStatusCounts
    claimed_counts: MatrixStatusCounts
    matrix_complete: bool
    trials: list[MatrixTrialView]
    contrasts: list[MatrixContrastView]
    dimensions: MatrixDimensions
    operator_group_ids: list[str]
    registered_selected_trials: int
    unadmitted_group_ids: list[str]


def _select(plan: MatrixPlan, pairs: list[str], strategies: list[str]) -> list[str]:
    from marketworld.scenarios.baseline_matrix import STRATEGIES
    from marketworld.scenarios.economic_matrix_dispatch import MAX_DISPATCH_TRIALS as LIMIT

    if LIMIT != MAX_DISPATCH_TRIALS:
        raise ValueError("matrix dispatch bound differs")
    available = {row["pair_id"] for row in plan.trials}
    if (
        not pairs or len(set(pairs)) != len(pairs) or not set(pairs) <= available
        or not strategies or len(set(strategies)) != len(strategies)
        or not set(strategies) <= set(STRATEGIES)
    ):
        raise ValueError("invalid matrix selection")
    selected = [
        row["trial_id"] for row in plan.trials
        if row["pair_id"] in pairs and row["strategy"] in strategies
    ]
    if not 1 <= len(selected) <= MAX_DISPATCH_TRIALS:
        raise ValueError("matrix group exceeds bounded trial count")
    return selected


def _details(
    record: RunRecord, *, verify_source: bool = True,
) -> tuple[MatrixPlan, Path, Path, list[str], list[str], list[str]]:
    from marketworld.scenarios.economic_matrix_dispatch import load_matrix_plan

    config = record.config
    if config.get("kind") != ECONOMIC_MATRIX_KIND:
        raise ValueError("not a typed economic matrix group")
    raw_path, digest = config.get("plan_path"), config.get("plan_sha256")
    pairs, strategies = config.get("pair_ids"), config.get("strategies")
    if (
        not isinstance(raw_path, str) or not Path(raw_path).is_absolute()
        or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
        or not isinstance(pairs, list) or not all(isinstance(x, str) for x in pairs)
        or not isinstance(strategies, list) or not all(isinstance(x, str) for x in strategies)
    ):
        raise ValueError("invalid registered matrix group")
    workspace = Path(record.workspace).resolve()
    requested = Path(raw_path)
    path = workspace / PLAN_SNAPSHOT
    if path.is_symlink() or path.resolve().parent != workspace:
        raise ValueError("frozen plan escaped workspace")
    if not path.exists():
        path = requested
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("private matrix plan location changed")
    plan = load_matrix_plan(path, digest, verify_source=verify_source)
    selected = _select(plan, pairs, strategies)
    if (
        selected != config.get("selected_trial_ids")
        or len(plan.trials) != config.get("planned_trials")
        or plan.artifact_hash != config.get("entrant_sha256")
        or plan.settings["history_mode"] != config.get("history_mode")
    ):
        raise ValueError("registered matrix commitment changed")
    root = workspace / MATRIX_DIR
    if root.is_symlink() or root.resolve() != root:
        raise ValueError("matrix work directory escaped workspace")
    return plan, path, root, pairs, strategies, selected


def register_economic_matrix(
    registry: RunRegistry, *, request_id: str, plan_path: Path, expected_plan_sha256: str,
    pair_ids: list[str], strategies: list[str], label: str | None = None,
) -> RunRecord:
    """Commit explicit pair/strategy groups, at most 14 arms, no hidden dispatch."""
    from marketworld.scenarios.economic_matrix_dispatch import load_matrix_plan

    try:
        path = plan_path.expanduser().resolve(strict=True)
        plan = load_matrix_plan(path, expected_plan_sha256, verify_source=True)
        selected = _select(plan, pair_ids, strategies)
        config = {
            "kind": ECONOMIC_MATRIX_KIND,
            "plan_path": str(path), "plan_sha256": plan.digest,
            "pair_ids": sorted(pair_ids), "strategies": sorted(strategies),
            "selected_trial_ids": selected, "planned_trials": len(plan.trials),
            "entrant_sha256": plan.artifact_hash, "history_mode": plan.settings["history_mode"],
        }
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise InvalidRequest("invalid committed economic matrix selection") from exc
    return registry.create(request_id=request_id, label=label, config=config)


def economic_matrix_worker_spec(record: RunRecord) -> WorkerSpec:
    from marketworld.scenarios.economic_matrix_dispatch import MAX_PLAN_BYTES, load_matrix_plan

    try:
        plan, path, root, pairs, strategies, selected = _details(record)
        if root.exists():
            raise ValueError("matrix group does not support in-place retry")
        frozen = Path(record.workspace).resolve() / PLAN_SNAPSHOT
        if path != frozen:
            with path.open("rb") as source:
                data = source.read(MAX_PLAN_BYTES + 1)
            if len(data) > MAX_PLAN_BYTES:
                raise ValueError("private plan exceeds byte budget")
            fd = os.open(frozen, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as target:
                target.write(data)
                target.flush()
                os.fsync(target.fileno())
            # Admission uses the frozen plan, including its actual entrant digest.
            copied = load_matrix_plan(frozen, plan.digest, verify_source=True)
            if copied != plan:
                raise ValueError("matrix plan changed during freeze")
            path = frozen
        args = [
            sys.executable, "-IB", "-X", "utf8", "-m",
            "marketworld.scenarios.economic_matrix_dispatch",
            "--plan", str(path), "--expected-plan-sha256", plan.digest,
            "dispatch", "--root", str(root), "--max-trials", str(len(selected)),
        ]
        for pair in pairs:
            args.extend(("--pair-id", pair))
        for strategy in strategies:
            args.extend(("--strategy", strategy))
        # Per-trial committed limits still apply inside dispatch. This separate
        # group guard also includes all retained prior trial workspaces and a
        # bounded final independent replay allowance.
        limits = ResourceLimits(
            rss_bytes=plan.settings["max_rss_mib"] * MIB,
            workspace_bytes=plan.settings["max_workspace_mib"] * MIB,
        )
        timeout = len(selected) * (plan.settings["max_wall_seconds"] + 300) + 60
        return WorkerSpec(command=tuple(args), timeout_seconds=timeout, limits=limits)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise WorkerError("committed matrix group inputs changed or are unavailable") from exc


def _progress_identity(record: RunRecord) -> tuple[Path, dict[str, Any], int]:
    """Bounded registry-only identity for frequent status polls."""
    config = record.config
    if config.get("kind") != ECONOMIC_MATRIX_KIND:
        raise ValueError("not a typed economic matrix group")
    selected, planned = config.get("selected_trial_ids"), config.get("planned_trials")
    digest, entrant_hash = config.get("plan_sha256"), config.get("entrant_sha256")
    history = config.get("history_mode")
    if (
        not isinstance(selected, list) or not 1 <= len(selected) <= MAX_DISPATCH_TRIALS
        or not all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", x)
                   for x in selected)
        or len(set(selected)) != len(selected)
        or type(planned) is not int or not len(selected) <= planned <= 1120
        or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
        or not isinstance(entrant_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", entrant_hash)
        or history not in ("reference", "continuous-v1")
    ):
        raise ValueError("invalid registered matrix progress identity")
    root = Path(record.workspace).resolve() / MATRIX_DIR
    if root.is_symlink() or root.resolve() != root:
        raise ValueError("matrix work directory escaped workspace")
    expected = {
        "dispatch_version": 1, "plan_sha256": digest, "history_mode": history,
        "entrant_sha256": entrant_hash, "selected_trial_ids": selected,
    }
    return root, expected, planned


def _check_root(root: Path, expected: dict[str, Any], *, active: bool = False) -> bool:
    from marketworld.scenarios.economic_matrix_dispatch import _read

    committed = root / "dispatch-commitment.json"
    if committed.is_symlink():
        raise ValueError("invalid matrix commitment path")
    if not committed.exists():
        return False
    try:
        content = _read(committed, 64 * 1024)
    except json.JSONDecodeError:
        if active:
            return False
        raise
    if content != expected:
        raise ValueError("matrix dispatch differs from registration")
    return True


def economic_matrix_progress(registry: RunRegistry, run_id: str) -> EconomicMatrixProgress:
    from marketworld.scenarios.economic_matrix_dispatch import _read

    record = registry.get(run_id)
    try:
        root, expected, planned = _progress_identity(record)
        selected = expected["selected_trial_ids"]
        admitted = _check_root(root, expected, active=not record.terminal)
        rows = []
        for trial_id in selected:
            slot = root / trial_id
            receipt_path = slot / "receipt.json"
            if slot.is_symlink() or receipt_path.is_symlink():
                raise ValueError("invalid receipt location")
            status = "pending" if not slot.exists() else "running"
            if record.terminal and not receipt_path.exists():
                status = "missing"
            if admitted and receipt_path.exists():
                try:
                    receipt = _read(receipt_path, 64 * 1024)
                except json.JSONDecodeError:
                    if not record.terminal:
                        rows.append({"trial_id": trial_id, "status": "publishing"})
                        continue
                    raise
                if receipt.get("trial_id") != trial_id or receipt.get("status") not in (
                    "scored", "unscored", "failed",
                ):
                    raise ValueError("invalid worker receipt")
                status = "reported_" + receipt["status"]
            rows.append({"trial_id": trial_id, "status": status})
        report = root / "public-aggregate.json"
        return EconomicMatrixProgress(
            run_id, record.state.value, expected["plan_sha256"], planned, len(selected),
            dict(Counter(row["status"] for row in rows)), rows,
            report.is_file() and not report.is_symlink(),
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise InvalidRequest("matrix progress unavailable or invalid") from exc


def evaluate_economic_matrix(registry: RunRegistry, run_ids: list[str]) -> dict[str, Any]:
    """Independently aggregate terminal disjoint groups; preserve missing coverage."""
    from marketworld.scenarios.economic_matrix_dispatch import _commitment, aggregate_matrix

    if not 1 <= len(run_ids) <= MAX_GROUPS or len(set(run_ids)) != len(run_ids):
        raise InvalidRequest("invalid explicit matrix groups")
    plan: MatrixPlan | None = None
    claimed: set[str] = set()
    roots: list[Path] = []
    unadmitted: list[str] = []
    try:
        for run_id in run_ids:
            record = registry.get(run_id)
            if record.state not in (RunState.COMPLETED, RunState.FAILED, RunState.CANCELLED):
                raise ValueError("matrix evaluation requires terminal groups")
            current, _, root, _, _, selected = _details(record, verify_source=False)
            if plan is None:
                plan = current
            elif plan.digest != current.digest:
                raise ValueError("matrix group commitments differ")
            if claimed.intersection(selected):
                raise ValueError("matrix groups overlap")
            claimed.update(selected)
            if _check_root(root, _commitment(current, selected)):
                roots.append(root)
            else:
                if record.state is RunState.COMPLETED:
                    raise ValueError("completed matrix group lacks dispatch commitment")
                unadmitted.append(run_id)
        assert plan is not None
        result = aggregate_matrix(plan, roots)
        result["operator_group_ids"] = run_ids
        result["registered_selected_trials"] = len(claimed)
        result["unadmitted_group_ids"] = unadmitted
        return result
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise InvalidRequest("matrix groups cannot be independently evaluated") from exc
