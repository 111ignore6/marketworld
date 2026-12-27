"""Commit private seed splits before running trusted or externally isolated entrants."""

import argparse
import json
import secrets
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.scenarios.batch import BatchPlan, load_batch, prepare_catalog, run_batch
from marketworld.scenarios.batch_state import atomic_json
from marketworld.scenarios.reference import load_manifest


def prepare_holdout(template: BatchPlan, base: Path, private: Path) -> str:
    """Replace every public seed, preserving case sizes and paired entrant order."""
    excluded = {seed for case in template.cases for seed in case.seeds}
    excluded.update(load_manifest(base / case.manifest).seed for case in template.cases)
    data = template.model_dump(mode="json")
    for case in data["cases"]:
        for index in range(len(case["seeds"])):
            seed = secrets.randbits(256)
            while seed in excluded:
                seed = secrets.randbits(256)
            excluded.add(seed)
            case["seeds"][index] = seed
    plan = BatchPlan.model_validate_json(json.dumps(data))
    _, catalog = prepare_catalog(plan, base)
    private.mkdir(mode=0o700, parents=True, exist_ok=False)
    atomic_json(private / "plan.json", data)
    return str(catalog["plan_fingerprint"])


def run_holdout(private: Path, base: Path, commitment: str) -> dict[str, Any]:
    """Produce an allowlisted publication, retaining full evidence privately."""
    result = run_batch(
        load_batch(private / "plan.json"), base, private / "batch",
        expected_fingerprint=commitment,
    )
    if result["status"] != "completed" or result["pending_trial_count"]:
        raise ValueError("incomplete holdout cannot be published")
    groups = []
    aliases: dict[str, int] = {}
    for summary in result["summaries"]:
        case = aliases.setdefault(summary["case_id"], len(aliases) + 1)
        groups.append({
            "case": case, "entrant_id": summary["entrant_id"],
            "planned": summary["planned_trials"], "scored": summary["scored_trials"],
            "failed_including_timeouts": summary["failed_trials"],
            "unscored": summary["unscored_completed_trials"],
            "metrics": summary["metrics"],
        })
    publication = {
        "protocol": "marketworld-holdout-v1", "commitment": commitment,
        "timeouts": result["timeout_trials"], "groups": groups,
    }
    if "entrant_artifact_sha256" in result:
        publication["entrant_artifact_sha256"] = result["entrant_artifact_sha256"]
    return publication


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private", type=Path, required=True)
    parser.add_argument("--base", type=Path, required=True, help="template directory")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", type=Path, help="public batch template")
    mode.add_argument("--run", help="previously published SHA-256 commitment")
    args = parser.parse_args(argv)
    if args.prepare:
        print(prepare_holdout(load_batch(args.prepare), args.base, args.private))
        return
    publication = run_holdout(args.private, args.base, args.run)
    print(json.dumps(publication, allow_nan=False, indent=2))
    if any(group["scored"] != group["planned"] for group in publication["groups"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
