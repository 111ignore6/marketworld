"""Screen dictionary-coded run slots for V10 locator storage.

This command rewrites only a temporary SQLite backup. It never mutates the
source database and emits aggregate metrics without run IDs or evidence rows.
The resulting layout is a research candidate, not a supported MarketWorld
format.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import closing
from hashlib import sha256
from itertools import zip_longest
from pathlib import Path
from typing import Any, cast

MAX_SOURCE_BYTES = 1_000_000_000
MIN_FREE_BYTES = 64 * 1024 * 1024
SOURCE_TABLE = "sealed_action_fingerprints"


def _sha256_file(path: Path) -> bytes:
    digest = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.digest()


def _locator_rows(db: sqlite3.Connection) -> Iterator[tuple[str, bytes, int]]:
    for run_id, fingerprint, sequence in db.execute(
        "SELECT run_id,fingerprint,sequence FROM sealed_action_fingerprints "
        "ORDER BY run_id,fingerprint,sequence"
    ):
        if not isinstance(run_id, str) or not isinstance(fingerprint, bytes):
            raise ValueError("V10 locator contains invalid SQLite storage classes")
        if type(sequence) is not int:
            raise ValueError("V10 locator contains an invalid sequence")
        yield run_id, fingerprint, sequence


def _convert_locator(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("BEGIN IMMEDIATE")
    db.execute(f"ALTER TABLE {SOURCE_TABLE} RENAME TO sealed_action_fingerprints_legacy")
    db.execute(
        "CREATE TABLE sealed_action_fingerprint_runs ("
        "run_slot INTEGER PRIMARY KEY CHECK(run_slot>0),"
        "run_id TEXT NOT NULL UNIQUE REFERENCES sealed_prefix(run_id) ON DELETE CASCADE)"
    )
    db.execute(
        "INSERT INTO sealed_action_fingerprint_runs(run_id) "
        "SELECT run_id FROM sealed_prefix ORDER BY run_id"
    )
    db.execute(
        "CREATE TABLE sealed_action_fingerprint_rows ("
        "run_slot INTEGER NOT NULL REFERENCES sealed_action_fingerprint_runs(run_slot) "
        "ON DELETE CASCADE,"
        "fingerprint BLOB NOT NULL CHECK(length(fingerprint)=8),"
        "sequence INTEGER NOT NULL CHECK(sequence>0),"
        "PRIMARY KEY(run_slot,fingerprint,sequence)) WITHOUT ROWID"
    )
    db.execute(
        "INSERT INTO sealed_action_fingerprint_rows(run_slot,fingerprint,sequence) "
        "SELECT r.run_slot,f.fingerprint,f.sequence "
        "FROM sealed_action_fingerprints_legacy AS f "
        "JOIN sealed_action_fingerprint_runs AS r USING(run_id)"
    )
    db.execute(f"DROP TABLE {SOURCE_TABLE}_legacy")
    db.execute(
        "CREATE VIEW sealed_action_fingerprints AS "
        "SELECT r.run_id,f.fingerprint,f.sequence "
        "FROM sealed_action_fingerprint_rows AS f "
        "JOIN sealed_action_fingerprint_runs AS r USING(run_slot)"
    )
    db.execute(
        "CREATE TRIGGER sealed_action_fingerprints_insert "
        "INSTEAD OF INSERT ON sealed_action_fingerprints BEGIN "
        "INSERT INTO sealed_action_fingerprint_runs(run_id) VALUES(NEW.run_id) "
        "ON CONFLICT(run_id) DO NOTHING; "
        "INSERT INTO sealed_action_fingerprint_rows(run_slot,fingerprint,sequence) "
        "SELECT run_slot,NEW.fingerprint,NEW.sequence "
        "FROM sealed_action_fingerprint_runs WHERE run_id=NEW.run_id; END"
    )
    db.execute(
        "CREATE TRIGGER sealed_action_fingerprints_update "
        "INSTEAD OF UPDATE ON sealed_action_fingerprints BEGIN "
        "INSERT INTO sealed_action_fingerprint_runs(run_id) VALUES(NEW.run_id) "
        "ON CONFLICT(run_id) DO NOTHING; "
        "DELETE FROM sealed_action_fingerprint_rows WHERE run_slot=("
        "SELECT run_slot FROM sealed_action_fingerprint_runs WHERE run_id=OLD.run_id) "
        "AND fingerprint=OLD.fingerprint AND sequence=OLD.sequence; "
        "INSERT INTO sealed_action_fingerprint_rows(run_slot,fingerprint,sequence) "
        "SELECT run_slot,NEW.fingerprint,NEW.sequence "
        "FROM sealed_action_fingerprint_runs WHERE run_id=NEW.run_id; END"
    )
    db.execute(
        "CREATE TRIGGER sealed_action_fingerprints_delete "
        "INSTEAD OF DELETE ON sealed_action_fingerprints BEGIN "
        "DELETE FROM sealed_action_fingerprint_rows WHERE run_slot=("
        "SELECT run_slot FROM sealed_action_fingerprint_runs WHERE run_id=OLD.run_id) "
        "AND fingerprint=OLD.fingerprint AND sequence=OLD.sequence; END"
    )
    db.execute("COMMIT")
    db.execute("PRAGMA foreign_keys=ON")


def _same_rows(source: sqlite3.Connection, candidate: sqlite3.Connection) -> bool:
    left = _locator_rows(source)
    right = _locator_rows(candidate)
    for source_row, candidate_row in zip_longest(left, right):
        if source_row != candidate_row:
            return False
    return True


def _write_probes(db: sqlite3.Connection) -> bool:
    run_id_row = db.execute(
        "SELECT run_id FROM sealed_action_fingerprint_runs ORDER BY run_slot LIMIT 1"
    ).fetchone()
    maximum = db.execute(
        "SELECT COALESCE(MAX(sequence),0) FROM sealed_action_fingerprint_rows"
    ).fetchone()[0]
    if run_id_row is None or type(maximum) is not int or maximum >= (1 << 63) - 2:
        return False
    run_id = cast(str, run_id_row[0])
    fingerprint = sha256(b"marketworld-run-slot-locator-screen").digest()[:8]
    sequence = maximum + 1
    db.execute("BEGIN")
    try:
        db.execute(
            "INSERT INTO sealed_action_fingerprints VALUES(?,?,?)",
            (run_id, fingerprint, sequence),
        )
        inserted = db.execute(
            "SELECT 1 FROM sealed_action_fingerprints "
            "WHERE run_id=? AND fingerprint=? AND sequence=?",
            (run_id, fingerprint, sequence),
        ).fetchone()
        db.execute(
            "UPDATE sealed_action_fingerprints SET sequence=? "
            "WHERE run_id=? AND fingerprint=? AND sequence=?",
            (sequence + 1, run_id, fingerprint, sequence),
        )
        updated = db.execute(
            "SELECT 1 FROM sealed_action_fingerprints "
            "WHERE run_id=? AND fingerprint=? AND sequence=?",
            (run_id, fingerprint, sequence + 1),
        ).fetchone()
        db.execute(
            "DELETE FROM sealed_action_fingerprints "
            "WHERE run_id=? AND fingerprint=? AND sequence=?",
            (run_id, fingerprint, sequence + 1),
        )
        deleted = db.execute(
            "SELECT 1 FROM sealed_action_fingerprints "
            "WHERE run_id=? AND fingerprint=? AND sequence=?",
            (run_id, fingerprint, sequence + 1),
        ).fetchone()
        return inserted is not None and updated is not None and deleted is None
    finally:
        db.rollback()


def screen_v10_locator(
    database: Path, *, reference_bytes: int | None = None,
    scratch_directory: Path | None = None,
) -> dict[str, Any]:
    """Compare V10's repeated text run IDs with integer-slot normalization."""
    source_path = database.expanduser().resolve(strict=True)
    if not source_path.is_file():
        raise ValueError("source must be a regular V10 database file")
    if reference_bytes is not None and (
        type(reference_bytes) is not int or reference_bytes <= 0
    ):
        raise ValueError("reference_bytes must be a positive integer")
    source_bytes = source_path.stat().st_size
    if source_bytes <= 0 or source_bytes > MAX_SOURCE_BYTES:
        raise ValueError("source database must be between 1 byte and 1 GB")
    sidecars = tuple(
        Path(f"{source_path}{suffix}") for suffix in ("-wal", "-shm", "-journal")
    )
    if any(path.exists() and path.stat().st_size for path in sidecars):
        raise ValueError("source file family must be quiescent and checkpointed")
    scratch = (
        scratch_directory.expanduser().resolve(strict=True)
        if scratch_directory is not None else None
    )
    temporary_parent = scratch if scratch is not None else Path(tempfile.gettempdir())
    if not temporary_parent.is_dir():
        raise ValueError("scratch_directory must be an existing directory")
    free_space = shutil.disk_usage(temporary_parent).free
    if free_space < source_bytes * 2 + MIN_FREE_BYTES:
        raise OSError("insufficient free space for a bounded locator copy and VACUUM")

    source_digest = _sha256_file(source_path)
    with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source:
        source.execute("BEGIN")
        if source.execute("PRAGMA user_version").fetchone()[0] != 10:
            raise ValueError("source database must use schema 10")
        if source.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
            raise ValueError("source database must use DELETE journaling")
        object_type = source.execute(
            "SELECT type FROM sqlite_master WHERE name=?", (SOURCE_TABLE,),
        ).fetchone()
        columns = tuple(
            row[1] for row in source.execute(f"PRAGMA table_info({SOURCE_TABLE})")
        )
        if object_type != ("table",) or columns != ("run_id", "fingerprint", "sequence"):
            raise ValueError("schema 10 source must contain its original fingerprint table")
        if source.execute(
            "SELECT 1 FROM sqlite_master WHERE name IN "
            "('sealed_action_fingerprint_runs','sealed_action_fingerprint_rows') LIMIT 1"
        ).fetchone() is not None:
            raise ValueError("source already contains a run-slot locator layout")
        run_count = int(source.execute("SELECT COUNT(*) FROM sealed_prefix").fetchone()[0])
        locator_rows = int(
            source.execute(f"SELECT COUNT(*) FROM {SOURCE_TABLE}").fetchone()[0]
        )
        if run_count < 1 or locator_rows < 1:
            raise ValueError("source V10 locator must contain sealed runs and rows")
        before_page_size = int(source.execute("PRAGMA page_size").fetchone()[0])
        before_page_count = int(source.execute("PRAGMA page_count").fetchone()[0])
        before_file_bytes = source_bytes

        with tempfile.TemporaryDirectory(
            prefix="mw-run-slot-screen-", dir=temporary_parent,
        ) as directory:
            candidate_path = Path(directory) / "candidate.sqlite3"
            with closing(sqlite3.connect(candidate_path, isolation_level=None)) as candidate:
                source.backup(candidate)
                _convert_locator(candidate)
                candidate_rows = int(
                    candidate.execute(
                        "SELECT COUNT(*) FROM sealed_action_fingerprint_rows"
                    ).fetchone()[0]
                )
                normalized_rows_match = candidate_rows == locator_rows and _same_rows(
                    source, candidate,
                )
                write_probes_passed = _write_probes(candidate)
                plan = [
                    str(row[3]) for row in candidate.execute(
                        "EXPLAIN QUERY PLAN SELECT sequence "
                        "FROM sealed_action_fingerprints WHERE run_id=? AND fingerprint=?",
                        ("screen-probe", b"\0" * 8),
                    )
                ]
                candidate.execute("VACUUM")
                after_file_bytes = candidate_path.stat().st_size
                after_page_size = int(candidate.execute("PRAGMA page_size").fetchone()[0])
                after_page_count = int(candidate.execute("PRAGMA page_count").fetchone()[0])
                integrity = str(candidate.execute("PRAGMA integrity_check").fetchone()[0])
                foreign_key_violations = len(
                    candidate.execute("PRAGMA foreign_key_check").fetchall()
                )

    source_unchanged = _sha256_file(source_path) == source_digest
    if not source_unchanged:
        raise RuntimeError("read-only source database changed during locator screen")
    if (
        not normalized_rows_match or not write_probes_passed
        or integrity != "ok" or foreign_key_violations != 0
        or not any("SEARCH f USING PRIMARY KEY" in row for row in plan)
    ):
        raise RuntimeError("normalized locator failed an exactness or SQLite access check")

    storage_reduction = 100.0 * (before_file_bytes - after_file_bytes) / before_file_bytes
    reference_reduction = (
        100.0 * (reference_bytes - after_file_bytes) / reference_bytes
        if reference_bytes is not None else None
    )
    return {
        "report_version": 1,
        "candidate_layout": "integer run_slot dictionary + fingerprint/sequence WITHOUT ROWID",
        "source_schema_version": 10,
        "source_database_bytes": before_file_bytes,
        "normalized_database_bytes": after_file_bytes,
        "bytes_saved_vs_v10": before_file_bytes - after_file_bytes,
        "storage_reduction_vs_v10_percent": round(storage_reduction, 6),
        "reference_database_bytes": reference_bytes,
        "reference_reduction_percent": (
            round(reference_reduction, 6) if reference_reduction is not None else None
        ),
        "target_80_percent_met": (
            after_file_bytes <= reference_bytes * 0.2
            if reference_bytes is not None else None
        ),
        "locator_rows": locator_rows,
        "run_count": run_count,
        "source_page_size": before_page_size,
        "source_page_count": before_page_count,
        "normalized_page_size": after_page_size,
        "normalized_page_count": after_page_count,
        "normalized_rows_match": normalized_rows_match,
        "insert_update_delete_probes_passed": write_probes_passed,
        "point_lookup_query_plan": plan,
        "integrity_check": integrity,
        "foreign_key_violations": foreign_key_violations,
        "source_bytes_unchanged": source_unchanged,
        "candidate_database_retained": False,
        "uploaded_user_data": False,
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--reference-bytes", type=int)
    parser.add_argument("--scratch-directory", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    report = screen_v10_locator(
        args.database,
        reference_bytes=args.reference_bytes,
        scratch_directory=args.scratch_directory,
    )
    serialized = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if args.report is not None:
        report_path = args.report.expanduser().resolve()
        if report_path.exists():
            raise FileExistsError("refusing to overwrite an existing report")
        report_path.parent.mkdir(parents=True, exist_ok=True)
        with report_path.open("x", encoding="utf-8") as output:
            output.write(serialized)
    print(serialized, end="")


if __name__ == "__main__":
    main()
