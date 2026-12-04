"""StorageLab S0/S1: same-source evidence import and read comparison.

Not an online RunManager adapter. A common normalized binary wire schema
preserves all six evidence tables, including SQLite's mixed text/blob fields.
All engines receive the same transactions, indexes and typed evidence.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sqlite3
import statistics
import time
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from itertools import zip_longest
from pathlib import Path
from random import Random
from typing import Any

from marketworld.benchmarks.hybrid_advanced import RUN_ID, _generate, _recover_v8
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.wire_schema import ARCHIVE_TABLES, TABLES, TableSpec

ENGINES = ("sqlite", "postgresql", "mysql", "duckdb")
MIXED = {"request_hash", "response_json"}
INDEXED = {"run_id", "participant_id", "action_id", "token_hash"}
MAX_GROUP = 256
VERIFY_WINDOW = 2048


def encode_row(spec: TableSpec, row: Sequence[Any]) -> tuple[Any, ...]:
    values: list[Any] = []
    for (name, kind), value in zip(spec[1], row, strict=True):
        if value is None:
            values.append(None)
        elif name in MIXED:
            if isinstance(value, str):
                values.append(b"T" + value.encode("utf-8"))
            elif isinstance(value, bytes):
                values.append(b"B" + value)
            else:
                raise ValueError("unsupported mixed wire value")
        elif kind.startswith("TEXT") and type(value) is str:
            encoded = value.encode("utf-8")
            if name in INDEXED and len(encoded) > 512:
                raise ValueError("StorageLab indexed key exceeds 512 bytes")
            values.append(encoded)
        elif kind.startswith("INTEGER") and type(value) is int:
            values.append(value)
        elif kind.startswith("BLOB") and type(value) is bytes:
            if name in INDEXED and len(value) > 512:
                raise ValueError("StorageLab indexed key exceeds 512 bytes")
            values.append(value)
        else:
            raise ValueError(f"unsupported wire type: {spec[0]}.{name}")
    return tuple(values)


def decode_row(spec: TableSpec, row: Sequence[Any]) -> tuple[Any, ...]:
    values: list[Any] = []
    for (name, kind), value in zip(spec[1], row, strict=True):
        if value is None or kind.startswith("INTEGER"):
            values.append(value)
            continue
        if not isinstance(value, (bytes, bytearray, memoryview)):
            raise ValueError("backend changed binary field type")
        raw = bytes(value)
        if name in MIXED:
            if raw[:1] == b"T":
                values.append(raw[1:].decode("utf-8"))
            elif raw[:1] == b"B":
                values.append(raw[1:])
            else:
                raise ValueError("invalid mixed wire tag")
        elif kind.startswith("TEXT"):
            values.append(raw.decode("utf-8"))
        else:
            values.append(raw)
    return tuple(values)


class Backend:
    """Private fresh lab database; never drops or rewrites existing tables."""

    def __init__(self, engine: str, root: Path, *, duckdb_method: str = "multi_values") -> None:
        if engine not in ENGINES:
            raise ValueError("unknown lab backend")
        self.engine = engine
        if duckdb_method not in ("executemany", "multi_values", "column_vectors"):
            raise ValueError("invalid DuckDB import method")
        self.duckdb_method = duckdb_method
        self.path = root / f"{engine}.db"
        self.marker = "%s" if engine in ("postgresql", "mysql") else "?"
        self.db: Any = None

    def connect(self, *, fresh: bool) -> None:
        if self.engine == "sqlite":
            if self.path.exists() == fresh:
                raise ValueError("unexpected SQLite lab file existence")
            self.db = sqlite3.connect(self.path, isolation_level=None)
        elif self.engine == "duckdb":
            if self.path.exists() == fresh:
                raise ValueError("unexpected DuckDB lab file existence")
            self.db = importlib.import_module("duckdb").connect(str(self.path))
        elif self.engine == "postgresql":
            self.db = importlib.import_module("psycopg").connect(
                os.environ["MWLAB_POSTGRES_DSN"], autocommit=True,
            )
        else:
            self.db = importlib.import_module("pymysql").connect(
                host=os.environ.get("MWLAB_MYSQL_HOST", "127.0.0.1"),
                port=int(os.environ.get("MWLAB_MYSQL_PORT", "3306")),
                user=os.environ["MWLAB_MYSQL_USER"],
                password=os.environ["MWLAB_MYSQL_PASSWORD"],
                database=os.environ["MWLAB_MYSQL_DATABASE"],
                autocommit=True, binary_prefix=True,
            )
        try:
            if self.engine in ("postgresql", "mysql"):
                sql = "SELECT current_database()" if self.engine == "postgresql" else (
                    "SELECT DATABASE()"
                )
                database = self.query(sql)[0][0]
                if not isinstance(database, str) or not database.startswith("mwlab_"):
                    raise ValueError("server database must be dedicated mwlab_*")
            if fresh:
                if self.engine == "sqlite":
                    names = self.query("SELECT name FROM sqlite_master WHERE type='table'")
                elif self.engine == "mysql":
                    names = self.query(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema=DATABASE()"
                    )
                else:
                    names = self.query(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema=current_schema()"
                    )
                if names:
                    raise ValueError("StorageLab requires an empty dedicated database")
            self.settings()
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self.db is not None:
            self.db.close()
            self.db = None

    @contextmanager
    def cursor(self) -> Iterator[Any]:
        if self.engine in ("sqlite", "duckdb"):
            yield self.db
        else:
            with self.db.cursor() as cursor:
                yield cursor

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[Any]:
        with self.cursor() as cursor:
            return list(cursor.execute(sql, params).fetchall()) if self.engine in (
                "sqlite", "duckdb",
            ) else self._server_query(cursor, sql, params)

    @staticmethod
    def _server_query(cursor: Any, sql: str, params: Sequence[Any]) -> list[Any]:
        cursor.execute(sql, params)
        return list(cursor.fetchall())

    def execute(self, sql: str, params: Sequence[Any] = ()) -> None:
        with self.cursor() as cursor:
            cursor.execute(sql, params)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self.execute("BEGIN")
        try:
            yield
            self.execute("COMMIT")
        except BaseException:
            self.execute("ROLLBACK")
            raise

    def settings(self) -> dict[str, Any]:
        if self.engine == "sqlite":
            mode = self.query("PRAGMA journal_mode=WAL")[0][0]
            self.execute("PRAGMA synchronous=FULL")
            if mode != "wal" or self.query("PRAGMA synchronous")[0][0] != 2:
                raise RuntimeError("SQLite strict profile not established")
            return {"version": sqlite3.sqlite_version, "journal": mode, "synchronous": "FULL"}
        if self.engine == "postgresql":
            self.execute("SET synchronous_commit=on")
            fsync = self.query("SHOW fsync")[0][0]
            sync = self.query("SHOW synchronous_commit")[0][0]
            full = self.query("SHOW full_page_writes")[0][0]
            if (fsync, sync, full) != ("on", "on", "on"):
                raise RuntimeError("PostgreSQL strict profile not established")
            return {
                "version": self.query("SHOW server_version")[0][0],
                "fsync": fsync, "synchronous_commit": sync, "full_page_writes": full,
            }
        if self.engine == "mysql":
            values = self.query(
                "SELECT VERSION(),@@innodb_flush_log_at_trx_commit,"
                "@@sync_binlog,@@log_bin,@@innodb_doublewrite"
            )[0]
            if int(values[1]) != 1 or (int(values[3]) and int(values[2]) != 1):
                raise RuntimeError("MySQL strict profile not established")
            if str(values[4]).upper() not in ("ON", "1"):
                raise RuntimeError("MySQL doublewrite must be enabled")
            return dict(zip(
                ("version", "innodb_flush_log_at_trx_commit", "sync_binlog",
                 "log_bin", "innodb_doublewrite"), values, strict=True,
            ))
        return {
            "version": self.query("SELECT version()")[0][0],
            "transaction_policy": "DuckDB default ACID; separate analytical profile",
        }

    def q(self, name: str) -> str:
        quote = "`" if self.engine == "mysql" else '"'
        return quote + name + quote

    def create(self, spec: TableSpec) -> None:
        table, columns, keys = spec
        fields = []
        for name, kind in columns:
            if kind.startswith("INTEGER"):
                sql_type = "BIGINT"
            elif self.engine == "postgresql":
                sql_type = "BYTEA"
            elif self.engine == "mysql":
                sql_type = "VARBINARY(512)" if name in INDEXED else "LONGBLOB"
            else:
                sql_type = "BLOB"
            fields.append(f"{self.q(name)} {sql_type}" + (
                " NOT NULL" if "NOT NULL" in kind else ""
            ))
        fields.append("PRIMARY KEY (" + ",".join(map(self.q, keys)) + ")")
        if table == "timeline":
            fields.append("UNIQUE (run_id,participant_id,action_id)")
        if table == "participants":
            fields.append("UNIQUE (token_hash)")
        suffix = " ENGINE=InnoDB" if self.engine == "mysql" else (
            " WITHOUT ROWID" if self.engine == "sqlite" else ""
        )
        self.execute(f"CREATE TABLE {self.q(table)} (" + ",".join(fields) + ")" + suffix)

    def insert(self, spec: TableSpec, rows: Sequence[Sequence[Any]]) -> None:
        if not rows:
            return
        sql = f"INSERT INTO {self.q(spec[0])} VALUES (" + ",".join(
            self.marker for _ in spec[1]
        ) + ")"
        with self.cursor() as cursor:
            encoded = [encode_row(spec, row) for row in rows]
            if self.engine == "duckdb" and self.duckdb_method == "column_vectors":
                # All lists have identical length, so side-by-side UNNEST
                # preserves row correspondence, including typed nulls.
                select = ",".join(
                    "unnest(?::BIGINT[])" if kind.startswith("INTEGER")
                    else "unnest(?::BLOB[])" for _, kind in spec[1]
                )
                cursor.execute(
                    f"INSERT INTO {self.q(spec[0])} SELECT " + select,
                    [list(column) for column in zip(*encoded, strict=True)],
                )
            elif self.engine == "duckdb" and self.duckdb_method == "multi_values":
                slots = "(" + ",".join("?" for _ in spec[1]) + ")"
                cursor.execute(
                    f"INSERT INTO {self.q(spec[0])} VALUES " + ",".join(
                        slots for _ in encoded
                    ),
                    [value for row in encoded for value in row],
                )
            else:
                cursor.executemany(sql, encoded)

    def retained_bytes(self) -> tuple[int, str]:
        if self.engine == "postgresql":
            return int(self.query("SELECT pg_database_size(current_database())")[0][0]), (
                "database allocation including catalogs, excluding cluster WAL"
            )
        if self.engine == "mysql":
            self.execute("SET SESSION information_schema_stats_expiry=0")
            value = self.query(
                "SELECT COALESCE(SUM(data_length+index_length),0) "
                "FROM information_schema.tables WHERE table_schema=DATABASE()"
            )[0][0]
            return int(value), "unreliable InnoDB statistics estimate; not for size ranking"
        if self.engine == "sqlite":
            self.query("PRAGMA wal_checkpoint(TRUNCATE)")
        else:
            self.execute("CHECKPOINT")
        return self.path.stat().st_size, "main file after explicit checkpoint"


def rows_at(
    db: sqlite3.Connection, spec: TableSpec, first: int, last: int,
) -> list[tuple[Any, ...]]:
    if spec in TABLES:
        return db.execute(
            f"SELECT * FROM {spec[0]} WHERE run_id=? AND sequence BETWEEN ? AND ? "
            f"ORDER BY {','.join(spec[2])}", (RUN_ID, first, last),
        ).fetchall()
    return db.execute(f"SELECT * FROM {spec[0]} ORDER BY {','.join(spec[2])}").fetchall()


def verify(
    source: sqlite3.Connection, target: Backend, head: int,
) -> dict[str, int]:
    counts: dict[str, int] = {}
    mark = target.marker
    for spec in ARCHIVE_TABLES:
        table = spec[0]
        count = 0
        ranges = (
            ((first, min(head, first + VERIFY_WINDOW - 1))
             for first in range(1, head + 1, VERIFY_WINDOW))
            if spec in TABLES else iter(((1, head),))
        )
        for first, last in ranges:
            suffix = (
                f" WHERE run_id={mark} AND sequence BETWEEN {mark} AND {mark}"
                if spec in TABLES else ""
            )
            params = (RUN_ID.encode(), first, last) if spec in TABLES else ()
            actual = target.query(
                f"SELECT * FROM {target.q(table)}{suffix} ORDER BY "
                + ",".join(map(target.q, spec[2])), params,
            )
            expected = rows_at(source, spec, first, last)
            for left, encoded in zip_longest(expected, actual):
                right = decode_row(spec, encoded) if encoded is not None else None
                if (
                    left is None or right is None or left != right
                    or tuple(map(type, left)) != tuple(map(type, right))
                ):
                    raise RuntimeError(f"typed evidence differs: {table}")
                count += 1
        if target.query(f"SELECT COUNT(*) FROM {target.q(table)}")[0][0] != count:
            raise RuntimeError(f"unexpected rows outside evidence range: {table}")
        counts[table] = count
    return counts


def compare_engine(
    source: sqlite3.Connection, root: Path, engine: str, head: int, group: int,
    *, duckdb_method: str = "multi_values",
) -> dict[str, Any]:
    target = Backend(engine, root, duckdb_method=duckdb_method)
    target.connect(fresh=True)
    latencies = []
    try:
        settings = target.settings()
        for spec in ARCHIVE_TABLES:
            target.create(spec)
        with target.transaction():
            for spec in ARCHIVE_TABLES:
                if spec not in TABLES:
                    target.insert(spec, rows_at(source, spec, 1, head))
        started = time.perf_counter()
        for first in range(1, head + 1, group):
            last = min(head, first + group - 1)
            batch = [(spec, rows_at(source, spec, first, last)) for spec in TABLES]
            then = time.perf_counter()
            with target.transaction():
                for spec, rows in batch:
                    target.insert(spec, rows)
            latencies.append(time.perf_counter() - then)
        seconds = time.perf_counter() - started
        size, size_scope = target.retained_bytes()
    finally:
        target.close()
    start = time.perf_counter()
    target.connect(fresh=False)
    opened = time.perf_counter()
    try:
        counts = verify(source, target, head)
        verified = time.perf_counter()
        keys = source.execute(
            "SELECT participant_id,action_id FROM timeline WHERE action_id IS NOT NULL "
            "ORDER BY sequence LIMIT 512"
        ).fetchall()
        keys.extend([("buyer", f"missing-{i}") for i in range(32)])
        Random(42).shuffle(keys)
        lookup_seconds = 0.0
        for pid, aid in keys:
            expected = source.execute(
                "SELECT * FROM timeline WHERE run_id=? AND participant_id=? AND action_id=?",
                (RUN_ID, pid, aid),
            ).fetchall()
            mark = target.marker
            then = time.perf_counter()
            actual = target.query(
                f"SELECT * FROM timeline WHERE run_id={mark} "
                f"AND participant_id={mark} AND action_id={mark}",
                (RUN_ID.encode(), pid.encode(), aid.encode()),
            )
            lookup_seconds += time.perf_counter() - then
            if [decode_row(TABLES[0], row) for row in actual] != expected:
                raise RuntimeError("point query differs")
        aggregation = (
            "SELECT instrument_id,COUNT(*),SUM(quantity),SUM(price_ticks*quantity) "
            "FROM action_trades GROUP BY instrument_id ORDER BY instrument_id"
        )
        expected_agg = source.execute(aggregation).fetchall()
        then = time.perf_counter()
        actual_agg = target.query(aggregation)
        agg_seconds = time.perf_counter() - then
        if [(bytes(r[0]).decode(), *(int(v) for v in r[1:])) for r in actual_agg] != (
            expected_agg
        ):
            raise RuntimeError("aggregate query differs")
    finally:
        target.close()
    ordered = sorted(latencies)
    return {
        "engine": engine, "settings": settings, "typed_evidence_match": True,
        "insert_method": duckdb_method if engine == "duckdb" else "executemany",
        "counts": counts, "event_import_seconds": seconds,
        "timeline_events_per_second": head / seconds,
        "event_group_count": len(latencies), "group_size": group,
        "p50_group_seconds": statistics.median(latencies),
        "p95_group_seconds": ordered[(len(ordered) * 95 + 99) // 100 - 1],
        "retained_bytes": size, "retained_bytes_scope": size_scope,
        "reconnect_seconds": opened - start, "full_typed_verify_seconds": verified - opened,
        "point_query_count": len(keys), "point_query_seconds": lookup_seconds,
        "aggregate_query_seconds": agg_seconds,
    }


def run_lab(
    root: Path, pairs: int, group: int, engines: Sequence[str],
    *, include_hybrid: bool = False,
) -> dict[str, Any]:
    if not 1 <= pairs <= 500_000 or not 1 <= group <= MAX_GROUP:
        raise ValueError("invalid lab scale or group")
    if not engines or len(set(engines)) != len(engines) or any(e not in ENGINES for e in engines):
        raise ValueError("invalid lab engine selection")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    source_path = root / "source.sqlite3"
    generation: dict[str, Any] = {}
    head = _generate(source_path, pairs, "short", generation)
    expected = _recover_v8(source_path)
    results = []
    with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source:
        source.execute("BEGIN")
        for engine in engines:
            report = compare_engine(source, root, engine, head, group)
            results.append(report)
            (root / f"{engine}.json").write_text(
                json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8",
            )
    representations: dict[str, Any] = {
        "v8": {"bytes": source_path.stat().st_size, "generation": generation},
    }
    if include_hybrid:
        path = root / "v10.sqlite3"
        started = time.perf_counter()
        built = build_hybrid_direct(
            source_path, path, RUN_ID, through_sequence=head * 9 // 10,
            compact=True, codec="zstd",
        )
        build_seconds = time.perf_counter() - started
        started = time.perf_counter()
        if recover_hybrid(path)["runs"] != expected:
            raise RuntimeError("V10 recovered state differs")
        representations["v10"] = {
            "bytes": path.stat().st_size, "build_seconds": build_seconds,
            "recovery_seconds": time.perf_counter() - started,
            "exact_recovered_state_match": True, "build": built,
        }
    result = {
        "lab_version": 1, "actions": pairs * 2, "fills": pairs, "timeline_events": head,
        "source_state_fingerprint": expected[RUN_ID]["state_fingerprint"],
        "results": results, "native_representations": representations,
        "notes": [
            "Common binary relational schema, six typed evidence tables and exact indexes.",
            "Import of previously generated evidence; not live matching or backend migration.",
            "Metadata is inserted once, no online head trigger, FK or runtime recovery on imports.",
            "Event timing includes bounded source reads and client serialization.",
            "All engines are sequential on one runner; source generation excluded from import.",
            "DuckDB default ACID is an analytical profile, not certified equivalent durability.",
            "Reported server size scopes differ; shared logs, memory and peak disk excluded.",
            "V8/V10 native representations are a separate construction/recovery track.",
            "No crash test or concurrency claim; no production dependencies added.",
        ],
    }
    (root / "lab-report.json").write_text(
        json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=5000)
    parser.add_argument("--group", type=int, default=128)
    parser.add_argument("--engines", nargs="+", choices=ENGINES, default=["sqlite"])
    parser.add_argument("--include-hybrid", action="store_true")
    args = parser.parse_args(argv)
    print(json.dumps(run_lab(
        args.workdir, args.pairs, args.group, args.engines, include_hybrid=args.include_hybrid,
    ), indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
