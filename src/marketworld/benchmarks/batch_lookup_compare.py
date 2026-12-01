"""Compare random scalar vs locality-ordered batch identity lookup on one V10."""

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
from unittest.mock import patch

from marketworld.benchmarks.hybrid_advanced import RUN_ID, _generate, _recover_v8
from marketworld.storage import evidence_reader
from marketworld.storage.evidence_reader import MAX_LOOKUP_BATCH, EvidenceReader
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.event_blocks import Row
from marketworld.storage.sealed_range import RangeBlock


def compare(root: Path, pairs: int = 50000, repeats: int = 3) -> dict[str, Any]:
    if not 1 <= pairs <= 50000 or not 1 <= repeats <= 5:
        raise ValueError("invalid lookup comparison size")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    source = root / "source.sqlite3"
    candidate = root / "candidate.sqlite3"
    head = _generate(source, pairs, "short")
    _recover_v8(source)
    build_hybrid_direct(
        source, candidate, RUN_ID, through_sequence=max(1, head * 9 // 10),
        codec="zstd", compact=True,
    )
    rng = Random(42)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        keys = []
        for seq in rng.sample(range(1, head + 1), min(512, head)):
            row = db.execute(
                "SELECT participant_id,action_id FROM timeline WHERE run_id=? AND sequence=?",
                (RUN_ID, seq),
            ).fetchone()
            if row is not None and row[0] is not None and row[1] is not None:
                keys.append(tuple(row))
        keys.extend(("buyer", f"missing-lookup-{i}") for i in range(32))
        rng.shuffle(keys)
        expected = tuple(db.execute(
            "SELECT * FROM timeline WHERE run_id=? AND participant_id=? AND action_id=?",
            (RUN_ID, pid, aid),
        ).fetchone() for pid, aid in keys)
    samples: dict[str, list[dict[str, Any]]] = {"scalar": [], "batch": []}
    original = evidence_reader.decode_range
    for repeat in range(repeats):
        for method in ("scalar", "batch") if repeat % 2 == 0 else ("batch", "scalar"):
            calls = 0

            def counted(block: RangeBlock) -> tuple[list[Row], list[Row]]:
                nonlocal calls
                calls += 1
                return original(block)

            with closing(sqlite3.connect(candidate.as_uri() + "?mode=ro", uri=True)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                reader = EvidenceReader(db, RUN_ID)
                reader.admit_indexed_ranges()
                with patch.object(evidence_reader, "decode_range", counted):
                    started = time.perf_counter()
                    if method == "scalar":
                        actual = tuple(reader.action(*key) for key in keys)
                    else:
                        actual = tuple(
                            row
                            for first in range(0, len(keys), MAX_LOOKUP_BATCH)
                            for row in reader.actions(keys[first:first + MAX_LOOKUP_BATCH])
                        )
                    elapsed = time.perf_counter() - started
                if actual != expected:
                    raise RuntimeError("batch point evidence differs from source")
            samples[method].append({"seconds": elapsed, "decoded_blocks": calls})
    medians = {
        name: {
            field: statistics.median(row[field] for row in rows)
            for field in ("seconds", "decoded_blocks")
        }
        for name, rows in samples.items()
    }
    result = {
        "actions": pairs * 2, "point_queries": len(keys), "repeats": repeats,
        "database_bytes": candidate.stat().st_size, "all_exact": True,
        "medians": medians, "samples": samples,
        "speedup": medians["scalar"]["seconds"] / medians["batch"]["seconds"],
        "notes": [
            "Same immutable V10, 1024-row Zstd blocks, default single-block cache.",
            "Fresh query-only snapshot per sample, admission excluded, warm OS cache.",
            "Uniform random identities and 32 misses, rotating scalar/batch order.",
            "All ordering hints remain subject to exact identity/collision validation.",
            "Batch limit 512 keys/16 MiB distinct result row wire bytes; not RSS.",
        ],
    }
    (root / "batch-lookup.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=50000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, args.pairs, args.repeats),
                     indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
