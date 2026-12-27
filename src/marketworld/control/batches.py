"""Register and supervise trusted independent batch runs through the control plane."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from marketworld.control.registry import InvalidRequest, RunRecord, RunRegistry, RunState
from marketworld.control.resources import ResourceLimits
from marketworld.control.worker import WorkerError, WorkerSpec
from marketworld.scenarios.batch import (
    MAX_TRIALS,
    _allowlisted_environment,
    load_batch,
    prepare_catalog,
)
from marketworld.scenarios.batch_status import inspect_batch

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
    return registry.create(request_id=request_id, label=label, config={
        "kind": BATCH_KIND,
        "plan_path": str(path),
        "plan_fingerprint": identity["plan_fingerprint"],
        "planned_trials": len(identity["trials"]),
    })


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
        if identity["plan_fingerprint"] != fingerprint or len(identity["trials"]) != count:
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
