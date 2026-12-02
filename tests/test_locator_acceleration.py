"""Exact lookup equivalence for optional in-memory filters and immutable mappings."""

import hashlib
import io
import random
from pathlib import Path

import pytest

from marketworld.storage.filtered_locator import FilteredLocator
from marketworld.storage.locator_filter import BlockedBloom
from marketworld.storage.mapped_locator import open_mapped_locator
from marketworld.storage.packed_locator import PackedLocator, write_locator
from marketworld.storage.segmented_locator import SegmentedLocator


@pytest.mark.parametrize("rounds", [0, 1, 7, 31])
def test_filtered_equivalence(rounds: int) -> None:
    rng = random.Random(7)
    snapshot = SegmentedLocator()
    for j in range(rounds):
        rows = sorted(
            (b"x" * 8 if i % 20 == 0 else rng.getrandbits(64).to_bytes(8, "big"), i)
            for i in range(j * 500 + 1, (j + 1) * 500 + 1)
        )
        snapshot, _ = snapshot.append((j + 1) * 500, rows, count=len(rows))
    filtered = FilteredLocator(snapshot)
    for fp in [f for f, _ in snapshot.rows()][::31] + [
        rng.getrandbits(64).to_bytes(8, "big") for _ in range(500)
    ]:
        assert filtered.candidates(fp, limit=4096) == snapshot.candidates(fp, limit=4096)
    probes = [fp for fp, _ in snapshot.rows()][::31] + [b"x" * 8, b"\0" * 8]
    assert filtered.candidates_many(probes, limit=4096) == snapshot.candidates_many(
        probes, limit=4096,
    )
    if rounds >= 7:
        with pytest.raises(ValueError):
            filtered.candidates(b"x" * 8)
    with pytest.raises(ValueError):
        filtered.candidates(b"short")


def test_bloom_membership() -> None:
    rng = random.Random(23)
    rows = [(rng.getrandbits(64).to_bytes(8, "big"), i) for i in range(10000)]
    bloom = BlockedBloom.build(rows, count=len(rows))
    assert all(bloom.may_contain(fp) for fp, _ in rows)
    with pytest.raises(ValueError):
        BlockedBloom.build(rows, count=len(rows) - 1)
    with pytest.raises(ValueError):
        BlockedBloom.build(rows, count=len(rows) + 1)


@pytest.mark.parametrize("n", [0, 100, 10000])
def test_mapping(tmp_path: Path, n: int) -> None:
    rows = sorted((i.to_bytes(8, "big"), i + 1) for i in range(n))
    path = tmp_path / "index.bin"
    with path.open("xb") as out:
        write_locator(out, rows, count=n, maximum=n)
    data = path.read_bytes()
    packed = PackedLocator.open(data)
    digest = hashlib.sha256(data).digest()
    with open_mapped_locator(path, expected_digest=digest) as mapped:
        assert list(mapped.rows()) == rows
        for fp, _ in rows[::17]:
            assert mapped.candidates(fp) == packed.candidates(fp)
    with pytest.raises(ValueError):
        mapped.candidates(b"x" * 8)
    with pytest.raises(ValueError, match="digest"):
        with open_mapped_locator(path, expected_digest=b"x" * 32):
            pass
    bad = data[:-1]
    path.write_bytes(bad)
    with pytest.raises(ValueError):
        with open_mapped_locator(path, expected_digest=hashlib.sha256(bad).digest()):
            pass


def test_bytes_contract() -> None:
    buf = io.BytesIO()
    write_locator(buf, [], count=0, maximum=0)
    with pytest.raises(ValueError):
        PackedLocator.open(bytearray(buf.getvalue()))  # type: ignore[arg-type]
