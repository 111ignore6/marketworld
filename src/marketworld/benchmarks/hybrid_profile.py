"""Measure actual retained hybrid bytes and independently verified V8 reconstruction."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import time
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.benchmarks.profile import WORKLOADS, _rss_peak_bytes, run_profile
from marketworld.participants.service import RunManager
from marketworld.storage.archive import _file_sha
from marketworld.storage.archive_next import _logical_summary
from marketworld.storage.hybrid_candidate import build_hybrid, rehydrate_hybrid
from marketworld.storage.sqlite import SQLiteStore

RUN_ID = "profile-persisted"


def run_hybrid_profile(
    root: Path, pairs: int, workload: str = "multi", codec: str = "deflate",
    block_rows: int = 1024, seal_percent: int = 90,
) -> dict[str, Any]:
    if type(seal_percent) is not int or not 1 <= seal_percent <= 100:
        raise ValueError("seal_percent must be 1..100")
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    source = root / "source.sqlite3"
    hybrid = root / "hybrid.sqlite3"
    restored = root / "restored.sqlite3"
    generated = run_profile(source, pairs, workload)
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.checkpoint_run(RUN_ID)
        head = store.timeline_head_sequence(RUN_ID)
        original_state = _state_fingerprint(manager.get_run(RUN_ID).export_state(
            include_journal=False
        ))
    finally:
        store.close()
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        original_tables = _logical_summary(db)
    original_file = _file_sha(source)
    started = time.perf_counter()
    candidate = build_hybrid(
        source, hybrid, RUN_ID, through_sequence=max(1, head * seal_percent // 100),
        block_rows=block_rows, codec=codec,
    )
    build_seconds = time.perf_counter() - started
    started = time.perf_counter()
    restored_result = rehydrate_hybrid(hybrid, restored)
    rehydrate_seconds = time.perf_counter() - started
    if restored_result["tables"] != original_tables or restored_result["verified"] is not True:
        raise RuntimeError("reconstructed V8 table digests differ")
    store = SQLiteStore(restored)
    try:
        recovered_state = _state_fingerprint(RunManager(store).get_run(RUN_ID).export_state(
            include_journal=False
        ))
    finally:
        store.close()
    if recovered_state != original_state or _file_sha(source) != original_file:
        raise RuntimeError("state mismatch or source modification")
    result = {
        "report_version": 1,
        "github_sha": os.environ.get("GITHUB_SHA"),
        "workload": generated["workload"],
        "codec": codec,
        "block_rows": block_rows,
        "seal_percent_requested": seal_percent,
        "candidate": candidate,
        "actual_candidate_to_source_ratio": (
            hybrid.stat().st_size / source.stat().st_size
        ),
        "source_database_bytes": source.stat().st_size,
        "candidate_database_bytes": hybrid.stat().st_size,
        "restored_database_bytes": restored.stat().st_size,
        "build_seconds": build_seconds,
        "rehydrate_seconds": rehydrate_seconds,
        "process_peak_rss_bytes": _rss_peak_bytes(),
        "exact_six_table_digest_match": True,
        "exact_state_match": True,
        "measurement_notes": [
            "Candidate replaces historical rows in an isolated V9 copy, including "
            "physical VACUUM and exact receipt locator overhead.",
            "Retained file lengths exclude transient staging, source and verification "
            "copies are retained; this is not peak storage or a production migration.",
            "Original V8 semantic recovery is executed on a new reconstructed V8 file.",
            "One process RSS includes generation, compaction and verification; not "
            "isolated per stage and Windows may report null.",
            "No live V9 writes, repeated online sealing or direct V9 replay are certified.",
        ],
    }
    with (root / "hybrid-report.json").open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True)
        output.write("\n")
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=5000)
    parser.add_argument("--workload", choices=WORKLOADS, default="multi")
    parser.add_argument("--codec", choices=("deflate", "zstd", "lz4"), default="deflate")
    parser.add_argument("--block-rows", type=int, default=1024)
    parser.add_argument("--seal-percent", type=int, default=90)
    args = parser.parse_args(argv)
    print(json.dumps(run_hybrid_profile(
        args.workdir, args.pairs, args.workload, args.codec,
        args.block_rows, args.seal_percent,
    ), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
