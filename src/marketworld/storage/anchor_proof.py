"""Historical block inclusion against the existing authenticated MMR frontier."""

import sqlite3
from bisect import bisect_left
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


@dataclass(frozen=True, slots=True)
class ProofNodes:
    """Rebuildable in-memory index for one authenticated prefix."""

    anchor: PrefixAnchor
    starts: tuple[int, ...]
    levels: tuple[bytes, ...]

    @property
    def digest_bytes(self) -> int:
        return sum(map(len, self.levels))

    def proof(self, first: int) -> BlockInclusion:
        ordinal = bisect_left(self.starts, first)
        if ordinal == len(self.starts) or self.starts[ordinal] != first:
            raise SealError("block start absent from proof index")
        _, height, _ = _peak(self.anchor, ordinal)
        siblings = []
        for level in range(height):
            offset = ((ordinal >> level) ^ 1) * 32
            siblings.append(self.levels[level][offset:offset + 32])
        return BlockInclusion(ordinal, tuple(siblings))


def build_proof_nodes(path: Path, token: bytes, *, key: bytes) -> ProofNodes:
    """Check directory peaks once and pack complete subtrees into fixed-width arrays."""
    anchor = decode_anchor(token, key)
    if anchor.block_count > 100_000:
        raise SealError("proof index exceeds 100,000 block budget")
    starts: list[int] = []
    leaves = bytearray()
    expected_first = 1
    uri = path.resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        if db.execute("PRAGMA user_version").fetchone() != (anchor.version,):
            raise SealError("candidate version differs from anchor")
        for first, last, digest in db.execute(
            "SELECT first_sequence,last_sequence,digest FROM sealed_blocks "
            "WHERE run_id=? AND first_sequence<=? ORDER BY first_sequence",
            (anchor.run_id, anchor.through_sequence),
        ):
            if (
                len(starts) >= anchor.block_count or first != expected_first
                or not first <= last <= anchor.through_sequence
                or not isinstance(digest, bytes) or len(digest) != 32
            ):
                raise SealError("invalid authenticated proof directory")
            starts.append(first)
            leaves.extend(_leaf_digest(anchor.run_id, anchor.version, first, last, digest))
            expected_first = last + 1
    if len(starts) != anchor.block_count or expected_first != anchor.through_sequence + 1:
        raise SealError("incomplete authenticated proof directory")
    levels = [bytes(leaves)]
    while len(levels[-1]) >= 64:
        data = levels[-1]
        levels.append(b"".join(
            _parent(data[i:i + 32], data[i + 32:i + 64])
            for i in range(0, len(data) - 63, 64)
        ))
    offset = 0
    for level in reversed(range(len(anchor.frontier))):
        peak = anchor.frontier[level]
        if peak is not None:
            node = (offset >> level) * 32
            if levels[level][node:node + 32] != peak:
                raise SealError("proof directory does not match authenticated peak")
            offset += 1 << level
    return ProofNodes(anchor, tuple(starts), tuple(levels))


def read_authenticated_block(
    path: Path, sequence: int, token: bytes, *, key: bytes, nodes: ProofNodes | None = None,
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
        if nodes is not None:
            if nodes.anchor != anchor:
                raise SealError("proof index belongs to a different anchor")
            proof = nodes.proof(first)
        else:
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
                    if (not 1 <= lo <= hi <= anchor.through_sequence
                            or not isinstance(digest, bytes)):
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

def _suffix_subtrees(old_count: int, new_count: int) -> Iterable[tuple[int, int]]:
    """Yield the maximal aligned subtrees that cover the appended block interval."""
    while old_count < new_count:
        size = min(old_count & -old_count, 1 << ((new_count - old_count).bit_length() - 1))
        yield old_count, size.bit_length() - 1
        old_count += size


def _check_append_pair(old: PrefixAnchor, new: PrefixAnchor) -> None:
    if (
        (old.run_id, old.version) != (new.run_id, new.version)
        or old.block_count > new.block_count
        or old.through_sequence > new.through_sequence
        or old.source_head_sequence > new.source_head_sequence
        or (old.source_head_sequence == new.source_head_sequence
            and old.source_head_hash != new.source_head_hash)
        or (old.block_count == new.block_count) != (old.through_sequence == new.through_sequence)
        or (old.block_count == new.block_count and old.head_hash != new.head_hash)
    ):
        raise SealError("anchors do not describe a forward transition")


def verify_append_consistency(
    old_token: bytes, new_token: bytes, proof: tuple[bytes, ...], *, key: bytes,
) -> None:
    """Verify that the new sealed block commitment extends the old commitment."""
    old = decode_anchor(old_token, key)
    new = decode_anchor(new_token, key)
    _check_append_pair(old, new)
    layout = tuple(_suffix_subtrees(old.block_count, new.block_count))
    if len(proof) != len(layout) or any(
        type(node) is not bytes or len(node) != 32 for node in proof
    ):
        raise SealError("invalid append consistency proof")
    frontier = list(old.frontier)
    for (_, level), digest in zip(layout, proof, strict=True):
        while level < len(frontier) and (left := frontier[level]) is not None:
            digest = _parent(left, digest)
            frontier[level] = None
            level += 1
        if level == len(frontier):
            frontier.append(digest)
        else:
            frontier[level] = digest
    if tuple(frontier) != new.frontier:
        raise SealError("append proof does not match new anchor")


def build_append_consistency(
    nodes: ProofNodes, old_token: bytes, new_token: bytes, *, key: bytes,
) -> tuple[bytes, ...]:
    """Extract an append proof from checked nodes of the newer anchor."""
    old = decode_anchor(old_token, key)
    new = decode_anchor(new_token, key)
    _check_append_pair(old, new)
    if nodes.anchor != new:
        raise SealError("proof index belongs to a different anchor")
    proof = []
    for start, level in _suffix_subtrees(old.block_count, new.block_count):
        offset = (start >> level) * 32
        proof.append(nodes.levels[level][offset:offset + 32])
    result = tuple(proof)
    verify_append_consistency(old_token, new_token, result, key=key)
    return result

@dataclass(frozen=True, slots=True)
class BlockRangeProof:
    first_ordinal: int
    block_count: int
    siblings: tuple[bytes, ...]


def _range_peaks(
    anchor: PrefixAnchor, first: int, stop: int,
) -> Iterable[tuple[int, int, bytes]]:
    if not 0 <= first < stop <= anchor.block_count:
        raise SealError("block range outside anchor")
    start = 0
    for level in reversed(range(len(anchor.frontier))):
        peak = anchor.frontier[level]
        if peak is None:
            continue
        end = start + (1 << level)
        if start < stop and first < end:
            yield start, level, peak
        start = end


def build_block_range_proof(
    nodes: ProofNodes, first_sequence: int, last_sequence: int,
) -> BlockRangeProof:
    """Collect boundary siblings for the blocks covering a requested interval."""
    if not 1 <= first_sequence <= last_sequence <= nodes.anchor.through_sequence:
        raise SealError("sequence range outside anchor")
    first = bisect_left(nodes.starts, first_sequence + 1) - 1
    stop = bisect_left(nodes.starts, last_sequence + 1)
    siblings = []

    def visit(start: int, level: int) -> None:
        end = start + (1 << level)
        if end <= first or stop <= start:
            offset = (start >> level) * 32
            siblings.append(nodes.levels[level][offset:offset + 32])
        elif not (first <= start and end <= stop):
            visit(start, level - 1)
            visit(start + (1 << (level - 1)), level - 1)

    for start, level, _ in _range_peaks(nodes.anchor, first, stop):
        visit(start, level)
    return BlockRangeProof(first, stop - first, tuple(siblings))


def verify_block_range(
    blocks: Iterable[RangeBlock], proof: BlockRangeProof, token: bytes, *,
    first_sequence: int, last_sequence: int, key: bytes,
) -> None:
    """Stream and verify exactly the authenticated blocks covering the interval."""
    anchor = decode_anchor(token, key)
    if not 1 <= first_sequence <= last_sequence <= anchor.through_sequence:
        raise SealError("sequence range outside anchor")
    first = proof.first_ordinal
    stop = first + proof.block_count
    if len(proof.siblings) > 2 * len(anchor.frontier):
        raise SealError("oversized block range proof")
    rows = iter(blocks)
    siblings = iter(proof.siblings)
    previous_end: int | None = None

    def visit(start: int, level: int) -> bytes:
        nonlocal previous_end
        end = start + (1 << level)
        if end <= first or stop <= start:
            digest = next(siblings, None)
            if type(digest) is not bytes or len(digest) != 32:
                raise SealError("missing or malformed range sibling")
            return digest
        if level:
            return _parent(visit(start, level - 1), visit(start + (1 << (level - 1)), level - 1))
        block = next(rows, None)
        if (
            block is None or block.run_id != anchor.run_id
            or block.last_sequence > anchor.through_sequence
            or (previous_end is None and not block.first_sequence <= first_sequence
                <= block.last_sequence)
            or (previous_end is not None and block.first_sequence != previous_end + 1)
            or (start == stop - 1 and not block.first_sequence <= last_sequence
                <= block.last_sequence)
        ):
            raise SealError("block range has incorrect coverage")
        decode_range(block)
        previous_end = block.last_sequence
        return _block_leaf(anchor.run_id, anchor.version, block)

    for start, level, peak in _range_peaks(anchor, first, stop):
        if visit(start, level) != peak:
            raise SealError("block range does not match authenticated peak")
    if next(rows, None) is not None or next(siblings, None) is not None:
        raise SealError("extra data in block range proof")

def read_authenticated_range(
    path: Path, first_sequence: int, last_sequence: int, token: bytes, *,
    key: bytes, nodes: ProofNodes,
) -> tuple[tuple[RangeBlock, ...], BlockRangeProof]:
    """Return a verified range bounded to 128 blocks and 16 MiB compressed payload."""
    anchor = decode_anchor(token, key)
    if nodes.anchor != anchor:
        raise SealError("proof index belongs to a different anchor")
    proof = build_block_range_proof(nodes, first_sequence, last_sequence)
    if proof.block_count > 128:
        raise SealError("authenticated range exceeds 128 block budget")
    blocks = []
    uri = path.resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        if db.execute("PRAGMA user_version").fetchone() != (anchor.version,):
            raise SealError("candidate version differs from anchor")
        first = nodes.starts[proof.first_ordinal]
        last = nodes.starts[proof.first_ordinal + proof.block_count - 1]
        params = (anchor.run_id, first, last)
        lengths = db.execute(
            "SELECT count(*),sum(length(timeline)+length(trades)),"
            "max(length(timeline)),max(length(trades)) FROM sealed_blocks "
            "WHERE run_id=? AND first_sequence BETWEEN ? AND ? "
            "AND typeof(timeline)='blob' AND typeof(trades)='blob'",
            params,
        ).fetchone()
        count, total, timeline_max, trades_max = lengths
        if count != proof.block_count:
            raise SealError("authenticated range directory changed")
        if total > 16 * 1024 * 1024 or max(timeline_max, trades_max) > MAX_STORED:
            raise SealError("authenticated range exceeds payload budget")

        def stream() -> Iterable[RangeBlock]:
            for row in db.execute(
                f"SELECT {FIELDS} FROM sealed_blocks "
                "WHERE run_id=? AND first_sequence BETWEEN ? AND ? ORDER BY first_sequence",
                params,
            ):
                block = RangeBlock(*row)
                blocks.append(block)
                yield block

        verify_block_range(stream(), proof, token, first_sequence=first_sequence,
                           last_sequence=last_sequence, key=key)
    return tuple(blocks), proof
