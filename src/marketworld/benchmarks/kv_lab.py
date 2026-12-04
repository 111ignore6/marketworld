"""StorageLab: same-byte SQLite and LMDB atomic evidence groups (not live writers)."""

from __future__ import annotations

import argparse
import ctypes
import importlib
import json
import os
import sqlite3
import statistics
import struct
import time
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from random import Random
from threading import Event, Thread
from typing import Any, cast

from marketworld.benchmarks.hybrid_advanced import RUN_ID, _generate, _recover_v8
from marketworld.benchmarks.storage_lab import rows_at
from marketworld.storage.event_blocks import Row, decode_rows, encode_rows
from marketworld.storage.wire_schema import ARCHIVE_TABLES, TABLES, TableSpec

HEAD = b"H"
MAP_BYTES = 128 * 1024 * 1024
ENGINES = ("sqlite", "lmdb", "rocksdb")


def _lmdb_path(path: Path) -> str:
    resolved = path.resolve()
    if os.name != "nt" or str(resolved).isascii():
        return str(resolved)
    # python-lmdb's Windows binding passes a narrow path to LMDB. Use an NTFS
    # short path for Unicode parents so local Windows usernames remain usable.
    win_ctypes = cast(Any, ctypes)
    kernel32 = win_ctypes.windll.kernel32
    get_short_path = kernel32.GetShortPathNameW
    get_short_path.argtypes = (
        ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint,
    )
    get_short_path.restype = ctypes.c_uint
    parent = str(resolved.parent)
    required = get_short_path(parent, None, 0)
    if not required:
        raise OSError(win_ctypes.get_last_error(), "could not resolve LMDB path alias", parent)
    buffer = ctypes.create_unicode_buffer(required + 1)
    written = get_short_path(parent, buffer, len(buffer))
    if not written or not buffer.value.isascii():
        raise OSError(
            win_ctypes.get_last_error(),
            "LMDB needs an ASCII path; this volume has no usable 8.3 alias", parent,
        )
    return str(Path(buffer.value) / resolved.name)


def key_part(value: object) -> bytes:
    if type(value) is int and 0 <= value < 2**63:
        return b"I" + struct.pack(">Q", value)
    if isinstance(value, str):
        data = value.encode("utf-8")
        return b"T" + struct.pack(">H", len(data)) + data
    raise ValueError("unsupported KV key")


def checked_key(key: bytes) -> bytes:
    if len(key) > 511:
        raise ValueError("KV key exceeds common LMDB key budget")
    return key


def primary(spec: TableSpec, row: Row) -> bytes:
    columns = [name for name, _ in spec[1]]
    return checked_key(bytes([ARCHIVE_TABLES.index(spec) + 1]) + b"".join(
        key_part(row[columns.index(name)]) for name in spec[2]
    ))


def identity(pid: str, aid: str) -> bytes:
    return checked_key(b"A" + key_part(RUN_ID) + key_part(pid) + key_part(aid))


def indexes(spec: TableSpec, row: Row) -> Iterator[bytes]:
    if spec == TABLES[0] and isinstance(row[4], str) and isinstance(row[5], str):
        yield identity(row[4], row[5])
    if spec[0] == "participants":
        if not isinstance(row[2], bytes):
            raise ValueError("invalid token hash")
        yield checked_key(b"P" + row[2])


class KV:
    def __init__(
        self, root: Path, engine: str, *, fresh: bool, disable_auto_compaction: bool = False,
    ) -> None:
        self.engine = engine
        self.path = root / (engine + ".db")
        if self.path.exists() == fresh:
            raise ValueError("unexpected KV path existence")
        root.mkdir(parents=True, exist_ok=True)
        self.db: Any
        self.txn: Any = None
        self.pending: dict[bytes, bytes] | None = None
        if engine == "sqlite":
            self.db = sqlite3.connect(self.path, isolation_level=None)
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=FULL")
            if fresh:
                self.db.execute(
                    "CREATE TABLE kv(k BLOB PRIMARY KEY,v BLOB NOT NULL) WITHOUT ROWID"
                )
        elif engine == "lmdb":
            self.db = importlib.import_module("lmdb").open(
                _lmdb_path(self.path), map_size=MAP_BYTES, create=fresh, subdir=True,
                sync=True, metasync=True, writemap=False, map_async=False,
            )
        elif engine == "rocksdb":
            self.rocks = importlib.import_module("rocksdict")
            options = self.rocks.Options(raw_mode=True)
            options.create_if_missing(fresh)
            options.set_disable_auto_compactions(disable_auto_compaction)
            self.db = self.rocks.Rdict(str(self.path), options)
            self.write_options = self.rocks.WriteOptions()
            self.write_options.sync = True
            self.write_options.disable_wal = False
        else:
            raise ValueError("unknown KV backend")

    @contextmanager
    def write(self) -> Iterator[None]:
        if self.engine == "sqlite":
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
        elif self.engine == "rocksdb":
            if self.pending is not None:
                raise RuntimeError("nested RocksDB batch")
            self.pending = {}
            try:
                yield
                batch = self.rocks.WriteBatch(raw_mode=True)
                for key, value in self.pending.items():
                    batch.put(key, value)
                self.db.write(batch, self.write_options)
            finally:
                self.pending = None
        else:
            with self.db.begin(write=True) as txn:
                self.txn = txn
                try:
                    yield
                finally:
                    self.txn = None

    def put(self, key: bytes, value: bytes, *, replace: bool = False) -> None:
        if self.engine == "sqlite":
            sql = "INSERT OR REPLACE" if replace else "INSERT"
            self.db.execute(sql + " INTO kv VALUES (?,?)", (key, value))
        elif self.engine == "rocksdb":
            if self.pending is None:
                raise RuntimeError("write outside RocksDB batch")
            if not replace and self.get(key) is not None:
                raise RuntimeError("duplicate KV evidence key")
            self.pending[key] = value
        elif not self.txn.put(key, value, overwrite=replace):
            raise RuntimeError("duplicate KV evidence key")

    def get(self, key: bytes) -> bytes | None:
        if self.engine == "sqlite":
            row = self.db.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
            return bytes(row[0]) if row is not None else None
        if self.engine == "rocksdb":
            if self.pending is not None and key in self.pending:
                return self.pending[key]
            value = self.db.get(key)
            return bytes(value) if value is not None else None
        if self.txn is not None:
            value = self.txn.get(key)
        else:
            with self.db.begin() as txn:
                value = txn.get(key)
        return bytes(value) if value is not None else None

    def count(self) -> int:
        if self.engine == "sqlite":
            return int(self.db.execute("SELECT COUNT(*) FROM kv").fetchone()[0])
        if self.engine == "rocksdb":
            return sum(1 for _ in self.db.keys())
        return int(self.db.stat()["entries"])

    def close(self) -> None:
        self.db.close()

    def size(self) -> dict[str, Any]:
        if self.engine == "sqlite":
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            paths = [p for p in self.path.parent.glob(self.path.name + "*") if p.is_file()]
        elif self.engine == "rocksdb":
            self.db.flush_wal(True)
            self.db.flush(True)
            paths = [p for p in self.path.iterdir() if p.is_file()]
        else:
            self.db.sync(True)
            paths = list(self.path.iterdir())
        stats = [p.stat() for p in paths]
        blocks = [getattr(item, "st_blocks", None) for item in stats]
        return {
            "file_bytes": sum(item.st_size for item in stats),
            "allocated_bytes": sum(n * 512 for n in blocks if n is not None)
            if all(n is not None for n in blocks) else None,
            "map_limit_bytes": MAP_BYTES if self.engine == "lmdb" else None,
        }


def _rocks_file_bytes(path: Path) -> dict[str, int]:
    totals = {"sst": 0, "wal": 0, "other": 0}
    for item in path.iterdir():
        try:
            stat = item.stat()
        except FileNotFoundError:
            # RocksDB can retire an SST while its directory is being sampled.
            continue
        kind = {".sst": "sst", ".log": "wal"}.get(item.suffix, "other")
        totals[kind] += stat.st_size
    return totals


def _measure_rocks_compaction(target: KV) -> dict[str, Any]:
    before = _rocks_file_bytes(target.path)
    before_sst_files = len(list(target.path.glob("*.sst")))
    stop = Event()
    peak = sum(before.values())
    samples = 0

    def sample() -> None:
        nonlocal peak, samples
        while not stop.wait(0.01):
            peak = max(peak, sum(_rocks_file_bytes(target.path).values()))
            samples += 1

    worker = Thread(target=sample, name="rocksdb-file-sampler")
    worker.start()
    wall, cpu = time.perf_counter(), time.process_time()
    try:
        target.db.compact_range(None, None)
        wall_seconds, cpu_seconds = time.perf_counter() - wall, time.process_time() - cpu
    finally:
        stop.set()
        worker.join()
    after = _rocks_file_bytes(target.path)
    return {
        "before_bytes": before, "after_bytes": after,
        "before_sst_files": before_sst_files,
        "after_sst_files": len(list(target.path.glob("*.sst"))),
        "sampled_peak_bytes": max(peak, sum(after.values())),
        "interval_samples": samples, "sample_interval_ms": 10,
        "wall_seconds": wall_seconds, "process_cpu_seconds": cpu_seconds,
    }


def store_row(target: KV, spec: TableSpec, row: Row) -> None:
    key = primary(spec, row)
    target.put(key, encode_rows([row], "row", len(spec[1])))
    for index in indexes(spec, row):
        target.put(index, key)


def verify(source: sqlite3.Connection, target: KV, head: int) -> int:
    count = 1
    for spec in ARCHIVE_TABLES:
        ranges = (
            ((i, min(head, i + 2047)) for i in range(1, head + 1, 2048))
            if spec in TABLES else iter(((1, head),))
        )
        for first, last in ranges:
            for row in rows_at(source, spec, first, last):
                key = primary(spec, row)
                data = target.get(key)
                if data is None:
                    raise RuntimeError("missing KV evidence")
                actual = decode_rows(data, 1, len(spec[1]), "row")[0]
                if actual != row or tuple(map(type, actual)) != tuple(map(type, row)):
                    raise RuntimeError("KV typed evidence differs")
                count += 1
                for index in indexes(spec, row):
                    if target.get(index) != key:
                        raise RuntimeError("KV secondary index differs")
                    count += 1
    expected = source.execute(
        "SELECT event_hash FROM timeline WHERE run_id=? AND sequence=?", (RUN_ID, head),
    ).fetchone()[0]
    if target.get(HEAD) != struct.pack(">Q", head) + expected or target.count() != count:
        raise RuntimeError("KV head or total key count differs")
    return count


def compare_engine(
    source: sqlite3.Connection, root: Path, engine: str, head: int, group: int,
    *, rocks_flush_every: int = 0,
) -> dict[str, Any]:
    force_flush = rocks_flush_every if engine == "rocksdb" else 0
    target = KV(root, engine, fresh=True, disable_auto_compaction=bool(force_flush))
    forced_flush_seconds = 0.0
    times = []
    try:
        with target.write():
            for spec in ARCHIVE_TABLES:
                if spec not in TABLES:
                    for row in rows_at(source, spec, 1, head):
                        store_row(target, spec, row)
            target.put(HEAD, struct.pack(">Q", 0))
        previous = b""
        started = time.perf_counter()
        for first in range(1, head + 1, group):
            last = min(head, first + group - 1)
            events = rows_at(source, TABLES[0], first, last)
            fills = rows_at(source, TABLES[1], first, last)
            then = time.perf_counter()
            with target.write():
                expected_head = struct.pack(">Q", first - 1) + previous
                if target.get(HEAD) != expected_head:
                    raise RuntimeError("KV head fence differs")
                for row in events:
                    store_row(target, TABLES[0], row)
                for row in fills:
                    store_row(target, TABLES[1], row)
                target.put(HEAD, struct.pack(">Q", last) + events[-1][12], replace=True)
            previous = events[-1][12]
            times.append(time.perf_counter() - then)
            if force_flush and len(times) % force_flush == 0:
                then = time.perf_counter()
                target.db.flush(True)
                forced_flush_seconds += time.perf_counter() - then
        elapsed = time.perf_counter() - started
        then = time.perf_counter()
        size = target.size()
        size_finalize_seconds = time.perf_counter() - then
        compaction = _measure_rocks_compaction(target) if engine == "rocksdb" else None
    finally:
        target.close()
    then = time.perf_counter()
    target = KV(root, engine, fresh=False)
    try:
        opened = time.perf_counter()
        count = verify(source, target, head)
        verified = time.perf_counter()
        keys = source.execute(
            "SELECT participant_id,action_id FROM timeline WHERE action_id IS NOT NULL "
            "ORDER BY sequence LIMIT 512"
        ).fetchall()
        keys.extend([("buyer", f"missing-{i}") for i in range(32)])
        Random(42).shuffle(keys)
        point_seconds = 0.0
        for pid, aid in keys:
            expected = source.execute(
                "SELECT * FROM timeline WHERE run_id=? AND participant_id=? AND action_id=?",
                (RUN_ID, pid, aid),
            ).fetchone()
            then = time.perf_counter()
            locator = target.get(identity(pid, aid))
            data = target.get(locator) if locator is not None else None
            actual = decode_rows(data, 1, len(TABLES[0][1]), "row")[0] if data else None
            point_seconds += time.perf_counter() - then
            if actual != expected:
                raise RuntimeError("KV point query differs")
        # A duplicate key must abort the complete group, including the first insert.
        try:
            with target.write():
                target.put(b"rollback-test", b"temporary")
                target.put(b"rollback-test", b"duplicate")
        except (sqlite3.IntegrityError, RuntimeError):
            pass
        if target.get(b"rollback-test") is not None or target.count() != count:
            raise RuntimeError("KV rollback failed")
    finally:
        target.close()
    ordered = sorted(times)
    return {
        "engine": engine, "typed_evidence_match": True, "rollback_verified": True,
        "keys": count, "group_size": group, "event_import_seconds": elapsed,
        "events_per_second": head / elapsed, "p50_group_seconds": statistics.median(times),
        "p95_group_seconds": ordered[(len(ordered) * 95 + 99) // 100 - 1],
        "full_verify_seconds": verified - opened, "point_query_seconds": point_seconds,
        "point_query_count": len(keys), "size": size,
        "size_finalize_seconds": size_finalize_seconds, "manual_compaction": compaction,
        "forced_flush_seconds": forced_flush_seconds, "forced_flush_every_groups": force_flush,
    }


def run_lab(
    root: Path, pairs: int, group: int, engines: Sequence[str], *, rocks_flush_every: int = 0,
) -> dict[str, Any]:
    if rocks_flush_every < 0 or (rocks_flush_every and list(engines) != ["rocksdb"]):
        raise ValueError("forced flush requires a RocksDB-only experiment")
    if not 1 <= pairs <= 50000 or not 1 <= group <= 256:
        raise ValueError("invalid KV lab scale")
    if not engines or len(set(engines)) != len(engines) or any(e not in ENGINES for e in engines):
        raise ValueError("invalid KV engine selection")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    path = root / "source.sqlite3"
    head = _generate(path, pairs, "short")
    state = _recover_v8(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        source.execute("BEGIN")
        reports = [
            compare_engine(source, root, e, head, group, rocks_flush_every=rocks_flush_every)
            for e in engines
        ]
    result = {
        "actions": pairs * 2, "fills": pairs, "timeline_events": head, "results": reports,
        "source_state_fingerprint": state[RUN_ID]["state_fingerprint"],
        "notes": [
            "Same bytes, primary keys, action/token indexes and atomic head update.",
            "SQLite WAL/FULL; LMDB sync/metasync; RocksDB raw WriteBatch with WAL and sync.",
            "RocksDB manual compaction follows import/flush timing; reported separately.",
            "Static six-table import; no live writer or semantic recovery adapter.",
            "Point lookup includes row decode. No independent crash or power-loss certificate.",
            "File length and allocated bytes reported separately; LMDB map limit is not RAM.",
            "One fixed-order sample; no final ranking or comparison to normalized SQL throughput.",
        ],
    }
    (root / "kv-report.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=5000)
    parser.add_argument("--group", type=int, default=128)
    parser.add_argument("--engines", nargs="+", choices=ENGINES, default=list(ENGINES))
    parser.add_argument('--rocks-flush-every', type=int, default=0)
    args = parser.parse_args(argv)
    print(json.dumps(run_lab(
        args.workdir, args.pairs, args.group, args.engines,
        rocks_flush_every=args.rocks_flush_every,
    ),
                     indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
