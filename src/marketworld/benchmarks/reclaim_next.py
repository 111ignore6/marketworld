"""Measure the complete terminal-run archive/reclaim lifecycle on synthetic data."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.benchmarks.profile import WORKLOADS, run_profile, sqlite_file_sizes
from marketworld.participants.service import RunManager
from marketworld.storage.archive import reclaim_run
from marketworld.storage.archive_next import archive_next, restore_next
from marketworld.storage.sqlite import SQLiteStore

RUN_ID = "profile-persisted"


def run_reclaim_profile(
    root: Path, pairs: int, workload: str = "multi", codec: str = "zstd",
) -> dict[str, Any]:
    if type(pairs) is not int or pairs <= 0 or workload not in WORKLOADS:
        raise ValueError("invalid synthetic workload")
    if codec not in {"deflate", "zstd", "lz4"}:
        raise ValueError("invalid codec")
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    source = root / "source.sqlite3"
    archive = root / "run.mwn"
    backup = root / "backup.mwn"
    restored = root / "restored.sqlite3"
    generated = run_profile(source, pairs, workload)
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.advance_run(RUN_ID, 10)
        original = _state_fingerprint(manager.get_run(RUN_ID).export_state(
            include_journal=False
        ))
    finally:
        store.close()
    before = sqlite_file_sizes(source)
    started = time.perf_counter()
    created = archive_next(source, archive, codec=codec, run_id=RUN_ID)
    archive_seconds = time.perf_counter() - started
    started = time.perf_counter()
    with archive.open("rb") as reader, backup.open("xb") as writer:
        shutil.copyfileobj(reader, writer, length=1024 * 1024)
        writer.flush()
        os.fsync(writer.fileno())
    copy_seconds = time.perf_counter() - started
    started = time.perf_counter()
    preview = reclaim_run(source, archive, backup, RUN_ID, archive_format="next")
    preview_seconds = time.perf_counter() - started
    if preview["applied"] is not False:
        raise RuntimeError("preview unexpectedly applied reclamation")
    started = time.perf_counter()
    applied = reclaim_run(
        source, archive, backup, RUN_ID, archive_format="next",
        apply=True, confirm_run_id=RUN_ID,
    )
    apply_seconds = time.perf_counter() - started
    if applied["applied"] is not True or applied["verified_rows"] != preview["verified_rows"]:
        raise RuntimeError("reclaim result does not match preview")
    after_apply = sqlite_file_sizes(source)
    store = SQLiteStore(source)
    started = time.perf_counter()
    try:
        if store.list_runs():
            raise RuntimeError("synthetic run was not reclaimed")
        with store.transaction() as db:
            directory = db.execute(
                "SELECT run_id, archive_sha256 FROM archived_runs"
            ).fetchall()
            if len(directory) != 1 or tuple(directory[0]) != (
                RUN_ID, applied["archive_sha256"],
            ):
                raise RuntimeError("reclaimed archive directory is incorrect")
            for table in ("participants", "timeline", "action_trades", "checkpoints"):
                if db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] != 0:
                    raise RuntimeError(f"reclaimed records remain in {table}")
        store.optimize()
    finally:
        store.close()
    optimize_seconds = time.perf_counter() - started
    after_optimize = sqlite_file_sizes(source)
    started = time.perf_counter()
    recovered = restore_next(backup, restored)
    restore_seconds = time.perf_counter() - started
    store = SQLiteStore(restored)
    try:
        state = _state_fingerprint(RunManager(store).get_run(RUN_ID).export_state(
            include_journal=False
        ))
    finally:
        store.close()
    if state != original or recovered["verified"] is not True:
        raise RuntimeError("backup restoration changed synthetic run state")
    retained_archive_bytes = archive.stat().st_size + backup.stat().st_size
    result = {
        "report_version": 1,
        "workload": generated["workload"],
        "github_sha": os.environ.get("GITHUB_SHA"),
        "codec": codec,
        "source_before": before,
        "source_after_reclaim": after_apply,
        "source_after_optimize": after_optimize,
        "archive_bytes": created["archive_bytes"],
        "two_verified_copies_bytes": retained_archive_bytes,
        "retained_hot_plus_cold_bytes": sum(after_optimize.values()) + retained_archive_bytes,
        "main_db_bytes_freed": before["database_bytes"] - after_optimize["database_bytes"],
        "seconds": {
            "archive": archive_seconds,
            "copy": copy_seconds,
            "preview": preview_seconds,
            "apply": apply_seconds,
            "optimize": optimize_seconds,
            "restore": restore_seconds,
        },
        "verified_rows": applied["verified_rows"],
        "exact_state_match": True,
        "measurement_notes": [
            "Only synthetic terminal runs in a new workspace are reclaimed.",
            "Both archives retained; backup independently restored after reclaim.",
            "Retained hot plus cold excludes restored verification DB, reports and scratch.",
            "File lengths are boundary measurements, not peak disk or allocated blocks.",
            "No production data or archive files are removed.",
        ],
    }
    with (root / "reclaim-report.json").open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True)
        output.write("\n")
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=5000)
    parser.add_argument("--workload", choices=WORKLOADS, default="multi")
    parser.add_argument("--codec", choices=("deflate", "zstd", "lz4"), default="zstd")
    args = parser.parse_args(argv)
    print(json.dumps(
        run_reclaim_profile(args.workdir, args.pairs, args.workload, args.codec),
        indent=2, sort_keys=True,
    ))


if __name__ == "__main__":
    main()
