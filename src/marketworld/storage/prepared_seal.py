"""Bounded read-only seal preparation; no persistent candidate authority."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path
from typing import cast

from marketworld.storage import action_locator
from marketworld.storage.event_blocks import DEFAULT_BLOCK_BYTES, RANGE_CODECS
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.sealed_range import (
    COMPACT_ACTION_HEX_VERSION,
    COMPACT_HEX_VERSION,
    HASHLESS_VERSION,
    RUN_ID_ELIDED_VERSION,
    TIMELINE_SPEC,
    TRADE_REFERENCE_VERSION,
    TRADE_SPEC,
    RangeBlock,
    SealError,
    _encode_range,
    _select_range,
    decode_range,
)
from marketworld.storage.sealed_range import (
    VERSION as RANGE_VERSION,
)

MAX_PREPARED_ROWS = 4096
MAX_PREPARED_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class PreparedSeal:
    run_id: str
    version: int
    prefix: int
    prefix_hash: bytes | None
    source_head: int
    source_hash: bytes
    through: int
    block_rows: int
    codec: str
    omit_chain_hashes: bool
    compact_hex_identifiers: bool
    reference_trade_order_ids: bool
    blocks: tuple[RangeBlock, ...]


def prepare_seal(
    path: Path, run_id: str, *, through_sequence: int,
    block_rows: int = 256, codec: str = "deflate",
    omit_chain_hashes: bool = False,
    compact_hex_identifiers: bool = False,
    reference_trade_order_ids: bool = False,
) -> PreparedSeal:
    """Prepare compressed candidates in a separate read-only snapshot.

    No file or lock is created. The snapshot is closed before returning.
    DELETE readers may delay writer commits; WAL permits concurrent writes.
    The caller must still own the cooperating writer when publishing.
    """
    if (type(block_rows) is not int or not 1 <= block_rows <= MAX_PREPARED_ROWS
            or type(through_sequence) is not int or codec not in RANGE_CODECS
            or type(omit_chain_hashes) is not bool
            or type(compact_hex_identifiers) is not bool
                or type(reference_trade_order_ids) is not bool):
        raise ValueError("invalid prepared seal settings")
    with closing(sqlite3.connect(
        path.resolve(strict=True).as_uri() + "?mode=ro", uri=True, isolation_level=None,
    )) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        reader = EvidenceReader(db, run_id)
        if reader.version in (
            action_locator.RUN_SLOT_LOCATOR_VERSION,
            action_locator.SINGLE_RUN_ROW_LOCATOR_VERSION,
        ):
            omit_chain_hashes = True
            compact_hex_identifiers = True
        if compact_hex_identifiers and not omit_chain_hashes:
            raise ValueError("compact identifiers require hashless ranges")
        if reference_trade_order_ids and not compact_hex_identifiers:
            raise ValueError("trade order references require compact identifiers")
        if not reader.prefix < through_sequence <= reader.head:
            raise SealError("prepared seal must advance within committed head")
        if through_sequence - reader.prefix > MAX_PREPARED_ROWS:
            raise SealError("prepared seal row budget exceeded")
        blocks = []
        previous = reader.prefix_hash
        weight = 0
        for first in range(reader.prefix + 1, through_sequence + 1, block_rows):
            last = min(first + block_rows - 1, through_sequence)
            block = _encode_range(
                db, run_id, first, last, previous, codec, DEFAULT_BLOCK_BYTES,
                omit_chain_hashes=omit_chain_hashes,
                compact_hex_identifiers=compact_hex_identifiers,
                reference_trade_order_ids=reference_trade_order_ids,
                omit_run_id=reader.version in (
                    action_locator.RUN_SLOT_LOCATOR_VERSION,
                    action_locator.SINGLE_RUN_ROW_LOCATOR_VERSION,
                ),
            )
            weight += block_weight(block)
            if weight > MAX_PREPARED_BYTES:
                raise SealError("prepared seal byte budget exceeded")
            blocks.append(block)
            previous = block.head_hash
        return PreparedSeal(
            run_id, reader.version, reader.prefix, reader.prefix_hash,
            reader.head, reader.head_hash, through_sequence, block_rows, codec,
            omit_chain_hashes, compact_hex_identifiers, reference_trade_order_ids,
            tuple(blocks),
        )


def block_weight(block: RangeBlock) -> int:
    return (block.timeline_raw_bytes + block.trades_raw_bytes
            + len(block.timeline) + len(block.trades))


def admit_prepared(plan: PreparedSeal, reader: EvidenceReader) -> None:
    """Check current boundary and complete candidate shape before mutation."""
    if (
        plan.run_id != reader.run_id or plan.version != reader.version
        or plan.prefix != reader.prefix or plan.prefix_hash != reader.prefix_hash
        or not reader.prefix < plan.through <= plan.source_head <= reader.head
        or plan.through - reader.prefix > MAX_PREPARED_ROWS
        or not 1 <= plan.block_rows <= MAX_PREPARED_ROWS
        or plan.codec not in RANGE_CODECS
        or type(plan.omit_chain_hashes) is not bool
        or type(plan.compact_hex_identifiers) is not bool
        or type(plan.reference_trade_order_ids) is not bool
        or (plan.compact_hex_identifiers and not plan.omit_chain_hashes)
        or (plan.reference_trade_order_ids and not plan.compact_hex_identifiers)
        or (reader.version in (
            action_locator.RUN_SLOT_LOCATOR_VERSION,
            action_locator.SINGLE_RUN_ROW_LOCATOR_VERSION,
        ) and (
            not plan.omit_chain_hashes or not plan.compact_hex_identifiers
        ))
    ):
        raise SealError("stale or invalid prepared seal boundary")
    anchor = reader.timeline_at(plan.source_head)
    if anchor is None or anchor[12] != plan.source_hash:
        raise SealError("prepared seal source head changed")
    if not 1 <= len(plan.blocks) <= MAX_PREPARED_ROWS:
        raise SealError("invalid prepared seal block count")
    expected = reader.prefix + 1
    previous = reader.prefix_hash
    weight = 0
    for block in plan.blocks:
        if (
            block.run_id != reader.run_id or block.first_sequence != expected
            or block.last_sequence != min(expected + plan.block_rows - 1, plan.through)
            or block.last_sequence < expected or block.previous_hash != previous
            or block.codec != plan.codec or block.timeline_raw_bytes < 0
            or block.trades_raw_bytes < 0
            or block.version not in (
                {RUN_ID_ELIDED_VERSION}
                if reader.version in (
                    action_locator.RUN_SLOT_LOCATOR_VERSION,
                    action_locator.SINGLE_RUN_ROW_LOCATOR_VERSION,
                ) else {
                    COMPACT_HEX_VERSION, TRADE_REFERENCE_VERSION,
                    COMPACT_ACTION_HEX_VERSION,
                }
                if plan.reference_trade_order_ids else
                {COMPACT_HEX_VERSION if plan.compact_hex_identifiers else
                 HASHLESS_VERSION if plan.omit_chain_hashes else RANGE_VERSION}
            )
        ):
            raise SealError("invalid prepared seal coverage")
        weight += block_weight(block)
        if weight > MAX_PREPARED_BYTES:
            raise SealError("prepared seal byte budget exceeded")
        expected = block.last_sequence + 1
        previous = block.head_hash
    if expected != plan.through + 1:
        raise SealError("incomplete prepared seal")


def verify_prepared_block(
    db: sqlite3.Connection, block: RangeBlock,
) -> list[tuple[str, str, str, int]]:
    """Exact current-source comparison. Never trust caller-provided keys."""
    if not db.in_transaction:
        raise SealError("prepared seal requires transaction")
    decoded = decode_range(block)
    old_limit = db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, DEFAULT_BLOCK_BYTES)
    try:
        for spec, rows in zip((TIMELINE_SPEC, TRADE_SPEC), decoded, strict=True):
            source = _select_range(
                db, spec, block.run_id, block.first_sequence, block.last_sequence,
            )
            for left, right in zip_longest(source, rows):
                if (
                    left is None or right is None or tuple(left) != right
                    or tuple(map(type, left)) != tuple(map(type, right))
                ):
                    raise SealError("prepared block differs from current source")
    finally:
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, old_limit)
    keys: list[tuple[str, str, str, int]] = []
    for row in decoded[0]:
        if row[4] is not None and row[5] is not None:
            if not isinstance(row[4], str) or not isinstance(row[5], str):
                raise SealError("invalid prepared source identity")
            keys.append((block.run_id, row[4], row[5], cast(int, row[1])))
    return keys
