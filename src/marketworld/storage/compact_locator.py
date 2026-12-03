"""Build a fresh V10 fingerprint-locator candidate from a verified V9 snapshot."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.storage import action_locator
from marketworld.storage.archive import _destination, _publish
from marketworld.storage.evidence_reader import VERSION
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sealed_range import SealError

DDL = """CREATE TABLE sealed_action_fingerprints (
    run_id TEXT NOT NULL REFERENCES sealed_prefix(run_id) ON DELETE CASCADE,
    fingerprint BLOB NOT NULL CHECK(length(fingerprint)=8),
    sequence INTEGER NOT NULL CHECK(sequence>0),
    PRIMARY KEY(run_id,fingerprint,sequence)
) WITHOUT ROWID"""

SINGLE_RUN_DDL = """CREATE TABLE sealed_action_fingerprint_rows (
    fingerprint BLOB NOT NULL CHECK(length(fingerprint)=8),
    sequence INTEGER NOT NULL CHECK(sequence>0),
    PRIMARY KEY(fingerprint,sequence)
) WITHOUT ROWID"""
SINGLE_RUN_VIEW_DDL = """CREATE VIEW sealed_action_fingerprints AS
    SELECT p.run_id,f.fingerprint,f.sequence
    FROM sealed_action_fingerprint_rows AS f
    CROSS JOIN sealed_prefix AS p"""

RUN_SLOT_DIRECTORY_DDL = """CREATE TABLE sealed_action_fingerprint_runs (
    run_slot INTEGER PRIMARY KEY CHECK(run_slot > 0),
    run_id TEXT NOT NULL UNIQUE REFERENCES sealed_prefix(run_id) ON DELETE CASCADE
) WITHOUT ROWID"""
RUN_SLOT_ROWS_DDL = """CREATE TABLE sealed_action_fingerprint_rows (
    run_slot INTEGER NOT NULL REFERENCES sealed_action_fingerprint_runs(run_slot)
        ON DELETE CASCADE,
    fingerprint BLOB NOT NULL CHECK(length(fingerprint)=8),
    sequence INTEGER NOT NULL CHECK(sequence>0),
    PRIMARY KEY(run_slot,fingerprint,sequence)
) WITHOUT ROWID"""

# V16 is the canonical single-run shape: ownership comes from the database's
# one-run metadata and is not repeated in each locator row or compatibility view.
SINGLE_RUN_ROW_LOCATOR_DDL = """CREATE TABLE sealed_action_fingerprint_single (
    fingerprint BLOB NOT NULL CHECK(length(fingerprint)=4),
    sequence INTEGER NOT NULL CHECK(sequence>0),
    PRIMARY KEY(fingerprint,sequence)
) WITHOUT ROWID"""


RANGE_INDEX_DDL = (
    "CREATE INDEX IF NOT EXISTS sealed_fingerprints_by_sequence "
    "ON sealed_action_fingerprints(run_id,sequence)"
)
RANGE_LOCATOR_SQL = (
    "SELECT fingerprint,sequence FROM sealed_action_fingerprints WHERE run_id=? "
    "AND sequence BETWEEN ? AND ? ORDER BY sequence,fingerprint"
)


def prepare_locator_range_index(candidate_path: Path) -> None:
    """Build an optional covering index for offline V10 range verification."""
    path = candidate_path.resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA user_version").fetchone() != (10,):
            raise SealError("locator range index requires an isolated V10 candidate")
        db.execute(RANGE_INDEX_DDL)


def _index_bytes(db: sqlite3.Connection, name: str) -> int | None:
    try:
        row = db.execute("SELECT SUM(pgsize) FROM dbstat WHERE name=?", (name,)).fetchone()
        return int(row[0]) if row is not None and row[0] is not None else None
    except sqlite3.OperationalError:
        return None


def build_compact_locator(source_path: Path, output: Path) -> dict[str, Any]:
    """Copy, certify, replace just the index, VACUUM, certify and publish.

    V9 source, all original evidence, full run hashes and checkpoint blobs remain
    unchanged. V10 is a research variant, never an online authority.
    """
    source_path = source_path.resolve(strict=True)
    output = _destination(output)
    suffixes = ("-wal", "-shm", "-journal")
    for suffix in suffixes:
        path = Path(str(output) + suffix)
        if path.exists() or path.is_symlink():
            raise FileExistsError("existing output sidecar")
    with TemporaryDirectory(prefix=".mw-fingerprint-", dir=output.parent) as directory:
        staged = Path(directory) / "candidate.sqlite3"
        with (
            closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(staged, isolation_level=None)) as db,
        ):
            source.execute("BEGIN")
            if source.execute("PRAGMA user_version").fetchone()[0] != VERSION:
                raise SealError("compact index requires isolated V9 input")
            source.backup(db)
            db.execute("PRAGMA journal_mode=DELETE")
            source.rollback()
        baseline = recover_hybrid(staged)
        with closing(sqlite3.connect(staged, isolation_level=None)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            # Compare both layouts after equivalent physical compaction.
            db.execute("VACUUM")
            before = staged.stat().st_size
            text_index_bytes = _index_bytes(db, "sealed_actions")
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute(DDL)
                count = int(db.execute("SELECT COUNT(*) FROM sealed_actions").fetchone()[0])
                rows = db.execute(
                    "SELECT run_id,participant_id,action_id,sequence FROM sealed_actions "
                    "ORDER BY run_id,participant_id,action_id"
                )
                db.executemany(
                    "INSERT INTO sealed_action_fingerprints VALUES (?,?,?)",
                    ((run_id, action_locator.action_fingerprint(pid, action), seq)
                     for run_id, pid, action, seq in rows),
                )
                actual = int(db.execute(
                    "SELECT COUNT(*) FROM sealed_action_fingerprints"
                ).fetchone()[0])
                if count != actual:
                    raise SealError("fingerprint locator cardinality changed")
                db.execute("DROP TABLE sealed_actions")
                db.execute(f"PRAGMA user_version={action_locator.FINGERPRINT_VERSION}")
                db.commit()
            except BaseException:
                db.rollback()
                raise
            db.execute("VACUUM")
            after = staged.stat().st_size
            compact_index_bytes = _index_bytes(db, "sealed_action_fingerprints")
        candidate = recover_hybrid(staged)
        if candidate != baseline:
            raise SealError("compact locator changed verified recovered state")
        for suffix in suffixes:
            path = Path(str(output) + suffix)
            if path.exists() or path.is_symlink():
                raise FileExistsError("existing output sidecar")
        _publish(staged, output)
    return {
        "version": action_locator.FINGERPRINT_VERSION,
        "locator_count": count,
        "text_index_page_bytes": text_index_bytes,
        "fingerprint_index_page_bytes": compact_index_bytes,
        "compacted_v9_bytes": before,
        "compacted_v10_bytes": after,
        "candidate_bytes_saved": before - after,
        "exact_recovery_match": True,
        "source_retained": True,
        "production_compatible": False,
    }
