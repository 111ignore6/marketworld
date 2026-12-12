"""Read-only triage of downloaded million-action artifacts, without certification."""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from marketworld.benchmarks.v14_layout_million_certification import (
    FAILURE_SCHEMA,
    REPORT_SCHEMA,
    _projection_from_stages,
)


def diagnose(roots: Iterable[Path]) -> list[dict[str, Any]]:
    """Keep attempts separate and report original failures alongside current checks."""
    rows: dict[tuple[str, str, int], dict[str, Any]] = {}
    for root in roots:
        if not root.is_dir():
            raise ValueError(f"missing artifact directory: {root}")
        paths = sorted(root.rglob("v14-layout-million-*.json"))
        seen = False
        for path in paths:
            if path.name not in (
                "v14-layout-million-report.json",
                "v14-layout-million-failure.json",
            ):
                continue
            seen = True
            data = json.loads(path.read_bytes())
            failure = path.name.endswith("-failure.json")
            if data["schema"] != (FAILURE_SCHEMA if failure else REPORT_SCHEMA):
                raise ValueError(f"unsupported diagnostic input: {path}")
            request = data["request"]
            key = (
                str(data["certification_run_id"]),
                str(data["certification_run_attempt"]),
                int(request["repetition"]),
            )
            identity = {
                "run_id": key[0],
                "attempt": key[1],
                "source": data["certification_source_sha"],
                "request": request,
            }
            row = rows.setdefault(key, identity.copy())
            if any(row[k] != v for k, v in identity.items()):
                raise ValueError(f"inconsistent artifact identities for {key}")
            field = "failure_stage" if failure else "original_status"
            if field in row:
                raise ValueError(f"duplicate {field} for {key}")
            if failure:
                row[field] = data["stage"]
                continue
            row[field] = data["certification_status"]
            projection = _projection_from_stages(data)
            for label, obj in (("original", data), ("recomputed", projection)):
                row[label + "_failed_gates"] = sorted(
                    k for k, v in obj["gates"].items() if v is not True
                )
            row["stage_resources"] = {
                name: {
                    "rss_bytes": stage["peak_rss_bytes"],
                    "workspace_bytes": stage["sampled_workspace_peak_bytes"],
                }
                for name, stage in data["stages"].items()
            }
            row["measurements"] = {
                name: {
                    "bytes": arm["retained_file_family_bytes"],
                    "v8_bytes": data["stages"]["generate-v8"]["result"]["file_family_bytes"],
                    "actions_per_second": arm["write_actions_per_second"],
                    "recovery_seconds": arm["independent_recovery_seconds"],
                    "p95_ms": arm["group_commit_latency_ms"]["p95"],
                    "p99_ms": arm["group_commit_latency_ms"]["p99"],
                }
                for name, arm in projection["arms"].items()
            }
        if not seen:
            raise ValueError(f"no million reports or failures in {root}")
    return [rows[k] for k in sorted(rows)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", type=Path, nargs="+")
    print(
        json.dumps(
            {"diagnostic_only": True, "observations": diagnose(parser.parse_args().roots)},
            allow_nan=False,
            indent=2,
        )
    )
