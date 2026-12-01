"""Same-source V10 block-size and adaptive codec comparison; no default change."""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import time
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from random import Random
from typing import Any

from marketworld.benchmarks.hybrid_advanced import RUN_ID, _generate, _recover_v8
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid

POLICIES = (
    (256, "zstd"), (1024, "zstd"), (4096, "zstd"),
    (1024, "lz4"), (1024, "auto"),
)


def compare(
    root: Path, pairs: int = 50000, repeats: int = 2,
) -> dict[str, Any]:
    if not 1 <= pairs <= 50000 or not 1 <= repeats <= 5:
        raise ValueError("invalid block policy comparison size")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    source_path = root / "source.sqlite3"
    head = _generate(source_path, pairs, "short")
    expected = _recover_v8(source_path)
    prefix = max(1, head * 9 // 10)
    # Uniform probes throughout sealed history, not just the first block.
    # Include hot history and guaranteed misses; compare original raw rows.
    rng = Random(42)
    with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source:
        samples = rng.sample(range(1, head + 1), min(512, head))
        keys = []
        for seq in samples:
            row = source.execute(
                "SELECT participant_id,action_id FROM timeline "
                "WHERE run_id=? AND sequence=?", (RUN_ID, seq),
            ).fetchone()
            if row is not None and row[0] is not None and row[1] is not None:
                keys.append(tuple(row))
        keys.extend(("buyer", f"missing-block-{i}") for i in range(32))
        rng.shuffle(keys)
        raw = [
            source.execute(
                "SELECT * FROM timeline WHERE run_id=? AND participant_id=? AND action_id=?",
                (RUN_ID, pid, aid),
            ).fetchone()
            for pid, aid in keys
        ]
    results: dict[str, dict[str, Any]] = {}
    paths: dict[str, Path] = {}
    for rows, codec in POLICIES:
        name = f"{rows}-{codec}"
        path = root / f"{name}.sqlite3"
        paths[name] = path
        started = time.perf_counter()
        built = build_hybrid_direct(
            source_path, path, RUN_ID, through_sequence=prefix,
            block_rows=rows, codec=codec, compact=True,
        )
        elapsed = time.perf_counter() - started
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            distribution = db.execute(
                "SELECT codec,COUNT(*),SUM(length(timeline)+length(trades)) "
                "FROM sealed_blocks GROUP BY codec ORDER BY codec"
            ).fetchall()
        results[name] = {
            "block_rows": rows, "requested_codec": codec, "build_seconds": elapsed,
            "database_bytes": path.stat().st_size, "build": built,
            "actual_codecs": [
                {"codec": a, "blocks": b, "payload_bytes": c}
                for a, b, c in distribution
            ],
            "recovery_seconds": [], "point_seconds": [],
        }
    order = list(paths)
    for repeat in range(repeats):
        for name in order[repeat % len(order):] + order[:repeat % len(order)]:
            path = paths[name]
            started = time.perf_counter()
            actual = recover_hybrid(path)["runs"]
            results[name]["recovery_seconds"].append(time.perf_counter() - started)
            if actual != expected:
                raise RuntimeError("block policy changed recovered market state")
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                reader = EvidenceReader(db, RUN_ID)
                reader.admit_indexed_ranges()
                started = time.perf_counter()
                found = [reader.action(pid, aid) for pid, aid in keys]
                results[name]["point_seconds"].append(time.perf_counter() - started)
                if found != raw:
                    raise RuntimeError("block policy changed exact point evidence")
    for value in results.values():
        for field in ("recovery_seconds", "point_seconds"):
            value["median_" + field] = statistics.median(value[field])
    report = {
        "actions": pairs * 2, "fills": pairs, "head": head, "sealed_through": prefix,
        "source_bytes": source_path.stat().st_size, "lookup_count": len(keys),
        "repeats": repeats, "all_exact": True, "policies": results,
        "notes": [
            "Same source, exact raw build and recovered state verification.",
            "Single build per policy; rotating recovery/lookup order, warm OS cache.",
            "Random identity lookups across the full history, plus misses.",
            "Catalog admission excluded from point timing; full recovery includes verification.",
            "Auto selects minimum combined compressed payload bytes per block, not file length.",
            "Auto needs optional zstd and lz4; persists existing codec labels only.",
            "File length excludes peak disk and runtime RAM; no production default change.",
        ],
    }
    (root / "block-policy.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return report


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=50000)
    parser.add_argument("--repeats", type=int, default=2)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, args.pairs, args.repeats),
                     indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
