"""Read-only operator view of a running or interrupted batch workspace."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.scenarios.batch import MAX_TRIALS, _validate_saved_trial
from marketworld.scenarios.batch_state import read_control


def inspect_batch(root: Path) -> dict[str, Any]:
    root = root.resolve(strict=True)
    identity = read_control(root / "batch-identity.json")
    descriptors = identity.get("trials")
    if (
        identity.get("catalog_version") != 1 or not isinstance(descriptors, list)
        or not 1 <= len(descriptors) <= MAX_TRIALS
    ):
        raise ValueError("invalid batch catalog")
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
    return {
        "catalog_version": 1,
        "plan_fingerprint": identity["plan_fingerprint"],
        "trial_count": len(descriptors), "counts": counts,
        "terminal_trials": len(descriptors) - counts["pending"]
        - counts["started_without_result"],
        "operator_lock_present": (root / ".operator-lock").is_dir(),
        "report_present": (root / "batch-report.json").is_file(),
        "trials": rows,
        "scope": "read-only operator status, not a consistent global snapshot or evidence audit",
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(inspect_batch(args.workdir), indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
