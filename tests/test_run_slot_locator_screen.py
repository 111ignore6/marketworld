"""Tests for the isolated V10 integer-slot locator size screen."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import pytest

from marketworld.benchmarks.run_slot_locator_screen import screen_v10_locator


def _v10_database(path: Path, *, rows_per_run: int = 2_000) -> None:
    with closing(sqlite3.connect(path)) as db:
        db.executescript(
            """
            PRAGMA foreign_keys=ON;
            CREATE TABLE runs(run_id TEXT PRIMARY KEY) WITHOUT ROWID;
            CREATE TABLE sealed_prefix(
                run_id TEXT PRIMARY KEY REFERENCES runs(run_id) ON DELETE CASCADE
            ) WITHOUT ROWID;
            CREATE TABLE sealed_action_fingerprints(
                run_id TEXT NOT NULL REFERENCES sealed_prefix(run_id) ON DELETE CASCADE,
                fingerprint BLOB NOT NULL CHECK(length(fingerprint)=8),
                sequence INTEGER NOT NULL CHECK(sequence>0),
                PRIMARY KEY(run_id,fingerprint,sequence)
            ) WITHOUT ROWID;
            PRAGMA user_version=10;
            """
        )
        for run_id in ("run-a", "run-b"):
            db.execute("INSERT INTO runs VALUES (?)", (run_id,))
            db.execute("INSERT INTO sealed_prefix VALUES (?)", (run_id,))
            db.executemany(
                "INSERT INTO sealed_action_fingerprints VALUES (?,?,?)",
                (
                    (run_id, sha256(f"{run_id}:{sequence}".encode()).digest()[:8], sequence)
                    for sequence in range(1, rows_per_run + 1)
                ),
            )
        db.commit()


def test_slot_screen_preserves_rows_and_triggered_writes(tmp_path: Path) -> None:
    source = tmp_path / "v10.sqlite3"
    _v10_database(source)
    original = sha256(source.read_bytes()).digest()

    report = screen_v10_locator(source, reference_bytes=source.stat().st_size * 10)

    assert report["source_bytes_unchanged"] is True
    assert report["locator_rows"] == 4_000
    assert report["run_count"] == 2
    assert report["normalized_rows_match"] is True
    assert report["insert_update_delete_probes_passed"] is True
    assert report["integrity_check"] == "ok"
    assert report["foreign_key_violations"] == 0
    assert report["reference_reduction_percent"] is not None
    assert report["target_80_percent_met"] is True
    assert any(
        "SEARCH f USING PRIMARY KEY (run_slot=? AND fingerprint=?)" in detail
        for detail in report["point_lookup_query_plan"]
    )
    assert sha256(source.read_bytes()).digest() == original
    assert sorted(path.name for path in tmp_path.iterdir()) == ["v10.sqlite3"]


def test_slot_screen_rejects_non_v10_source(tmp_path: Path) -> None:
    source = tmp_path / "v9.sqlite3"
    _v10_database(source)
    with closing(sqlite3.connect(source)) as db:
        db.execute("PRAGMA user_version=9")

    with pytest.raises(ValueError, match="schema 10"):
        screen_v10_locator(source)


def test_slot_screen_rejects_missing_source(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        screen_v10_locator(tmp_path / "missing.sqlite3")
