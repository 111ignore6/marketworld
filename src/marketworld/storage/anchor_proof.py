"""Historical block inclusion against the existing authenticated MMR frontier."""

from collections.abc import Iterable
from dataclasses import dataclass
from hashlib import sha256

from marketworld.storage.incremental_anchor import (
    _NODE_DOMAIN,
    PrefixAnchor,
    _block_leaf,
    decode_anchor,
)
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
    start, height, expected = _peak(anchor, ordinal)
    target = ordinal - start
    stack: list[bytes | None] = [None] * (height + 1)
    siblings: list[bytes | None] = [None] * height
    count = 0
    for block in ordered_peak_blocks:
        if count >= (1 << height) or block.run_id != anchor.run_id:
            raise SealError("invalid MMR peak input")
        digest = _block_leaf(anchor.run_id, anchor.version, block)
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
