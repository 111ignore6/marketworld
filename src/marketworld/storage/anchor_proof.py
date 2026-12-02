"""Historical block inclusion against the existing authenticated MMR frontier."""

import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from marketworld.storage.event_blocks import MAX_STORED
from marketworld.storage.incremental_anchor import (
    _NODE_DOMAIN,
    PrefixAnchor,
    _block_leaf,
    _leaf_digest,
    decode_anchor,
)
from marketworld.storage.sealed_catalog import FIELDS
from marketworld.storage.sealed_range import RangeBlock, SealError, decode_range


@dataclass(frozen=True, slots=True)
class BlockInclusion:
    ordinal: int
    siblings: tuple[bytes, ...]


def _peak(anchor: PrefixAnchor, ordinal: int) -> tuple[int, int, bytes]:
    if type(ordinal) is not int or not 0 <= ordinal < anchor.block_count:
        raise SealError("block ordinal outside anchor")
    start = 0
    for level in reversed(range(len(anchor.frontier))):
        digest = anchor.frontier[level]
        if digest is not None:
            if ordinal < start + (1 << level):
                return start, level, digest
            start += 1 << level
    raise SealError("missing anchor peak")


def _parent(left: bytes, right: bytes) -> bytes:
    return sha256(_NODE_DOMAIN + left + right).digest()


def verify_block_inclusion(
    block: RangeBlock, proof: BlockInclusion, token: bytes, *, key: bytes,
) -> None:
    """Authenticate this block's content and ordinal in the caller's anchor."""
    anchor = decode_anchor(token, key)
    start, height, expected = _peak(anchor, proof.ordinal)
    if (
        block.run_id != anchor.run_id or block.last_sequence > anchor.through_sequence
        or len(proof.siblings) != height
        or any(type(node) is not bytes or len(node) != 32 for node in proof.siblings)
    ):
        raise SealError("invalid block inclusion proof")
    digest = _block_leaf(anchor.run_id, anchor.version, block)
    offset = proof.ordinal - start
    for level, sibling in enumerate(proof.siblings):
        digest = _parent(sibling, digest) if offset & (1 << level) else _parent(digest, sibling)
    if digest != expected:
        raise SealError("block does not match authenticated MMR peak")
    decode_range(block)


def build_block_inclusion(
    ordered_peak_blocks: Iterable[RangeBlock], ordinal: int, token: bytes, *, key: bytes,
) -> BlockInclusion:
    """Stream exactly the containing peak in order, with logarithmic working state."""
    anchor = decode_anchor(token, key)
    def leaves() -> Iterable[bytes]:
        for block in ordered_peak_blocks:
            if block.run_id != anchor.run_id:
                raise SealError("invalid MMR peak input")
            yield _block_leaf(anchor.run_id, anchor.version, block)

    return _build_proof(leaves(), ordinal, anchor)


def _build_proof(leaves: Iterable[bytes], ordinal: int, anchor: PrefixAnchor) -> BlockInclusion:
    start, height, expected = _peak(anchor, ordinal)
    target = ordinal - start
    stack: list[bytes | None] = [None] * (height + 1)
    siblings: list[bytes | None] = [None] * height
    count = 0
    for digest in leaves:
        if count >= (1 << height):
            raise SealError("invalid MMR peak input")
        level = 0
        while True:
            if level < height and (count >> level) == ((target >> level) ^ 1):
                siblings[level] = digest
            left = stack[level]
            if left is None:
                stack[level] = digest
                break
            digest = _parent(left, digest)
            stack[level] = None
            level += 1
        count += 1
    if count != (1 << height) or stack[height] != expected:
        raise SealError("peak input does not match authenticated digest")
    return BlockInclusion(ordinal, tuple(node for node in siblings if node is not None))


def read_authenticated_block(
    path: Path, sequence: int, token: bytes, *, key: bytes,
) -> tuple[RangeBlock, BlockInclusion]:
    """Read one sealed block from a pinned snapshot and authenticate it against the token."""
    anchor = decode_anchor(token, key)
    if type(sequence) is not int or not 1 <= sequence <= anchor.through_sequence:
        raise SealError("sequence outside authenticated prefix")
    uri = path.resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        if db.execute("PRAGMA user_version").fetchone() != (anchor.version,):
            raise SealError("candidate version differs from anchor")
        target = db.execute(
            "SELECT first_sequence,last_sequence FROM sealed_blocks "
            "WHERE run_id=? AND first_sequence<=? ORDER BY first_sequence DESC LIMIT 1",
            (anchor.run_id, sequence),
        ).fetchone()
        if target is None or not target[0] <= sequence <= target[1] <= anchor.through_sequence:
            raise SealError("missing authenticated block range")
        first = target[0]
        ordinal = db.execute(
            "SELECT count(*) FROM sealed_blocks WHERE run_id=? AND first_sequence<?",
            (anchor.run_id, first),
        ).fetchone()[0]
        start, height, _ = _peak(anchor, ordinal)

        def leaves() -> Iterable[bytes]:
            for lo, hi, digest in db.execute(
                "SELECT first_sequence,last_sequence,digest FROM sealed_blocks "
                "WHERE run_id=? AND first_sequence<=? ORDER BY first_sequence LIMIT ? OFFSET ?",
                (anchor.run_id, anchor.through_sequence, 1 << height, start),
            ):
                if not 1 <= lo <= hi <= anchor.through_sequence or not isinstance(digest, bytes):
                    raise SealError("invalid block header")
                if len(digest) != 32:
                    raise SealError("invalid block digest length")
                yield _leaf_digest(anchor.run_id, anchor.version, lo, hi, digest)

        proof = _build_proof(leaves(), ordinal, anchor)
        row = db.execute(
            f"SELECT {FIELDS} FROM sealed_blocks WHERE run_id=? AND first_sequence=? "
            "AND length(timeline)<=? AND length(trades)<=?",
            (anchor.run_id, first, MAX_STORED, MAX_STORED),
        ).fetchone()
        if row is None:
            raise SealError("missing or oversized authenticated block")
        block = RangeBlock(*row)
        verify_block_inclusion(block, proof, token, key=key)
        return block, proof
