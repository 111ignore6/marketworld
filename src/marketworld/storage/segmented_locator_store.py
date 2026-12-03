"""Transactional persistence for the experimental writable segmented locator."""

from __future__ import annotations

import sqlite3

from marketworld.storage.packed_locator import PackedLocator
from marketworld.storage.segmented_locator import LocatorSegment, SegmentedLocator

DDL = """CREATE TABLE sealed_locator_segments (
    first_sequence INTEGER PRIMARY KEY CHECK(first_sequence > 0),
    last_sequence INTEGER NOT NULL CHECK(last_sequence >= first_sequence),
    level INTEGER NOT NULL CHECK(level >= 0),
    digest BLOB NOT NULL CHECK(length(digest)=32),
    payload BLOB NOT NULL
) WITHOUT ROWID"""

MAX_SEGMENTS = 32
MAX_PACKED_BYTES = 160_262_170


def load_segments(db: sqlite3.Connection, through: int) -> SegmentedLocator:
    """Admit the complete, bounded segment directory inside a pinned snapshot."""
    if not db.in_transaction or type(through) is not int or through < 0:
        raise ValueError("segmented locator admission requires a transaction and prefix")
    rows = db.execute(
        "SELECT first_sequence,last_sequence,level,digest,payload "
        "FROM sealed_locator_segments ORDER BY first_sequence LIMIT ?",
        (MAX_SEGMENTS + 1,),
    ).fetchall()
    if len(rows) > MAX_SEGMENTS:
        raise ValueError("segmented locator directory exceeds its bound")
    segments: list[LocatorSegment] = []
    total_bytes = 0
    fingerprint_widths: set[int] = set()
    for first, last, level, digest, payload in rows:
        if (
            type(first) is not int or type(last) is not int or type(level) is not int
            or type(digest) is not bytes or len(digest) != 32
            or type(payload) is not bytes
        ):
            raise ValueError("invalid persisted locator segment fields")
        total_bytes += len(payload)
        if total_bytes > MAX_PACKED_BYTES:
            raise ValueError("segmented locator payload exceeds its byte bound")
        try:
            segment = LocatorSegment(first, last, level, PackedLocator.open(payload))
        except (TypeError, ValueError) as exc:
            raise ValueError("invalid packed locator segment") from exc
        if segment.digest() != digest:
            raise ValueError("locator segment digest differs")
        fingerprint_widths.add(segment.packed.fingerprint_bytes)
        segments.append(segment)
    if len(fingerprint_widths) > 1:
        raise ValueError("segmented locator mixes fingerprint widths")
    # Empty schema-13 candidates start with the compact V2 encoding. Existing
    # V1 snapshots retain their 64-bit width across future appends.
    fingerprint_bytes = next(iter(fingerprint_widths), 4)
    try:
        snapshot = SegmentedLocator(tuple(segments), fingerprint_bytes)
    except ValueError as exc:
        raise ValueError("invalid segmented locator directory") from exc
    if snapshot.through != through or (through == 0 and segments):
        raise ValueError("segmented locator does not cover the sealed prefix")
    return snapshot


def persist_segments(
    db: sqlite3.Connection,
    previous: SegmentedLocator,
    updated: SegmentedLocator,
) -> None:
    """Publish only changed binary-carry segments in the caller's transaction."""
    if not db.in_transaction:
        raise ValueError("segmented locator publication requires a transaction")
    if len(updated.segments) > MAX_SEGMENTS or updated.bytes > MAX_PACKED_BYTES:
        raise ValueError("segmented locator exceeds its storage bound")
    old = {
        segment.first: (
            segment.last, segment.level, segment.digest(), segment.packed.data,
        )
        for segment in previous.segments
    }
    new = {
        segment.first: (
            segment.last, segment.level, segment.digest(), segment.packed.data,
        )
        for segment in updated.segments
    }
    changed = {first for first in old.keys() & new.keys() if old[first] != new[first]}
    removed = (old.keys() - new.keys()) | changed
    if removed:
        db.executemany(
            "DELETE FROM sealed_locator_segments WHERE first_sequence=?",
            ((first,) for first in sorted(removed)),
        )
    additions = [
        (first, *value) for first, value in new.items() if first not in old or first in changed
    ]
    if additions:
        db.executemany(
            "INSERT INTO sealed_locator_segments "
            "(first_sequence,last_sequence,level,digest,payload) VALUES (?,?,?,?,?)",
            additions,
        )
