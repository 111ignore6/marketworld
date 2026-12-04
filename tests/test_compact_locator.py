"""Compact locator must preserve exact identity even with forced collisions."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.storage import action_locator
from marketworld.storage.compact_locator import build_compact_locator
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.hybrid_candidate import build_hybrid, rehydrate_hybrid
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sqlite import StorageError
from marketworld.storage.wire_schema import ARCHIVE_TABLES

RUN_ID = "profile-persisted"


@pytest.mark.parametrize("forced_collision", [False, True])
def test_fingerprint_locator_exact_hits_misses_and_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, forced_collision: bool,
) -> None:
    original = tmp_path / "source.sqlite3"
    v9 = tmp_path / "v9.sqlite3"
    v10 = tmp_path / "v10.sqlite3"
    restored = tmp_path / "restored.sqlite3"
    run_profile(original, pairs=12, workload="multi")
    build_hybrid(original, v9, RUN_ID, through_sequence=18, block_rows=4)
    baseline = recover_hybrid(v9)
    if forced_collision:
        monkeypatch.setattr(action_locator, "action_fingerprint", lambda *_: b"\0" * 8)
    before = v9.read_bytes()
    report = build_compact_locator(v9, v10)
    assert report["exact_recovery_match"] is True
    assert v9.read_bytes() == before
    assert recover_hybrid(v10) == baseline
    with (
        closing(sqlite3.connect(original)) as source,
        closing(sqlite3.connect(v10)) as compact,
    ):
        assert compact.execute("PRAGMA user_version").fetchone()[0] == 10
        compact.execute("BEGIN")
        reader = EvidenceReader(compact, RUN_ID)
        rows = source.execute(
            "SELECT participant_id,action_id,sequence FROM timeline "
            "WHERE action_id IS NOT NULL ORDER BY sequence"
        ).fetchall()
        for participant, action, sequence in rows:
            found = reader.action(participant, action)
            assert found is not None and found[1] == sequence
        assert reader.action("buyer", "nonexistent") is None
        assert reader.action("missing-participant", rows[0][1]) is None
        reader.verify_locator_collisions()
    assert rehydrate_hybrid(v10, restored)["verified"] is True
    with (
        closing(sqlite3.connect(original)) as source,
        closing(sqlite3.connect(restored)) as target,
    ):
        for table, columns, keys in ARCHIVE_TABLES:
            fields = ", ".join(name for name, _ in columns)
            sql = f"SELECT {fields} FROM {table} ORDER BY {', '.join(keys)}"
            assert source.execute(sql).fetchall() == target.execute(sql).fetchall()


def test_fingerprint_corruption_rejected(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    v9 = tmp_path / "v9.sqlite3"
    v10 = tmp_path / "v10.sqlite3"
    run_profile(source, pairs=6)
    build_hybrid(source, v9, RUN_ID, through_sequence=10)
    build_compact_locator(v9, v10)
    with closing(sqlite3.connect(v10)) as db:
        db.execute("UPDATE sealed_action_fingerprints SET fingerprint=zeroblob(8)")
        db.commit()
    with pytest.raises(StorageError, match="hash chain"):
        recover_hybrid(v10)

def test_compact_hit_reuses_verified_original_row(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "source.sqlite3"
    v9 = tmp_path / "v9.sqlite3"
    v10 = tmp_path / "v10.sqlite3"
    run_profile(source, pairs=6)
    build_hybrid(source, v9, RUN_ID, through_sequence=10)
    build_compact_locator(v9, v10)
    with closing(sqlite3.connect(v10)) as db:
        db.execute("BEGIN")
        reader = EvidenceReader(db, RUN_ID)
        raw = next(row for row in reader.timeline() if row[5] is not None)
        original = reader.timeline_at
        calls = 0

        def counted(sequence):
            nonlocal calls
            calls += 1
            return original(sequence)

        monkeypatch.setattr(reader, "timeline_at", counted)
        assert reader.action(raw[4], raw[5]) == raw
        assert calls == 1
