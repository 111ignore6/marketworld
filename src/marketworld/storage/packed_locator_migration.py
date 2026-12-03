"""Non-destructive V11 to packed-locator V12 migration candidate."""

from __future__ import annotations

import hashlib
import io
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any

from marketworld.storage import action_locator
from marketworld.storage.archive import _destination, _publish
from marketworld.storage.group_commit import open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.packed_locator import PackedLocator, write_locator
from marketworld.storage.sqlite import StorageError

PACKED_LOCATOR_DDL = """CREATE TABLE sealed_locator_pack (
    slot INTEGER NOT NULL PRIMARY KEY CHECK(slot=0),
    row_count INTEGER NOT NULL CHECK(row_count>=0),
    maximum_sequence INTEGER NOT NULL CHECK(maximum_sequence>=0),
    payload BLOB NOT NULL,
    payload_sha256 BLOB NOT NULL CHECK(length(payload_sha256)=32)
) WITHOUT ROWID"""


def migrate_v11_to_v12(source_path: Path, output_path: Path) -> dict[str, Any]:
    """Create an independently recoverable read-only V12 copy; retain V11.

    V12 stores the complete sorted fingerprint locator in one validated packed
    BLOB. It remains offline/read-only until incremental append and rollback
    semantics have separate certification.
    """
    source_path = source_path.expanduser().resolve(strict=True)
    output_path = output_path.expanduser().absolute()
    if source_path == output_path.resolve(strict=False):
        raise ValueError("migration output must differ from its V11 source")
    output_path = _destination(output_path)
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(output_path) + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise FileExistsError("existing migration output sidecar")

    run_id = _read_single_run_id(source_path)
    baseline: dict[str, Any]
    packed_bytes = 0
    row_count = 0
    maximum_sequence = 0
    encode_seconds = 0.0
    before_vacuum = 0
    with TemporaryDirectory(prefix=".mw-v12-migrate-", dir=output_path.parent) as directory:
        staged = Path(directory) / "candidate.sqlite3"
        with open_group_writer(
            source_path, run_id, required_version=action_locator.SINGLE_RUN_FINGERPRINT_VERSION,
        ):
            before_hash = _sha256(source_path)
            baseline = recover_hybrid(source_path)
            if (
                not baseline["verified"] or len(baseline["runs"]) != 1
                or run_id not in baseline["runs"]
            ):
                raise StorageError("V11 source did not pass full independent recovery")
            with (
                closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source,
                closing(sqlite3.connect(staged, isolation_level=None)) as target,
            ):
                source.execute("BEGIN")
                if source.execute("PRAGMA user_version").fetchone() != (
                    action_locator.SINGLE_RUN_FINGERPRINT_VERSION,
                ):
                    raise StorageError("V11 migration source changed schema during backup")
                target.execute("PRAGMA journal_mode=DELETE")
                source.backup(target)
                source.rollback()
            if before_hash != _sha256(source_path):
                raise StorageError("packed-locator migration changed V11 source bytes")

        with closing(sqlite3.connect(staged, isolation_level=None)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            if db.execute("PRAGMA user_version").fetchone() != (
                action_locator.SINGLE_RUN_FINGERPRINT_VERSION,
            ):
                raise StorageError("staged packed-locator source is not V11")
            rows = db.execute(
                "SELECT fingerprint,sequence FROM sealed_action_fingerprint_rows "
                "ORDER BY fingerprint,sequence",
            )
            row_count, maximum_sequence = db.execute(
                "SELECT COUNT(*),COALESCE(MAX(sequence),0) "
                "FROM sealed_action_fingerprint_rows",
            ).fetchone()
            packed = io.BytesIO()
            started = perf_counter()
            packed_bytes = write_locator(
                packed, rows, count=int(row_count), maximum=int(maximum_sequence),
            )
            encode_seconds = perf_counter() - started
            payload = packed.getvalue()
            if packed_bytes != len(payload):
                raise StorageError("packed locator byte count differs from output buffer")
            try:
                admitted = PackedLocator.open(payload)
            except ValueError as exc:
                raise StorageError("packed locator failed format admission") from exc
            if admitted.count != row_count or admitted.maximum != maximum_sequence:
                raise StorageError("packed locator dimensions differ from source rows")
            digest = hashlib.sha256(payload).digest()
            db.execute("BEGIN IMMEDIATE")
            try:
                if db.execute("PRAGMA user_version").fetchone() != (
                    action_locator.SINGLE_RUN_FINGERPRINT_VERSION,
                ):
                    raise StorageError("staged V11 changed before packed replacement")
                if db.execute(
                    "SELECT COUNT(*),COALESCE(MAX(sequence),0) "
                    "FROM sealed_action_fingerprint_rows",
                ).fetchone() != (row_count, maximum_sequence):
                    raise StorageError("V11 locator dimensions changed before replacement")
                db.execute(PACKED_LOCATOR_DDL)
                db.execute(
                    "INSERT INTO sealed_locator_pack "
                    "(slot,row_count,maximum_sequence,payload,payload_sha256) "
                    "VALUES (0,?,?,?,?)",
                    (row_count, maximum_sequence, payload, digest),
                )
                db.execute("DROP VIEW sealed_action_fingerprints")
                db.execute("DROP TABLE sealed_action_fingerprint_rows")
                db.execute(
                    f"PRAGMA user_version={action_locator.PACKED_SINGLE_RUN_FINGERPRINT_VERSION}",
                )
                if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise StorageError("packed-locator migration foreign-key check failed")
                db.commit()
            except BaseException:
                db.rollback()
                raise
            before_vacuum = staged.stat().st_size
            db.execute("VACUUM")
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise StorageError("packed-locator migration integrity check failed")

        migrated = recover_hybrid(staged)
        if migrated != baseline:
            raise StorageError("V12 packed-locator recovery differs from V11 source")
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = Path(str(output_path) + suffix)
            if sidecar.exists() or sidecar.is_symlink():
                raise FileExistsError("migration output sidecar appeared before publication")
        _publish(staged, output_path)

    return {
        "source_version": action_locator.SINGLE_RUN_FINGERPRINT_VERSION,
        "output_version": action_locator.PACKED_SINGLE_RUN_FINGERPRINT_VERSION,
        "source_retained": True,
        "source_bytes_identical": True,
        "source_database_bytes": source_path.stat().st_size,
        "output_database_bytes": output_path.stat().st_size,
        "locator_rows": int(row_count),
        "maximum_locator_sequence": int(maximum_sequence),
        "packed_locator_bytes": packed_bytes,
        "packed_locator_encode_seconds": encode_seconds,
        "pre_vacuum_staged_database_bytes": before_vacuum,
        "exact_independent_recovery_match": True,
        "external_v11_anchor_reissue_required": True,
        "external_anchor_supported_for_output_version": False,
        "read_only_candidate": True,
        "database": output_path.name,
    }


def _read_single_run_id(source_path: Path) -> str:
    with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] != (
            action_locator.SINGLE_RUN_FINGERPRINT_VERSION
        ):
            raise StorageError("packed-locator migration source must use schema 11")
        rows = db.execute("SELECT run_id FROM runs LIMIT 2").fetchall()
        prefixes = db.execute("SELECT run_id FROM sealed_prefix LIMIT 2").fetchall()
        if len(rows) != 1 or prefixes != rows:
            raise StorageError("packed-locator migration requires one matching run and prefix")
        return str(rows[0][0])


def _sha256(path: Path) -> bytes:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.digest()
