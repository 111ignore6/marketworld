from __future__ import annotations

from typing import Any

import pytest

from marketworld.storage import action_locator
from marketworld.storage.evidence_reader import (
    MAX_COLLISION_BUCKET,
    EvidenceReader,
)
from marketworld.storage.sealed_range import SealError
from marketworld.storage.segmented_locator import SegmentedLocator


def _reader_with_locator(
    locator: SegmentedLocator, rows: dict[int, tuple[Any, ...]],
) -> tuple[EvidenceReader, list[int]]:
    reader = object.__new__(EvidenceReader)
    reader.version = action_locator.SEGMENTED_SINGLE_RUN_VERSION
    reader._segmented_locator = locator
    reader._packed_locator = None
    reader.prefix = locator.through
    reads: list[int] = []

    def timeline_at(sequence: int) -> tuple[Any, ...] | None:
        reads.append(sequence)
        return rows.get(sequence)

    reader.timeline_at = timeline_at
    return reader, reads


def _locator_with_bucket(fingerprint: bytes, count: int) -> SegmentedLocator:
    locator, _ = SegmentedLocator(fingerprint_bytes=len(fingerprint)).append(
        count,
        ((fingerprint, sequence) for sequence in range(1, count + 1)),
        count=count,
    )
    return locator


def test_real_blake2b_32bit_collision_still_checks_full_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = ("seller", "memory-ask-55086")
    second = ("seller", "memory-ask-91342")
    fingerprint = action_locator.action_fingerprint(*first, digest_size=4)
    assert action_locator.action_fingerprint(*second, digest_size=4) == fingerprint
    locator = _locator_with_bucket(fingerprint, 2)
    rows = {
        1: ("run", 1, 0, 0, *first),
        2: ("run", 2, 0, 0, *second),
    }
    reader, _ = _reader_with_locator(locator, rows)
    original_fingerprint = action_locator.action_fingerprint

    def same_bucket_for_absent(
        participant_id: str, action_id: str, *, digest_size: int = 8,
    ) -> bytes:
        if (participant_id, action_id) == ("seller", "memory-ask-absent"):
            return fingerprint
        return original_fingerprint(participant_id, action_id, digest_size=digest_size)

    monkeypatch.setattr(action_locator, "action_fingerprint", same_bucket_for_absent)
    assert reader.sealed_action_sequence(*first) == 1
    assert reader.sealed_action_sequence(*second) == 2
    assert reader.sealed_action_sequence("seller", "memory-ask-absent") is None


def test_extreme_collision_bucket_obeys_query_budget_before_evidence_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fingerprint = b"\xa5" * 4

    def collide(_participant_id: str, _action_id: str, *, digest_size: int = 8) -> bytes:
        return b"\xa5" * digest_size

    monkeypatch.setattr(action_locator, "action_fingerprint", collide)
    permitted = _locator_with_bucket(fingerprint, MAX_COLLISION_BUCKET)
    permitted_rows = {
        sequence: ("run", sequence, 0, 0, "participant", f"action-{sequence}")
        for sequence in range(1, MAX_COLLISION_BUCKET + 1)
    }
    reader, reads = _reader_with_locator(permitted, permitted_rows)
    assert reader.sealed_action_sequence("attacker", "absent") is None
    assert len(reads) == MAX_COLLISION_BUCKET

    oversized = _locator_with_bucket(fingerprint, MAX_COLLISION_BUCKET + 1)
    oversized_rows = {
        sequence: ("run", sequence, 0, 0, "participant", f"action-{sequence}")
        for sequence in range(1, MAX_COLLISION_BUCKET + 2)
    }
    reader, reads = _reader_with_locator(oversized, oversized_rows)
    with pytest.raises(SealError, match="query safety budget"):
        reader.sealed_action_sequence("attacker", "absent")
    assert reads == []


def test_batched_absence_checks_exact_collisions_and_hot_rows(monkeypatch):
    import sqlite3
    from contextlib import closing

    first = ("seller", "memory-ask-55086")
    second = ("seller", "memory-ask-91342")
    hot = ("seller", "new-hot-collision")
    absent = ("seller", "missing-exact-collision")
    fingerprint = action_locator.action_fingerprint(*first, digest_size=4)
    assert action_locator.action_fingerprint(*second, digest_size=4) == fingerprint
    locator = _locator_with_bucket(fingerprint, 2)
    rows = {1: ("run", 1, 0, 0, *first), 2: ("run", 2, 0, 0, *second)}
    reader, _ = _reader_with_locator(locator, rows)
    original = action_locator.action_fingerprint

    def collide(participant_id, action_id, *, digest_size=8):
        if (participant_id, action_id) in (hot, absent):
            return fingerprint
        return original(participant_id, action_id, digest_size=digest_size)

    monkeypatch.setattr(action_locator, "action_fingerprint", collide)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE timeline (run_id TEXT, participant_id TEXT, action_id TEXT)")
        db.execute("INSERT INTO timeline VALUES (?,?,?)", ("run", *hot))
        reader.db = db
        reader.run_id = "run"

        def no_per_key(*_):
            raise AssertionError("batch path must not individually resolve sealed keys")

        reader.sealed_action_sequence = no_per_key
        assert reader._absent_binary_batch(
            locator, [first, second, hot, absent, absent],
        ) == {absent}
        db.rollback()
