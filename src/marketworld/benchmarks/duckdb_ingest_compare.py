"""Paired DuckDB import-method screening, one source and identical groups/indexes."""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

from marketworld.benchmarks.hybrid_advanced import _generate, _recover_v8
from marketworld.benchmarks.storage_lab import compare_engine


def compare(root: Path, pairs: int, repeats: int) -> dict[str, Any]:
    if not 1 <= pairs <= 50000 or not 1 <= repeats <= 5:
        raise ValueError("invalid comparison size")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    source_path = root / "source.sqlite3"
    head = _generate(source_path, pairs, "short")
    _recover_v8(source_path)
    methods = ("executemany", "multi_values", "column_vectors")
    samples: dict[str, list[dict[str, Any]]] = {name: [] for name in methods}
    with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source:
        source.execute("BEGIN")
        for repeat in range(repeats):
            order = methods if repeat % 2 == 0 else tuple(reversed(methods))
            for method in order:
                path = root / f"{repeat}-{method}"
                path.mkdir()
                samples[method].append(compare_engine(
                    source, path, "duckdb", head, 128, duckdb_method=method,
                ))
    medians = {
        name: statistics.median(row["event_import_seconds"] for row in rows)
        for name, rows in samples.items()
    }
    report = {
        "actions": pairs * 2, "fills": pairs, "repeats": repeats,
        "all_typed_evidence_match": True, "median_import_seconds": medians,
        "speedup_vs_executemany": {
            name: medians["executemany"] / seconds for name, seconds in medians.items()
        },
        "samples": samples,
        "scope": "same DuckDB version, source, groups and indexes; no live market writer",
    }
    (root / "duckdb-compare.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return report


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=5000)
    parser.add_argument("--repeats", type=int, default=2)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, args.pairs, args.repeats),
                     indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
