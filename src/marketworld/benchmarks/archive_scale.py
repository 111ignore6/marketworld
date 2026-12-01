"""Isolated full Storage Next archive/restore scale certification.

Only creates new synthetic workspaces. Never reclaims or overwrites evidence.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.benchmarks.profile import WORKLOADS, _rss_peak_bytes, run_profile
from marketworld.participants.service import RunManager
from marketworld.storage.archive_next import archive_next, restore_next
from marketworld.storage.sqlite import SQLiteStore

STAGES = ("generate", "archive", "restore", "verify")
CODECS = ("deflate", "zstd", "lz4")
SAMPLE_INTERVAL = 0.1


def workspace_bytes(root: Path) -> int:
    """Sample logical file lengths, including temporary SQLite and archive files."""
    size = 0
    for directory, _, files in os.walk(root):
        for name in files:
            path = Path(directory) / name
            try:
                size += path.stat().st_size
            except FileNotFoundError:
                # A staging file may be renamed or removed between walk/stat.
                continue
    return size


def _fingerprints(path: Path) -> dict[str, str]:
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        return {
            str(row["run_id"]): _state_fingerprint(
                manager.get_run(str(row["run_id"])).export_state(include_journal=False)
            )
            for row in store.list_runs()
        }
    finally:
        store.close()


def _worker(stage: str, root: Path, pairs: int, workload: str, codec: str) -> None:
    source = root / "source.sqlite3"
    archive = root / "source.mwn"
    started = time.perf_counter()
    result: dict[str, Any]
    if stage == "generate":
        result = run_profile(source, pairs, workload)
    elif stage == "archive":
        result = archive_next(source, archive, codec=codec)
    elif stage == "restore":
        result = restore_next(archive, root / "restored.sqlite3")
    elif stage == "verify":
        original = _fingerprints(source)
        restored = _fingerprints(root / "restored.sqlite3")
        if not original or original != restored:
            raise RuntimeError("independent restored state fingerprint mismatch")
        result = {"exact_state_match": True, "state_fingerprints": original}
    else:
        raise ValueError("invalid stage")
    print(json.dumps({
        "stage": stage,
        "worker_seconds": time.perf_counter() - started,
        "process_peak_rss_bytes": _rss_peak_bytes(),
        "result": result,
    }))


def _run_stage(
    stage: str, root: Path, pairs: int, workload: str, codec: str
) -> dict[str, Any]:
    before = workspace_bytes(root)
    peak = before
    samples = 0
    report_path = root / f"{stage}.json"
    command = [
        sys.executable, "-m", "marketworld.benchmarks.archive_scale",
        "--worker", stage, "--workdir", str(root), "--pairs", str(pairs),
        "--workload", workload, "--codec", codec,
    ]
    started = time.perf_counter()
    with report_path.open("x", encoding="utf-8") as output:
        process = subprocess.Popen(command, stdout=output)
        try:
            while process.poll() is None:
                peak = max(peak, workspace_bytes(root))
                samples += 1
                time.sleep(SAMPLE_INTERVAL)
            code = process.wait()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if code != 0:
        raise RuntimeError(f"{stage} failed with exit code {code}; workspace retained: {root}")
    after = workspace_bytes(root)
    peak = max(peak, after)
    result: dict[str, Any] = json.loads(report_path.read_text(encoding="utf-8"))
    if result["stage"] != stage:
        raise RuntimeError("unexpected stage report")
    result["subprocess_wall_seconds"] = time.perf_counter() - started
    result["workspace_bytes_before"] = before
    result["workspace_bytes_after"] = after
    result["sampled_workspace_peak_bytes"] = peak
    result["sampled_workspace_growth_bytes"] = peak - before
    result["disk_sample_count"] = samples
    return result


def run_scale(
    root: Path, pairs: int, workload: str = "matched", codec: str = "zstd"
) -> dict[str, Any]:
    if type(pairs) is not int or pairs <= 0:
        raise ValueError("pairs must be a positive integer")
    if workload not in WORKLOADS or codec not in CODECS:
        raise ValueError("unsupported workload or codec")
    root = root.expanduser().resolve()
    # Exclusive new workspace; existing sources, reports and sidecars are untouched.
    root.mkdir(parents=True, exist_ok=False)
    stages = {
        stage: _run_stage(stage, root, pairs, workload, codec)
        for stage in STAGES
    }
    source = stages["generate"]["result"]
    archived = stages["archive"]["result"]
    restored = stages["restore"]["result"]
    if (
        archived["verified"] is not True
        or restored["verified"] is not True
        or archived["source_retained"] is not True
        or archived["tables"] != restored["tables"]
        or archived["runs"] != restored["runs"]
        or stages["verify"]["result"]["exact_state_match"] is not True
    ):
        raise RuntimeError("full archive certification failed")
    source_bytes = (root / "source.sqlite3").stat().st_size
    archive_bytes = (root / "source.mwn").stat().st_size
    restored_bytes = (root / "restored.sqlite3").stat().st_size
    if archive_bytes != archived["archive_bytes"] or restored_bytes != restored["database_bytes"]:
        raise RuntimeError("reported file sizes differ from retained files")
    actions = source["workload"]["actions"]
    result = {
        "report_version": 1,
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "github_sha": os.environ.get("GITHUB_SHA"),
            "block_kernel": os.environ.get("MARKETWORLD_BLOCK_KERNEL", "python"),
        },
        "workload": source["workload"],
        "codec": codec,
        "verified": True,
        "exact_state_match": True,
        "source_database_bytes": source_bytes,
        "archive_bytes": archive_bytes,
        "restored_database_bytes": restored_bytes,
        "archive_bytes_per_action": archive_bytes / actions,
        "archive_to_source_ratio": archive_bytes / source_bytes,
        "two_archive_copies_bytes": 2 * archive_bytes,
        "sampled_workspace_peak_bytes": max(
            stage["sampled_workspace_peak_bytes"] for stage in stages.values()
        ),
        "stages": stages,
        "measurement_notes": [
            "Synthetic workload only; not a realistic market or online Storage Next writer.",
            "Archive creation includes its independent verified restore and row comparison.",
            "Standalone restore revalidates all six tables and semantic recovery.",
            "A separate verification stage compares compact state fingerprints including "
            "the full canonical accounting journal digest; not timed as archive or restore.",
            "Each stage has its own fresh process RSS high-water mark; Windows may report null.",
            "Disk peak is a sampled lower bound of logical workspace file lengths, not "
            "filesystem allocation or a hard quota; short-lived peaks may be missed.",
            "Workspace includes retained source, archive, restored database, stage reports "
            "and sampled staging files/sidecars; excludes dependencies and external temp paths.",
            "Two-copy bytes is arithmetic only; no second independent archive is created.",
            "Generation includes the existing in-memory and durable profile with tracing; "
            "do not interpret its wall time as archive throughput.",
            "All files retained for inspection. No reclaim or production migration.",
        ],
    }
    with (root / "report.json").open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True)
        output.write("\n")
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=50_000)
    parser.add_argument("--workload", choices=WORKLOADS, default="matched")
    parser.add_argument("--codec", choices=CODECS, default="zstd")
    parser.add_argument("--worker", choices=STAGES, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        _worker(args.worker, args.workdir, args.pairs, args.workload, args.codec)
    else:
        result = run_scale(args.workdir, args.pairs, args.workload, args.codec)
        print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
