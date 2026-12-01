"""Measure verified shadow prefix storage for the SN3 sealing decision."""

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

from marketworld.benchmarks.profile import WORKLOADS, run_profile
from marketworld.storage.sealed_catalog import build_shadow

RUN_ID = "profile-persisted"


def run_seal_profile(
    root: Path, pairs: int, workload: str = "multi", codec: str = "deflate",
    block_rows: int = 1024,
) -> dict[str, Any]:
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    source = root / "source.sqlite3"
    generated = run_profile(source, pairs, workload)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        head = db.execute(
            "SELECT head_sequence FROM runs WHERE run_id=?", (RUN_ID,),
        ).fetchone()[0]
        # dbstat is optional in some SQLite distributions, particularly Windows.
        try:
            objects = dict(db.execute("SELECT name,SUM(pgsize) FROM dbstat GROUP BY name"))
            page_bytes = {
                key: size for key, size in objects.items()
                if key in {"timeline", "action_trades"} or key.startswith(
                    "sqlite_autoindex_timeline_"
                )
            }
        except sqlite3.OperationalError:
            page_bytes = {}
    source_bytes = source.stat().st_size
    started = time.perf_counter()
    shadow = build_shadow(
        source, root / "shadow.sqlite3", RUN_ID,
        through_sequence=head, codec=codec, block_rows=block_rows,
    )
    elapsed = time.perf_counter() - started
    if source.stat().st_size != source_bytes:
        raise RuntimeError("source file size changed during shadow export")
    result = {
        "report_version": 1,
        "github_sha": os.environ.get("GITHUB_SHA"),
        "workload": generated["workload"],
        "codec": codec,
        "block_rows": block_rows,
        "source_database_bytes": source_bytes,
        "source_timeline_trade_pages": page_bytes,
        "source_timeline_trade_page_bytes": sum(page_bytes.values()) if page_bytes else None,
        "shadow": shadow,
        "shadow_build_and_verify_seconds": elapsed,
        "measurement_notes": [
            "Single synthetic run; shadow covers the full committed timeline including "
            "lifecycle events and normalized trades.",
            "Shadow is additional storage, not a replacement. No actual hot space is saved.",
            "Projection excludes remaining V8 tables and a future sealed idempotency index.",
            "Optional dbstat measures source table/index pages, not total DB or peak disk.",
            "Block metadata and SQLite catalog overhead included in shadow database size.",
            "Do not extrapolate this projection into complete online storage savings.",
        ],
    }
    with (root / "seal-report.json").open("x", encoding="utf-8") as output:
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
    args = parser.parse_args(argv)
    print(json.dumps(run_seal_profile(
        args.workdir, args.pairs, args.workload, args.codec, args.block_rows,
    ), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
