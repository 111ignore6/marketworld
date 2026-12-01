"""Experimental bounded event blocks, not a replacement for SQLite or full archives."""

from __future__ import annotations

import importlib
import sqlite3
import struct
import zlib
from collections.abc import Iterator, Sequence
from hashlib import sha256
from typing import BinaryIO

from marketworld.benchmarks.storage_layout import TABLES

type Value = int | str | bytes | None
type Row = tuple[Value, ...]

MAGIC = b"MWNEXT\x01"
FRAME = struct.Struct(">BIII32s")
U32 = struct.Struct(">I")
I64 = struct.Struct(">q")
MAX_RAW = 64 * 1024 * 1024
MAX_STORED = MAX_RAW + 1024 * 1024
MAX_ROWS = 16384
CODECS = ("deflate", "zstd", "lz4")
LAYOUTS = ("row", "column")


class BlockError(ValueError):
    """Invalid, damaged or unsupported event stream."""


class Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.offset = 0

    def take(self, size: int) -> bytes:
        end = self.offset + size
        if size < 0 or end > len(self.data):
            raise BlockError("truncated field")
        value = self.data[self.offset:end]
        self.offset = end
        return value

    def byte(self) -> int:
        return self.take(1)[0]

    def length(self) -> int:
        return int(U32.unpack(self.take(4))[0])

    def finish(self) -> None:
        if self.offset != len(self.data):
            raise BlockError("trailing field bytes")


def _scalar(value: Value) -> bytes:
    if value is None:
        return b"\x00"
    if type(value) is int:
        return b"\x01" + I64.pack(value)
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return b"\x02" + U32.pack(len(raw)) + raw
    if isinstance(value, bytes):
        return b"\x03" + U32.pack(len(value)) + value
    raise BlockError("unsupported SQLite storage class")


def _read_scalar(reader: Reader) -> Value:
    tag = reader.byte()
    if tag == 0:
        return None
    if tag == 1:
        return int(I64.unpack(reader.take(8))[0])
    if tag in (2, 3):
        data = reader.take(reader.length())
        if tag == 3:
            return data
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BlockError("invalid UTF-8") from exc
    raise BlockError("unknown scalar tag")


def _pack(values: Sequence[int], width: int) -> bytes:
    output = bytearray()
    acc = used = 0
    for value in values:
        acc |= value << used
        used += width
        while used >= 8:
            output.append(acc & 255)
            acc >>= 8
            used -= 8
    if used:
        output.append(acc)
    return bytes(output)


def _unpack(reader: Reader, count: int, width: int) -> list[int]:
    if not 0 <= width <= 65:
        raise BlockError("invalid bit width")
    raw = reader.take((count * width + 7) // 8)
    values: list[int] = []
    acc = used = pos = 0
    mask = (1 << width) - 1
    for _ in range(count):
        while used < width:
            acc |= raw[pos] << used
            pos += 1
            used += 8
        values.append(acc & mask)
        acc >>= width
        used -= width
    if acc:
        raise BlockError("nonzero padding bits")
    return values


def _bits(values: Sequence[int]) -> int:
    return max(values, default=0).bit_length()


def _zigzag(value: int) -> int:
    return 2 * value if value >= 0 else -2 * value - 1


def _column(values: Sequence[Value]) -> bytes:
    # Choose by actual encoded bytes, not a heuristic compression claim.
    plain = b"\x00" + b"".join(map(_scalar, values))
    symbols: dict[Value, int] = {}
    ids = [symbols.setdefault(value, len(symbols)) for value in values]
    width = _bits(ids)
    dictionary = (
        b"\x01" + U32.pack(len(symbols)) + bytes([width])
        + b"".join(map(_scalar, symbols)) + _pack(ids, width)
    )
    best = min((plain, dictionary), key=len)
    if all(type(value) is int for value in values):
        integers = [int(value) for value in values if isinstance(value, int)]
        base = min(integers)
        offsets = [value - base for value in integers]
        width = _bits(offsets)
        frame = b"\x02" + bytes([width]) + I64.pack(base) + _pack(offsets, width)
        deltas = [_zigzag(b - a) for a, b in zip(integers, integers[1:], strict=False)]
        width = _bits(deltas)
        delta = b"\x03" + bytes([width]) + I64.pack(integers[0]) + _pack(deltas, width)
        best = min((best, frame, delta), key=len)
    return best


def _decode_column(data: bytes, count: int) -> list[Value]:
    reader = Reader(data)
    tag = reader.byte()
    values: list[Value]
    if tag == 0:
        values = [_read_scalar(reader) for _ in range(count)]
    elif tag == 1:
        n = reader.length()
        width = reader.byte()
        if not 1 <= n <= count or width != (n - 1).bit_length():
            raise BlockError("invalid dictionary size or width")
        symbols = [_read_scalar(reader) for _ in range(n)]
        if len(set(symbols)) != n:
            raise BlockError("duplicate dictionary symbol")
        ids = _unpack(reader, count, width)
        if any(i >= n for i in ids):
            raise BlockError("invalid dictionary reference")
        values = [symbols[i] for i in ids]
    elif tag in (2, 3):
        width = reader.byte()
        base = int(I64.unpack(reader.take(8))[0])
        offsets = _unpack(reader, count if tag == 2 else count - 1, width)
        if tag == 2:
            values = [base + offset for offset in offsets]
        else:
            values = [base]
            for offset in offsets:
                base += (offset >> 1) ^ -(offset & 1)
                values.append(base)
        if any(isinstance(v, int) and not -(2**63) <= v < 2**63 for v in values):
            raise BlockError("integer out of range")
    else:
        raise BlockError("unknown column encoding")
    reader.finish()
    return values


def encode_rows(rows: Sequence[Row], layout: str, columns: int) -> bytes:
    if not 1 <= len(rows) <= MAX_ROWS or any(len(row) != columns for row in rows):
        raise BlockError("invalid block shape")
    if layout == "row":
        data = b"".join(_scalar(value) for row in rows for value in row)
    elif layout == "column":
        parts = [_column(values) for values in zip(*rows, strict=True)]
        data = b"".join(U32.pack(len(part)) + part for part in parts)
    else:
        raise BlockError("unknown layout")
    if len(data) > MAX_RAW:
        raise BlockError("block exceeds raw size limit")
    return data


def decode_rows(data: bytes, count: int, columns: int, layout: str) -> list[Row]:
    if not 1 <= count <= MAX_ROWS or len(data) > MAX_RAW:
        raise BlockError("invalid block size")
    reader = Reader(data)
    if layout == "row":
        rows = [tuple(_read_scalar(reader) for _ in range(columns)) for _ in range(count)]
    elif layout == "column":
        values = [_decode_column(reader.take(reader.length()), count) for _ in range(columns)]
        rows = list(zip(*values, strict=True))
    else:
        raise BlockError("unknown layout")
    reader.finish()
    return rows


def compress(data: bytes, codec: str) -> bytes:
    if codec == "deflate":
        return zlib.compress(data, 6)
    if codec == "zstd":
        module = importlib.import_module("zstandard")
        return bytes(module.ZstdCompressor(level=3).compress(data))
    if codec == "lz4":
        module = importlib.import_module("lz4.block")
        return bytes(module.compress(data, store_size=False))
    raise BlockError("unknown compressor")


def decompress(data: bytes, codec: str, expected: int) -> bytes:
    if not 0 < expected <= MAX_RAW:
        raise BlockError("invalid raw length")
    try:
        if codec == "deflate":
            decoder = zlib.decompressobj()
            raw = decoder.decompress(data, expected + 1)
            if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                raise BlockError("invalid deflate frame")
        elif codec == "zstd":
            module = importlib.import_module("zstandard")
            if module.frame_content_size(data) != expected:
                raise BlockError("invalid Zstandard content size")
            raw = bytes(module.ZstdDecompressor(max_window_size=MAX_RAW // 1024).decompress(
                data, max_output_size=expected, allow_extra_data=False
            ))
        elif codec == "lz4":
            module = importlib.import_module("lz4.block")
            raw = bytes(module.decompress(data, uncompressed_size=expected))
        else:
            raise BlockError("unknown compressor")
    except (BlockError, ImportError):
        raise
    except Exception as exc:
        raise BlockError("decompression failed") from exc
    if len(raw) != expected:
        raise BlockError("decoded length mismatch")
    return raw


def source_rows(connection: sqlite3.Connection, tag: int) -> sqlite3.Cursor:
    table, columns, keys = TABLES[tag - 1]
    fields = ", ".join(name for name, _ in columns)
    return connection.execute(f"SELECT {fields} FROM {table} ORDER BY {', '.join(keys)}")


def write_events(
    connection: sqlite3.Connection,
    output: BinaryIO,
    layout: str,
    codec: str,
    block_rows: int = 4096,
) -> dict[str, int]:
    """Write an offline projection of schema-v8 evidence in a caller-held snapshot."""
    if layout not in LAYOUTS or codec not in CODECS or not 1 <= block_rows <= MAX_ROWS:
        raise BlockError("unsupported settings")
    if connection.execute("PRAGMA user_version").fetchone()[0] != 8:
        raise BlockError("experimental exporter requires schema v8")
    if not connection.in_transaction:
        raise BlockError("source read transaction required")
    header = MAGIC + bytes([LAYOUTS.index(layout), CODECS.index(codec)])
    output.write(header)
    digest = sha256(header)
    counts: dict[str, int] = {}
    for tag, (table, columns, _) in enumerate(TABLES, 1):
        cursor = source_rows(connection, tag)
        counts[table] = 0
        while rows := cursor.fetchmany(block_rows):
            raw = encode_rows(rows, layout, len(columns))
            stored = compress(raw, codec)
            if len(stored) > MAX_STORED:
                raise BlockError("compressed block exceeds limit")
            frame = FRAME.pack(tag, len(rows), len(raw), len(stored), sha256(raw).digest())
            output.write(frame)
            output.write(stored)
            digest.update(frame)
            digest.update(stored)
            counts[table] += len(rows)
    output.write(FRAME.pack(0, 0, 0, 0, digest.digest()))
    return counts


def _read_exact(stream: BinaryIO, n: int) -> bytes:
    result = stream.read(n)
    if len(result) != n:
        raise BlockError("truncated event stream")
    return result


def read_events(stream: BinaryIO) -> Iterator[tuple[int, Row]]:
    """Consume to EOF to verify the footer. Do not publish partial decoded evidence."""
    header = _read_exact(stream, len(MAGIC) + 2)
    if header[:-2] != MAGIC or header[-2] >= len(LAYOUTS) or header[-1] >= len(CODECS):
        raise BlockError("unsupported event stream")
    layout, codec = LAYOUTS[header[-2]], CODECS[header[-1]]
    digest = sha256(header)
    last_tag = 1
    while True:
        frame = _read_exact(stream, FRAME.size)
        tag, count, raw_size, stored_size, expected = FRAME.unpack(frame)
        if tag == 0:
            if count or raw_size or stored_size or expected != digest.digest() or stream.read(1):
                raise BlockError("invalid stream footer")
            return
        if not last_tag <= tag <= len(TABLES) or not 1 <= count <= MAX_ROWS:
            raise BlockError("invalid table order or count")
        if not 0 < raw_size <= MAX_RAW or not 0 < stored_size <= MAX_STORED:
            raise BlockError("invalid frame size")
        last_tag = tag
        stored = _read_exact(stream, stored_size)
        digest.update(frame)
        digest.update(stored)
        raw = decompress(stored, codec, raw_size)
        if sha256(raw).digest() != expected:
            raise BlockError("block digest mismatch")
        for row in decode_rows(raw, count, len(TABLES[tag - 1][1]), layout):
            yield tag, row
