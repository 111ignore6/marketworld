"""Externally authenticated anchors for isolated hybrid storage candidates.

An anchor is a caller-owned HMAC-authenticated token. The key and token must be
kept outside the candidate database. Creating or auditing an anchor performs a
complete evidence comparison and semantic recovery; extending one verifies
only the newly admitted prefix. It does not certify that already anchored bytes
have remained unchanged since the last full audit. Full anchor creation and
audit support schemas V9 through V13; incremental write operations support
schemas V9, V10, V11 and V13.
"""

from __future__ import annotations

import hmac
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from itertools import zip_longest
from pathlib import Path
from typing import cast

from marketworld.storage.archive_next import _check_schema
from marketworld.storage.event_blocks import table_rows
from marketworld.storage.hybrid_candidate import _verify
from marketworld.storage.hybrid_recovery import _recover_hybrid
from marketworld.storage.sealed_range import RangeBlock, SealError
from marketworld.storage.wire_schema import ARCHIVE_TABLES, TABLES

_FORMAT = "marketworld-incremental-evidence-anchor-v1"
_LEAF_DOMAIN = b"marketworld-evidence-mmr-leaf-v1\x00"
_NODE_DOMAIN = b"marketworld-evidence-mmr-node-v1\x00"
_ROOT_DOMAIN = b"marketworld-evidence-mmr-root-v1\x00"
_KEY_BYTES = 32
_MAX_TOKEN_BYTES = 16 * 1024
_ANCHORABLE_VERSIONS = (9, 10, 11, 12, 13)


@dataclass(frozen=True, slots=True)
class PrefixAnchor:
    run_id: str
    version: int
    through_sequence: int
    head_hash: bytes
    block_count: int
    frontier: tuple[bytes | None, ...]
    root: bytes
    source_head_sequence: int
    source_head_hash: bytes


def _require_key(key: bytes) -> None:
    if type(key) is not bytes or len(key) < _KEY_BYTES:
        raise ValueError("anchor key must contain at least 32 bytes")


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    ).encode("ascii")


def _object_without_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise SealError("duplicate field in evidence anchor")
        result[key] = value
    return result


def _frontier_root(frontier: tuple[bytes | None, ...] | list[bytes | None], count: int) -> bytes:
    if count <= 0 or len(frontier) != count.bit_length():
        raise SealError("invalid evidence anchor frontier length")
    represented = 0
    for level, peak in enumerate(frontier):
        occupied = bool(count & (1 << level))
        if occupied != (peak is not None):
            raise SealError("invalid evidence anchor frontier shape")
        if peak is not None:
            if len(peak) != 32:
                raise SealError("invalid evidence anchor frontier digest")
            represented += 1 << level
    if represented != count:
        raise SealError("evidence anchor frontier count mismatch")
    root = sha256(_ROOT_DOMAIN + count.to_bytes(8, "big")).digest()
    for level in range(len(frontier) - 1, -1, -1):
        peak = frontier[level]
        if peak is not None:
            root = sha256(
                _ROOT_DOMAIN + b"bag\x00" + level.to_bytes(4, "big") + peak + root,
            ).digest()
    return root


def _block_leaf(run_id: str, version: int, block: RangeBlock) -> bytes:
    return _leaf_digest(run_id, version, block.first_sequence, block.last_sequence, block.digest)


def _leaf_digest(run_id: str, version: int, first: int, last: int, digest: bytes) -> bytes:
    run = run_id.encode("utf-8")
    return sha256(
        _LEAF_DOMAIN + version.to_bytes(2, "big") + len(run).to_bytes(4, "big")
        + run + first.to_bytes(8, "big")
        + last.to_bytes(8, "big") + digest,
    ).digest()


def _append_block(
    frontier: list[bytes | None], count: int, run_id: str, version: int,
    block: RangeBlock,
) -> tuple[list[bytes | None], int]:
    return _append_leaf(frontier, count, _block_leaf(run_id, version, block))


def _append_leaf(
    frontier: list[bytes | None], count: int, leaf: bytes,
) -> tuple[list[bytes | None], int]:
    if count < 0 or len(frontier) != count.bit_length() or len(leaf) != 32:
        raise SealError("invalid prior evidence frontier or leaf")
    level = 0
    while level < len(frontier) and frontier[level] is not None:
        left = frontier[level]
        assert left is not None
        leaf = sha256(_NODE_DOMAIN + left + leaf).digest()
        frontier[level] = None
        level += 1
    if level == len(frontier):
        frontier.append(leaf)
    else:
        frontier[level] = leaf
    return frontier, count + 1


def _scan_verified_frontier(
    db: sqlite3.Connection, run_id: str, version: int, through: int, head_hash: bytes,
    *, old: PrefixAnchor | None = None,
) -> tuple[list[bytes | None], int]:
    """Accumulate headers after full payload verification in this same snapshot.

    Private helper: this does not validate compressed payloads. Callers must
    already have checked the entire evidence chain without leaving the
    transaction. Keep the complete directory scan and old-prefix comparison.
    """
    if not db.in_transaction:
        raise SealError("verified frontier scan requires an active transaction")
    frontier: list[bytes | None] = []
    count = 0
    expected_first = 1
    previous: bytes | None = None
    matched = old is None
    for first, last, predecessor, head, digest in db.execute(
        "SELECT first_sequence,last_sequence,previous_hash,head_hash,digest "
        "FROM sealed_blocks WHERE run_id=? ORDER BY first_sequence",
        (run_id,),
    ):
        if (
            type(first) is not int or type(last) is not int
            or first != expected_first or not first <= last <= through
            or predecessor != previous
            or not isinstance(head, bytes) or len(head) != 32
            or not isinstance(digest, bytes) or len(digest) != 32
        ):
            raise SealError("anchor audit found an invalid sealed prefix")
        frontier, count = _append_leaf(
            frontier, count, _leaf_digest(run_id, version, first, last, digest),
        )
        if old is not None and last == old.through_sequence:
            matched = (
                count == old.block_count and tuple(frontier) == old.frontier
                and head == old.head_hash
            )
        expected_first = last + 1
        previous = head
    if expected_first != through + 1 or previous != head_hash:
        raise SealError("anchor audit found incomplete sealed coverage")
    if not matched:
        raise SealError("standalone candidate changed the anchored sealed prefix")
    return frontier, count


def _payload(anchor: PrefixAnchor) -> dict[str, object]:
    return {
        "format": _FORMAT,
        "run_id": anchor.run_id,
        "version": anchor.version,
        "through_sequence": anchor.through_sequence,
        "head_hash": anchor.head_hash.hex(),
        "block_count": anchor.block_count,
        "frontier": [None if peak is None else peak.hex() for peak in anchor.frontier],
        "root": anchor.root.hex(),
        "source_head_sequence": anchor.source_head_sequence,
        "source_head_hash": anchor.source_head_hash.hex(),
    }


def encode_anchor(anchor: PrefixAnchor, key: bytes) -> bytes:
    _require_key(key)
    if (
        not anchor.run_id or anchor.version not in _ANCHORABLE_VERSIONS
        or anchor.through_sequence < 1 or len(anchor.head_hash) != 32
        or anchor.block_count < 1 or len(anchor.root) != 32
        or anchor.source_head_sequence < anchor.through_sequence
        or len(anchor.source_head_hash) != 32
        or _frontier_root(anchor.frontier, anchor.block_count) != anchor.root
    ):
        raise SealError("invalid evidence anchor state")
    payload = _payload(anchor)
    signature = hmac.new(key, _canonical_json(payload), sha256).hexdigest()
    return _canonical_json({**payload, "hmac_sha256": signature})


def decode_anchor(token: bytes, key: bytes) -> PrefixAnchor:
    _require_key(key)
    if type(token) is not bytes or not 1 <= len(token) <= _MAX_TOKEN_BYTES:
        raise SealError("invalid evidence anchor token length")
    try:
        document = json.loads(token, object_pairs_hook=_object_without_duplicate_keys)
    except (UnicodeDecodeError, json.JSONDecodeError, SealError) as exc:
        raise SealError("invalid evidence anchor JSON") from exc
    if not isinstance(document, dict):
        raise SealError("invalid evidence anchor document")
    expected_fields = {
        "format", "run_id", "version", "through_sequence", "head_hash",
        "block_count", "frontier", "root", "hmac_sha256",
        "source_head_sequence", "source_head_hash",
    }
    if set(document) != expected_fields or document.get("format") != _FORMAT:
        raise SealError("unsupported evidence anchor format")
    signature = document.get("hmac_sha256")
    if not isinstance(signature, str) or len(signature) != 64:
        raise SealError("invalid evidence anchor authentication tag")
    payload = {name: value for name, value in document.items() if name != "hmac_sha256"}
    expected_signature = hmac.new(key, _canonical_json(payload), sha256).hexdigest()
    if not hmac.compare_digest(signature, expected_signature):
        raise SealError("evidence anchor authentication failed")
    if token != _canonical_json(document):
        raise SealError("evidence anchor is not canonical")
    run_id = document["run_id"]
    version = document["version"]
    through = document["through_sequence"]
    block_count = document["block_count"]
    head_hex = document["head_hash"]
    root_hex = document["root"]
    source_head_sequence = document["source_head_sequence"]
    source_head_hex = document["source_head_hash"]
    raw_frontier = document["frontier"]
    if (
        not isinstance(run_id, str) or not run_id
        or type(version) is not int or version not in _ANCHORABLE_VERSIONS
        or type(through) is not int or through < 1
        or type(block_count) is not int or block_count < 1
        or type(source_head_sequence) is not int or source_head_sequence < through
        or not isinstance(head_hex, str) or not isinstance(root_hex, str)
        or not isinstance(source_head_hex, str)
        or not isinstance(raw_frontier, list)
    ):
        raise SealError("invalid evidence anchor fields")
    try:
        head_hash = bytes.fromhex(head_hex)
        root = bytes.fromhex(root_hex)
        source_head_hash = bytes.fromhex(source_head_hex)
        frontier = tuple(
            None if peak is None else bytes.fromhex(cast(str, peak))
            for peak in raw_frontier
        )
    except (ValueError, TypeError) as exc:
        raise SealError("invalid evidence anchor digest") from exc
    if (
        len(head_hash) != 32 or len(root) != 32 or len(source_head_hash) != 32
        or any(peak is not None and len(peak) != 32 for peak in frontier)
        or _frontier_root(frontier, block_count) != root
    ):
        raise SealError("invalid evidence anchor digest state")
    return PrefixAnchor(
        run_id, version, through, head_hash, block_count, frontier, root,
        source_head_sequence, source_head_hash,
    )


def _full_audited_anchor(
    source_path: Path, candidate_path: Path, run_id: str, key: bytes,
) -> tuple[bytes, PrefixAnchor]:
    _require_key(key)
    source_path = source_path.resolve(strict=True)
    candidate_path = candidate_path.resolve(strict=True)
    if source_path.samefile(candidate_path):
        raise SealError("source and candidate must be different files")
    with (
        closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source,
        closing(sqlite3.connect(candidate_path.as_uri() + "?mode=ro", uri=True)) as candidate,
    ):
        source.execute("BEGIN")
        candidate.execute("BEGIN")
        _check_schema(source)
        if (
            source.execute("SELECT run_id FROM runs LIMIT 2").fetchall() != [(run_id,)]
            or candidate.execute("SELECT run_id FROM runs LIMIT 2").fetchall() != [(run_id,)]
        ):
            raise SealError("anchor audit requires exactly one matching run")
        version = int(candidate.execute("PRAGMA user_version").fetchone()[0])
        if version not in _ANCHORABLE_VERSIONS:
            raise SealError("anchor audit requires an isolated V9/V10/V11/V12/V13 candidate")
        for spec in ARCHIVE_TABLES:
            if spec in TABLES:
                continue
            for left, right in zip_longest(table_rows(source, spec), table_rows(candidate, spec)):
                if (
                    left is None or right is None or left != right
                    or tuple(map(type, left)) != tuple(map(type, right))
                ):
                    raise SealError(f"anchor audit metadata differs: {spec[0]}")
        _verify(source, candidate, run_id, within_transaction=True)
        try:
            recovered = _recover_hybrid(candidate_path, candidate)
        finally:
            candidate.row_factory = None
        run = recovered.get("runs", {}).get(run_id)
        if not recovered.get("verified") or not isinstance(run, dict):
            raise SealError("candidate semantic recovery failed during anchor audit")
        prefix = candidate.execute(
            "SELECT last_sequence,head_hash FROM sealed_prefix WHERE run_id=?", (run_id,),
        ).fetchone()
        if prefix is None or type(prefix[0]) is not int or not isinstance(prefix[1], bytes):
            raise SealError("anchor audit requires a non-empty sealed prefix")
        source_head = candidate.execute(
            "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (run_id,),
        ).fetchone()
        if (
            run.get("head_sequence") != source_head[0]
            or not isinstance(source_head[1], bytes)
        ):
            raise SealError("semantic recovery head changed during anchor audit")
        # _verify and semantic recovery both ran in this pinned transaction.
        # Reuse their payload validation; only project headers to form the MMR.
        frontier, block_count = _scan_verified_frontier(
            candidate, run_id, version, prefix[0], prefix[1],
        )
        root = _frontier_root(frontier, block_count)
        anchor = PrefixAnchor(
            run_id, version, prefix[0], prefix[1], block_count,
            tuple(frontier), root, source_head[0], source_head[1],
        )
        return encode_anchor(anchor, key), anchor


def create_incremental_anchor(
    source_path: Path, candidate_path: Path, run_id: str, *, key: bytes,
) -> bytes:
    """Fully audit a source/candidate pair and return its external prefix token.

    The caller must retain the returned bytes and key outside the candidate DB.
    """
    token, _ = _full_audited_anchor(source_path, candidate_path, run_id, key)
    return token


def audit_incremental_anchor(
    source_path: Path, candidate_path: Path, run_id: str, token: bytes, *, key: bytes,
) -> dict[str, int | str | bool]:
    """Run a complete source comparison and recovery, then compare the token."""
    expected = decode_anchor(token, key)
    if expected.run_id != run_id:
        raise SealError("evidence anchor run identity differs")
    rebuilt, rebuilt_state = _full_audited_anchor(source_path, candidate_path, run_id, key)
    if not hmac.compare_digest(token, rebuilt):
        raise SealError("complete audit does not match the external evidence anchor")
    return {
        "run_id": run_id,
        "version": rebuilt_state.version,
        "sealed_through": rebuilt_state.through_sequence,
        "blocks": rebuilt_state.block_count,
        "verified": True,
        "full_audit": True,
    }
