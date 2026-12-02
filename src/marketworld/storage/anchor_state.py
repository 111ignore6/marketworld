"""Transactional external anchor publication for one isolated candidate."""

import sqlite3
from contextlib import closing
from pathlib import Path

from marketworld.storage.anchor_proof import verify_append_consistency
from marketworld.storage.incremental_anchor import decode_anchor
from marketworld.storage.sealed_range import SealError


def publish_anchor(
    path: Path, token: bytes, *, expected: bytes | None, key: bytes,
    append_proof: tuple[bytes, ...] | None = None,
) -> None:
    """Compare and replace after candidate commit, with idempotent publication.

    Use a dedicated path outside the candidate database, in a trusted directory.
    The HMAC key belongs to the caller and is never persisted here.
    When supplied, append_proof binds the replacement to the previous sealed prefix.
    """
    if append_proof is not None:
        if expected is None:
            raise ValueError("an append proof requires a previous anchor")
        verify_append_consistency(expected, token, append_proof, key=key)
    updated = decode_anchor(token, key)
    if expected is not None:
        old = decode_anchor(expected, key)
        if (
            (old.run_id, old.version) != (updated.run_id, updated.version)
            or old.source_head_sequence > updated.source_head_sequence
            or old.through_sequence > updated.through_sequence
            or old.block_count > updated.block_count
            or (old.through_sequence == updated.through_sequence
                and (old.root, old.head_hash) != (updated.root, updated.head_hash))
            or (old.source_head_sequence == updated.source_head_sequence
                and old.source_head_hash != updated.source_head_hash)
        ):
            raise SealError("anchor publication would roll back or change identity")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' AND name!='anchor_state'"
        ).fetchone() is not None:
            raise SealError("external anchor store requires a dedicated database")
        db.execute(
            "CREATE TABLE IF NOT EXISTS anchor_state "
            "(id INTEGER PRIMARY KEY CHECK(id=1), token BLOB NOT NULL)"
        )
        row = db.execute("SELECT token FROM anchor_state WHERE id=1").fetchone()
        current = row[0] if row is not None else None
        if current == token:
            return
        if current != expected:
            raise SealError("external anchor publication has a stale expectation")
        db.execute("INSERT OR REPLACE INTO anchor_state VALUES (1,?)", (token,))


def load_anchor(path: Path, *, key: bytes) -> bytes:
    """Read and authenticate an existing published token without creating files."""
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT token FROM anchor_state WHERE id=1").fetchone()
        if row is None or not isinstance(row[0], bytes):
            raise SealError("no published external anchor")
        token = row[0]
        decode_anchor(token, key)
        return token
