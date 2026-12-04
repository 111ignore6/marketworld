"""Isolated V9 candidate tests; the production SQLiteStore must reject V9."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.benchmarks.profile import run_profile
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.hybrid_candidate import _seal, build_hybrid, rehydrate_hybrid
from marketworld.storage.sealed_range import (
    TIMELINE_SPEC,
    TRADE_SPEC,
    SealError,
    _select_range,
)
from marketworld.storage.sqlite import SQLiteStore, StorageError
from marketworld.storage.wire_schema import ARCHIVE_TABLES

RUN_ID = "profile-persisted"


@pytest.mark.parametrize("workload", ["matched", "resting", "cancel", "multi"])
def test_hybrid_raw_reader_and_physical_replacement(tmp_path: Path, workload: str) -> None:
    source = tmp_path / "source.sqlite3"
    output = tmp_path / "hybrid.sqlite3"
    run_profile(source, pairs=8, workload=workload)
    store = SQLiteStore(source)
    try:
        RunManager(store).checkpoint_run(RUN_ID)
    finally:
        store.close()
    original = source.read_bytes()
    with closing(sqlite3.connect(source)) as db:
        head = db.execute("SELECT head_sequence FROM runs").fetchone()[0]
    through = head // 2
    report = build_hybrid(source, output, RUN_ID, through_sequence=through, block_rows=3)
    assert report["exact_raw_evidence_match"] is True
    assert report["candidate_database_bytes"] == output.stat().st_size
    assert source.read_bytes() == original
    with (
        closing(sqlite3.connect(source)) as old,
        closing(sqlite3.connect(output)) as new,
    ):
        assert new.execute("PRAGMA user_version").fetchone()[0] == 9
        assert new.execute("SELECT MIN(sequence) FROM timeline").fetchone()[0] == through + 1
        assert new.execute(
            "SELECT COUNT(*) FROM action_trades WHERE sequence<=?", (through,),
        ).fetchone()[0] == 0
        assert old.execute("SELECT * FROM checkpoints").fetchall() == (
            new.execute("SELECT * FROM checkpoints").fetchall()
        )
        new.execute("BEGIN")
        reader = EvidenceReader(new, RUN_ID)
        for first, last in ((1, head), (through, through + 1), (head, head), (2, 4)):
            assert list(reader.timeline(first, last)) == list(
                _select_range(old, TIMELINE_SPEC, RUN_ID, first, last)
            )
            assert list(reader.trades(first, last)) == list(
                _select_range(old, TRADE_SPEC, RUN_ID, first, last)
            )
        for row in _select_range(old, TIMELINE_SPEC, RUN_ID, 1, head):
            assert reader.timeline_at(row[1]) == row
            if row[4] is not None and row[5] is not None:
                assert reader.action(row[4], row[5]) == row
        assert reader.action("missing", "missing") is None
        assert list(reader.registration_ids(head)) == [
            row[0] for row in old.execute(
                "SELECT participant_id FROM timeline WHERE event_type='participant_registered' "
                "ORDER BY sequence"
            )
        ]
    with pytest.raises(StorageError, match="newer than supported"):
        SQLiteStore(output)
    with pytest.raises(FileExistsError):
        build_hybrid(source, output, RUN_ID, through_sequence=through)


def test_failed_seal_rolls_back_schema_blocks_locators_and_rows(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    run_profile(source, pairs=4)
    with closing(sqlite3.connect(source, isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        head = db.execute("SELECT head_sequence FROM runs").fetchone()[0]
        count = db.execute("SELECT COUNT(*) FROM timeline").fetchone()[0]
        db.execute(
            "CREATE TRIGGER injected_delete BEFORE DELETE ON timeline "
            "BEGIN SELECT RAISE(ABORT, 'injected seal failure'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="injected seal"):
            _seal(db, RUN_ID, head, 3, "deflate")
        assert db.execute("PRAGMA user_version").fetchone()[0] == 8
        assert db.execute("SELECT COUNT(*) FROM timeline").fetchone()[0] == count
        assert db.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE name LIKE 'sealed_%'"
        ).fetchone()[0] == 0


def test_corrupt_locator_fails_closed(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    output = tmp_path / "hybrid.sqlite3"
    run_profile(source, pairs=4)
    with closing(sqlite3.connect(source)) as db:
        head = db.execute("SELECT head_sequence FROM runs").fetchone()[0]
    build_hybrid(source, output, RUN_ID, through_sequence=head)
    with closing(sqlite3.connect(output)) as db:
        participant, action = db.execute(
            "SELECT participant_id,action_id FROM sealed_actions LIMIT 1"
        ).fetchone()
        db.execute("UPDATE sealed_actions SET sequence=1")
        db.commit()
        db.execute("BEGIN")
        with pytest.raises(SealError, match="locator"):
            EvidenceReader(db, RUN_ID).action(participant, action)


def test_rejected_receipt_survives_sealing(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    output = tmp_path / "hybrid.sqlite3"
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.create_run(ExperimentConfig(
            run_id=RUN_ID, seed=7, duration_ticks=10,
            instruments=(InstrumentSpec("ACME", "Acme", initial_price_ticks=100),),
        ))
        token = manager.register_participant(RUN_ID, "poor", cash_minor=0)
        manager.start_run(RUN_ID)
        principal = manager.authenticate(RUN_ID, token)
        receipt = manager.submit_order(principal, "rejected", "b1", "ACME", Side.BUY, 100, 1)
        assert receipt.accepted is False
        head = store.timeline_head_sequence(RUN_ID)
    finally:
        store.close()
    build_hybrid(source, output, RUN_ID, through_sequence=head)
    with (
        closing(sqlite3.connect(source)) as old,
        closing(sqlite3.connect(output)) as new,
    ):
        original = old.execute(
            "SELECT " + ", ".join(name for name, _ in TIMELINE_SPEC[1]) +
            " FROM timeline WHERE participant_id='poor' AND action_id='rejected'"
        ).fetchone()
        new.execute("BEGIN")
        assert EvidenceReader(new, RUN_ID).action("poor", "rejected") == original
        assert original[9] == 0


@pytest.mark.parametrize("workload", ["matched", "resting", "cancel", "multi"])
def test_hybrid_rehydrates_to_exact_v8_and_recovers(tmp_path: Path, workload: str) -> None:
    source = tmp_path / "source.sqlite3"
    hybrid = tmp_path / "hybrid.sqlite3"
    restored = tmp_path / "restored.sqlite3"
    run_profile(source, pairs=12, workload=workload)
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.checkpoint_run(RUN_ID)
        original_state = _state_fingerprint(manager.get_run(RUN_ID).export_state(
            include_journal=False
        ))
        head = store.timeline_head_sequence(RUN_ID)
    finally:
        store.close()
    original = source.read_bytes()
    build_hybrid(source, hybrid, RUN_ID, through_sequence=head - 2, block_rows=3)
    result = rehydrate_hybrid(hybrid, restored)
    assert result["verified"] is True
    assert source.read_bytes() == original
    with (
        closing(sqlite3.connect(source)) as old,
        closing(sqlite3.connect(restored)) as new,
    ):
        for table, columns, keys in ARCHIVE_TABLES:
            fields = ", ".join(name for name, _ in columns)
            sql = f"SELECT {fields} FROM {table} ORDER BY {', '.join(keys)}"
            assert old.execute(sql).fetchall() == new.execute(sql).fetchall()
    store = SQLiteStore(restored)
    try:
        assert store.verify_hash_chain(RUN_ID)
        assert _state_fingerprint(RunManager(store).get_run(RUN_ID).export_state(
            include_journal=False
        )) == original_state
    finally:
        store.close()


def test_rehydration_refuses_corrupted_block_without_publication(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    hybrid = tmp_path / "hybrid.sqlite3"
    restored = tmp_path / "restored.sqlite3"
    run_profile(source, pairs=4)
    build_hybrid(source, hybrid, RUN_ID, through_sequence=3)
    with closing(sqlite3.connect(hybrid)) as db:
        db.execute("UPDATE sealed_blocks SET digest=zeroblob(32)")
        db.commit()
    with pytest.raises(SealError, match="digest"):
        rehydrate_hybrid(hybrid, restored)
    assert not restored.exists()


def test_point_cache_reuses_only_identical_verified_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage import evidence_reader

    source = tmp_path / "source.sqlite3"
    output = tmp_path / "hybrid.sqlite3"
    run_profile(source, pairs=4)
    build_hybrid(source, output, RUN_ID, through_sequence=6, block_rows=3)
    original_decode = evidence_reader.decode_range
    calls = 0

    def counted(block):
        nonlocal calls
        calls += 1
        return original_decode(block)

    monkeypatch.setattr(evidence_reader, "decode_range", counted)
    with closing(sqlite3.connect(output)) as db:
        db.execute("BEGIN")
        reader = EvidenceReader(db, RUN_ID)
        assert reader.timeline_at(1)[1] == 1
        assert reader.timeline_at(2)[1] == 2
        assert reader.timeline_at(3)[1] == 3
        assert calls == 1
        assert reader.timeline_at(4)[1] == 4
        assert calls == 2
        assert reader.timeline_at(1)[1] == 1
        assert calls == 3
        # Even a changed block read on this connection cannot hit the cache.
        db.execute("UPDATE sealed_blocks SET digest=zeroblob(32) WHERE first_sequence=1")
        with pytest.raises(SealError, match="digest"):
            reader.timeline_at(1)
        db.rollback()


def test_merged_events_decode_once_per_range_and_preserve_fills(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage import evidence_reader

    source = tmp_path / "source.sqlite3"
    output = tmp_path / "hybrid.sqlite3"
    run_profile(source, pairs=12, workload="multi")
    build_hybrid(source, output, RUN_ID, through_sequence=12, block_rows=3)
    original_decode = evidence_reader.decode_range
    calls = 0

    def counted(block):
        nonlocal calls
        calls += 1
        return original_decode(block)

    monkeypatch.setattr(evidence_reader, "decode_range", counted)
    with (
        closing(sqlite3.connect(source)) as old,
        closing(sqlite3.connect(output)) as new,
    ):
        new.execute("BEGIN")
        reader = EvidenceReader(new, RUN_ID)
        merged = list(reader.events())
        assert calls == 4
        assert [event for event, _ in merged] == list(
            _select_range(old, TIMELINE_SPEC, RUN_ID, 1, reader.head)
        )
        assert [trade for _, fills in merged for trade in fills] == list(
            _select_range(old, TRADE_SPEC, RUN_ID, 1, reader.head)
        )
        assert list(reader.events(11, 14)) == [
            (event, fills) for event, fills in merged if 11 <= event[1] <= 14
        ]

def test_hybrid_read_comparison_counts_and_digest_match(tmp_path: Path) -> None:
    from marketworld.benchmarks.hybrid_read_compare import compare_reads

    source = tmp_path / "source.sqlite3"
    output = tmp_path / "hybrid.sqlite3"
    run_profile(source, pairs=12, workload="multi")
    build_hybrid(source, output, RUN_ID, through_sequence=12, block_rows=3)
    report = compare_reads(output, RUN_ID, repeats=2)
    assert report["exact_typed_stream_digests_match"] is True
    assert report["summary"]["separate"]["median_decodes"] == 8
    assert report["summary"]["merged"]["median_decodes"] == 4
    assert len(report["samples"]["merged"]) == 2
