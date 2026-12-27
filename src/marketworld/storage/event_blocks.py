"""Versioned bounded event blocks for Storage Next projections and archives."""

from __future__ import annotations

import importlib
import sqlite3
import struct
import zlib
from collections.abc import Iterator, Sequence
from hashlib import sha256
from itertools import pairwise
from typing import IO, Any, cast

from marketworld.storage.block_kernel import native_column_kernel, native_kernel
from marketworld.storage.stage_profile import profile_stage
from marketworld.storage.wire_schema import ARCHIVE_TABLES, TABLES, TableSpec

type Value = int | str | bytes | None
type Row = tuple[Value, ...]

MAGIC = b"MWNEXT\x01"
ARCHIVE_MAGIC = b"MWARCH\x01"
ARCHIVE_HASHLESS_MAGIC = b"MWARCH\x02"
DEFAULT_BLOCK_BYTES = 8 * 1024 * 1024
FRAME = struct.Struct(">BIII32s")
U32 = struct.Struct(">I")
I64 = struct.Struct(">q")
MAX_RAW = 64 * 1024 * 1024
MAX_STORED = MAX_RAW + 1024 * 1024
MAX_ROWS = 16384
MAX_COLUMNS = 64
PACK_CHUNK_VALUES = 32
CODECS = ("deflate", "zstd", "lz4")
_RANGE_ZSTD_LEVELS = {
    "zstd": 3,
    "zstd-3": 3,
    "zstd-5": 5,
    "zstd-9": 9,
    "zstd-19": 19,
}
RANGE_CODECS = (*CODECS, "zstd-3", "zstd-5", "zstd-9", "zstd-19")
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


def _hex_identifier(value: str) -> tuple[int, bytes] | None:
    """Return a canonical case code and the exact binary value when eligible."""
    if len(value) != 128 or not value.isascii():
        return None
    try:
        raw = bytes.fromhex(value)
    except ValueError:
        return None
    if len(raw) != 64:
        return None
    if value == value.lower():
        return 1, raw
    if value == value.upper():
        return 2, raw
    return 3, raw


def _compact_hex_scalar(value: str) -> bytes | None:
    """Encode a uniformly cased 128-character hex value as 64 bytes."""
    encoded = _hex_identifier(value)
    if encoded is None or encoded[0] == 3:
        return None
    case, raw = encoded
    return bytes((3 + case,)) + raw


def _scalar(value: Value, *, compact_hex_identifiers: bool = False) -> bytes:
    if value is None:
        return b"\x00"
    if type(value) is int:
        return b"\x01" + I64.pack(value)
    if isinstance(value, str):
        if compact_hex_identifiers:
            compact = _compact_hex_scalar(value)
            if compact is not None:
                return compact
        raw = value.encode("utf-8")
        return b"\x02" + U32.pack(len(raw)) + raw
    if isinstance(value, bytes):
        return b"\x03" + U32.pack(len(value)) + value
    raise BlockError("unsupported SQLite storage class")


def _read_scalar(reader: Reader, *, compact_hex_identifiers: bool = False) -> Value:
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
    if tag in (4, 5) and compact_hex_identifiers:
        value = reader.take(64).hex()
        return value.upper() if tag == 5 else value
    raise BlockError("unknown scalar tag")


def _pack(values: Sequence[int], width: int) -> bytes:
    kernel = native_kernel()
    if kernel is not None:
        try:
            return bytes(kernel.pack(values, width))
        except (ValueError, OverflowError) as exc:
            raise BlockError("invalid native bit packing input") from exc
    if width == 0:
        return b""
    if width == 8:
        return bytes(values)
    if width < 8:
        # The paired CI benchmark found scalar packing cheaper at low widths.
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
    # 32 values always end at a byte boundary for integer bit widths.
    # Use bounded Python big integers and C-level to_bytes instead of
    # individual byte writes. The final partial chunk retains zero padding.
    output = bytearray()
    for start in range(0, len(values), PACK_CHUNK_VALUES):
        acc = used = 0
        for value in values[start:start + PACK_CHUNK_VALUES]:
            acc |= value << used
            used += width
        output.extend(acc.to_bytes((used + 7) // 8, "little"))
    return bytes(output)


def _unpack(reader: Reader, count: int, width: int) -> list[int]:
    if not 0 <= width <= 65:
        raise BlockError("invalid bit width")
    raw = reader.take((count * width + 7) // 8)
    kernel = native_kernel()
    if kernel is not None:
        try:
            return list(kernel.unpack(raw, count, width))
        except (ValueError, OverflowError) as exc:
            raise BlockError("invalid native packed integers") from exc
    if width == 0:
        return [0] * count
    if width == 8:
        return list(raw)
    values: list[int] = []
    mask = (1 << width) - 1
    pos = 0
    for start in range(0, count, PACK_CHUNK_VALUES):
        length = min(PACK_CHUNK_VALUES, count - start)
        size = (length * width + 7) // 8
        acc = int.from_bytes(raw[pos:pos + size], "little")
        pos += size
        for _ in range(length):
            values.append(acc & mask)
            acc >>= width
        if acc:
            raise BlockError("nonzero padding bits")
    return values


def _bits(values: Sequence[int]) -> int:
    return max(values, default=0).bit_length()


def _zigzag(value: int) -> int:
    return 2 * value if value >= 0 else -2 * value - 1


def _integer_column(values: Sequence[int]) -> bytes:
    # Exact v1 sizes, without constructing scalar bytes, ids, offsets or
    # deltas for losing candidates. Preserve original tie order.
    count = len(values)
    base = min(values)
    maximum = max(values)
    if base < -(2**63) or maximum >= 2**63:
        # Preserve the reference path's signed i64 validation.
        I64.pack(base)
        I64.pack(maximum)
    distinct = len(set(values))
    width = (distinct - 1).bit_length()
    offset_width = (maximum - base).bit_length()
    delta_width = max(
        (_zigzag(b - a) for a, b in pairwise(values)), default=0,
    ).bit_length()
    sizes = (
        1 + 9 * count,
        6 + 9 * distinct + (count * width + 7) // 8,
        10 + (count * offset_width + 7) // 8,
        10 + ((count - 1) * delta_width + 7) // 8,
    )
    tag = min(range(4), key=sizes.__getitem__)
    if tag == 0:
        return b"\x00" + b"".join(_scalar(value) for value in values)
    if tag == 1:
        symbols: dict[int, int] = {}
        ids = [symbols.setdefault(value, len(symbols)) for value in values]
        return (b"\x01" + U32.pack(distinct) + bytes([width])
                + b"".join(_scalar(value) for value in symbols) + _pack(ids, width))
    if tag == 2:
        offsets = [value - base for value in values]
        return b"\x02" + bytes([offset_width]) + I64.pack(base) + _pack(offsets, offset_width)
    deltas = [_zigzag(b - a) for a, b in pairwise(values)]
    return b"\x03" + bytes([delta_width]) + I64.pack(values[0]) + _pack(deltas, delta_width)


def _column(values: Sequence[Value], *, compact_hex_identifiers: bool = False) -> bytes:
    if all(type(value) is int for value in values):
        return _integer_column(cast(Sequence[int], values))
    if compact_hex_identifiers:
        compact = _compact_hex_column(values)
        if compact is not None:
            return compact
    # Mixed/text/blob columns retain their original dictionary selection.
    symbols: dict[Value, int] = {}
    ids = [symbols.setdefault(value, len(symbols)) for value in values]
    scalars = [
        _scalar(value, compact_hex_identifiers=compact_hex_identifiers)
        for value in symbols
    ]
    lengths = [len(item) for item in scalars]
    width = _bits(ids)
    sizes = (1 + sum(lengths[i] for i in ids),
             6 + sum(lengths) + (len(ids) * width + 7) // 8)
    if sizes[0] <= sizes[1]:
        return b"\x00" + b"".join(scalars[i] for i in ids)
    return (b"\x01" + U32.pack(len(symbols)) + bytes([width])
            + b"".join(scalars) + _pack(ids, width))


def _compact_hex_column(values: Sequence[Value]) -> bytes | None:
    cases: list[int] = []
    raw_values: list[bytes] = []
    saw_lower = saw_upper = False
    for value in values:
        if value is None:
            cases.append(0)
            continue
        if not isinstance(value, str):
            return None
        encoded = _hex_identifier(value)
        if encoded is None or encoded[0] == 3:
            return None
        case, raw = encoded
        cases.append(case)
        raw_values.append(raw)
        saw_lower |= case == 1
        saw_upper |= case == 2
    if not raw_values:
        return None
    payload = b"".join(raw_values)
    if saw_lower and saw_upper:
        # 0 = NULL, 1 = lowercase, 2 = uppercase; code 3 is invalid.
        return b"\x06" + _pack(cases, 2) + payload
    # A single case mode needs only one presence bit per row.
    present = [int(case != 0) for case in cases]
    return bytes((4 if saw_lower else 5,)) + _pack(present, 1) + payload


class _DecodeBudget:
    __slots__ = ("used",)

    def __init__(self, columns: int) -> None:
        self.used = 5 * columns

    def spend(self, amount: int) -> None:
        self.used += amount
        if self.used > MAX_RAW:
            raise BlockError("expanded block exceeds input budget")


def _scalar_input_bytes(value: Value) -> int:
    if value is None:
        return 1
    if type(value) is int:
        return 9
    if isinstance(value, str):
        return 5 + 4 * len(value)
    if isinstance(value, bytes):
        return 5 + len(value)
    raise BlockError("unsupported SQLite storage class")


def _decode_column(
    data: bytes, count: int, budget: _DecodeBudget | None = None, *,
    compact_hex_identifiers: bool = False,
) -> list[Value]:
    if budget is None:
        # Keep the single-column reference helper bounded for direct callers.
        budget = _DecodeBudget(1)
    reader = Reader(data)
    tag = reader.byte()
    values: list[Value]
    if tag == 0:
        values = []
        for _ in range(count):
            value = _read_scalar(reader, compact_hex_identifiers=compact_hex_identifiers)
            budget.spend(_scalar_input_bytes(value))
            values.append(value)
    elif tag == 1:
        n = reader.length()
        width = reader.byte()
        if not 1 <= n <= count or width != (n - 1).bit_length():
            raise BlockError("invalid dictionary size or width")
        symbols = [
            _read_scalar(reader, compact_hex_identifiers=compact_hex_identifiers)
            for _ in range(n)
        ]
        if len(set(symbols)) != n:
            raise BlockError("duplicate dictionary symbol")
        ids = _unpack(reader, count, width)
        if any(i >= n for i in ids):
            raise BlockError("invalid dictionary reference")
        values = []
        for index in ids:
            value = symbols[index]
            budget.spend(_scalar_input_bytes(value))
            values.append(value)
    elif tag in (4, 5):
        present = _unpack(reader, count, 1)
        if not any(present):
            raise BlockError("empty compact hex column")
        values = []
        for is_present in present:
            if is_present:
                budget.spend(5 + 4 * 128)
                value = reader.take(64).hex()
                values.append(value.upper() if tag == 5 else value)
            else:
                budget.spend(1)
                values.append(None)
    elif tag == 6:
        cases = _unpack(reader, count, 2)
        if 1 not in cases or 2 not in cases or any(case == 3 for case in cases):
            raise BlockError("invalid mixed-case hex column codes")
        values = []
        for case in cases:
            if case == 0:
                budget.spend(1)
                values.append(None)
            else:
                budget.spend(5 + 4 * 128)
                value = reader.take(64).hex()
                values.append(value.upper() if case == 2 else value)
    elif tag in (2, 3):
        budget.spend(9 * count)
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


def _decode_columns_reference(
    data: bytes, count: int, columns: int, *, compact_hex_identifiers: bool,
) -> list[Row]:
    reader = Reader(data)
    budget = _DecodeBudget(columns)
    values = [
        _decode_column(
            reader.take(reader.length()), count, budget,
            compact_hex_identifiers=compact_hex_identifiers,
        )
        for _ in range(columns)
    ]
    reader.finish()
    return list(zip(*values, strict=True))


def row_input_bytes(row: Row) -> int:
    """Conservative pre-encoding scalar byte budget, without allocating UTF-8 copies."""
    return sum(_scalar_input_bytes(value) for value in row)


def encode_rows(
    rows: Sequence[Row], layout: str, columns: int, *,
    compact_hex_identifiers: bool = False,
) -> bytes:
    if type(compact_hex_identifiers) is not bool:
        raise BlockError("invalid identifier encoding option")
    if (
        type(columns) is not int or not 1 <= len(rows) <= MAX_ROWS
        or not 1 <= columns <= MAX_COLUMNS
        or any(len(row) != columns for row in rows)
    ):
        raise BlockError("invalid block shape")
    input_bytes = sum(map(row_input_bytes, rows))
    if input_bytes + 5 * columns > MAX_RAW:
        raise BlockError("input block exceeds raw size budget")
    with profile_stage("event_block_encoding") as sample:
        result = _encode_budgeted_rows(
            rows, layout, columns, compact_hex_identifiers=compact_hex_identifiers,
        )
        if sample is not None:
            sample.input_bytes = input_bytes
            sample.output_bytes = len(result)
        return result


def _encode_budgeted_rows(
    rows: Sequence[Row], layout: str, columns: int, *,
    compact_hex_identifiers: bool = False,
) -> bytes:
    # Stream batches have already passed the same input byte budget in _batches.
    # The native boundary also validates independently.
    if layout == "row":
        data = b"".join(
            _scalar(value, compact_hex_identifiers=compact_hex_identifiers)
            for row in rows for value in row
        )
    elif layout == "column":
        # Existing ABI 2 wheels retain the reference compact encoder.
        # Only the explicit capability enables exact native compact bytes.
        kernel = native_column_kernel()
        native_compact = (
            kernel is not None and getattr(kernel, "COMPACT_HEX_ENCODE_API", None) == 1
        )
        if kernel is not None and (not compact_hex_identifiers or native_compact):
            try:
                data = bytes(
                    kernel.encode_columns(rows, columns, True) if compact_hex_identifiers
                    else kernel.encode_columns(rows, columns)
                )
            except ValueError as exc:
                raise BlockError(str(exc)) from exc
            except (TypeError, OverflowError) as exc:
                raise BlockError("invalid native column block") from exc
        else:
            parts = [
                _column(values, compact_hex_identifiers=compact_hex_identifiers)
                for values in zip(*rows, strict=True)
            ]
            data = b"".join(U32.pack(len(part)) + part for part in parts)
    else:
        raise BlockError("unknown layout")
    if len(data) > MAX_RAW:
        raise BlockError("block exceeds raw size limit")
    return data


def decode_rows(
    data: bytes, count: int, columns: int, layout: str, *,
    compact_hex_identifiers: bool = False,
) -> list[Row]:
    if type(compact_hex_identifiers) is not bool:
        raise BlockError("invalid identifier encoding option")
    if type(columns) is not int or not 1 <= columns <= MAX_COLUMNS:
        raise BlockError("invalid block shape")
    if (
        type(count) is not int or not 1 <= count <= MAX_ROWS or len(data) > MAX_RAW
    ):
        raise BlockError("invalid block size")
    if layout == "row":
        reader = Reader(data)
        rows = [tuple(
            _read_scalar(reader, compact_hex_identifiers=compact_hex_identifiers)
            for _ in range(columns)
        ) for _ in range(count)]
    elif layout == "column":
        kernel = native_column_kernel()
        native_compact_hex = (
            kernel is not None
            and getattr(kernel, "COMPACT_HEX_API", None) == 1
        )
        if kernel is not None and (not compact_hex_identifiers or native_compact_hex):
            try:
                if compact_hex_identifiers:
                    return list(kernel.decode_columns(data, count, columns, True))
                return list(kernel.decode_columns(data, count, columns))
            except (ValueError, TypeError, OverflowError):
                # The reference decoder owns the public error contract. Retry
                # only rejected native input so malformed blocks keep the
                # same exception type and message on both backends.
                return _decode_columns_reference(
                    data, count, columns,
                    compact_hex_identifiers=compact_hex_identifiers,
                )
        return _decode_columns_reference(
            data, count, columns,
            compact_hex_identifiers=compact_hex_identifiers,
        )
    else:
        raise BlockError("unknown layout")
    reader.finish()
    return rows


def compress(data: bytes, codec: str) -> bytes:
    with profile_stage(f"compression.{codec}") as sample:
        if codec == "deflate":
            result = zlib.compress(data, 6)
        elif codec in _RANGE_ZSTD_LEVELS:
            module = importlib.import_module("zstandard")
            result = bytes(module.ZstdCompressor(
                level=_RANGE_ZSTD_LEVELS[codec],
            ).compress(data))
        elif codec == "lz4":
            module = importlib.import_module("lz4.block")
            result = bytes(module.compress(data, store_size=False))
        else:
            raise BlockError("unknown compressor")
        if sample is not None:
            sample.input_bytes = len(data)
            sample.output_bytes = len(result)
        return result


def decompress(data: bytes, codec: str, expected: int) -> bytes:
    if not 0 < expected <= MAX_RAW:
        raise BlockError("invalid raw length")
    with profile_stage(f"decompression.{codec}") as sample:
        try:
            if codec == "deflate":
                decoder = zlib.decompressobj()
                raw = decoder.decompress(data, expected + 1)
                if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                    raise BlockError("invalid deflate frame")
            elif codec in _RANGE_ZSTD_LEVELS:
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
        if sample is not None:
            sample.input_bytes = len(data)
            sample.output_bytes = len(raw)
        return raw


def table_rows(connection: sqlite3.Connection, spec: TableSpec) -> sqlite3.Cursor:
    table, columns, keys = spec
    fields = ", ".join(name for name, _ in columns)
    return connection.execute(f"SELECT {fields} FROM {table} ORDER BY {', '.join(keys)}")


def source_rows(connection: sqlite3.Connection, tag: int) -> sqlite3.Cursor:
    return table_rows(connection, TABLES[tag - 1])


def _batches(cursor: sqlite3.Cursor, rows_limit: int, byte_limit: int,
             columns: int) -> Iterator[list[Row]]:
    rows: list[Row] = []
    overhead = 5 * columns
    size = overhead
    for row in cursor:
        cost = row_input_bytes(row)
        if cost + overhead > byte_limit:
            raise BlockError("single row exceeds input block budget")
        if rows and (len(rows) >= rows_limit or size + cost > byte_limit):
            yield rows
            rows = []
            size = overhead
        rows.append(row)
        size += cost
    if rows:
        yield rows


def _write_stream(
    connection: sqlite3.Connection,
    output: IO[bytes],
    layout: str,
    codec: str,
    block_rows: int,
    block_bytes: int,
    tables: Sequence[TableSpec],
    magic: bytes,
    omit_chain_hashes: bool = False,
) -> dict[str, int]:
    if (
        layout not in LAYOUTS or codec not in CODECS
        or not 1 <= block_rows <= MAX_ROWS or not 1 <= block_bytes <= MAX_RAW
    ):
        raise BlockError("unsupported settings")
    if connection.execute("PRAGMA user_version").fetchone()[0] != 8:
        raise BlockError("exporter requires schema v8")
    if not connection.in_transaction:
        raise BlockError("source read transaction required")
    if omit_chain_hashes and magic != ARCHIVE_HASHLESS_MAGIC:
        raise BlockError("hashless timeline encoding requires archive v2")
    header = magic + bytes([LAYOUTS.index(layout), CODECS.index(codec)])
    output.write(header)
    digest = sha256(header)
    counts: dict[str, int] = {}
    old_limit = connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, block_bytes)
    try:
        for tag, spec in enumerate(tables, 1):
            table, columns, _ = spec
            counts[table] = 0
            for rows in _batches(table_rows(connection, spec), block_rows, block_bytes,
                                 len(columns)):
                if omit_chain_hashes and table == "timeline":
                    compact: list[Row] = []
                    for row in rows:
                        previous, event_hash = row[11], row[12]
                        if previous is not None and (
                            not isinstance(previous, bytes) or len(previous) != 32
                        ):
                            raise BlockError("invalid redundant previous hash")
                        if not isinstance(event_hash, bytes) or len(event_hash) != 32:
                            raise BlockError("invalid event hash")
                        # Empty BLOB marks a source row that stored its previous hash;
                        # valid 32-byte chain hashes cannot collide with this marker.
                        compact.append((
                            *row[:11], b"" if previous is not None else None,
                            None, *row[13:],
                        ))
                    rows = compact
                raw = _encode_budgeted_rows(rows, layout, len(columns))
                stored = compress(raw, codec)
                if len(stored) > MAX_STORED:
                    raise BlockError("compressed block exceeds limit")
                frame = FRAME.pack(tag, len(rows), len(raw), len(stored), sha256(raw).digest())
                output.write(frame)
                output.write(stored)
                digest.update(frame)
                digest.update(stored)
                counts[table] += len(rows)
    finally:
        connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, old_limit)
    output.write(FRAME.pack(0, 0, 0, 0, digest.digest()))
    return counts


def write_events(
    connection: sqlite3.Connection,
    output: IO[bytes],
    layout: str,
    codec: str,
    block_rows: int = 4096,
    block_bytes: int = DEFAULT_BLOCK_BYTES,
) -> dict[str, int]:
    return _write_stream(connection, output, layout, codec, block_rows, block_bytes, TABLES, MAGIC)


def write_archive_rows(
    connection: sqlite3.Connection,
    output: IO[bytes],
    codec: str,
    block_rows: int = 4096,
    block_bytes: int = DEFAULT_BLOCK_BYTES,
    omit_chain_hashes: bool = False,
) -> dict[str, int]:
    return _write_stream(
        connection, output, "column", codec, block_rows, block_bytes,
        ARCHIVE_TABLES,
        ARCHIVE_HASHLESS_MAGIC if omit_chain_hashes else ARCHIVE_MAGIC,
        omit_chain_hashes,
    )


def _read_exact(stream: IO[bytes], n: int) -> bytes:
    result = stream.read(n)
    if len(result) != n:
        raise BlockError("truncated event stream")
    return result


def _read_stream(
    stream: IO[bytes], tables: Sequence[TableSpec], magic: bytes, strict_keys: bool,
) -> Iterator[tuple[int, Row]]:
    header = _read_exact(stream, len(magic) + 2)
    if header[:-2] != magic or header[-2] >= len(LAYOUTS) or header[-1] >= len(CODECS):
        raise BlockError("unsupported event stream")
    layout, codec = LAYOUTS[header[-2]], CODECS[header[-1]]
    digest = sha256(header)
    last_tag = 1
    previous: tuple[Any, ...] | None = None
    while True:
        frame = _read_exact(stream, FRAME.size)
        tag, count, raw_size, stored_size, expected = FRAME.unpack(frame)
        if tag == 0:
            if count or raw_size or stored_size or expected != digest.digest() or stream.read(1):
                raise BlockError("invalid stream footer")
            return
        if not last_tag <= tag <= len(tables) or not 1 <= count <= MAX_ROWS:
            raise BlockError("invalid table order or count")
        if not 0 < raw_size <= MAX_RAW or not 0 < stored_size <= MAX_STORED:
            raise BlockError("invalid frame size")
        if last_tag != tag:
            previous = None
        last_tag = tag
        stored = _read_exact(stream, stored_size)
        digest.update(frame)
        digest.update(stored)
        raw = decompress(stored, codec, raw_size)
        if sha256(raw).digest() != expected:
            raise BlockError("block digest mismatch")
        _, columns, keys = tables[tag - 1]
        rows = decode_rows(raw, count, len(columns), layout)
        if strict_keys:
            if sum(map(row_input_bytes, rows)) + 5 * len(columns) > MAX_RAW:
                raise BlockError("decoded block exceeds input budget")
            indexes = [next(i for i, (name, _) in enumerate(columns) if name == key)
                       for key in keys]
            for row in rows:
                key_values = tuple(row[i] for i in indexes)
                for i, value in zip(indexes, key_values, strict=True):
                    if columns[i][1].startswith("TEXT"):
                        if type(value) is not str:
                            raise BlockError("invalid text key")
                    elif type(value) is not int:
                        raise BlockError("invalid integer key")
                key: tuple[Any, ...] = key_values
                if previous is not None and key <= previous:
                    raise BlockError("duplicate or unordered row key")
                previous = key
        for row in rows:
            yield tag, row


def read_events(stream: IO[bytes]) -> Iterator[tuple[int, Row]]:
    """Consume to EOF to verify the footer. Do not publish partial decoded evidence."""
    yield from _read_stream(stream, TABLES, MAGIC, False)


def read_archive_rows(
    stream: IO[bytes], *, omit_chain_hashes: bool = False,
) -> Iterator[tuple[int, Row]]:
    magic = ARCHIVE_HASHLESS_MAGIC if omit_chain_hashes else ARCHIVE_MAGIC
    yield from _read_stream(stream, ARCHIVE_TABLES, magic, True)
