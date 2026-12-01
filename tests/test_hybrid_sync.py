"""Snapshot suffix sync with fills, checkpoints, idempotency and rollback."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_incremental import extend_sealed_prefix
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_sync import sync_hybrid_suffix
from marketworld.storage.sealed_range import SealError
from marketworld.storage.sqlite import SQLiteStore

RUN = "sync-run"


def _rows(path: Path, table: str):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall()


def _start(path: Path):
    store = SQLiteStore(path)
    manager = RunManager(store, checkpoint_interval_events=None)
    manager.create_run(ExperimentConfig(
        RUN, 42, (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),), 10,
    ))
    buyer = manager.authenticate(RUN, manager.register_participant(
        RUN, "buyer", cash_minor=10000,
    ))
    seller = manager.authenticate(RUN, manager.register_participant(
        RUN, "seller", positions={"ACME": 10},
    ))
    manager.start_run(RUN)
    assert manager.submit_order(seller, "ask", "ask", "ACME", Side.SELL, 100, 2).accepted
    manager.checkpoint_run(RUN)
    return store, manager, buyer


@pytest.mark.parametrize("compact", [False, True])
def test_sync_new_suffix_and_extend_again(tmp_path: Path, compact: bool) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    rebuilt = tmp_path / "rebuilt.sqlite3"
    store, manager, buyer = _start(source)
    try:
        first = store.timeline_head_sequence(RUN)
        build_hybrid_direct(source, candidate, RUN, through_sequence=first, compact=compact)
        blocks = _rows(candidate, "sealed_blocks")
        assert manager.submit_order(buyer, "bid-1", "bid-1", "ACME", Side.BUY, 100, 1).accepted
        manager.advance_run(RUN, 2)
        manager.checkpoint_run(RUN)
        assert manager.submit_order(buyer, "bid-2", "bid-2", "ACME", Side.BUY, 100, 1).accepted
        manager.advance_run(RUN, 10)
        manager.checkpoint_run(RUN)
        head = store.timeline_head_sequence(RUN)
        report = sync_hybrid_suffix(source, candidate, RUN)
        assert report["old_head"] == first and report["new_head"] == head
        assert report["appended_fills"] == 2
        assert _rows(candidate, "sealed_blocks") == blocks
        assert _rows(candidate, "checkpoints") == _rows(source, "checkpoints")
        build_hybrid_direct(source, rebuilt, RUN, through_sequence=head, compact=compact)
        assert recover_hybrid(candidate) == recover_hybrid(rebuilt)
        assert sync_hybrid_suffix(source, candidate, RUN)["appended_timeline_rows"] == 0
        extend_sealed_prefix(source, candidate, RUN, through_sequence=head)
        assert recover_hybrid(candidate) == recover_hybrid(rebuilt)
        assert _rows(candidate, "sealed_blocks")[:len(blocks)] == blocks
    finally:
        store.close()


def test_sync_rolls_back_if_old_evidence_diverges(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    store, manager, buyer = _start(source)
    try:
        build_hybrid_direct(source, candidate, RUN, through_sequence=2)
        with closing(sqlite3.connect(candidate)) as db:
            db.execute("UPDATE timeline SET event_hash=zeroblob(32) WHERE sequence=4")
            db.commit()
        before = _rows(candidate, "timeline")
        old_head = _rows(candidate, "runs")
        assert manager.submit_order(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1).accepted
        with pytest.raises(SealError, match="differs|mismatch"):
            sync_hybrid_suffix(source, candidate, RUN)
        assert _rows(candidate, "timeline") == before
        assert _rows(candidate, "runs") == old_head
    finally:
        store.close()
