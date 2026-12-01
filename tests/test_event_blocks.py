import io
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.storage.event_blocks import (
    CODECS,
    LAYOUTS,
    BlockError,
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
