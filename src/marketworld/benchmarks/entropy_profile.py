"""Bounded empirical entropy and actual codec measurements for V8 event columns.

The sample statistics diagnose redundancy; they are not universal compression
lower bounds or whole-database savings. No raw values are emitted.
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
from collections import Counter
from collections.abc import Iterable, Sequence
from contextlib import closing
from pathlib import Path
from typing import Any, cast

from marketworld.storage.event_blocks import (
    CODECS,
    DEFAULT_BLOCK_BYTES,
    Row,
    Value,
    _scalar,
    compress,
    encode_rows,
    row_input_bytes,
)
from marketworld.storage.wire_schema import TABLES, TableSpec

MAX_SAMPLE_ROWS = 4096


def entropy(counts: Iterable[int]) -> float:
    values = tuple(counts)
    total = sum(values)
    if not total:
        return 0.0
    return math.fsum(
        -(count / total) * math.log2(count / total) for count in values if count
    )


def column_profile(values: Sequence[Value], codec: str) -> dict[str, Any]:
    count = len(values)
    if not count:
        raise ValueError("empty entropy sample")
    frequencies = Counter(values)
    prev = Counter(values[:-1])
    transitions = Counter(zip(values[:-1], values[1:], strict=True))
    conditional = max(0.0, entropy(transitions.values()) - entropy(prev.values()))
    scalars = b"".join(map(_scalar, values))
    encoded = encode_rows([(value,) for value in values], "column", 1)
    deltas: list[int] = []
    if all(type(value) is int for value in values):
        numbers = cast(Sequence[int], values)
        deltas = [b - a for a, b in zip(numbers[:-1], numbers[1:], strict=True)]
    return {
        "sample_rows": count,
        "distinct_values": len(frequencies),
        "distinct_ratio": len(frequencies) / count,
        "null_count": frequencies.get(None, 0),
        "empirical_value_entropy_bits_per_value": entropy(frequencies.values()),
        "empirical_next_given_previous_bits_per_value": conditional if count > 1 else None,
        "singleton_value_count": sum(n == 1 for n in frequencies.values()),
        "empirical_delta_entropy_bits_per_value": (
            entropy(Counter(deltas).values()) if deltas else None
        ),
        "scalar_byte_entropy_bits_per_byte": entropy(Counter(scalars).values()),
        "scalar_bytes": len(scalars),
        "scalar_compressed_bytes": len(compress(scalars, codec)),
        "adaptive_column_bytes": len(encoded),
        "adaptive_column_compressed_bytes": len(compress(encoded, codec)),
    }


def _sample(
    db: sqlite3.Connection, spec: TableSpec, run_id: str, first: int, limit: int,
) -> list[Row]:
    table, fields, keys = spec
    names = ", ".join(name for name, _ in fields)
    sql = (
        f"SELECT {names} FROM {table} WHERE run_id=? AND sequence>=? "
        f"ORDER BY {', '.join(keys)} LIMIT ?"
    )
    rows: list[Row] = []
    budget = 5 * len(fields)
    old = db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, DEFAULT_BLOCK_BYTES)
    try:
        for record in db.execute(sql, (run_id, first, limit)):
            row = cast(Row, tuple(record))
            budget += row_input_bytes(row)
            if budget > DEFAULT_BLOCK_BYTES:
                if not rows:
                    raise ValueError("single sample row exceeds byte budget")
                break
            rows.append(row)
    finally:
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, old)
    return rows


def profile_entropy(
    source: Path, run_id: str, *, first: int = 1,
    rows: int = MAX_SAMPLE_ROWS, codec: str = "deflate",
) -> dict[str, Any]:
    if (
        type(first) is not int or first < 1
        or type(rows) is not int or not 1 <= rows <= MAX_SAMPLE_ROWS
        or codec not in CODECS
    ):
        raise ValueError("invalid sample settings")
    source = source.resolve(strict=True)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if db.execute("PRAGMA user_version").fetchone()[0] != 8:
            raise ValueError("entropy profiler requires V8")
        if db.execute("SELECT 1 FROM runs WHERE run_id=?", (run_id,)).fetchone() is None:
            raise ValueError("unknown run")
        tables: dict[str, Any] = {}
        for spec in TABLES:
            table, columns, _ = spec
            sample = _sample(db, spec, run_id, first, rows)
            tables[table] = {
                "sample_rows": len(sample),
                "columns": {
                    name: column_profile(values, codec)
                    for (name, _), values in zip(columns, zip(*sample, strict=True), strict=True)
                } if sample else {},
            }
    return {
        "report_version": 1,
        "run_id": run_id,
        "first_sequence_requested": first,
        "max_sample_rows_per_table": rows,
        "codec": codec,
        "tables": tables,
        "notes": [
            "One contiguous ordered sample per table, limited by rows and conservative bytes.",
            "Plug-in entropy is descriptive, biased for sparse/high-cardinality samples; "
            "conditional entropy can be misleading when predecessors are mostly unique.",
            "Delta entropy applies only to all-integer columns. No model/dictionary overhead "
            "is included in empirical entropy; do not treat it as achievable file size.",
            "Actual compressed lengths compare independent scalar and adaptive-column "
            "streams for each sampled field, excluding complete container and index overhead.",
            "No raw values or credentials emitted; source opened read-only.",
        ],
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--first-sequence", type=int, default=1)
    parser.add_argument("--rows", type=int, default=MAX_SAMPLE_ROWS)
    parser.add_argument("--codec", choices=CODECS, default="deflate")
    parser.add_argument("--json-output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = profile_entropy(
        args.database, args.run_id, first=args.first_sequence, rows=args.rows, codec=args.codec,
    )
    with args.json_output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
