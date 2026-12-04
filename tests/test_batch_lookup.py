"""Batch lookup preserves exact identity, missing keys, repeats and corruption checks."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.hybrid_advanced import RUN_ID, _generate
from marketworld.storage import evidence_reader
from marketworld.storage.evidence_reader import MAX_LOOKUP_BATCH, EvidenceReader
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.sealed_range import SealError


@pytest.mark.parametrize("compact", [False, True])
def test_batch_lookup_order_and_bounds(tmp_path: Path, compact: bool) -> None:
    source = tmp_path / "source.sqlite3"
    target = tmp_path / "hybrid.sqlite3"
    head = _generate(source, 40, "short")
    build_hybrid_direct(
        source, target, RUN_ID, through_sequence=head // 2, compact=compact, block_rows=8,
    )
    keys = [("buyer", "buy-action-39"), ("seller", "sell-action-0"),
            ("buyer", "missing"), ("seller", "sell-action-0")]
    with closing(sqlite3.connect(target)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        reader = EvidenceReader(db, RUN_ID)
        with pytest.raises(SealError, match="admitted"):
            reader.actions(keys)
        reader.admit_indexed_ranges()
        expected = tuple(reader.action(*key) for key in keys)
        assert expected[0] is not None and expected[1] is not None and expected[2] is None
        assert reader.actions(keys) == expected
        assert reader.actions([]) == ()
        with pytest.raises(SealError, match="key budget"):
            reader.actions([keys[0]] * (MAX_LOOKUP_BATCH + 1))


def test_batch_lookup_collision_and_corrupt_locator(tmp_path: Path, monkeypatch) -> None:
    from marketworld.storage import action_locator

    monkeypatch.setattr(action_locator, "action_fingerprint", lambda *_: b"12345678")
    source = tmp_path / "source.sqlite3"
    target = tmp_path / "hybrid.sqlite3"
    head = _generate(source, 10, "short")
    build_hybrid_direct(source, target, RUN_ID, through_sequence=head // 2, compact=True)
    keys = [("buyer", "buy-action-0"), ("seller", "sell-action-0"),
            ("buyer", "missing"), ("seller", "sell-action-9")]
    with closing(sqlite3.connect(target)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        reader = EvidenceReader(db, RUN_ID)
        reader.admit_indexed_ranges()
        assert reader.actions(keys) == tuple(reader.action(*key) for key in keys)
        monkeypatch.setattr(evidence_reader, "MAX_LOOKUP_RESULT_BYTES", 1)
        with pytest.raises(SealError, match="result byte budget"):
            reader.actions(keys)
    with closing(sqlite3.connect(target)) as db:
        db.execute(
            "UPDATE sealed_action_fingerprints SET sequence=? WHERE sequence=("
            "SELECT MAX(sequence) FROM sealed_action_fingerprints)", (head,),
        )
        db.commit()
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        reader = EvidenceReader(db, RUN_ID)
        reader.admit_indexed_ranges()
        with pytest.raises(SealError, match="outside sealed prefix"):
            reader.actions(keys)
