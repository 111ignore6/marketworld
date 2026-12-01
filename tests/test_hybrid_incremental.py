"""Incremental seal equivalence, existing-block preservation and atomic rollback."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_incremental import extend_sealed_prefix
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sealed_range import SealError

RUN_ID = "profile-persisted"


def snapshot(path: Path):
    with closing(sqlite3.connect(path)) as db:
        return {
            table: db.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall()
            for table in ("sealed_prefix", "sealed_blocks", "timeline", "action_trades")
        }


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("workload", ["matched", "cancel", "multi"])
@pytest.mark.parametrize("reuse_pages", [False, True])
def test_incremental_seal_preserves_state_and_existing_blocks(
    tmp_path: Path, compact: bool, workload: str, reuse_pages: bool,
) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    run_profile(source, pairs=32, workload=workload)
    build_hybrid_direct(source, candidate, RUN_ID, through_sequence=8,
                        block_rows=4, compact=compact)
    before = snapshot(candidate)
    source_bytes = source.read_bytes()
    state = recover_hybrid(candidate)
    for through in (20, 40):
        report = extend_sealed_prefix(
            source, candidate, RUN_ID, through_sequence=through, block_rows=6,
            reuse_pages=reuse_pages,
        )
        assert report["exact_raw_evidence_match"] is True
        assert report["sealed_through"] == through
        assert snapshot(candidate)["sealed_blocks"][:len(before["sealed_blocks"])] == (
            before["sealed_blocks"]
        )
        assert recover_hybrid(candidate) == state
    assert source.read_bytes() == source_bytes


def test_incremental_rolls_back_after_partial_work(tmp_path: Path, monkeypatch) -> None:
    from marketworld.storage import hybrid_incremental

    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN_ID, through_sequence=8)
    before = snapshot(candidate)
    original = hybrid_incremental.build_range

    def fail_second(db, run_id, first, last, **kwargs):
        if first > 9:
            raise SealError("injected range failure")
        return original(db, run_id, first, last, **kwargs)

    monkeypatch.setattr(hybrid_incremental, "build_range", fail_second)
    with pytest.raises(SealError, match="injected"):
        extend_sealed_prefix(source, candidate, RUN_ID, through_sequence=20, block_rows=4)
    assert snapshot(candidate) == before
    assert recover_hybrid(candidate)["verified"] is True


def test_incremental_rejects_corrupt_hot_rows_without_repair(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN_ID, through_sequence=8)
    with closing(sqlite3.connect(candidate)) as db:
        db.execute("UPDATE timeline SET event_hash=zeroblob(32) WHERE sequence=12")
        db.commit()
    before = snapshot(candidate)
    with pytest.raises(SealError, match="differs"):
        extend_sealed_prefix(source, candidate, RUN_ID, through_sequence=20, block_rows=4)
    assert snapshot(candidate) == before
