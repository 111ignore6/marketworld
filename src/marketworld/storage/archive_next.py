"""Storage Next full logical V8 archive, with standalone verified restore."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from hashlib import sha256
from itertools import zip_longest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import ZIP_STORED, ZipFile

from marketworld.storage.archive import (
    CHUNK_SIZE,
    DEFAULT_MAX_RESTORE_BYTES,
    _destination,
    _digest,
    _publish,
    _verify_database,
)
from marketworld.storage.event_blocks import (
    DEFAULT_BLOCK_BYTES,
    MAX_RAW,
    read_archive_rows,
    row_input_bytes,
    table_rows,
    write_archive_rows,
)
from marketworld.storage.sqlite import SQLiteStore, StorageError
from marketworld.storage.wire_schema import ARCHIVE_TABLES

FORMAT = "marketworld-storage-next-archive-v1"
MEMBER = "evidence.mwa"
MANIFEST = "manifest.json"


def _check_schema(connection: sqlite3.Connection) -> None:
    if connection.execute("PRAGMA user_version").fetchone()[0] != 8:
        raise StorageError("Storage Next v1 requires SQLite schema v8")
    tables = {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )}
    if tables != {spec[0] for spec in ARCHIVE_TABLES}:
        raise StorageError("unrecognized source tables")
    for table, columns, _ in ARCHIVE_TABLES:
        names = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        if names != {name for name, _ in columns}:
            raise StorageError(f"unrecognized source columns: {table}")


def _checkpoint_digests(connection: sqlite3.Connection) -> None:
    for blob, digest in connection.execute("SELECT state_blob, state_hash FROM checkpoints"):
        if sha256(blob).digest() != digest:
            raise StorageError("checkpoint digest mismatch")


def _logical_summary(connection: sqlite3.Connection) -> dict[str, Any]:
    # Hash fixed row representations, with explicit field tags and length prefixes.
    # This binds every field, including metadata outside the existing timeline hash.
    from marketworld.storage.event_blocks import _scalar

    result: dict[str, Any] = {}
    for spec in ARCHIVE_TABLES:
        digest = sha256()
        count = 0
        for row in table_rows(connection, spec):
            for value in row:
                digest.update(_scalar(value))
            count += 1
        result[spec[0]] = {"rows": count, "sha256": digest.hexdigest()}
    return result


def _compare(source: sqlite3.Connection, restored: Path) -> None:
    with closing(sqlite3.connect(restored.as_uri() + "?mode=ro", uri=True)) as target:
        for spec in ARCHIVE_TABLES:
            for a, b in zip_longest(table_rows(source, spec), table_rows(target, spec)):
                if a != b or a is None or b is None or tuple(map(type, a)) != tuple(map(type, b)):
                    raise StorageError(f"archive round trip changed original rows: {spec[0]}")


def _manifest(package: ZipFile, max_bytes: int) -> dict[str, Any]:
    if sorted(package.namelist()) != sorted([MEMBER, MANIFEST]):
        raise StorageError("invalid Storage Next member layout")
    if any(package.getinfo(name).compress_type != ZIP_STORED for name in (MEMBER, MANIFEST)):
        raise StorageError("outer Storage Next ZIP members must be stored")
    if package.getinfo(MANIFEST).file_size > CHUNK_SIZE:
        raise StorageError("manifest exceeds size limit")
    manifest = json.loads(package.read(MANIFEST))
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise StorageError("unsupported Storage Next archive format")
    size = manifest.get("stream_bytes")
    if (
        type(size) is not int or not 0 < size <= max_bytes
        or size != package.getinfo(MEMBER).file_size
        or not isinstance(manifest.get("stream_sha256"), str)
        or len(manifest["stream_sha256"]) != 64
        or manifest.get("sqlite_schema") != 8
        or not isinstance(manifest.get("tables"), dict)
        or set(manifest["tables"]) != {spec[0] for spec in ARCHIVE_TABLES}
    ):
        raise StorageError("invalid Storage Next manifest")
    for entry in manifest["tables"].values():
        if (
            not isinstance(entry, dict) or set(entry) != {"rows", "sha256"}
            or type(entry["rows"]) is not int or entry["rows"] < 0
            or not _is_sha256(entry["sha256"])
        ):
            raise StorageError("invalid Storage Next table manifest")
    if not _is_sha256(manifest["stream_sha256"]):
        raise StorageError("invalid Storage Next stream digest")
    return manifest


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str) and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def _restore_to(source: Path, staged: Path, max_bytes: int) -> dict[str, Any]:
    with ZipFile(source) as package:
        manifest = _manifest(package, max_bytes)
        with package.open(MEMBER) as stream:
            size, fingerprint = _digest(stream, manifest["stream_bytes"])
        if (size, fingerprint) != (manifest["stream_bytes"], manifest["stream_sha256"]):
            raise StorageError("Storage Next stream checksum mismatch")
        store = SQLiteStore(staged)
        try:
            with store.transaction() as db:
                db.execute("CREATE TEMP TABLE expected_heads(run_id TEXT PRIMARY KEY, "
                           "sequence INTEGER NOT NULL, hash BLOB)")
                counts = dict.fromkeys((spec[0] for spec in ARCHIVE_TABLES), 0)
                total = 0
                with package.open(MEMBER) as stream:
                    for tag, row in read_archive_rows(stream):
                        total += row_input_bytes(row)
                        if total > max_bytes:
                            raise StorageError("decoded evidence exceeds restore byte limit")
                        table, columns, _ = ARCHIVE_TABLES[tag - 1]
                        fields = ", ".join(name for name, _ in columns)
                        placeholders = ", ".join("?" for _ in columns)
                        if table == "runs":
                            db.execute("INSERT INTO expected_heads VALUES (?, ?, ?)",
                                       (row[0], row[6], row[7]))
                            row = (*row[:6], 0, None)
                        db.execute(f"INSERT INTO {table} ({fields}) VALUES ({placeholders})", row)
                        counts[table] += 1
                if db.execute(
                    "SELECT 1 FROM runs AS r JOIN expected_heads AS e USING(run_id) "
                    "WHERE r.head_sequence != e.sequence OR r.head_hash IS NOT e.hash"
                ).fetchone() is not None:
                    raise StorageError("restored timeline head differs from archive")
                if counts["runs"] == 0 and counts["archived_runs"] == 0:
                    raise StorageError("empty archive")
                for table, count in counts.items():
                    if count != manifest["tables"][table]["rows"]:
                        raise StorageError(f"archive row count mismatch: {table}")
        finally:
            store.close()
    with closing(sqlite3.connect(staged.as_uri() + "?mode=ro", uri=True)) as db:
        _checkpoint_digests(db)
        if _logical_summary(db) != manifest["tables"]:
            raise StorageError("restored logical evidence digest mismatch")
    runs = _verify_database(staged)
    # The normal recovery path must not rewrite archived raw evidence.
    with closing(sqlite3.connect(staged.as_uri() + "?mode=ro", uri=True)) as db:
        if _logical_summary(db) != manifest["tables"]:
            raise StorageError("recovery changed archived evidence")
    return {"runs": runs, "tables": manifest["tables"], "verified": True}


def archive_next(
    source: Path, output: Path, *, codec: str = "zstd",
    block_rows: int = 4096, block_bytes: int = DEFAULT_BLOCK_BYTES,
    max_bytes: int = DEFAULT_MAX_RESTORE_BYTES,
) -> dict[str, Any]:
    """Archive an offline V8 database; verify a fresh independent restore before publish."""
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("max_bytes must be positive")
    if not 1 <= block_bytes <= MAX_RAW:
        raise ValueError("invalid block byte budget")
    start = time.perf_counter()
    source = source.resolve(strict=True)
    output = _destination(output)
    with (
        TemporaryDirectory(prefix=".mw-next-", dir=output.parent) as folder,
        closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db,
    ):
        db.execute("BEGIN")
        _check_schema(db)
        staging = Path(folder)
        staged = staging / "archive.mwn"
        with ZipFile(staged, "w", compression=ZIP_STORED) as package:
            with package.open(MEMBER, "w", force_zip64=True) as stream:
                counts = write_archive_rows(db, stream, codec, block_rows, block_bytes)
        # Input budget already checked by the block writer. Hold the same snapshot.
        tables = _logical_summary(db)
        if counts != {table: entry["rows"] for table, entry in tables.items()}:
            raise StorageError("source count changed during archive")
        with ZipFile(staged) as package:
            with package.open(MEMBER) as stream:
                size, fingerprint = _digest(stream, max_bytes)
        manifest = {
            "format": FORMAT, "sqlite_schema": 8, "stream_bytes": size,
            "stream_sha256": fingerprint, "tables": tables,
        }
        with ZipFile(staged, "a", compression=ZIP_STORED) as package:
            package.writestr(MANIFEST, json.dumps(manifest, sort_keys=True))
        restored = staging / "verification.sqlite3"
        result = _restore_to(staged, restored, max_bytes)
        _compare(db, restored)
        archive_bytes = staged.stat().st_size
        _publish(staged, output)
    return {
        **result, "archive_path": str(output), "archive_bytes": archive_bytes,
        "source_retained": True, "elapsed_seconds": time.perf_counter() - start,
    }


def restore_next(
    source: Path, output: Path, max_bytes: int = DEFAULT_MAX_RESTORE_BYTES,
) -> dict[str, Any]:
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("max_bytes must be positive")
    start = time.perf_counter()
    output = _destination(output)
    with TemporaryDirectory(prefix=".mw-next-restore-", dir=output.parent) as folder:
        staged = Path(folder) / "database.sqlite3"
        result = _restore_to(source, staged, max_bytes)
        _publish(staged, output)
    return {
        **result, "database_path": str(output), "database_bytes": output.stat().st_size,
        "elapsed_seconds": time.perf_counter() - start,
    }
