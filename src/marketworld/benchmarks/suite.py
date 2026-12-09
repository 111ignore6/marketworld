"""Run the storage benchmark suite at a chosen scale and report per workload.

This is the product-sized version of the certification: the same stages, the same
measurements, a scale small enough to run on a laptop, and one report that a reader
can compare across workloads.
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path
from typing import Any

from marketworld.benchmarks.online_storage_certification import (
    _run_stage,
    _workload_totals,
)

SUITE_WORKLOADS = ("matched", "resting", "cancel")
STAGES = ("generate-v8", "online-v14", "verify-v14")


def run_suite(
    *,
    workloads: tuple[str, ...] = SUITE_WORKLOADS,
    pairs: int = 2_000,
    identifiers: str = "long",
    range_codec: str = "zstd-5",
    checkpoint_layout: str = "lab-reservation-history-v1",
    workspace: Path | None = None,
) -> dict[str, Any]:
    """Run every stage for every workload and collect the measurements."""
    if pairs <= 0:
        raise ValueError("pairs must be positive")
    if not workloads:
        raise ValueError("at least one workload is required")
    root = Path(workspace) if workspace is not None else Path(
        tempfile.mkdtemp(prefix="mw-suite-")
    )
    root.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    rows: list[dict[str, Any]] = []
    for workload in workloads:
        workdir = root / workload
        workdir.mkdir(parents=True, exist_ok=True)
        stages: dict[str, dict[str, Any]] = {}
        for stage in STAGES:
            stages[stage] = _run_stage(
                stage, workdir, pairs, identifiers,
                locator_fanout=8, range_codec=range_codec,
                workload=workload, checkpoint_layout=checkpoint_layout,
            )
        online_stage = stages["online-v14"]
        online = online_stage["result"]
        reference_family = stages["generate-v8"]["result"].get("file_family_bytes")
        verify = stages["verify-v14"]["result"]
        actions, fills = _workload_totals(pairs, workload)
        rows.append({
            "workload": workload,
            "durable_actions": actions,
            "fills": fills,
            "reference_peak_rss_bytes": stages["generate-v8"]["peak_rss_bytes"],
            "candidate_peak_rss_bytes": online_stage["peak_rss_bytes"],
            "verify_peak_rss_bytes": stages["verify-v14"]["peak_rss_bytes"],
            "file_family_reduction_percent": (
                100.0 * (reference_family - retained) / reference_family
                if reference_family and (retained := online.get("retained_file_family_bytes"))
                else None
            ),
            "retained_file_family_bytes": online.get("retained_file_family_bytes"),
            "write_actions_per_second": online.get("write_actions_per_second"),
            "checkpoint_skipped": online.get("checkpoint_skipped"),
            "verified": verify.get("verified"),
        })
    return {
        "schema": "marketworld-benchmark-suite-v1",
        "pairs": pairs,
        "identifiers": identifiers,
        "range_codec": range_codec,
        "checkpoint_layout": checkpoint_layout,
        "workspace": str(root),
        "seconds": time.perf_counter() - started,
        "rows": rows,
    }


def render(report: dict[str, Any]) -> str:
    header = (
        f"{'workload':10s} {'actions':>9s} {'fills':>7s} "
        f"{'ref MB':>8s} {'cand MB':>8s} {'verify MB':>9s} "
        f"{'family MB':>10s} {'reduction':>10s} {'actions/s':>10s} {'verified':>8s}"
    )
    lines = [header, "-" * len(header)]
    for row in report["rows"]:
        lines.append(
            f"{row['workload']:10s} {row['durable_actions']:9d} {row['fills']:7d} "
            f"{row['reference_peak_rss_bytes'] / 1e6:8.1f} "
            f"{row['candidate_peak_rss_bytes'] / 1e6:8.1f} "
            f"{row['verify_peak_rss_bytes'] / 1e6:9.1f} "
            f"{(row['retained_file_family_bytes'] or 0) / 1e6:10.1f} "
            f"{(row['file_family_reduction_percent'] or 0):9.1f}% "
            f"{(row['write_actions_per_second'] or 0):10.0f} "
            f"{str(row['verified']):>8s}"
        )
    lines.append("")
    lines.append(
        f"pairs={report['pairs']} identifiers={report['identifiers']} "
        f"codec={report['range_codec']} layout={report['checkpoint_layout']} "
        f"in {report['seconds']:.1f}s"
    )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marketworld-benchmark-suite",
        description="Run the storage benchmark suite and print one comparable table.",
    )
    parser.add_argument("--workloads", default=",".join(SUITE_WORKLOADS))
    parser.add_argument("--pairs", type=int, default=2_000)
    parser.add_argument("--identifiers", default="long", choices=("short", "long"))
    parser.add_argument("--range-codec", default="zstd-5")
    parser.add_argument("--checkpoint-layout", default="lab-reservation-history-v1")
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--output", default=None, help="write the JSON report here")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    workloads = tuple(item.strip() for item in arguments.workloads.split(",") if item.strip())
    report = run_suite(
        workloads=workloads,
        pairs=arguments.pairs,
        identifiers=arguments.identifiers,
        range_codec=arguments.range_codec,
        checkpoint_layout=arguments.checkpoint_layout,
        workspace=Path(arguments.workspace) if arguments.workspace else None,
    )
    if arguments.output:
        Path(arguments.output).write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8",
        )
    print(json.dumps(report, indent=2, sort_keys=True) if arguments.json else render(report))
    return 0 if all(row["verified"] for row in report["rows"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
