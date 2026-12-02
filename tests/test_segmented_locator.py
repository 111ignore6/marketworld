"""Differential segmented locator tests."""

import random

import pytest

from marketworld.storage.segmented_locator import SegmentedLocator


@pytest.mark.parametrize("rounds", [1, 3, 17, 64])
def test_segments(rounds: int) -> None:
    rng = random.Random(42)
    snapshot = SegmentedLocator()
    expected = []
    for j in range(rounds):
        last = (j + 1) * 500
        rows = sorted(
            (b"x" * 8 if i % 100 == 0 else rng.getrandbits(64).to_bytes(8, "big"), i)
            for i in range(j * 500 + 1, last + 1)
        )
        previous = snapshot
        snapshot, written = snapshot.append(last, rows, count=len(rows))
        expected.extend(rows)
        assert len(snapshot.segments) == (j + 1).bit_count()
        assert previous.through == j * 500
        assert written >= len(rows) * 8
    assert list(snapshot.rows()) == sorted(expected)
    for fp, _ in expected[::113]:
        assert snapshot.candidates(fp, limit=4096) == tuple(
            sorted(i for f, i in expected if f == fp)
        )
    assert snapshot.candidates(b"\0" * 8) == ()
    queries = [fp for fp, _ in expected[::113]] + [b"x" * 8, b"\0" * 8, b"x" * 8]
    assert snapshot.candidates_many(queries, limit=4096) == tuple(
        snapshot.candidates(fp, limit=4096) for fp in queries
    )
    if rounds >= 17:
        with pytest.raises(ValueError):
            snapshot.candidates(b"x" * 8)


def test_empty_and_invalid() -> None:
    snapshot, _ = SegmentedLocator().append(5, [], count=0)
    snapshot, _ = snapshot.append(10, [(b"x" * 8, 9)], count=1)
    assert list(snapshot.rows()) == [(b"x" * 8, 9)]
    for last, rows, count in (
        (10, [], 0), (11, [(b"x" * 8, 10)], 1), (11, [(b"x" * 8, 12)], 1),
        (12, [(b"x" * 8, 12), (b"x" * 8, 11)], 2), (12, [], 1),
    ):
        with pytest.raises(ValueError):
            snapshot.append(last, rows, count=count)
    with pytest.raises(ValueError):
        SegmentedLocator().append(1, [(b"x" * 8, True)], count=1)
