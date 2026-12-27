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
    decode_rows,
    encode_rows,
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
        for backend in ("python", "rust-bit", "rust"):
            with use_kernel(backend):
                stream = io.BytesIO()
                write_events(db, stream, "column", "deflate", block_rows=7)
                outputs.append(stream.getvalue())
                with pytest.raises(BlockError):
                    _unpack(Reader(b"\xff"), 1, 1)
    assert outputs[0] == outputs[1] == outputs[2]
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


def test_whole_native_block_differential() -> None:
    pytest.importorskip("marketworld_block_kernel")
    rng = random.Random(801)
    for count in (1, 2, 7, 257, 4096):
        rows = [
            (i, -(2**63) if i % 2 else 2**63 - 1, rng.randrange(-100, 100),
             rng.choice([None, "", "汉字", b"", b"abc", 0]), f"unique-{i}", b"\xff" * 32)
            for i in range(count)
        ]
        with use_kernel("python"):
            expected = encode_rows(rows, "column", 6)
        with use_kernel("rust"):
            assert encode_rows(rows, "column", 6) == expected
            actual = decode_rows(expected, count, 6, "column")
            assert actual == rows
            assert [tuple(map(type, row)) for row in actual] == [
                tuple(map(type, row)) for row in rows
            ]


@pytest.mark.parametrize("backend", ("python", "rust"))
def test_column_count_limit_is_backend_independent(backend: str) -> None:
    if backend == "rust":
        kernel = pytest.importorskip("marketworld_block_kernel")
    else:
        kernel = None
    row = tuple(range(65))
    with use_kernel(backend), pytest.raises(BlockError, match="invalid block shape"):
        encode_rows([row], "column", 65)
    with use_kernel(backend), pytest.raises(BlockError, match="invalid block shape"):
        decode_rows(b"", 1, 65, "column")
    if kernel is not None:
        with pytest.raises(ValueError, match="invalid column block shape"):
            kernel.encode_columns([row], 65)
        with pytest.raises(ValueError, match="invalid column block shape"):
            kernel.decode_columns(b"", 1, 65)


def test_native_compact_hex_column_decode_matches_python() -> None:
    kernel = pytest.importorskip("marketworld_block_kernel")
    assert getattr(kernel, "COMPACT_HEX_API", None) == 1
    lower = "0123456789abcdef" * 8
    upper = lower.upper()
    cases = (
        ([(lower,), (None,), ("fedcba9876543210" * 8,)], 4),
        ([(upper,), (None,), ("FEDCBA9876543210" * 8,)], 5),
        ([(lower,), (upper,), (None,)], 6),
    )
    for rows, expected_tag in cases:
        compact = encode_rows(rows, "column", 1, compact_hex_identifiers=True)
        assert compact[4] == expected_tag
        with use_kernel("python"):
            expected = decode_rows(
                compact, len(rows), 1, "column", compact_hex_identifiers=True,
            )
        with use_kernel("rust"):
            actual = decode_rows(
                compact, len(rows), 1, "column", compact_hex_identifiers=True,
            )
        assert actual == expected == rows
        assert [tuple(map(type, row)) for row in actual] == [
            tuple(map(type, row)) for row in rows
        ]


def test_native_compact_hex_scalar_tags_and_rejection() -> None:
    kernel = pytest.importorskip("marketworld_block_kernel")
    assert getattr(kernel, "COMPACT_HEX_API", None) == 1
    lower = bytes(range(64)).hex()
    upper = lower.upper()
    for tag, expected in ((4, lower), (5, upper)):
        column = bytes((0, tag)) + bytes(range(64)) + b"\x00"
        block = U32.pack(len(column)) + column
        with use_kernel("rust"):
            assert decode_rows(
                block, 2, 1, "column", compact_hex_identifiers=True,
            ) == [(expected,), (None,)]

    malformed = (
        (b"\x04\x00", 1),  # compact presence bitmap cannot be empty
        (b"\x04\x03" + bytes(64), 1),  # nonzero bitmap padding
        (b"\x06\x0d" + bytes(128), 2),  # reserved mixed-case code
        (b"\x06\x05" + bytes(64), 2),  # missing one case or truncated data
    )
    with use_kernel("rust"):
        for column, count in malformed:
            block = U32.pack(len(column)) + column
            with pytest.raises(BlockError):
                decode_rows(
                    block, count, 1, "column", compact_hex_identifiers=True,
                )


@pytest.mark.parametrize("backend", ["python", "rust"])
def test_whole_block_rejects_malformed_columns(backend: str) -> None:
    if backend == "rust":
        pytest.importorskip("marketworld_block_kernel")
    # Truncated scalar, unknown encoding, invalid dictionary reference, bad padding.
    columns = [
        b"\x00\x02\x00\x00\x00\x03a",
        b"\xff",
        b"\x01\x00\x00\x00\x03\x02\x00\x02\x00\x00\x00\x00\x03\x00\x00\x00\x00\x03",
        b"\x02\x01" + I64.pack(0) + b"\xff",
    ]
    with use_kernel(backend):
        for column in columns:
            with pytest.raises(BlockError):
                decode_rows(U32.pack(len(column)) + column, 3, 1, "column")


@pytest.mark.parametrize("backend", ("python", "rust"))
def test_expanded_budget_rejected_before_return(backend: str) -> None:
    if backend == "rust":
        pytest.importorskip("marketworld_block_kernel")
    # A tiny dictionary compared with its 128 MiB expanded representation.
    blob = b"x" * (1024 * 1024)
    column = b"\x01" + U32.pack(1) + b"\x00" + _scalar(blob)
    with (
        use_kernel(backend),
        pytest.raises(BlockError, match="expanded block exceeds input budget"),
    ):
        decode_rows(U32.pack(len(column)) + column, 128, 1, "column")


def test_native_word_window_all_widths_and_tails() -> None:
    kernel = pytest.importorskip("marketworld_block_kernel")
    rng = random.Random(421)
    for width in range(66):
        for count in (0, 1, 2, 7, 31, 32, 257, 16384):
            values = [rng.getrandbits(width) for _ in range(count)]
            # Independent little-endian integer oracle, bounded by test shape.
            chunks = []
            for start in range(0, count, 32):
                batch = values[start:start + 32]
                packed = sum(value << (index * width) for index, value in enumerate(batch))
                chunks.append(packed.to_bytes((len(batch) * width + 7) // 8, "little"))
            raw = b"".join(chunks)
            assert list(kernel.unpack(raw, count, width)) == values
            assert bytes(kernel.pack(values, width)) == raw
            if count * width % 8:
                corrupt = raw[:-1] + bytes([raw[-1] | 128])
                with pytest.raises(ValueError, match="padding"):
                    kernel.unpack(corrupt, count, width)
            with pytest.raises(ValueError):
                kernel.unpack(raw + b"\x00", count, width)


def test_native_compact_hex_encoder_exact_reference_bytes() -> None:
    from random import Random

    kernel = pytest.importorskip("marketworld_block_kernel")
    if getattr(kernel, "COMPACT_HEX_ENCODE_API", None) != 1:
        pytest.skip("installed native kernel predates optional compact encoder")
    rng = Random(717)
    lower = bytes(range(64)).hex()
    upper = lower.upper()
    mixed = lower[:64].upper() + lower[64:]
    numeric = "1234567890" * 12 + "01234567"
    duplicate = [lower] * 20
    cases = [
        [(lower,), (None,), ("fedcba9876543210" * 8,)],
        [(upper,), (None,), ("FEDCBA9876543210" * 8,)],
        [(lower,), (upper,), (None,), (numeric,)],
        [(mixed,), (upper,), ("中文🐉",), (b"x",), (17,)],
        [(None,), (None,)],
        [(x,) for x in duplicate],
        [(0,), (-(2**63),), (2**63-1,)],
        [("ab " * 42 + "aa",), ("z" * 128,), (None,)],
    ]
    for length in (1, 3, 7, 8, 9, 64, 127, 256):
        cases.append([
            (rng.choice([lower, upper, mixed, numeric, None, "", b"\x00", -23]),
             i, rng.choice([None, lower, upper, numeric, i]), "café", bytes([i % 256]))
            for i in range(length)
        ])
    for rows in cases:
        columns = len(rows[0])
        with use_kernel("python"):
            expected = encode_rows(rows, "column", columns, compact_hex_identifiers=True)
        native = bytes(kernel.encode_columns(rows, columns, True))
        assert native == expected
        with use_kernel("rust"):
            assert encode_rows(rows, "column", columns, compact_hex_identifiers=True) == expected
            assert decode_rows(
                native, len(rows), columns, "column", compact_hex_identifiers=True,
            ) == rows


def test_native_compact_encoder_legacy_wheel_fallback(monkeypatch) -> None:
    import marketworld.storage.event_blocks as blocks

    rows = [("ab" * 64,), ("CD" * 64,), (None,)]
    with use_kernel("python"):
        expected = encode_rows(rows, "column", 1, compact_hex_identifiers=True)

    class ExistingKernel:
        COMPACT_HEX_API = 1

        def encode_columns(self, *_):
            raise AssertionError("old native wheels cannot encode compact identifiers")

    monkeypatch.setattr(blocks, "native_column_kernel", lambda: ExistingKernel())
    assert encode_rows(rows, "column", 1, compact_hex_identifiers=True) == expected


def test_native_compact_encoder_explicit_capability_and_no_silent_failure(monkeypatch) -> None:
    import marketworld.storage.event_blocks as blocks

    rows = [("ab" * 64,), ("CD" * 64,), (None,)]
    with use_kernel("python"):
        expected = encode_rows(rows, "column", 1, compact_hex_identifiers=True)

    class NewKernel:
        COMPACT_HEX_ENCODE_API = 1

        def __init__(self):
            self.calls = []

        def encode_columns(self, values, columns, compact):
            self.calls.append((values, columns, compact))
            return expected

    native = NewKernel()
    monkeypatch.setattr(blocks, "native_column_kernel", lambda: native)
    assert encode_rows(rows, "column", 1, compact_hex_identifiers=True) == expected
    assert native.calls == [(rows, 1, True)]

    def broken(*_):
        raise ValueError("injected native encoder error")

    monkeypatch.setattr(native, "encode_columns", broken)
    with pytest.raises(BlockError, match="injected native encoder error"):
        encode_rows(rows, "column", 1, compact_hex_identifiers=True)
