"""Non-destructive V10 to single-run V11 locator migration."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.storage.action_locator import FINGERPRINT_VERSION, SINGLE_RUN_FINGERPRINT_VERSION
from marketworld.storage.archive import _destination, _publish
from marketworld.storage.compact_locator import SINGLE_RUN_DDL, SINGLE_RUN_VIEW_DDL
from marketworld.storage.group_commit import open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sqlite import StorageError


def migrate_v10_to_v11(source_path: Path, output_path: Path) -> dict[str, Any]:
    """Create and independently verify a V11 copy; retain the V10 source.

    V11 stores a single run's sealed fingerprints without repeating the run ID.
    Migration writes only a new output path and refuses to overwrite any file.
    Existing externally signed V10 anchors do not authenticate the V11 copy;
    the caller must establish a new V11 anchor after migration.
    """
    source_path = source_path.expanduser().resolve(strict=True)
    output_path = output_path.expanduser().absolute()
    if source_path == output_path.resolve(strict=False):
        raise ValueError("migration output must differ from its V10 source")
    output_path = _destination(output_path)
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(output_path) + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise FileExistsError("existing migration output sidecar")

    with TemporaryDirectory(prefix=".mw-v11-migrate-", dir=output_path.parent) as directory:
        staged = Path(directory) / "candidate.sqlite3"
        # Keep the cooperative writer lock from baseline verification through
        # backup, so no MarketWorld writer can change the source mid-copy.
        run_id = _read_single_run_id(source_path)
        with open_group_writer(
            source_path, run_id, required_version=FINGERPRINT_VERSION,
        ):
            baseline = recover_hybrid(source_path)
            with (
                closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source,
                closing(sqlite3.connect(staged, isolation_level=None)) as target,
            ):
                source.execute("BEGIN")
                if source.execute("PRAGMA user_version").fetchone() != (FINGERPRINT_VERSION,):
                    raise StorageError("migration source changed schema during backup")
                source.backup(target)
                source.rollback()
            if (
                len(baseline["runs"]) != 1
                or run_id not in baseline["runs"]
                or not baseline["verified"]
            ):
                raise StorageError("V10 source did not pass full independent recovery")

        with closing(sqlite3.connect(staged, isolation_level=None)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                if db.execute("PRAGMA user_version").fetchone() != (FINGERPRINT_VERSION,):
                    raise StorageError("staged migration candidate is not V10")
                runs = db.execute("SELECT run_id FROM runs LIMIT 2").fetchall()
                if len(runs) != 1:
                    raise StorageError("single-run locator migration requires exactly one run")
                run_id = str(runs[0][0])
                prefixes = db.execute(
                    "SELECT run_id FROM sealed_prefix LIMIT 2",
                ).fetchall()
                if prefixes != [(run_id,)]:
                    raise StorageError("single-run locator prefix does not match the run")
                expected = int(db.execute(
                    "SELECT COUNT(*) FROM sealed_action_fingerprints WHERE run_id=?",
                    (run_id,),
                ).fetchone()[0])
                foreign = db.execute(
                    "SELECT COUNT(*) FROM sealed_action_fingerprints WHERE run_id<>?",
                    (run_id,),
                ).fetchone()[0]
                if foreign:
                    raise StorageError("V10 locator contains foreign run rows")
                db.execute(SINGLE_RUN_DDL)
                db.execute(
                    "INSERT INTO sealed_action_fingerprint_rows(fingerprint,sequence) "
                    "SELECT fingerprint,sequence FROM sealed_action_fingerprints "
                    "WHERE run_id=? ORDER BY fingerprint,sequence",
                    (run_id,),
                )
                actual = int(db.execute(
                    "SELECT COUNT(*) FROM sealed_action_fingerprint_rows",
                ).fetchone()[0])
                if expected != actual:
                    raise StorageError("V11 locator cardinality differs from V10")
                db.execute("DROP TABLE sealed_action_fingerprints")
                db.execute(SINGLE_RUN_VIEW_DDL)
                db.execute(f"PRAGMA user_version={SINGLE_RUN_FINGERPRINT_VERSION}")
                if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise StorageError("migrated candidate foreign key check failed")
                db.commit()
            except BaseException:
                db.rollback()
                raise
            before_vacuum = staged.stat().st_size
            db.execute("VACUUM")
            after_vacuum = staged.stat().st_size
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise StorageError("migrated candidate integrity check failed")

        migrated = recover_hybrid(staged)
        if migrated != baseline:
            raise StorageError("V11 migration changed independently recovered state")
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = Path(str(output_path) + suffix)
            if sidecar.exists() or sidecar.is_symlink():
                raise FileExistsError("migration output sidecar appeared before publication")
        _publish(staged, output_path)

    return {
        "source_version": FINGERPRINT_VERSION,
        "output_version": SINGLE_RUN_FINGERPRINT_VERSION,
        "source_retained": True,
        "source_database_bytes": source_path.stat().st_size,
        "output_database_bytes": output_path.stat().st_size,
        "bytes_saved_by_locator_rewrite_and_vacuum": before_vacuum - after_vacuum,
        "exact_independent_recovery_match": True,
        "external_v10_anchor_reissue_required": True,
        "database": str(output_path),
    }


def _read_single_run_id(source_path: Path) -> str:
    with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA user_version").fetchone() != (FINGERPRINT_VERSION,):
            raise StorageError("migration source must use schema 10")
        rows = db.execute("SELECT run_id FROM runs LIMIT 2").fetchall()
        if len(rows) != 1:
            raise StorageError("single-run locator migration requires exactly one run")
        return str(rows[0][0])
