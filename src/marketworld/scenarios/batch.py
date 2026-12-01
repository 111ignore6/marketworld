"""Serial independent-world batch evaluation with explicit failure accounting."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from marketworld.evaluation.metrics import METRIC_DEFINITIONS
from marketworld.scenarios.information import InformationPlan, load_information
from marketworld.scenarios.manifest import (
    MAX_MANIFEST_BYTES,
    MAX_REFERENCE_ACTIONS,
    ScenarioManifest,
)
from marketworld.scenarios.process_decider import DecisionTimeout, ProcessDecider
from marketworld.scenarios.reference import load_manifest
from marketworld.scenarios.windows import MAX_ACTIONS, run_windows

MAX_TRIALS = 128
ID = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
Seed = Annotated[int, Field(ge=0, lt=2**256)]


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


class Entrant(BatchModel):
    entrant_id: ID
    command: Annotated[
        tuple[Annotated[str, Field(min_length=1, max_length=32768)], ...],
        Field(min_length=1, max_length=64),
    ]
    timeout_seconds: Annotated[float, Field(gt=0, le=3600)]


class BatchPlan(BatchModel):
    schema_version: Literal[1]
    cases: Annotated[tuple[Case, ...], Field(min_length=1, max_length=32)]
    entrants: Annotated[tuple[Entrant, ...], Field(min_length=1, max_length=32)]

    @model_validator(mode="after")
    def validate_matrix(self) -> BatchPlan:
        if type(self.schema_version) is not int:
            raise ValueError("batch version must be an integer")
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
            "failed_trials": sum(row["status"] in ("failed", "timeout") for row in rows),
            "unscored_completed_trials": sum(row["status"] == "unscored" for row in rows),
            "metrics": metrics,
        })
    return summaries


def run_batch(plan: BatchPlan, base: Path, root: Path) -> dict[str, Any]:
    """Run each case/seed/entrant exactly once in an isolated new world.

    Each command must be operator-trusted or separately OS-sandboxed.
    No secret values or command arguments are copied to public reports.
    """
    plan = BatchPlan.model_validate_json(plan.model_dump_json())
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
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    trials: list[dict[str, Any]] = []
    started = time.perf_counter()
    with (root / "trials.jsonl").open("x", encoding="utf-8") as journal:
        for case, seed, manifest, information in prepared:
            for entrant in plan.entrants:
                number = len(trials) + 1
                trial_root = root / f"trial-{number:04d}"
                trial_root.mkdir()
                agent_root = trial_root / "agent"
                agent_root.mkdir()
                row: dict[str, Any] = {
                    "trial": number, "case_id": case.case_id,
                    "scenario_id": manifest.scenario_id, "seed": seed,
                    "entrant_id": entrant.entrant_id,
                    "timeout_seconds_per_window": entrant.timeout_seconds,
                    "world_directory": f"trial-{number:04d}/world",
                    "metrics": None,
                }
                trial_started = time.perf_counter()
                try:
                    with ProcessDecider(
                        entrant.command, agent_root, entrant.timeout_seconds,
                    ) as decide:
                        report = run_windows(
                            manifest, trial_root / "world", decide, information=information,
                        )
                    row.update({
                        "status": "scored" if report["independent_metrics"] else "unscored",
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
                    row.update({"status": "timeout", "error_type": "DecisionTimeout"})
                except Exception as exc:
                    # Never publish arbitrary exception messages from external code.
                    # Failed trials stay in the denominator and receive no score.
                    row.update({"status": "failed", "error_type": type(exc).__name__})
                row["wall_seconds"] = time.perf_counter() - trial_started
                trials.append(row)
                journal.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")
                journal.flush()
    result = {
        "report_version": 1, "protocol": "marketworld-independent-batch-v1",
        "trial_count": len(trials),
        "scored_trials": sum(row["status"] == "scored" for row in trials),
        "timeout_trials": sum(row["status"] == "timeout" for row in trials),
        "failed_trials": sum(row["status"] == "failed" for row in trials),
        "unscored_trials": sum(row["status"] == "unscored" for row in trials),
        "wall_seconds": time.perf_counter() - started,
        "trials": trials, "summaries": summarize_trials(trials),
        "notes": [
            "Serial case/seed/entrant order; fresh agent process and world per trial.",
            "Identical starting assets, declared scenario and seed per case; "
            "entrant actions can change endogenous market state.",
            "No retries, omitted failures or synthetic failure metrics; aggregate "
            "statistics describe only scored trials and report their count.",
            "No composite score, cross-case pooling, leaderboard rank or significance claims.",
            "Per-window deadline covers process pipe exchange, not a total experiment quota.",
            "OS isolation, resource quotas, privacy of seed/config/evidence and external "
            "model access are operator responsibilities; subprocess is not a sandbox.",
        ],
    }
    with (root / "batch-report.json").open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    args = parser.parse_args(argv)
    plan_path = args.plan.resolve(strict=True)
    result = run_batch(load_batch(plan_path), plan_path.parent, args.workdir)
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    if result["failed_trials"] or result["timeout_trials"] or result["unscored_trials"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
