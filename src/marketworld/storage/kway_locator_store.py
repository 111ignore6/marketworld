"""Transactional persistence for the isolated schema-14 k-way locator."""

from __future__ import annotations

import sqlite3

from marketworld.storage.packed_locator import PackedLocator
from marketworld.storage.segmented_locator import KWaySegmentedLocator, LocatorSegment

CONFIG_DDL = """CREATE TABLE sealed_locator_kway_config (
    slot INTEGER PRIMARY KEY CHECK(slot=0),
    fanout INTEGER NOT NULL CHECK(fanout IN (4,8,16))
) WITHOUT ROWID"""

SEGMENTS_DDL = """CREATE TABLE sealed_locator_kway_segments (
    first_sequence INTEGER PRIMARY KEY CHECK(first_sequence > 0),
    last_sequence INTEGER NOT NULL CHECK(last_sequence >= first_sequence),
    level INTEGER NOT NULL CHECK(level >= 0),
    digest BLOB NOT NULL CHECK(length(digest)=32),
    payload BLOB NOT NULL
) WITHOUT ROWID"""

MAX_SEGMENTS = 64
MAX_PACKED_BYTES = 160_262_170


def initialize_kway_locator(db: sqlite3.Connection, fanout: int) -> None:
    if not db.in_transaction:
        raise ValueError("k-way locator initialization requires a transaction")
    if type(fanout) is not int or fanout not in (4, 8, 16):
        raise ValueError("unsupported locator compaction fanout")
    db.execute(CONFIG_DDL)
    db.execute(SEGMENTS_DDL)
    db.execute("INSERT INTO sealed_locator_kway_config VALUES (0,?)", (fanout,))


def load_kway_locator(db: sqlite3.Connection, through: int) -> KWaySegmentedLocator:
    if not db.in_transaction or type(through) is not int or through < 0:
        raise ValueError("k-way locator admission requires a transaction and prefix")
    objects = {
        tuple(row) for row in db.execute(
            "SELECT name,type FROM sqlite_master WHERE name IN "
            "('sealed_locator_kway_config','sealed_locator_kway_segments')",
        )
    }
    if set(objects) != {
        ("sealed_locator_kway_config", "table"),
        ("sealed_locator_kway_segments", "table"),
    }:
        raise ValueError("k-way locator objects must be physical tables")
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('view','trigger') "
        "AND tbl_name IN ('sealed_locator_kway_config','sealed_locator_kway_segments') LIMIT 1",
    ).fetchone() is not None:
        raise ValueError("k-way locator cannot use views or triggers")
    config = db.execute(
        "SELECT slot,fanout FROM sealed_locator_kway_config LIMIT 2",
    ).fetchall()
    if (
        len(config) != 1 or type(config[0][0]) is not int or config[0][0] != 0
        or type(config[0][1]) is not int or config[0][1] not in (4, 8, 16)
    ):
        raise ValueError("invalid k-way locator configuration")
    fanout = config[0][1]
    rows = db.execute(
        "SELECT first_sequence,last_sequence,level,digest,payload "
        "FROM sealed_locator_kway_segments ORDER BY first_sequence LIMIT ?",
        (MAX_SEGMENTS + 1,),
    ).fetchall()
    if len(rows) > MAX_SEGMENTS:
        raise ValueError("k-way locator directory exceeds its bound")
    segments: list[LocatorSegment] = []
    total_bytes = 0
    fingerprint_widths: set[int] = set()
    for first, last, level, digest, payload in rows:
        if (
            type(first) is not int or type(last) is not int or type(level) is not int
            or type(digest) is not bytes or len(digest) != 32
            or type(payload) is not bytes
        ):
            raise ValueError("invalid persisted k-way segment fields")
        total_bytes += len(payload)
        if total_bytes > MAX_PACKED_BYTES:
            raise ValueError("k-way locator payload exceeds its byte bound")
        try:
            segment = LocatorSegment(first, last, level, PackedLocator.open(payload))
        except (TypeError, ValueError) as exc:
            raise ValueError("invalid packed k-way locator segment") from exc
        if segment.digest() != digest:
            raise ValueError("k-way locator segment digest differs")
        fingerprint_widths.add(segment.packed.fingerprint_bytes)
        segments.append(segment)
    if len(fingerprint_widths) > 1:
        raise ValueError("k-way locator mixes fingerprint widths")
    fingerprint_bytes = next(iter(fingerprint_widths), 4)
    try:
        snapshot = KWaySegmentedLocator(tuple(segments), fingerprint_bytes, fanout)
    except ValueError as exc:
        raise ValueError("invalid k-way locator directory") from exc
    if snapshot.through != through or (through == 0 and segments):
        raise ValueError("k-way locator does not cover the sealed prefix")
    return snapshot


def persist_kway_locator(
    db: sqlite3.Connection,
    previous: KWaySegmentedLocator,
    updated: KWaySegmentedLocator,
) -> None:
    if not db.in_transaction:
        raise ValueError("k-way locator publication requires a transaction")
    if previous.fanout != updated.fanout:
        raise ValueError("k-way locator fanout cannot change after initialization")
    if previous.fingerprint_bytes != updated.fingerprint_bytes:
        raise ValueError("k-way locator fingerprint width cannot change after initialization")
    if len(updated.segments) > MAX_SEGMENTS or updated.bytes > MAX_PACKED_BYTES:
        raise ValueError("k-way locator exceeds its storage bound")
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
            "DELETE FROM sealed_locator_kway_segments WHERE first_sequence=?",
            ((first,) for first in sorted(removed)),
        )
    additions = [
        (first, *value) for first, value in new.items() if first not in old or first in changed
    ]
    if additions:
        db.executemany(
            "INSERT INTO sealed_locator_kway_segments "
            "(first_sequence,last_sequence,level,digest,payload) VALUES (?,?,?,?,?)",
            additions,
        )
