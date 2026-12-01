"""Offline isolated comparison of string and dictionary-coded trade rows.

This is a physical-layout experiment, not a production schema migration.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

TRADE_COLUMNS = (
    "run_id, sequence, trade_index, trade_id, instrument_id, buyer_id, seller_id, "
    "price_ticks, quantity, buy_order_id, sell_order_id, executed_at"
)
TEXT_SCHEMA = """
CREATE TABLE trades (
    run_id TEXT NOT NULL, sequence INTEGER NOT NULL, trade_index INTEGER NOT NULL,
    trade_id TEXT NOT NULL, instrument_id TEXT NOT NULL, buyer_id TEXT NOT NULL,
    seller_id TEXT NOT NULL, price_ticks INTEGER NOT NULL, quantity INTEGER NOT NULL,
    buy_order_id TEXT NOT NULL, sell_order_id TEXT NOT NULL, executed_at INTEGER NOT NULL,
    PRIMARY KEY(run_id, sequence, trade_index)
) WITHOUT ROWID
"""
DICT_SCHEMA = """
CREATE TABLE symbols (id INTEGER PRIMARY KEY, value TEXT NOT NULL UNIQUE);
CREATE TABLE trades (
    run_id INTEGER NOT NULL REFERENCES symbols(id),
    sequence INTEGER NOT NULL, trade_index INTEGER NOT NULL,
    trade_id TEXT NOT NULL, instrument_id INTEGER NOT NULL REFERENCES symbols(id),
    buyer_id INTEGER NOT NULL REFERENCES symbols(id),
    seller_id INTEGER NOT NULL REFERENCES symbols(id),
    price_ticks INTEGER NOT NULL, quantity INTEGER NOT NULL,
    buy_order_id TEXT NOT NULL, sell_order_id TEXT NOT NULL, executed_at INTEGER NOT NULL,
    PRIMARY KEY(run_id, sequence, trade_index)
) WITHOUT ROWID;
"""
DECODE = """
SELECT r.value, t.sequence, t.trade_index, t.trade_id, i.value, b.value, s.value,
       t.price_ticks, t.quantity, t.buy_order_id, t.sell_order_id, t.executed_at
FROM trades AS t JOIN symbols AS r ON t.run_id=r.id
JOIN symbols AS i ON t.instrument_id=i.id
JOIN symbols AS b ON t.buyer_id=b.id JOIN symbols AS s ON t.seller_id=s.id
"""


def _measure(source: Path, scratch: Path, compact: bool) -> dict[str, object]:
    start = time.perf_counter()
    with closing(sqlite3.connect(scratch, uri=True)) as db:
        db.execute("PRAGMA page_size=4096")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("ATTACH DATABASE ? AS source", (source.as_uri() + "?mode=ro",))
        if compact:
            db.executescript(DICT_SCHEMA)
            db.execute("""
                INSERT INTO symbols(value)
                SELECT run_id FROM source.action_trades
                UNION SELECT instrument_id FROM source.action_trades
                UNION SELECT buyer_id FROM source.action_trades
                UNION SELECT seller_id FROM source.action_trades ORDER BY 1
            """)
            db.execute("""
                INSERT INTO trades
                SELECT r.id, t.sequence, t.trade_index, t.trade_id, i.id, b.id, s.id,
                       t.price_ticks, t.quantity, t.buy_order_id, t.sell_order_id, t.executed_at
                FROM source.action_trades AS t JOIN symbols AS r ON t.run_id=r.value
                JOIN symbols AS i ON t.instrument_id=i.value
                JOIN symbols AS b ON t.buyer_id=b.value
                JOIN symbols AS s ON t.seller_id=s.value
                ORDER BY r.id, t.sequence, t.trade_index
            """)
            query = DECODE
        else:
            db.execute(TEXT_SCHEMA)
            db.execute(
                f"INSERT INTO trades SELECT {TRADE_COLUMNS} "
                "FROM source.action_trades ORDER BY run_id, sequence, trade_index"
            )
            query = f"SELECT {TRADE_COLUMNS} FROM trades"
        db.commit()
        build_seconds = time.perf_counter() - start
        count = int(db.execute("SELECT COUNT(*) FROM trades").fetchone()[0])
        source_count = int(db.execute("SELECT COUNT(*) FROM source.action_trades").fetchone()[0])
        scan_start = time.perf_counter()
        decoded_count = sum(1 for _ in db.execute(query))
        scan_seconds = time.perf_counter() - scan_start
        original = f"SELECT {TRADE_COLUMNS} FROM source.action_trades"
        if (
            count != source_count or decoded_count != count
            or db.execute(f"{query} EXCEPT {original} LIMIT 1").fetchone() is not None
            or db.execute(f"{original} EXCEPT {query} LIMIT 1").fetchone() is not None
        ):
            raise RuntimeError("dictionary experiment changed trade evidence")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise RuntimeError("dictionary experiment has invalid references")
        symbols = (
            int(db.execute("SELECT COUNT(*) FROM symbols").fetchone()[0]) if compact else 0
        )
    return {
        "rows": count,
        "symbols": symbols,
        "bytes": scratch.stat().st_size,
        "build_seconds": build_seconds,
        "scan_seconds": scan_seconds,
        "exact_rows_match": True,
    }


def run_dictionary_profile(source: Path) -> dict[str, object]:
    source = source.resolve(strict=True)
    with TemporaryDirectory(prefix="mw-dictionary-lab-") as directory:
        root = Path(directory)
        plain = _measure(source, root / "text.sqlite3", False)
        compact = _measure(source, root / "dictionary.sqlite3", True)
    return {
        "scope": "isolated normalized trade tables, not whole product database",
        "text": plain,
        "dictionary": compact,
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--json-output", required=True, type=Path)
    args = parser.parse_args(argv)
    report = run_dictionary_profile(args.database)
    args.json_output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
