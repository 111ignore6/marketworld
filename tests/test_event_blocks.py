import io
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.storage.block_kernel import use_kernel
from marketworld.storage.event_blocks import (
    CODECS,
    LAYOUTS,
    BlockError,
    compress,
    decode_rows,
    decompress,
    encode_rows,
    read_events,
    source_rows,
    write_events,
)


@pytest.mark.parametrize("layout", LAYOUTS)
def test_exact_mixed_values(layout: str) -> None:
    rows = [
        (None, -(2**63), b"\x00\xff", "汉字", ""),
        (b"", 2**63 - 1, b"\x00\xff", "汉字", None),
        ("", -1, None, "a", b""),
    ]
    assert decode_rows(encode_rows(rows, layout, 5), 3, 5, layout) == rows


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("backend", ("python", "rust"))
def test_compact_hex_identifiers_are_lossless_and_version_gated(
    layout: str, backend: str,
) -> None:
    if backend == "rust":
        pytest.importorskip("marketworld_block_kernel")
    lower = "0123456789abcdef" * 8
    upper = lower.upper()
    mixed = lower[:64] + upper[64:]
    rows = [(lower,), (upper,), (mixed,), ("g" + lower[1:],)]

    with use_kernel(backend):
        original = encode_rows(rows, layout, 1)
        compact = encode_rows(rows, layout, 1, compact_hex_identifiers=True)

    assert compact != original
    assert len(compact) < len(original)
    with use_kernel(backend):
        assert decode_rows(
            compact, len(rows), 1, layout, compact_hex_identifiers=True,
        ) == rows
        with pytest.raises(BlockError, match="unknown (scalar tag|column encoding)"):
            decode_rows(compact, len(rows), 1, layout)


def test_compact_hex_option_requires_a_boolean() -> None:
    with pytest.raises(BlockError, match="identifier encoding option"):
        encode_rows([("value",)], "row", 1, compact_hex_identifiers=1)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("values", "column_tag"),
    [
        ([("ab" * 64,), (None,), ("cd" * 64,)], 4),
        ([("AB" * 64,), (None,), ("CD" * 64,)], 5),
        ([("ab" * 64,), ("CD" * 64,), (None,)], 6),
    ],
)
def test_compact_hex_column_elides_per_value_tags(values, column_tag: int) -> None:
    compact = encode_rows(values, "column", 1, compact_hex_identifiers=True)
    assert compact[4] == column_tag
    assert decode_rows(
        compact, len(values), 1, "column", compact_hex_identifiers=True,
    ) == values


@pytest.mark.parametrize("values", [
    [0] * 100, list(range(100)), list(range(100, 0, -1)),
    [-(2**63), 2**63 - 1] * 50, [None, "a", b"a", 1] * 25,
])
def test_column_encodings(values) -> None:
    rows = [(v,) for v in values]
    assert decode_rows(encode_rows(rows, "column", 1), len(rows), 1, "column") == rows


@pytest.mark.parametrize("codec", CODECS)
@pytest.mark.parametrize("layout", LAYOUTS)
def test_stream_roundtrip_and_corruption(tmp_path: Path, codec: str, layout: str) -> None:
    if codec == "zstd":
        pytest.importorskip("zstandard")
    if codec == "lz4":
        pytest.importorskip("lz4.block")
    path = tmp_path / "source.sqlite3"
    run_profile(path, pairs=5, workload="multi")
    original = path.read_bytes()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.execute("BEGIN")
        stream = io.BytesIO()
        write_events(connection, stream, layout, codec, block_rows=3)
        expected = [(tag, row) for tag in (1, 2) for row in source_rows(connection, tag)]
    data = stream.getvalue()
    assert list(read_events(io.BytesIO(data))) == expected
    assert path.read_bytes() == original
    for bad in (data[:-1], data + b"x", data[:100] + bytes([data[100] ^ 1]) + data[101:]):
        with pytest.raises(BlockError):
            list(read_events(io.BytesIO(bad)))


def test_decompression_bound() -> None:
    import zlib
    with pytest.raises(BlockError):
        decompress(zlib.compress(b"x" * 10000), "deflate", 1)


def test_zstd_19_range_codec_roundtrip() -> None:
    pytest.importorskip("zstandard")
    raw = b"marketworld-range-v3" * 1024
    assert decompress(compress(raw, "zstd-19"), "zstd-19", len(raw)) == raw
    assert CODECS == ("deflate", "zstd", "lz4")


@pytest.mark.parametrize("codec", ("zstd-3", "zstd-5", "zstd-9", "zstd-19"))
def test_range_zstd_levels_roundtrip(codec: str) -> None:
    pytest.importorskip("zstandard")
    raw = b"marketworld-lifecycle-codec-screen" * 1024

    assert decompress(compress(raw, codec), codec, len(raw)) == raw
