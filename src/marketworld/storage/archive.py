"""Offline, lossless database and per-run archives; never delete source evidence."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from itertools import zip_longest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import IO, Any
from zipfile import ZIP_DEFLATED, ZipFile

from marketworld.participants.service import RunManager
from marketworld.storage.sqlite import SQLiteStore, StorageError

FORMAT = "marketworld-sqlite-archive-v1"
DB_MEMBER = "database.sqlite3"
MANIFEST_MEMBER = "manifest.json"
DEFAULT_MAX_RESTORE_BYTES = 2 * 1024**3
CHUNK_SIZE = 1024 * 1024


def _destination(path: Path) -> Path:
    path = path.absolute()
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"refusing to overwrite {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _publish(staged: Path, destination: Path) -> None:
    # Same-directory staging + hard link: atomically publish without overwrite,
    # including a race with another operator. Fail closed on unsupported filesystems.
    with staged.open("r+b") as stream:
        os.fsync(stream.fileno())
    os.link(staged, destination)


def _digest(stream: IO[bytes], limit: int, target: IO[bytes] | None = None) -> tuple[int, str]:
    digest = sha256()
    total = 0
    while chunk := stream.read(CHUNK_SIZE):
        total += len(chunk)
        if total > limit:
            raise StorageError("archive database exceeds the declared size or restore limit")
        digest.update(chunk)
        if target is not None:
            target.write(chunk)
    return total, digest.hexdigest()


class _RecoveryTimedStore(SQLiteStore):
    def __init__(self, path: Path) -> None:
        super().__init__(path)
        self.hash_seconds = 0.0

    def verify_hash_chain(self, run_id: str) -> bool:
        started = time.perf_counter()
        try:
            return super().verify_hash_chain(run_id)
        finally:
            self.hash_seconds += time.perf_counter() - started


def _verify_database(
    path: Path, *, timings: dict[str, float] | None = None,
) -> list[dict[str, object]]:
    """Validate SQLite structure and all run histories through normal recovery."""
    started = time.perf_counter()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise StorageError("archive SQLite integrity check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise StorageError("archive SQLite foreign key check failed")
        version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if not 1 <= version <= SQLiteStore.SCHEMA_VERSION:
            raise StorageError("unsupported archive database schema")
        if connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='runs'"
        ).fetchone() is None:
            raise StorageError("archive database has no run table")

    if timings is not None:
        timings["sqlite_integrity_fk"] = time.perf_counter() - started
    started = time.perf_counter()
    store = _RecoveryTimedStore(path)
    try:
        manager = RunManager(store)
        if timings is not None:
            timings["hash_chain"] = store.hash_seconds
            timings["recovery_other"] = time.perf_counter() - started - store.hash_seconds
        summaries: list[dict[str, object]] = []
        for row in store.list_runs():
            run_id = str(row["run_id"])
            run = manager.get_run(run_id)
            summaries.append({
                "run_id": run_id,
                "status": run.status.value,
                "tick": run.current_tick,
                "market_revision": run.market_revision,
                "head_sequence": store.timeline_head_sequence(run_id),
            })
        if not summaries:
            with store.transaction() as connection:
                if connection.execute("SELECT 1 FROM archived_runs LIMIT 1").fetchone() is None:
                    raise StorageError("refusing to archive an empty run database")
        return summaries
    finally:
        store.close()


def _manifest(archive: ZipFile, max_bytes: int) -> dict[str, Any]:
    names = archive.namelist()
    if len(names) != 2 or set(names) != {DB_MEMBER, MANIFEST_MEMBER}:
        raise StorageError("invalid archive member layout")
    if archive.getinfo(MANIFEST_MEMBER).file_size > CHUNK_SIZE:
        raise StorageError("archive manifest exceeds size limit")
    manifest = json.loads(archive.read(MANIFEST_MEMBER))
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise StorageError("unsupported archive format")
    size = manifest.get("database_bytes")
    fingerprint = manifest.get("database_sha256")
    if (
        type(size) is not int
        or not 0 < size <= max_bytes
        or size != archive.getinfo(DB_MEMBER).file_size
        or not isinstance(fingerprint, str)
        or len(fingerprint) != 64
        or not isinstance(manifest.get("runs"), list)
    ):
        raise StorageError("invalid archive manifest")
    return manifest


def _verify_stream(
    archive: ZipFile, manifest: dict[str, Any], target: IO[bytes] | None = None
) -> None:
    with archive.open(DB_MEMBER) as stream:
        size, fingerprint = _digest(stream, manifest["database_bytes"], target)
    if (size, fingerprint) != (manifest["database_bytes"], manifest["database_sha256"]):
        raise StorageError("archive database checksum mismatch")


# Explicit column contracts avoid depending on column order after schema migration.
_RUN_COLUMNS = (
    "run_id, config_json, status, current_tick, created_at, updated_at, "
    "head_sequence, head_hash"
)
_RUN_TABLES = (
    ("participants",
     "run_id, participant_id, token_hash, scopes_json, initial_cash_minor, "
     "initial_positions_json, created_at", "participant_id"),
    ("timeline",
     "run_id, sequence, tick, event_type, participant_id, action_id, request_hash, "
     "payload_json, payload_blob, accepted, response_json, previous_hash, event_hash, "
     "hash_version, created_at", "sequence"),
    ("action_trades",
     "run_id, sequence, trade_index, trade_id, instrument_id, buyer_id, seller_id, "
     "price_ticks, quantity, buy_order_id, sell_order_id, executed_at",
     "sequence, trade_index"),
    ("checkpoints",
     "run_id, sequence, tick, compression, state_blob, state_hash, created_at", "sequence"),
)


def _copy_run(
    source: Path,
    snapshot: Path,
    run_id: str,
    *,
    schema_check: Callable[[sqlite3.Connection], None] | None = None,
) -> None:
    """Copy one consistent read snapshot; use original hashes, never regenerate evidence."""
    store = SQLiteStore(snapshot)
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader:
            reader.execute("BEGIN")
            version = reader.execute("PRAGMA user_version").fetchone()[0]
            if version != SQLiteStore.SCHEMA_VERSION:
                raise StorageError("upgrade source to current schema before per-run export")
            if schema_check is not None:
                schema_check(reader)
            row = reader.execute(
                f"SELECT {_RUN_COLUMNS} FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if row is None:
                raise StorageError(f"unknown run: {run_id}")
            if row[2] not in {"completed", "failed"}:
                raise StorageError("per-run archive requires a completed or failed run")
            with store.transaction() as writer:
                writer.execute(
                    f"INSERT INTO runs ({_RUN_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, 0, NULL)",
                    row[:6],
                )
                for table, columns, order in _RUN_TABLES:
                    cursor = reader.execute(
                        f"SELECT {columns} FROM {table} WHERE run_id = ? ORDER BY {order}",
                        (run_id,),
                    )
                    placeholders = ", ".join("?" for _ in columns.split(","))
                    # Checkpoints may each contain up to a large compressed blob.
                    # Iterate cursor rows, not an unbounded fetchall.
                    writer.executemany(
                        f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", cursor
                    )
                head = writer.execute(
                    "SELECT head_sequence, head_hash FROM runs WHERE run_id = ?", (run_id,)
                ).fetchone()
                if tuple(head) != row[6:]:
                    raise StorageError("exported timeline head differs from source")
    finally:
        store.close()


def archive_database(
    source: Path, output: Path, *, run_id: str | None = None
) -> dict[str, object]:
    """Create and verify a compressed backup of all runs or one terminal run."""
    started = time.perf_counter()
    source = source.resolve(strict=True)
    if not source.is_file():
        raise StorageError("archive source must be an existing database file")
    output = _destination(output)
    with TemporaryDirectory(prefix=".mw-archive-", dir=output.parent) as directory:
        staging = Path(directory)
        snapshot = staging / DB_MEMBER
        if run_id is None:
            with (
                closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader,
                closing(sqlite3.connect(snapshot)) as writer,
            ):
                reader.backup(writer, pages=256)
        else:
            _copy_run(source, snapshot, run_id)
        runs = _verify_database(snapshot)
        size = snapshot.stat().st_size
        with snapshot.open("rb") as stream:
            _, fingerprint = _digest(stream, size)
        manifest = {
            "format": FORMAT,
            "database_bytes": size,
            "database_sha256": fingerprint,
            "runs": runs,
        }
        staged = staging / "archive.zip"
        with ZipFile(staged, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            archive.write(snapshot, DB_MEMBER)
            archive.writestr(MANIFEST_MEMBER, json.dumps(manifest, sort_keys=True))
        with ZipFile(staged) as archive:
            verified = _manifest(archive, size)
            _verify_stream(archive, verified)
            if verified != manifest:
                raise StorageError("archive manifest changed during write")
        archive_bytes = staged.stat().st_size
        _publish(staged, output)
    return {
        **manifest,
        "archive_path": str(output),
        "archive_bytes": archive_bytes,
        "compression_ratio": size / archive_bytes,
        "source_retained": True,
        "selected_run_id": run_id,
        "elapsed_seconds": time.perf_counter() - started,
    }


def restore_database(
    source: Path, output: Path, max_bytes: int = DEFAULT_MAX_RESTORE_BYTES
) -> dict[str, object]:
    """Restore a trusted archive to a new file after checksum and replay validation."""
    started = time.perf_counter()
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")
    output = _destination(output)
    with TemporaryDirectory(prefix=".mw-restore-", dir=output.parent) as directory:
        staged = Path(directory) / DB_MEMBER
        with ZipFile(source) as archive:
            manifest = _manifest(archive, max_bytes)
            with staged.open("xb") as target:
                _verify_stream(archive, manifest, target)
        runs = _verify_database(staged)
        if runs != manifest["runs"]:
            raise StorageError("restored run summaries differ from archive manifest")
        _publish(staged, output)
    return {
        "database_path": str(output),
        "database_bytes": output.stat().st_size,
        "runs": runs,
        "verified": True,
        "elapsed_seconds": time.perf_counter() - started,
    }


def _file_sha(path: Path) -> str:
    with path.open("rb") as stream:
        return _digest(stream, path.stat().st_size)[1]


def _same_run_rows(
    live: sqlite3.Connection, archived: sqlite3.Connection, run_id: str
) -> dict[str, int]:
    """Compare every stored field, including metadata outside the timeline hash."""
    counts: dict[str, int] = {}
    for table, columns, order in (("runs", _RUN_COLUMNS, "run_id"), *_RUN_TABLES):
        sql = f"SELECT {columns} FROM {table} WHERE run_id = ? ORDER BY {order}"
        count = 0
        for left, right in zip_longest(
            live.execute(sql, (run_id,)), archived.execute(sql, (run_id,))
        ):
            if (
                left is None
                or right is None
                or left != right
                or tuple(map(type, left)) != tuple(map(type, right))
            ):
                raise StorageError(f"archive differs from live evidence: {table}")
            count += 1
        counts[table] = count
    return counts


def reclaim_run(
    source: Path,
    archive: Path,
    backup: Path,
    run_id: str,
    *,
    apply: bool = False,
    confirm_run_id: str | None = None,
    max_bytes: int = DEFAULT_MAX_RESTORE_BYTES,
    archive_format: str = "sqlite",
) -> dict[str, object]:
    """Offline preview or transactional removal backed by two verified archive copies.

    The operator must stop all writers and keep both archives in trusted storage.
    This cannot protect against subsequent external deletion of archive files.
    Physical page reclamation is a separate optimize-db operation.
    """
    if archive_format not in {"sqlite", "next"}:
        raise ValueError("unsupported reclaim archive format")
    if apply and confirm_run_id != run_id:
        raise StorageError("apply requires explicit matching --confirm-run-id")
    source = source.resolve(strict=True)
    archive = archive.resolve(strict=True)
    backup = backup.resolve(strict=True)
    if archive.samefile(backup) or source.samefile(archive) or source.samefile(backup):
        raise StorageError("two distinct archive files are required")
    fingerprint = _file_sha(archive)
    if _file_sha(backup) != fingerprint:
        raise StorageError("archive backup checksum differs")
    with TemporaryDirectory(prefix=".mw-reclaim-", dir=source.parent) as directory:
        restored = Path(directory) / DB_MEMBER
        if archive_format == "next":
            # Deferred import avoids the archive_next -> archive helper dependency cycle.
            from marketworld.storage.archive_next import restore_next

            restore_next(archive, restored, max_bytes)
        else:
            restore_database(archive, restored, max_bytes)
        # Only current-schema sources are eligible. No implicit source migration.
        with (
            closing(sqlite3.connect(source.as_uri() + ("?mode=rw" if apply else "?mode=ro"),
                                    uri=True)) as live,
            closing(sqlite3.connect(restored.as_uri() + "?mode=ro", uri=True)) as cold,
        ):
            live.execute("PRAGMA foreign_keys=ON")
            live.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
            try:
                if live.execute("PRAGMA user_version").fetchone()[0] != SQLiteStore.SCHEMA_VERSION:
                    raise StorageError("upgrade source to current schema before reclaim")
                if archive_format == "next":
                    from marketworld.storage.archive_next import _check_schema

                    # Reject unrecognized live fields before comparing/deleting any row.
                    _check_schema(live)
                    if cold.execute("SELECT 1 FROM archived_runs LIMIT 1").fetchone():
                        raise StorageError("reclaim requires an isolated single-run archive")
                archived_runs = cold.execute("SELECT run_id FROM runs").fetchall()
                if archived_runs != [(run_id,)]:
                    raise StorageError("reclaim requires a single-run archive for the target")
                row = live.execute(
                    "SELECT status, head_sequence, head_hash FROM runs WHERE run_id = ?",
                    (run_id,),
                ).fetchone()
                if row is None or row[0] not in {"completed", "failed"}:
                    raise StorageError("reclaim requires an existing terminal run")
                counts = _same_run_rows(live, cold, run_id)
                if counts["runs"] != 1 or counts["timeline"] < 1:
                    raise StorageError("archive evidence is incomplete")
                # Recheck both file contents while the live writer lock is held.
                if _file_sha(archive) != fingerprint or _file_sha(backup) != fingerprint:
                    raise StorageError("archive copies changed during verification")
                if apply:
                    live.execute(
                        """
                        INSERT INTO archived_runs(
                            run_id, head_sequence, head_hash, archive_sha256,
                            archive_path, backup_path, reclaimed_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (run_id, row[1], row[2], fingerprint, str(archive), str(backup),
                         datetime.now(UTC).isoformat(timespec="seconds")),
                    )
                    cursor = live.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))
                    if cursor.rowcount != 1:
                        raise StorageError("unexpected reclaim deletion count")
                    live.commit()
                else:
                    live.rollback()
            except BaseException:
                live.rollback()
                raise
    return {
        "run_id": run_id,
        "verified_rows": counts,
        "archive_sha256": fingerprint,
        "archive_format": archive_format,
        "archive_path": str(archive),
        "backup_path": str(backup),
        "applied": apply,
        "physical_compaction_required": apply,
    }
