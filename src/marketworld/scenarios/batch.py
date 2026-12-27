"""Serial independent-world batch evaluation with explicit failure accounting."""

from __future__ import annotations

import argparse
import json
import math
import os
import stat
import statistics
import time
from collections.abc import Mapping, Sequence
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from marketworld.evaluation.comparison import compare_trials
from marketworld.evaluation.metrics import METRIC_DEFINITIONS
from marketworld.runs.checkpoint import (
    RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    checkpoint_compression_for_layout,
)
from marketworld.scenarios.batch_state import (
    acknowledge_batch_cancel,
    atomic_json,
    batch_lock,
    cancellation_requested,
    canonical,
    read_control,
    rebuild_journal,
    request_batch_cancel,
)
from marketworld.scenarios.information import InformationPlan, load_information
from marketworld.scenarios.manifest import (
    MAX_MANIFEST_BYTES,
    MAX_REFERENCE_ACTIONS,
    ScenarioManifest,
)
from marketworld.scenarios.process_decider import DecisionTimeout, ProcessDecider
from marketworld.scenarios.reference import load_manifest
from marketworld.scenarios.windows import (
    MAX_ACTIONS,
    PROTOCOL,
    PROTOCOL_V2,
    WindowEngine,
    replay_scores,
    run_windows,
)
from marketworld.storage.stage_profile import StageProfiler

MAX_TRIALS = 128
MAX_ARTIFACT_BYTES = 64 * 1024 * 1024
ID = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
Seed = Annotated[int, Field(ge=0, lt=2**256)]
EnvironmentName = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$"),
]
EnvironmentRevision = Annotated[
    str,
    Field(min_length=2, max_length=16, pattern=r"^v[0-9]+(?:\.[0-9]+){0,2}$"),
]
_RESERVED_ENVIRONMENT_NAMES = frozenset({
    "APPDATA", "COMSPEC", "HOME", "LANG", "LC_ALL", "LC_CTYPE",
    "LOCALAPPDATA", "PATH", "PATHEXT", "PYTHONHOME", "PYTHONIOENCODING",
    "PYTHONPATH", "PYTHONUTF8", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR",
    "TZ", "USERPROFILE", "WINDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME",
})


class BatchModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Case(BatchModel):
    case_id: ID
    manifest: Annotated[str, Field(min_length=1, max_length=4096)]
    seeds: Annotated[tuple[Seed, ...], Field(min_length=1, max_length=32)]
    information: Annotated[str, Field(min_length=1, max_length=4096)] | None = None

    @model_validator(mode="after")
    def unique_seeds(self) -> Case:
        if len(set(self.seeds)) != len(self.seeds):
            raise ValueError("duplicate scenario seed")
        return self


class EntrantArtifact(BatchModel):
    """Operator-declared non-secret local build input; not an execution sandbox."""

    path: Annotated[str, Field(min_length=1, max_length=4096)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class EntrantArtifactMismatch(ValueError):
    """An explicitly declared artifact is missing, changed or unreadable."""


class Entrant(BatchModel):
    entrant_id: ID
    command: Annotated[
        tuple[Annotated[str, Field(min_length=1, max_length=32768)], ...],
        Field(min_length=1, max_length=64),
    ]
    timeout_seconds: Annotated[float, Field(gt=0, le=3600)]
    environment_allowlist: Annotated[tuple[EnvironmentName, ...], Field(max_length=64)] = ()
    environment_revision: EnvironmentRevision | None = None
    artifacts: Annotated[tuple[EntrantArtifact, ...], Field(max_length=16)] = ()

    @model_validator(mode="after")
    def validate_environment_allowlist(self) -> Entrant:
        if len({artifact.path for artifact in self.artifacts}) != len(self.artifacts):
            raise ValueError("duplicate entrant artifact path")
        normalized = [
            name.casefold() if os.name == "nt" else name
            for name in self.environment_allowlist
        ]
        if len(set(normalized)) != len(normalized):
            raise ValueError("duplicate environment allowlist name")
        if any(
            name.upper().startswith("MARKETWORLD_")
            or name.upper() in _RESERVED_ENVIRONMENT_NAMES
            for name in self.environment_allowlist
        ):
            raise ValueError("reserved environment variables cannot be forwarded")
        if self.environment_allowlist and self.environment_revision is None:
            raise ValueError(
                "environment_revision is required when environment_allowlist is non-empty",
            )
        if not self.environment_allowlist and self.environment_revision is not None:
            raise ValueError(
                "environment_revision requires a non-empty environment_allowlist",
            )
        return self


class BatchPlan(BatchModel):
    schema_version: Literal[1, 2]
    storage_engine: WindowEngine = "v8"
    cases: Annotated[tuple[Case, ...], Field(min_length=1, max_length=32)]
    entrants: Annotated[tuple[Entrant, ...], Field(min_length=1, max_length=32)]

    @model_validator(mode="after")
    def validate_matrix(self) -> BatchPlan:
        if type(self.schema_version) is not int:
            raise ValueError("batch version must be an integer")
        if self.schema_version == 2 and "storage_engine" not in self.model_fields_set:
            # Resolve the version-specific default after strict JSON tuple validation.
            object.__setattr__(self, "storage_engine", "v14-lab")
        if self.schema_version == 2 and self.storage_engine != "v14-lab":
            raise ValueError("batch schema 2 requires the V14 Lab product engine")
        if len({case.case_id for case in self.cases}) != len(self.cases):
            raise ValueError("duplicate case ID")
        if len({entrant.entrant_id for entrant in self.entrants}) != len(self.entrants):
            raise ValueError("duplicate entrant ID")
        if len({entrant.timeout_seconds for entrant in self.entrants}) != 1:
            raise ValueError("entrants must share the same decision timeout budget")
        if len(self.entrants) * sum(len(case.seeds) for case in self.cases) > MAX_TRIALS:
            raise ValueError("batch trial budget exceeded")
        return self


def load_batch(path: Path) -> BatchPlan:
    with path.open("rb") as stream:
        raw = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError("batch configuration exceeds input budget")
    return BatchPlan.model_validate_json(raw)


def verify_entrant_artifacts(entrant: Entrant, base: Path) -> None:
    """Check bounded file bytes before admission/launch and before awarding a score.

    This does not attest undeclared dependencies, process behavior, or transient
    changes between checks. Only operator-trusted, non-secret files are valid.
    """
    visited: set[Path] = set()
    for artifact in entrant.artifacts:
        try:
            path = (base / artifact.path).resolve(strict=True)
            if path in visited:
                raise EntrantArtifactMismatch("duplicate resolved entrant artifact")
            visited.add(path)
            if not stat.S_ISREG(path.stat().st_mode):
                raise EntrantArtifactMismatch("entrant artifact is not a regular file")
            digest = sha256()
            total = 0
            with path.open("rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise EntrantArtifactMismatch("entrant artifact is not a regular file")
                while chunk := stream.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_ARTIFACT_BYTES:
                        raise EntrantArtifactMismatch("entrant artifact exceeds byte budget")
                    digest.update(chunk)
            if digest.hexdigest() != artifact.sha256:
                raise EntrantArtifactMismatch("entrant artifact SHA-256 differs")
        except OSError as exc:
            raise EntrantArtifactMismatch("entrant artifact is missing or unreadable") from exc


def _allowlisted_environment(entrant: Entrant) -> dict[str, str]:
    """Resolve only explicitly requested host variables; never serialize values."""
    source = os.environ
    casefolded = (
        {name.casefold(): value for name, value in source.items()}
        if os.name == "nt" else {}
    )
    result: dict[str, str] = {}
    for name in entrant.environment_allowlist:
        value = source.get(name)
        if value is None and os.name == "nt":
            value = casefolded.get(name.casefold())
        if value is None:
            raise ValueError(f"allowlisted entrant environment variable is unset: {name}")
        result[name] = value
    return result


def _agent_environment(
    agent_root: Path,
    allowlisted: Mapping[str, str],
) -> dict[str, str]:
    """Build a small per-trial environment without inheriting operator secrets."""
    home = agent_root / ".home"
    temporary = agent_root / ".tmp"
    config = home / ".config"
    cache = home / ".cache"
    appdata = home / "AppData" / "Roaming"
    local_appdata = home / "AppData" / "Local"
    for directory in (home, temporary, config, cache, appdata, local_appdata):
        directory.mkdir(parents=True, exist_ok=True)

    environment = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(home),
        "TMPDIR": str(temporary),
        "TEMP": str(temporary),
        "TMP": str(temporary),
        "XDG_CONFIG_HOME": str(config),
        "XDG_CACHE_HOME": str(cache),
        "PYTHONIOENCODING": "utf-8",
    }
    if os.name == "nt":
        environment.update({
            "USERPROFILE": str(home),
            "APPDATA": str(appdata),
            "LOCALAPPDATA": str(local_appdata),
        })
        for name in ("SystemRoot", "WINDIR", "COMSPEC", "PATHEXT"):
            value = os.environ.get(name)
            if value is not None:
                environment[name] = value
    else:
        for name in ("LANG", "LC_ALL", "LC_CTYPE", "TZ"):
            value = os.environ.get(name)
            if value is not None:
                environment[name] = value
    environment.update(allowlisted)
    return environment


def summarize_trials(trials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Independent per-case/per-entrant statistics; no cross-metric score or ranking."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for trial in trials:
        groups.setdefault((trial["case_id"], trial["entrant_id"]), []).append(trial)
    summaries = []
    for (case_id, entrant_id), rows in groups.items():
        scored = [row for row in rows if row["status"] == "scored"]
        metrics = {}
        for definition in METRIC_DEFINITIONS:
            values = [float(row["metrics"][definition.metric_id]) for row in scored]
            metrics[definition.metric_id] = {
                "direction": definition.direction,
                "n": len(values),
                "mean": statistics.fmean(values) if values else None,
                "median": statistics.median(values) if values else None,
                "min": min(values) if values else None,
                "max": max(values) if values else None,
                "sample_stddev": statistics.stdev(values) if len(values) >= 2 else None,
            }
        summaries.append({
            "case_id": case_id, "entrant_id": entrant_id,
            "planned_trials": len(rows), "scored_trials": len(scored),
            "failed_trials": sum(
                row["status"] in ("failed", "timeout", "interrupted") for row in rows
            ),
            "unscored_completed_trials": sum(row["status"] == "unscored" for row in rows),
            "metrics": metrics,
        })
    return summaries


def _validate_saved_trial(
    row: dict[str, Any], descriptor: dict[str, Any], world: str,
) -> None:
    if any(row.get(key) != value for key, value in descriptor.items()):
        raise ValueError("saved trial identity differs")
    if row.get("world_directory") != world:
        raise ValueError("saved trial directory differs")
    if row.get("status") not in ("scored", "unscored", "failed", "timeout", "interrupted"):
        raise ValueError("invalid saved trial status")
    wall = row.get("wall_seconds")
    if row["status"] == "interrupted":
        if wall is not None:
            raise ValueError("interrupted elapsed time must be unknown")
    elif (
        not isinstance(wall, (int, float)) or isinstance(wall, bool)
        or not math.isfinite(wall) or wall < 0
    ):
        raise ValueError("invalid saved trial elapsed time")
    metrics = row.get("metrics")
    if row["status"] == "scored":
        if (
            row.get("recovery_verified") is not True or not isinstance(metrics, dict)
            or metrics.get("metric_version") != "marketworld-equity-v1"
        ):
            raise ValueError("saved scored trial lacks verified metrics")
        for metric in METRIC_DEFINITIONS:
            value = metrics.get(metric.metric_id)
            if (
                not isinstance(value, (int, float)) or isinstance(value, bool)
                or not math.isfinite(value)
            ):
                raise ValueError("invalid saved metric")
    elif metrics is not None:
        raise ValueError("unscored trial cannot have metrics")
    resources = row.get("resource_usage")
    if resources is not None:
        if not isinstance(resources, dict):
            raise ValueError("invalid saved trial resource usage")
        interval = resources.get("sampling_interval_seconds")
        sample_count = resources.get("sample_count")
        peak_rss = resources.get("sampled_peak_process_rss_bytes")
        peak_workspace = resources.get("sampled_peak_workspace_bytes")
        if (
            resources.get("resource_version") != 1
            or resources.get("agent_child_process_included") is not False
            or resources.get("workspace_scope") != "all files under the batch root"
            or not isinstance(interval, (int, float)) or isinstance(interval, bool)
            or not math.isfinite(interval) or interval <= 0
            or not isinstance(sample_count, int) or isinstance(sample_count, bool)
            or sample_count < 1
            or (
                peak_rss is not None
                and (
                    not isinstance(peak_rss, int) or isinstance(peak_rss, bool)
                    or peak_rss < 0
                )
            )
            or not isinstance(peak_workspace, int) or isinstance(peak_workspace, bool)
            or peak_workspace < 0
        ):
            raise ValueError("invalid saved trial resource usage")


def prepare_catalog(
    plan: BatchPlan, base: Path,
) -> tuple[list[tuple[Case, int, ScenarioManifest, InformationPlan | None]], dict[str, Any]]:
    """Resolve and fingerprint the same inputs used for execution."""
    if plan.storage_engine == "v14-lab":
        checkpoint_compression_for_layout(RESERVATION_HISTORY_CHECKPOINT_COMPRESSION)
    for entrant in plan.entrants:
        verify_entrant_artifacts(entrant, base)
    prepared: list[tuple[Case, int, ScenarioManifest, InformationPlan | None]] = []
    for case in plan.cases:
        manifest = load_manifest((base / case.manifest).resolve(strict=True))
        if manifest.rounds * (MAX_ACTIONS + 4 * len(manifest.instruments)) > MAX_REFERENCE_ACTIONS:
            raise ValueError("scenario exceeds decision-window action budget")
        information = (
            load_information((base / case.information).resolve(strict=True))
            if case.information is not None else None
        )
        if information is not None:
            information.validate_for(manifest)
        for seed in case.seeds:
            data = manifest.model_dump(mode="json")
            data["seed"] = seed
            prepared.append((
                case, seed, ScenarioManifest.model_validate_json(json.dumps(data)), information,
            ))
    # Commit a fingerprint of the exact plan, canonical seeded manifests and
    # information schedules, without persisting command arguments or credentials.
    descriptors: list[dict[str, Any]] = []
    for case, seed, manifest, information in prepared:
        for entrant in plan.entrants:
            descriptor = {
                "trial": len(descriptors) + 1,
                "decision_protocol": PROTOCOL_V2 if information is not None else PROTOCOL,
                "case_id": case.case_id, "scenario_id": manifest.scenario_id,
                "seed": seed, "entrant_id": entrant.entrant_id,
                "timeout_seconds_per_window": entrant.timeout_seconds,
                "manifest_sha256": sha256(canonical(
                    manifest.model_dump(mode="json"),
                ).encode("utf-8")).hexdigest(),
                "information_sha256": sha256(
                    information.canonical().encode("utf-8"),
                ).hexdigest() if information is not None else None,
            }
            if plan.storage_engine != "v8":
                descriptor["storage_engine"] = plan.storage_engine
            if entrant.artifacts:
                descriptor["entrant_artifact_sha256"] = [
                    artifact.sha256 for artifact in entrant.artifacts
                ]
            descriptors.append(descriptor)
    plan_identity = plan.model_dump(mode="json")
    if plan.storage_engine == "v8":
        plan_identity.pop("storage_engine")
    # Normalize omitted environment settings within this protocol revision.
    for entrant_identity in plan_identity["entrants"]:
        if not entrant_identity.get("environment_allowlist"):
            entrant_identity.pop("environment_allowlist", None)
            entrant_identity.pop("environment_revision", None)
        if not entrant_identity.get("artifacts"):
            entrant_identity.pop("artifacts", None)
    identity = {
        "catalog_version": 1,
        "plan_fingerprint": sha256(canonical({
            "plan": plan_identity, "trials": descriptors,
        }).encode("utf-8")).hexdigest(),
        "trials": descriptors,
    }
    return prepared, identity


def run_batch(
    plan: BatchPlan, base: Path, root: Path, *, resume: bool = False,
    expected_fingerprint: str | None = None,
) -> dict[str, Any]:
    """Run independent trials with explicit restart boundaries and no silent retry.

    Each command must be operator-trusted or separately OS-sandboxed.
    No secret values or command arguments are copied to public reports.
    """
    plan = BatchPlan.model_validate_json(plan.model_dump_json())
    entrant_environments = {
        entrant.entrant_id: _allowlisted_environment(entrant)
        for entrant in plan.entrants
    }
    prepared, identity = prepare_catalog(plan, base)
    if expected_fingerprint is not None and identity["plan_fingerprint"] != expected_fingerprint:
        raise ValueError("batch differs from the published commitment")
    descriptors = identity["trials"]
    root = root.expanduser().resolve()
    trials: list[dict[str, Any]] = []
    started = time.perf_counter()
    with batch_lock(root, resume=resume):
        catalog = root / "batch-identity.json"
        if resume:
            if read_control(catalog) != identity:
                raise ValueError("batch plan or scenario fingerprint differs")
            # Continuing after cancellation is an explicit operator choice.
            # Keep the old signal in history instead of deleting it.
            acknowledge_batch_cancel(root)
        else:
            atomic_json(catalog, identity)
        cancelled = False
        number = 0
        for _case, _seed, manifest, information in prepared:
            if cancelled:
                break
            for entrant in plan.entrants:
                number += 1
                descriptor = descriptors[number - 1]
                trial_root = root / f"trial-{number:04d}"
                row: dict[str, Any] = {
                    **descriptor, "world_directory": f"trial-{number:04d}/world",
                    "metrics": None,
                }
                result_path = trial_root / "result.json"
                if result_path.is_file():
                    completed = read_control(result_path)
                    _validate_saved_trial(completed, descriptor, row["world_directory"])
                    if completed["status"] in ("scored", "unscored"):
                        world = trial_root / "world"
                        saved_report = read_control(world / "report.json")
                        if (
                            not (world / "market.sqlite3").is_file()
                            or saved_report.get("protocol") != descriptor["decision_protocol"]
                            or saved_report.get("state_fingerprint") != completed.get(
                                "state_fingerprint"
                            )
                            or saved_report.get("independent_metrics") != completed["metrics"]
                            or saved_report.get("manifest_sha256") != descriptor["manifest_sha256"]
                            or saved_report.get("information_sha256") != descriptor[
                                "information_sha256"
                            ]
                            or saved_report.get("storage_engine", "v8") != plan.storage_engine
                            or saved_report.get("recovery_verified") is not True
                        ):
                            raise ValueError("saved world report differs from trial record")
                        state, metrics, error = replay_scores(
                            world / "market.sqlite3", manifest, storage_engine=plan.storage_engine,
                        )
                        if (
                            state != completed["state_fingerprint"]
                            or canonical(metrics) != canonical(completed["metrics"])
                            or error != completed.get("evaluation_error")
                        ):
                            raise ValueError("saved scores differ from database replay")
                    trials.append(completed)
                    continue
                if trial_root.exists():
                    # A prior trial started but never published a terminal record.
                    # Retain its evidence and count interruption, never rerun it.
                    row.update({
                        "status": "interrupted", "error_type": "InterruptedTrial",
                        "wall_seconds": None,
                    })
                    atomic_json(result_path, row)
                    trials.append(row)
                    rebuild_journal(root, trials)
                    continue
                # Reconcile every already-published result and interrupted
                # trial before honoring cancellation, so the partial report
                # always includes known terminal state.
                if cancellation_requested(root):
                    cancelled = True
                    break
                trial_root.mkdir()
                agent_root = trial_root / "agent"
                agent_root.mkdir()
                trial_started = time.perf_counter()
                profiler = StageProfiler(root, sample_interval_seconds=0.5)
                with profiler:
                    with profiler.measure("trial"):
                        try:
                            verify_entrant_artifacts(entrant, base)
                            with ProcessDecider(
                                entrant.command,
                                agent_root,
                                entrant.timeout_seconds,
                                env=_agent_environment(
                                    agent_root, entrant_environments[entrant.entrant_id],
                                ),
                            ) as decide:
                                report = run_windows(
                                    manifest, trial_root / "world", decide,
                                    information=information,
                                    **({"storage_engine": plan.storage_engine}
                                       if plan.storage_engine != "v8" else {}),
                                )
                            verify_entrant_artifacts(entrant, base)
                            row.update({
                                "status": (
                                    "scored" if report["independent_metrics"] else "unscored"
                                ),
                                "metrics": report["independent_metrics"],
                                "evaluation_error": report["evaluation_error"],
                                "manifest_sha256": report["manifest_sha256"],
                                "decision_protocol": report["protocol"],
                                "information_sha256": report.get("information_sha256"),
                                "state_fingerprint": report["state_fingerprint"],
                                "recovery_verified": report["recovery_verified"],
                                "entrant_actions": report["entrant_actions"],
                                "entrant_accepted": report["entrant_accepted"],
                                "database_bytes": report["database_bytes"],
                            })
                        except DecisionTimeout:
                            row.update({
                                "status": "timeout", "error_type": "DecisionTimeout",
                            })
                        except Exception as exc:
                            # Never publish arbitrary exception messages from external code.
                            # Failed trials stay in the denominator and receive no score.
                            row.update({"status": "failed", "error_type": type(exc).__name__})
                profiled_trial = profiler.report().get("trial")
                if profiled_trial is not None:
                    row["resource_usage"] = {
                        "resource_version": 1,
                        "sampling_interval_seconds": 0.5,
                        "sample_count": profiled_trial["resource_samples"],
                        "sampled_peak_process_rss_bytes": (
                            profiled_trial["sampled_peak_rss_bytes"]
                        ),
                        "sampled_peak_workspace_bytes": (
                            profiled_trial["sampled_peak_workspace_bytes"]
                        ),
                        "agent_child_process_included": False,
                        "workspace_scope": "all files under the batch root",
                    }
                row["wall_seconds"] = time.perf_counter() - trial_started
                _validate_saved_trial(row, descriptor, row["world_directory"])
                atomic_json(result_path, row)
                trials.append(row)
                rebuild_journal(root, trials)
                if cancellation_requested(root):
                    cancelled = True
                    break
        rebuild_journal(root, trials)
        pending_trial_count = len(descriptors) - len(trials)
        if pending_trial_count == 0:
            # A request arriving after the final trial cannot undo completion.
            cancelled = False
        resource_rows = [
            row["resource_usage"] for row in trials
            if isinstance(row.get("resource_usage"), dict)
        ]
        rss_values = [
            row["sampled_peak_process_rss_bytes"] for row in resource_rows
            if isinstance(row.get("sampled_peak_process_rss_bytes"), int)
            and not isinstance(row.get("sampled_peak_process_rss_bytes"), bool)
        ]
        workspace_values = [
            row["sampled_peak_workspace_bytes"] for row in resource_rows
        ]
        result = {
            "report_version": 1, "protocol": "marketworld-independent-batch-v1",
            "status": "cancelled" if cancelled else "completed",
            "planned_trial_count": len(descriptors),
            "trial_count": len(trials),
            "pending_trial_count": pending_trial_count,
            "scored_trials": sum(row["status"] == "scored" for row in trials),
            "timeout_trials": sum(row["status"] == "timeout" for row in trials),
            "failed_trials": sum(row["status"] in ("failed", "interrupted") for row in trials),
            "interrupted_trials": sum(row["status"] == "interrupted" for row in trials),
            "unscored_trials": sum(row["status"] == "unscored" for row in trials),
            "wall_seconds_this_invocation": time.perf_counter() - started,
            "known_trial_wall_seconds": sum(
                row["wall_seconds"] for row in trials if row["wall_seconds"] is not None
            ),
            "wall_seconds": sum(
                row["wall_seconds"] for row in trials if row["wall_seconds"] is not None
            ),
            "plan_fingerprint": identity["plan_fingerprint"],
            "entrant_environment_revisions": {
                entrant.entrant_id: entrant.environment_revision
                for entrant in plan.entrants
                if entrant.environment_revision is not None
            },
            "resource_usage": {
                "measured_trials": len(resource_rows),
                "sample_interval_seconds": 0.5,
                "sampled_peak_process_rss_bytes": max(rss_values) if rss_values else None,
                "sampled_peak_workspace_bytes": (
                    max(workspace_values) if workspace_values else None
                ),
                "process_metric": "OS-reported process RSS/working set; semantics vary by OS",
                "workspace_metric": "sampled sum of file lengths under the batch root",
                "agent_child_process_included": False,
            },
            "trials": trials, "summaries": summarize_trials(trials),
            "case_comparisons": compare_trials(trials),
            "notes": [
                "Serial case/seed/entrant order; fresh agent process and world per trial.",
                "Identical starting assets, declared scenario and seed per case; "
                "entrant actions can change endogenous market state.",
                "Interrupted trials are terminal failures; no silent retries. Aggregate "
                "statistics describe only scored trials and report their count.",
                "Independent case rankings require a fully scored cohort; no composite, "
                "cross-case pooling or significance claims.",
                "Per-window deadline covers process pipe exchange, not a total experiment quota.",
                "Child processes receive a minimal OS environment and only explicitly "
                "allowlisted host variables; values are not written to reports.",
                "Cancellation is cooperative at trial boundaries; an in-flight trial is "
                "allowed to finish. Explicit --resume acknowledges and archives the current "
                "cancel signal.",
                "Resource samples cover the batch coordinator process and all workspace "
                "files; entrant child-process RSS is excluded. Process RSS/working-set "
                "semantics vary by OS, samples are taken every 500 ms, and values are not "
                "hard peaks or resource quotas.",
                "Filesystem/network isolation, process-tree and resource quotas, and privacy "
                "of seed/config/evidence remain operator responsibilities; subprocess is "
                "not a sandbox.",
            ],
        }
        declared_artifacts = {
            entrant.entrant_id: [artifact.sha256 for artifact in entrant.artifacts]
            for entrant in plan.entrants if entrant.artifacts
        }
        if declared_artifacts:
            result["entrant_artifact_sha256"] = declared_artifacts
            result["notes"].append(
                "Declared local artifact files were checked before admission, before execution "
                "and before scoring. Undeclared dependencies and transient mutations are not "
                "attested. Artifact paths are private."
            )
        atomic_json(root / "batch-report.json", result)
        if pending_trial_count == 0:
            # Publish completion first so a concurrent canceller can distinguish
            # an already-finished batch from an active one. Preserve the signal.
            acknowledge_batch_cancel(root)
        return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--expected-fingerprint", help="previously committed batch identity")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--resume", action="store_true")
    mode.add_argument(
        "--cancel", action="store_true",
        help="request a cooperative stop after the current trial boundary",
    )
    args = parser.parse_args(argv)
    if args.cancel:
        cancel_result = request_batch_cancel(args.workdir)
        print(json.dumps(cancel_result, indent=2, sort_keys=True))
        return
    if args.plan is None:
        parser.error("--plan is required unless --cancel is used")
    plan_path = args.plan.resolve(strict=True)
    result = run_batch(
        load_batch(plan_path), plan_path.parent, args.workdir, resume=args.resume,
        expected_fingerprint=args.expected_fingerprint,
    )
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    if result["status"] == "cancelled":
        raise SystemExit(130)
    if result["failed_trials"] or result["timeout_trials"] or result["unscored_trials"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
