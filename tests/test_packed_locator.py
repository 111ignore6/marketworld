"""Round-trip and fail-closed packed locator format tests."""

import io
import random
import struct

import pytest

from marketworld.storage.packed_locator import PackedLocator, write_locator


@pytest.mark.parametrize("n,maximum", [
    (0, 0), (1, 255), (100, 256), (2048, 65536), (10000, 2**63 - 1), (300000, 300000),
])
def test_roundtrip(n: int, maximum: int) -> None:
    rng = random.Random(3)
    rows = sorted((rng.getrandbits(64).to_bytes(8, "big"), i % maximum + 1) for i in range(n))
    buf = io.BytesIO()
    write_locator(buf, rows, count=n, maximum=maximum)
    locator = PackedLocator.open(buf.getvalue())
    assert list(locator.rows()) == rows
    for fp, seq in rows[::max(1, n // 100)]:
        assert seq in locator.candidates(fp)
    assert locator.candidates(b"\0" * 8) == ()


def test_collision_and_malformed() -> None:
    fp = b"x" * 8
    rows = [(fp, i) for i in range(1, 66)]
    buf = io.BytesIO()
    write_locator(buf, rows, count=65, maximum=65)
    data = buf.getvalue()
    locator = PackedLocator.open(data)
    assert locator.candidates(fp, limit=65) == tuple(range(1, 66))
    with pytest.raises(ValueError):
        locator.candidates(fp)
    for bad in (
        data[:-1], data + b"x", b"bad" + data[3:],
        data[:22] + struct.pack(">I", 1) + data[26:],
    ):
        with pytest.raises(ValueError):
            PackedLocator.open(bad)
    for bad_rows, count in (
        (rows[::-1], 65), (rows + rows[-1:], 66), (rows, 66), (rows, 64), ([(fp, 0)], 1),
    ):
        with pytest.raises(ValueError):
            write_locator(io.BytesIO(), bad_rows, count=count, maximum=65)


def test_v2_compact_fingerprint_roundtrip_and_collisions() -> None:
    rows = [(b"\x01\x02\x03\x04", i) for i in range(1, 66)]
    rows.extend((i.to_bytes(4, "big"), i + 65) for i in range(1, 1000))
    rows.sort()
    target = io.BytesIO()
    write_locator(target, rows, count=len(rows), maximum=1065, fingerprint_bytes=4)
    locator = PackedLocator.open(target.getvalue())
    assert locator.fingerprint_bytes == 4
    assert list(locator.rows()) == rows
    assert locator.candidates(b"\x01\x02\x03\x04", limit=65) == tuple(range(1, 66))
    assert locator.candidates_many(
        [b"\x01\x02\x03\x04", b"\xff" * 4], limit=65,
    ) == (tuple(range(1, 66)), ())
    assert locator.candidates(b"\xff" * 4) == ()
    with pytest.raises(ValueError):
        locator.candidates(b"\0" * 8)
