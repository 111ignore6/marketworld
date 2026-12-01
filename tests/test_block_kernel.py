import io
import random
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.storage.block_kernel import use_kernel
from marketworld.storage.event_blocks import (
    I64,
    U32,
    BlockError,
    Reader,
    _column,
    _pack,
    _scalar,
    _unpack,
    _zigzag,
    read_events,
    write_events,
)


# Fixed v1 vectors independent of either backend.
@pytest.mark.parametrize(("values", "expected"), [
    ([None, None, None], "00000000"),
    ([7, 7, 7, 7], "02000000000000000007"),
    (["a"] * 10, "010000000100020000000161"),
])
def test_frozen_column_vectors(values, expected: str) -> None:
    with use_kernel("python"):
        assert _column(values) == bytes.fromhex(expected)


@pytest.mark.parametrize("width", [0, 1, 2, 7, 8, 9, 31, 32, 63, 64, 65])
def test_native_packing_differential(width: int) -> None:
    pytest.importorskip("marketworld_block_kernel")
    rng = random.Random(177 + width)
    values = [rng.getrandbits(width) for _ in range(4097)]
    with use_kernel("python"):
        expected = _pack(values, width)
        assert _unpack(Reader(expected), len(values), width) == values
    with use_kernel("rust"):
        assert _pack(values, width) == expected
        assert _unpack(Reader(expected), len(values), width) == values


def test_native_padding_and_stream_equivalence(tmp_path: Path) -> None:
    pytest.importorskip("marketworld_block_kernel")
    source = tmp_path / "source.sqlite3"
    run_profile(source, pairs=25, workload="multi")
    outputs = []
    with closing(sqlite3.connect(source)) as db:
        db.execute("BEGIN")
        for backend in ("python", "rust"):
            with use_kernel(backend):
                stream = io.BytesIO()
                write_events(db, stream, "column", "deflate", block_rows=7)
                outputs.append(stream.getvalue())
                with pytest.raises(BlockError):
                    _unpack(Reader(b"\xff"), 1, 1)
    assert outputs[0] == outputs[1]
    with use_kernel("python"):
        expected = list(read_events(io.BytesIO(outputs[1])))
    with use_kernel("rust"):
        assert list(read_events(io.BytesIO(outputs[0]))) == expected


def _reference_column(values):
    # SN0/SN1 original eager v1 encoder, retained here only as a compatibility oracle.
    plain = b"\x00" + b"".join(map(_scalar, values))
    symbols = {}
    ids = [symbols.setdefault(value, len(symbols)) for value in values]
    width = max(ids).bit_length()
    dictionary = (
        b"\x01" + U32.pack(len(symbols)) + bytes([width])
        + b"".join(map(_scalar, symbols)) + _pack(ids, width)
    )
    candidates = [plain, dictionary]
    if all(type(value) is int for value in values):
        base = min(values)
        offsets = [value - base for value in values]
        width = max(offsets).bit_length()
        candidates.append(b"\x02" + bytes([width]) + I64.pack(base) + _pack(offsets, width))
        deltas = [_zigzag(b - a) for a, b in zip(values, values[1:], strict=False)]
        width = max(deltas, default=0).bit_length()
        candidates.append(
            b"\x03" + bytes([width]) + I64.pack(values[0]) + _pack(deltas, width)
        )
    return min(candidates, key=len)


def test_lazy_selection_matches_eager_v1() -> None:
    rng = random.Random(167)
    with use_kernel("python"):
        for n in (1, 2, 3, 7, 32, 257):
            for values in (
                list(range(n)),
                [-(2**63) if i % 2 else 2**63 - 1 for i in range(n)],
                [rng.randrange(-50, 50) for _ in range(n)],
                [rng.choice([None, "", "汉字", b"", b"abc", 0]) for _ in range(n)],
                ["unique-" + str(i) for i in range(n)],
            ):
                assert _column(values) == _reference_column(values)
