"""Shadow sealing preserves V8 evidence and publishes only contiguous prefixes."""

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.storage.sealed_catalog import (
    append_block,
    build_shadow,
    initialize_catalog,
    verify_catalog,
)
from marketworld.storage.sealed_range import SealError, build_range, decode_range

RUN_ID = "profile-persisted"


@pytest.mark.parametrize("workload", ["matched", "resting", "cancel", "multi"])
def test_shadow_preserves_complete_typed_prefix(tmp_path: Path, workload: str) -> None:
    source = tmp_path / "source.sqlite3"
    target = tmp_path / "shadow.sqlite3"
    run_profile(source, pairs=8, workload=workload)
    before = source.read_bytes()
    with closing(sqlite3.connect(source)) as db:
        head = db.execute("SELECT head_sequence FROM runs").fetchone()[0]
    report = build_shadow(source, target, RUN_ID, through_sequence=head, block_rows=3)
    assert report["verified"] is True
    assert report["source_rows_retained"] is True
    assert report["through_sequence"] == head
    assert report["blocks"] == (head + 2) // 3
    assert report["catalog_database_bytes"] == target.stat().st_size
    assert source.read_bytes() == before
    with (
        closing(sqlite3.connect(source)) as original,
        closing(sqlite3.connect(target)) as shadow,
    ):
        original.execute("BEGIN")
        shadow.execute("BEGIN")
        assert verify_catalog(original, shadow, RUN_ID) == head
        assert shadow.execute("SELECT SUM(timeline_count) FROM blocks").fetchone()[0] == head
        assert shadow.execute("SELECT SUM(trade_count) FROM blocks").fetchone()[0] == (
            original.execute("SELECT COUNT(*) FROM action_trades").fetchone()[0]
        )
    with pytest.raises(FileExistsError):
        build_shadow(source, target, RUN_ID, through_sequence=head)


def test_range_rejects_corruption_and_catalog_gap(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    target = tmp_path / "shadow.sqlite3"
    run_profile(source, pairs=4)
    initialize_catalog(target)
    with (
        closing(sqlite3.connect(source)) as original,
        closing(sqlite3.connect(target, isolation_level=None)) as shadow,
    ):
        original.execute("BEGIN")
        first = build_range(original, RUN_ID, 1, 2)
        second = build_range(original, RUN_ID, 3, 4)
        with pytest.raises(SealError, match="digest"):
            decode_range(replace(first, timeline=first.timeline[:-1] + bytes([
                first.timeline[-1] ^ 1
            ])))
        with pytest.raises(SealError, match="contiguous"):
            append_block(shadow, second)
        assert shadow.execute("SELECT COUNT(*) FROM catalog").fetchone()[0] == 0
        append_block(shadow, first)
        with pytest.raises(SealError, match="contiguous"):
            append_block(shadow, first)
        assert shadow.execute("SELECT COUNT(*) FROM blocks").fetchone()[0] == 1
        append_block(shadow, second)
        shadow.execute("BEGIN")
        assert verify_catalog(original, shadow, RUN_ID) == 4
        shadow.rollback()


def test_catalog_head_update_failure_rolls_back_block(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    target = tmp_path / "shadow.sqlite3"
    run_profile(source, pairs=4)
    initialize_catalog(target)
    with (
        closing(sqlite3.connect(source)) as original,
        closing(sqlite3.connect(target, isolation_level=None)) as shadow,
    ):
        original.execute("BEGIN")
        block = build_range(original, RUN_ID, 1, 2)
        shadow.execute(
            "CREATE TRIGGER injected BEFORE UPDATE ON catalog "
            "BEGIN SELECT RAISE(ABORT, 'injected head update failure'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="injected"):
            append_block(shadow, block)
        assert shadow.execute("SELECT COUNT(*) FROM blocks").fetchone()[0] == 0
        assert shadow.execute("SELECT COUNT(*) FROM catalog").fetchone()[0] == 0


def test_shadow_failure_does_not_publish(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    target = tmp_path / "shadow.sqlite3"
    run_profile(source, pairs=2)
    before = source.read_bytes()
    with pytest.raises(SealError, match="committed source head"):
        build_shadow(source, target, RUN_ID, through_sequence=1_000_000)
    assert not target.exists()
    assert source.read_bytes() == before
    assert not list(tmp_path.glob(".mw-seal-*"))


def test_shadow_rejects_live_metadata_drift(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    target = tmp_path / "shadow.sqlite3"
    run_profile(source, pairs=2)
    build_shadow(source, target, RUN_ID, through_sequence=2)
    with closing(sqlite3.connect(source)) as db:
        db.execute("UPDATE timeline SET created_at='changed' WHERE sequence=1")
        db.commit()
    with (
        closing(sqlite3.connect(source)) as original,
        closing(sqlite3.connect(target)) as shadow,
    ):
        original.execute("BEGIN")
        shadow.execute("BEGIN")
        with pytest.raises(SealError, match="differs from live evidence"):
            verify_catalog(original, shadow, RUN_ID)
