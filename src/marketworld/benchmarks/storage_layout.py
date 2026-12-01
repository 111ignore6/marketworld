"""Same-source physical layout experiment; never modify the product database."""

from __future__ import annotations

import argparse
import json
import sqlite3
import time
from collections.abc import Sequence
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from typing import Any

TIMELINE = (
    ("run_id", "TEXT NOT NULL"), ("sequence", "INTEGER NOT NULL"),
    ("tick", "INTEGER NOT NULL"), ("event_type", "TEXT NOT NULL"),
    ("participant_id", "TEXT"), ("action_id", "TEXT"),
    ("request_hash", "BLOB"), ("payload_json", "TEXT NOT NULL"),
    ("payload_blob", "BLOB"), ("accepted", "INTEGER"),
    ("response_json", "TEXT"), ("previous_hash", "BLOB"),
    ("event_hash", "BLOB NOT NULL"), ("hash_version", "INTEGER NOT NULL"),
    ("created_at", "TEXT NOT NULL"),
)
TRADES = (
    ("run_id", "TEXT NOT NULL"), ("sequence", "INTEGER NOT NULL"),
    ("trade_index", "INTEGER NOT NULL"), ("trade_id", "TEXT NOT NULL"),
    ("instrument_id", "TEXT NOT NULL"), ("buyer_id", "TEXT NOT NULL"),
    ("seller_id", "TEXT NOT NULL"), ("price_ticks", "INTEGER NOT NULL"),
    ("quantity", "INTEGER NOT NULL"), ("buy_order_id", "TEXT NOT NULL"),
    ("sell_order_id", "TEXT NOT NULL"), ("executed_at", "INTEGER NOT NULL"),
)
TABLES = (
    ("timeline", TIMELINE, ("run_id", "sequence")),
    ("action_trades", TRADES, ("run_id", "sequence", "trade_index")),
)
MODES = ("text", "dictionary", "dictionary_timestamp")
REPEATED = {
    "run_id", "event_type", "participant_id", "instrument_id", "buyer_id", "seller_id",
}


def _encoded(mode: str) -> set[str]:
    if mode == "text":
        return set()
    return REPEATED | ({"created_at"} if mode == "dictionary_timestamp" else set())


def _table_sql(
    table: str,
    columns: Sequence[tuple[str, str]],
    keys: Sequence[str],
    encoded: set[str],
) -> str:
    declarations = [
        f"{name} {kind.replace('TEXT', 'INTEGER')} REFERENCES symbols(id)"
        if name in encoded else f"{name} {kind}"
        for name, kind in columns
    ]
    declarations.append(f"PRIMARY KEY({', '.join(keys)})")
    if table == "timeline":
        declarations.append("UNIQUE(run_id, participant_id, action_id)")
    else:
        declarations.append("FOREIGN KEY(run_id, sequence) REFERENCES timeline(run_id, sequence)")
    return f"CREATE TABLE {table} ({', '.join(declarations)}) WITHOUT ROWID"


def _select(
    table: str,
    columns: Sequence[tuple[str, str]],
    encoded: set[str],
    *,
    decode: bool,
) -> str:
    fields = []
    joins = []
    for name, _ in columns:
        if name not in encoded:
            fields.append(f"t.{name}")
            continue
        alias = f"s_{name}"
        fields.append(f"{alias}.{'value' if decode else 'id'} AS {name}")
        key = "id" if decode else "value"
        joins.append(f"LEFT JOIN symbols AS {alias} ON t.{name}={alias}.{key}")
    prefix = "" if decode else "source."
    return f"SELECT {', '.join(fields)} FROM {prefix}{table} AS t " + " ".join(joins)


def _rows_equal(
    left: sqlite3.Cursor, right: sqlite3.Cursor,
) -> int:
    count = 0
    for a, b in zip_longest(left, right):
        # SQLite equality normally coerces numeric values. Preserve storage
        # classes and exact bytes as well as values in this experiment.
        if a != b or a is None or b is None or tuple(map(type, a)) != tuple(map(type, b)):
            raise RuntimeError("decoded row differs from original evidence")
        count += 1
    return count


def _measure(source: Path, scratch: Path, mode: str) -> dict[str, Any]:
    encoded = _encoded(mode)
    with closing(sqlite3.connect(scratch, uri=True)) as db:
        db.execute("PRAGMA page_size=4096")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA temp_store=FILE")
        db.execute("ATTACH DATABASE ? AS source", (source.as_uri() + "?mode=ro",))
        start = time.perf_counter()
        db.execute("BEGIN")
        if encoded:
            db.execute("CREATE TABLE symbols(id INTEGER PRIMARY KEY, value TEXT NOT NULL UNIQUE)")
            selects = [
                f"SELECT {name} FROM source.{table} WHERE {name} IS NOT NULL"
                for table, columns, _ in TABLES for name, _ in columns if name in encoded
            ]
            db.execute("INSERT INTO symbols(value) " + " UNION ".join(selects) + " ORDER BY 1")
        for table, columns, keys in TABLES:
            db.execute(_table_sql(table, columns, keys, encoded))
            query = _select(table, columns, encoded, decode=False)
            # Dictionary IDs are assigned in lexical order. Use physical key
            # order to avoid introducing a bulk-build fragmentation bias.
            db.execute(f"INSERT INTO {table} {query} ORDER BY {', '.join(keys)}")
        db.commit()
        build_seconds = time.perf_counter() - start
        counts = {}
        scan_seconds = {}
        for table, columns, keys in TABLES:
            query = _select(table, columns, encoded, decode=True)
            source_query = f"SELECT {', '.join(name for name, _ in columns)} FROM source.{table}"
            start = time.perf_counter()
            decoded_count = sum(1 for _ in db.execute(query))
            scan_seconds[table] = time.perf_counter() - start
            order = ", ".join(f"t.{key}" for key in keys)
            counts[table] = _rows_equal(
                db.execute(source_query + f" ORDER BY {', '.join(keys)}"),
                db.execute(query + f" ORDER BY {order}"),
            )
            if counts[table] != decoded_count:
                raise RuntimeError("scan row count mismatch")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise RuntimeError("layout contains invalid foreign references")

        fields = ", ".join(name for name, _ in TIMELINE)
        source_rows = db.execute(
            f"SELECT {fields} FROM source.timeline "
            "WHERE participant_id IS NOT NULL AND action_id IS NOT NULL "
            "ORDER BY run_id, sequence LIMIT 1000"
        ).fetchall()
        lookup = _select("timeline", TIMELINE, encoded, decode=True)
        if encoded:
            lookup += (
                " WHERE t.run_id=(SELECT id FROM symbols WHERE value=?)"
                " AND t.participant_id=(SELECT id FROM symbols WHERE value=?) AND t.action_id=?"
            )
        else:
            lookup += " WHERE t.run_id=? AND t.participant_id=? AND t.action_id=?"
        start = time.perf_counter()
        for row in source_rows:
            result = db.execute(lookup, (row[0], row[4], row[5])).fetchone()
            if result != row:
                raise RuntimeError("indexed action lookup changed receipt evidence")
        lookup_seconds = time.perf_counter() - start
        if source_rows:
            # Uniqueness must remain enforced; do not just measure a smaller
            # table that has lost the idempotency contract.
            raw = db.execute(
                "SELECT * FROM timeline WHERE participant_id IS NOT NULL AND action_id IS NOT NULL "
                "LIMIT 1"
            ).fetchone()
            duplicate = list(raw)
            duplicate[1] = db.execute(
                "SELECT MAX(sequence) FROM timeline WHERE run_id=?", (raw[0],)
            ).fetchone()[0] + 1
            try:
                db.execute("INSERT INTO timeline VALUES (" + ",".join("?" for _ in raw) + ")",
                           duplicate)
            except sqlite3.IntegrityError:
                db.rollback()
            else:
                db.rollback()
                raise RuntimeError("layout failed idempotency uniqueness")
        sizes: dict[str, int] = {}
        try:
            sizes = dict(db.execute("SELECT name, SUM(pgsize) FROM dbstat GROUP BY name"))
        except sqlite3.OperationalError:
            pass
        symbols = db.execute("SELECT COUNT(*) FROM symbols").fetchone()[0] if encoded else 0
    return {
        "bytes": scratch.stat().st_size,
        "object_bytes": sizes,
        "rows": counts,
        "symbols": symbols,
        "build_seconds": build_seconds,
        "scan_seconds": scan_seconds,
        "lookup_seconds": lookup_seconds,
        "lookups": len(source_rows),
        "exact_rows_match": True,
        "idempotency_uniqueness_checked": bool(source_rows),
    }


def run_layout_profile(source: Path, repeats: int = 3) -> dict[str, Any]:
    if not 1 <= repeats <= 9:
        raise ValueError("repeats must be between 1 and 9")
    source = source.resolve(strict=True)
    results: dict[str, list[dict[str, Any]]] = {mode: [] for mode in MODES}
    with TemporaryDirectory(prefix="mw-layout-") as directory:
        root = Path(directory)
        for repeat in range(repeats):
            # Rotate measurement order to reduce systematic cache bias.
            for mode in MODES[repeat % len(MODES):] + MODES[:repeat % len(MODES)]:
                scratch = root / f"{mode}-{repeat}.sqlite3"
                results[mode].append(_measure(source, scratch, mode))
                scratch.unlink()
    summary = {
        mode: {
            "bytes": median([r["bytes"] for r in samples]),
            "object_bytes": samples[0]["object_bytes"],
            "rows": samples[0]["rows"],
            "symbols": samples[0]["symbols"],
            "median_build_seconds": median([r["build_seconds"] for r in samples]),
            "median_timeline_scan_seconds": median(
                [r["scan_seconds"]["timeline"] for r in samples]
            ),
            "median_trade_scan_seconds": median(
                [r["scan_seconds"]["action_trades"] for r in samples]
            ),
            "median_lookup_seconds": median([r["lookup_seconds"] for r in samples]),
            "lookups_per_sample": samples[0]["lookups"],
            "exact_rows_match": all(r["exact_rows_match"] for r in samples),
            "idempotency_uniqueness_checked": all(
                r["idempotency_uniqueness_checked"] for r in samples
            ),
        }
        for mode, samples in results.items()
    }
    return {
        "scope": "isolated timeline, trade tables, idempotency index and symbol tables",
        "repeats": repeats,
        "summary": summary,
        "samples": results,
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--json-output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    report = run_layout_profile(args.database, args.repeats)
    args.json_output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
