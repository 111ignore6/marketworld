"""Read-only operator view of a running or interrupted batch workspace."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.scenarios.batch import MAX_TRIALS, _validate_saved_trial
from marketworld.scenarios.batch_state import cancellation_requested, read_control


def inspect_batch(root: Path) -> dict[str, Any]:
    root = root.resolve(strict=True)
    identity = read_control(root / "batch-identity.json")
    descriptors = identity.get("trials")
    if (
        identity.get("catalog_version") != 1 or not isinstance(descriptors, list)
        or not 1 <= len(descriptors) <= MAX_TRIALS
    ):
        raise ValueError("invalid batch catalog")
    report_path = root / "batch-report.json"
    report = read_control(report_path) if report_path.is_file() else None
    if report is not None and report.get("report_version") != 1:
        raise ValueError("invalid batch report")
    rows = []
    counts = {
        "scored": 0, "unscored": 0, "failed": 0, "timeout": 0,
        "interrupted": 0, "started_without_result": 0, "pending": 0,
    }
    for number, descriptor in enumerate(descriptors, 1):
        if not isinstance(descriptor, dict) or descriptor.get("trial") != number:
            raise ValueError("invalid batch trial descriptor")
        trial_root = root / f"trial-{number:04d}"
        result = trial_root / "result.json"
        if result.is_file():
            row = read_control(result)
            _validate_saved_trial(row, descriptor, f"trial-{number:04d}/world")
            status = row["status"]
        elif trial_root.exists():
            status = "started_without_result"
        else:
            status = "pending"
        counts[status] += 1
        rows.append({
            "trial": number, "case_id": descriptor["case_id"],
            "entrant_id": descriptor["entrant_id"], "seed": descriptor["seed"],
            "status": status,
        })
    lock_present = (root / ".operator-lock").is_dir()
    cancel_requested = cancellation_requested(root)
    if lock_present:
        # A leftover lock after a hard kill is indistinguishable from a live
        # operator without a process lease; callers must inspect the workspace.
        status = "cancelling" if cancel_requested else "running"
    elif report is not None:
        saved_status = report.get("status")
        if saved_status is None:
            # Schema-v1 reports predate partial cancellation and represent a
            # completed matrix only when every descriptor has a result.
            status = "completed" if counts["pending"] == 0 else "interrupted"
        elif saved_status in ("completed", "cancelled"):
            status = saved_status
        else:
            raise ValueError("invalid batch report status")
        if report.get("planned_trial_count", len(descriptors)) != len(descriptors):
            raise ValueError("batch report plan count differs")
        if report.get("pending_trial_count", counts["pending"]) != counts["pending"]:
            raise ValueError("batch report pending count differs")
    elif counts["started_without_result"] or any(
        counts[key] for key in ("scored", "unscored", "failed", "timeout", "interrupted")
    ):
        status = "interrupted"
    else:
        status = "pending"
    return {
        "catalog_version": 1,
        "plan_fingerprint": identity["plan_fingerprint"],
        "status": status,
        "trial_count": len(descriptors), "counts": counts,
        "terminal_trials": len(descriptors) - counts["pending"]
        - counts["started_without_result"],
        "operator_lock_present": lock_present,
        "cancel_requested": cancel_requested,
        "report_present": report is not None,
        "resource_usage": report.get("resource_usage") if report is not None else None,
        "trials": rows,
        "scope": (
            "read-only operator status, not a consistent global snapshot or evidence audit; "
            "a lock may be stale after hard termination"
        ),
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(inspect_batch(args.workdir), indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
