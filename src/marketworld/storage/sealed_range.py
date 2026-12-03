"""Bounded, versioned, single-run timeline range blocks for future hot sealing.

These are lossless candidates, not authoritative storage. No source rows are
removed and V8 readers/writers remain unchanged.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, replace
from hashlib import sha256
from itertools import zip_longest
from typing import cast

from marketworld.storage.block_kernel import native_column_kernel
from marketworld.storage.event_blocks import (
    DEFAULT_BLOCK_BYTES,
    MAX_RAW,
    MAX_ROWS,
    MAX_STORED,
    RANGE_CODECS,
    Row,
    compress,
    decode_rows,
    decompress,
    encode_rows,
    row_input_bytes,
)
from marketworld.storage.hashless_archive import rebuild_hashless_range
from marketworld.storage.sqlite import StorageError
from marketworld.storage.wire_schema import TIMELINE, TRADES, TableSpec

VERSION = 1
HASHLESS_VERSION = 2
COMPACT_HEX_VERSION = 3
HASHLESS_VERSIONS = (HASHLESS_VERSION, COMPACT_HEX_VERSION)
DOMAIN = b"marketworld-sealed-range-v1\x00"
HASHLESS_DOMAIN = b"marketworld-sealed-range-v2\x00"
COMPACT_HEX_DOMAIN = b"marketworld-sealed-range-v3\x00"


class SealError(ValueError):
    """Invalid or unverified range block."""


@dataclass(frozen=True, slots=True)
class RangeBlock:
    version: int
    run_id: str
    first_sequence: int
    last_sequence: int
    previous_hash: bytes | None
    head_hash: bytes
    codec: str
    timeline_count: int
    trade_count: int
    timeline_raw_bytes: int
    trades_raw_bytes: int
    timeline: bytes
    trades: bytes
    digest: bytes


def _digest(block: RangeBlock) -> bytes:
    if block.version not in (VERSION, *HASHLESS_VERSIONS):
        raise SealError("unsupported range version")
    domain = {
        VERSION: DOMAIN,
        HASHLESS_VERSION: HASHLESS_DOMAIN,
        COMPACT_HEX_VERSION: COMPACT_HEX_DOMAIN,
    }[block.version]
    digest = sha256(domain)
    # Unambiguous fixed-order length-prefixed fields. None has its own tag.
    for value in (
        block.version, block.run_id, block.first_sequence, block.last_sequence,
        block.previous_hash, block.head_hash, block.codec, block.timeline_count,
        block.trade_count, block.timeline_raw_bytes, block.trades_raw_bytes,
        block.timeline, block.trades,
    ):
        if value is None:
            digest.update(b"N")
            continue
        if type(value) is int:
            raw = str(value).encode("ascii")
            digest.update(b"I")
        elif isinstance(value, str):
            raw = value.encode("utf-8")
            digest.update(b"S")
        elif isinstance(value, bytes):
            raw = value
            digest.update(b"B")
        else:
            raise SealError("unsupported range metadata")
        digest.update(len(raw).to_bytes(8, "big"))
        digest.update(raw)
    return digest.digest()


def _select_range(
    connection: sqlite3.Connection, spec: TableSpec, run_id: str, first: int, last: int,
) -> sqlite3.Cursor:
    table, fields, keys = spec
    columns = ", ".join(name for name, _ in fields)
    return connection.execute(
        f"SELECT {columns} FROM {table} WHERE run_id=? AND sequence BETWEEN ? AND ? "
        f"ORDER BY {', '.join(keys)}",
        (run_id, first, last),
    )


TIMELINE_SPEC: TableSpec = ("timeline", TIMELINE, ("run_id", "sequence"))
TRADE_SPEC: TableSpec = ("action_trades", TRADES, ("run_id", "sequence", "trade_index"))


def _read_bounded(
    connection: sqlite3.Connection, spec: TableSpec,
    run_id: str, first: int, last: int, budget: int,
) -> list[Row]:
    rows: list[Row] = []
    used = 5 * len(spec[1])
    for record in _select_range(connection, spec, run_id, first, last):
        row = cast(Row, tuple(record))
        used += row_input_bytes(row)
        if len(rows) >= MAX_ROWS or used > budget:
            raise SealError("range exceeds bounded row or byte budget")
        rows.append(row)
    return rows


def _validate_rows(
    block: RangeBlock, timeline: list[Row], trades: list[Row],
) -> None:
    if len(timeline) != block.timeline_count or len(trades) != block.trade_count:
        raise SealError("range row counts differ")
    previous = block.previous_hash
    for index, row in enumerate(timeline):
        if row[0] != block.run_id or row[1] != block.first_sequence + index:
            raise SealError("noncontiguous or foreign timeline row")
        # v8 compact events may omit the stored previous hash; when present
        # it must agree with the logical predecessor. Preserve nulls exactly.
        if row[11] is not None and row[11] != previous:
            raise SealError("stored previous hash does not match predecessor")
        if not isinstance(row[12], bytes) or len(row[12]) != 32:
            raise SealError("invalid event hash")
        previous = row[12]
    if previous != block.head_hash:
        raise SealError("range head mismatch")
    prior_sequence = 0
    expected_index = 0
    for row in trades:
        sequence = row[1]
        if (
            row[0] != block.run_id or type(sequence) is not int
            or not block.first_sequence <= sequence <= block.last_sequence
        ):
            raise SealError("trade outside range")
        if sequence != prior_sequence:
            if sequence < prior_sequence:
                raise SealError("trade sequence out of order")
            expected_index = 0
            prior_sequence = sequence
        if type(row[2]) is not int or row[2] != expected_index:
            raise SealError("trade index is not contiguous")
        expected_index += 1


def decode_range(block: RangeBlock) -> tuple[list[Row], list[Row]]:
    """Validate framing and decode bounded blocks; not a full run hash-chain check."""
    if (
        block.version not in (VERSION, *HASHLESS_VERSIONS)
        or not block.run_id
        or block.codec not in RANGE_CODECS
        or not 1 <= block.first_sequence <= block.last_sequence
        or not 1 <= block.timeline_count <= MAX_ROWS
        or block.timeline_count != block.last_sequence - block.first_sequence + 1
        or not 0 <= block.trade_count <= MAX_ROWS
        or len(block.head_hash) != 32
        or (block.previous_hash is not None and len(block.previous_hash) != 32)
        or (block.first_sequence == 1) != (block.previous_hash is None)
        or not 0 < block.timeline_raw_bytes <= MAX_RAW
        or not 0 < len(block.timeline) <= MAX_STORED
        or (block.trade_count == 0 and (block.trades or block.trades_raw_bytes))
        or (block.trade_count > 0 and not 0 < block.trades_raw_bytes <= MAX_RAW)
        or len(block.trades) > MAX_STORED
        or len(block.digest) != 32
    ):
        raise SealError("invalid range metadata")
    if _digest(block) != block.digest:
        raise SealError("range digest mismatch")
    timeline = decode_rows(
        decompress(block.timeline, block.codec, block.timeline_raw_bytes),
        block.timeline_count, len(TIMELINE), "column",
        compact_hex_identifiers=block.version == COMPACT_HEX_VERSION,
    )
    trades = decode_rows(
        decompress(block.trades, block.codec, block.trades_raw_bytes),
        block.trade_count, len(TRADES), "column",
        compact_hex_identifiers=block.version == COMPACT_HEX_VERSION,
    ) if block.trade_count else []
    if block.version in HASHLESS_VERSIONS:
        try:
            timeline, rebuilt_head = rebuild_hashless_range(
                block.run_id, block.first_sequence, block.previous_hash, timeline, trades,
            )
        except StorageError as exc:
            raise SealError("could not rebuild hashless event chain") from exc
        if rebuilt_head != block.head_hash:
            raise SealError("rebuilt hashless range head differs")
    # Whole-column ABI 2 enforces the same expanded scalar budget during
    # decoding, before constructing Python rows. Do not repeat that scan.
    # The Python and bit-only paths still require the full budget check.
    if block.version == COMPACT_HEX_VERSION or native_column_kernel() is None:
        for rows, columns in ((timeline, TIMELINE), (trades, TRADES)):
            if sum(map(row_input_bytes, rows)) + 5 * len(columns) > MAX_RAW:
                raise SealError("decoded scalar budget exceeded")
    _validate_rows(block, timeline, trades)
    return timeline, trades


def build_range(
    connection: sqlite3.Connection,
    run_id: str,
    first: int,
    last: int,
    *,
    codec: str = "deflate",
    byte_budget: int = DEFAULT_BLOCK_BYTES,
    identity_sink: list[tuple[str, str, str, int]] | None = None,
    omit_chain_hashes: bool = False,
    compact_hex_identifiers: bool = False,
) -> RangeBlock:
    """Encode one bounded range inside the caller's consistent V8 transaction."""
    if not connection.in_transaction:
        raise SealError("consistent source transaction required")
    if (
        not run_id or type(first) is not int or type(last) is not int
        or not 1 <= first <= last or last - first + 1 > MAX_ROWS
        or codec not in (*RANGE_CODECS, "auto") or not 1 <= byte_budget <= MAX_RAW
        or type(omit_chain_hashes) is not bool
        or type(compact_hex_identifiers) is not bool
        or (compact_hex_identifiers and not omit_chain_hashes)
    ):
        raise SealError("invalid range settings")
    if connection.execute("PRAGMA user_version").fetchone()[0] != 8:
        raise SealError("range builder requires schema v8")
    head = connection.execute(
        "SELECT head_sequence FROM runs WHERE run_id=?", (run_id,),
    ).fetchone()
    if head is None or last > head[0]:
        raise SealError("range exceeds committed head")
    previous = None
    if first > 1:
        anchor = connection.execute(
            "SELECT event_hash FROM timeline WHERE run_id=? AND sequence=?",
            (run_id, first - 1),
        ).fetchone()
        if anchor is None or not isinstance(anchor[0], bytes):
            raise SealError("range predecessor missing")
        previous = anchor[0]
    return _encode_range(
        connection, run_id, first, last, previous, codec, byte_budget,
        identity_sink=identity_sink, omit_chain_hashes=omit_chain_hashes,
        compact_hex_identifiers=compact_hex_identifiers,
    )


def build_hot_range(
    connection: sqlite3.Connection, run_id: str, first: int, last: int,
    *, codec: str = "deflate", byte_budget: int = DEFAULT_BLOCK_BYTES,
    identity_sink: list[tuple[str, str, str, int]] | None = None,
    omit_chain_hashes: bool = False,
    compact_hex_identifiers: bool = False,
) -> RangeBlock:
    """Encode the next contiguous hybrid hot range in the caller's transaction."""
    if not connection.in_transaction:
        raise SealError("consistent source transaction required")
    if (
        not run_id or type(first) is not int or type(last) is not int
        or not 1 <= first <= last or last - first + 1 > MAX_ROWS
        or codec not in (*RANGE_CODECS, "auto") or not 1 <= byte_budget <= MAX_RAW
        or type(omit_chain_hashes) is not bool
        or type(compact_hex_identifiers) is not bool
        or (compact_hex_identifiers and not omit_chain_hashes)
        or connection.execute("PRAGMA user_version").fetchone()[0] not in (9, 10, 11, 13)
    ):
        raise SealError("invalid hybrid range settings")
    row = connection.execute(
        "SELECT p.last_sequence,p.head_hash,r.head_sequence "
        "FROM sealed_prefix p JOIN runs r ON r.run_id=p.run_id WHERE p.run_id=?",
        (run_id,),
    ).fetchone()
    if (
        row is None or first != int(row[0]) + 1 or last > int(row[2])
        or not isinstance(row[1], bytes) or len(row[1]) != 32
    ):
        raise SealError("hybrid range does not extend the sealed anchor")
    return _encode_range(
        connection, run_id, first, last, row[1], codec, byte_budget,
        identity_sink=identity_sink, omit_chain_hashes=omit_chain_hashes,
        compact_hex_identifiers=compact_hex_identifiers,
    )


def _encode_range(
    connection: sqlite3.Connection, run_id: str, first: int, last: int,
    previous: bytes | None, codec: str, byte_budget: int,
    *, identity_sink: list[tuple[str, str, str, int]] | None = None,
    omit_chain_hashes: bool = False,
    compact_hex_identifiers: bool = False,
) -> RangeBlock:
    if (type(omit_chain_hashes) is not bool or type(compact_hex_identifiers) is not bool
            or (compact_hex_identifiers and not omit_chain_hashes)):
        raise SealError("invalid range encoding settings")
    old_limit = connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, byte_budget)
    try:
        timeline = _read_bounded(connection, TIMELINE_SPEC, run_id, first, last, byte_budget)
        trades = _read_bounded(connection, TRADE_SPEC, run_id, first, last, byte_budget)
    finally:
        connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, old_limit)
    if len(timeline) != last - first + 1:
        raise SealError("source timeline range incomplete")
    head_hash = timeline[-1][12]
    if not isinstance(head_hash, bytes):
        raise SealError("invalid source head hash")
    if omit_chain_hashes:
        compact_timeline: list[Row] = []
        for row in timeline:
            stored_previous, event_hash = row[11], row[12]
            if stored_previous is not None and (
                not isinstance(stored_previous, bytes) or len(stored_previous) != 32
            ):
                raise SealError("invalid redundant previous hash")
            if not isinstance(event_hash, bytes) or len(event_hash) != 32:
                raise SealError("invalid event hash")
            compact_timeline.append((
                *row[:11], b"" if stored_previous is not None else None,
                None, *row[13:],
            ))
    else:
        compact_timeline = timeline
    raw_timeline = encode_rows(
        compact_timeline, "column", len(TIMELINE),
        compact_hex_identifiers=compact_hex_identifiers,
    )
    raw_trades = encode_rows(
        trades, "column", len(TRADES),
        compact_hex_identifiers=compact_hex_identifiers,
    ) if trades else b""
    # Adaptive compression is an opt-in construction policy, not a new
    # persisted codec. Evaluate the actual payload bytes, including framing.
    # Missing optional dependencies fail explicitly rather than silently
    # altering the candidate set. Only the best payload pair is retained.
    choices = ("zstd", "deflate", "lz4") if codec == "auto" else (codec,)
    best: tuple[int, str, bytes, bytes] | None = None
    for choice in choices:
        encoded_timeline = compress(raw_timeline, choice)
        encoded_trades = compress(raw_trades, choice) if trades else b""
        size = len(encoded_timeline) + len(encoded_trades)
        if best is None or size < best[0]:
            best = (size, choice, encoded_timeline, encoded_trades)
    if best is None:
        raise SealError("no compression candidate")
    _, selected, encoded_timeline, encoded_trades = best
    block = RangeBlock(
        ((COMPACT_HEX_VERSION if compact_hex_identifiers else HASHLESS_VERSION)
         if omit_chain_hashes else VERSION),
        run_id, first, last, previous, head_hash, selected,
        len(timeline), len(trades), len(raw_timeline), len(raw_trades),
        encoded_timeline, encoded_trades, b"",
    )
    block = replace(block, digest=_digest(block))
    decoded = decode_range(block)
    # Exact storage-class comparison, not just Python numeric equality.
    for source_rows, restored_rows in zip((timeline, trades), decoded, strict=True):
        for source, restored in zip_longest(source_rows, restored_rows):
            if (
                source is None or restored is None or source != restored
                or tuple(map(type, source)) != tuple(map(type, restored))
            ):
                raise SealError("range encoding changed source evidence")
    if identity_sink is not None:
        # The block has now passed the exact typed source roundtrip.
        # Reuse these same bounded source rows for the locator insertion.
        for source in timeline:
            if source[4] is not None and source[5] is not None:
                if not isinstance(source[4], str) or not isinstance(source[5], str):
                    raise SealError("invalid source action identity")
                identity_sink.append((run_id, source[4], source[5], cast(int, source[1])))
    return block


def verify_range_source(connection: sqlite3.Connection, block: RangeBlock) -> None:
    """Compare a persisted candidate against a consistent authoritative V8 snapshot."""
    if not connection.in_transaction:
        raise SealError("consistent source transaction required")
    if block.first_sequence > 1:
        predecessor = connection.execute(
            "SELECT event_hash FROM timeline WHERE run_id=? AND sequence=?",
            (block.run_id, block.first_sequence - 1),
        ).fetchone()
        if predecessor is None or predecessor[0] != block.previous_hash:
            raise SealError("source predecessor differs from sealed range")
    decoded = decode_range(block)
    for spec, rows in zip((TIMELINE_SPEC, TRADE_SPEC), decoded, strict=True):
        source = _select_range(
            connection, spec, block.run_id, block.first_sequence, block.last_sequence,
        )
        for left, right in zip_longest(source, rows):
            if (
                left is None or right is None or tuple(left) != right
                or tuple(map(type, left)) != tuple(map(type, right))
            ):
                raise SealError("sealed range differs from live evidence")
