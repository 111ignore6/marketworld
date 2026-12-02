"""Authenticated derived locator snapshots in a dedicated SQLite sidecar."""

from __future__ import annotations

import hmac
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from marketworld.storage.packed_locator import PackedLocator
from marketworld.storage.segmented_locator import LocatorSegment, SegmentedLocator

_APP_ID = 0x4D574C31
_MAX_BYTES = 170_000_000


def _binding(run_id: str, anchor: bytes, key: bytes) -> tuple[bytes, bytes]:
    if (
        type(run_id) is not str or not run_id or len(run_id.encode("utf-8")) > 4096
        or type(anchor) is not bytes or not 1 <= len(anchor) <= 65536
        or type(key) is not bytes or len(key) < 32
    ):
        raise ValueError("invalid locator snapshot binding")
    return run_id.encode("utf-8"), sha256(anchor).digest()


def snapshot_tag(snapshot: SegmentedLocator, *, run_id: str, anchor: bytes, key: bytes) -> bytes:
    """Bind complete segment contents to a caller-held anchor, not proof of completeness."""
    run, anchor_hash = _binding(run_id, anchor, key)
    mac = hmac.new(key, b"marketworld-locator-snapshot-v1\0", sha256)
    mac.update(len(run).to_bytes(4, "big") + run + anchor_hash)
    mac.update(snapshot.through.to_bytes(8, "big"))
    mac.update(len(snapshot.segments).to_bytes(4, "big"))
    for segment in snapshot.segments:
        mac.update(segment.digest())
    return mac.digest()


def _check_schema(db: sqlite3.Connection, *, initialize: bool) -> None:
    app = db.execute("PRAGMA application_id").fetchone()[0]
    objects = set(db.execute(
        "SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"
    ))
    if initialize and app == 0 and not objects:
        db.execute(f"PRAGMA application_id={_APP_ID}")
        db.execute(
            "CREATE TABLE state(id INTEGER PRIMARY KEY CHECK(id=1),run TEXT NOT NULL,"
            "through INTEGER NOT NULL,anchor_hash BLOB NOT NULL,tag BLOB NOT NULL)"
        )
        db.execute(
            "CREATE TABLE segments(first INTEGER PRIMARY KEY,last INTEGER NOT NULL,"
            "level INTEGER NOT NULL,digest BLOB NOT NULL,packed BLOB NOT NULL)"
        )
        return
    if app != _APP_ID or objects != {("table", "state"), ("table", "segments")}:
        raise ValueError("not a dedicated locator snapshot database")


def _bounded(db: sqlite3.Connection) -> None:
    count, size = db.execute(
        "SELECT COUNT(*),COALESCE(SUM(length(packed)),0) FROM segments"
    ).fetchone()
    if not 0 <= count <= 32 or not 0 <= size <= _MAX_BYTES:
        raise ValueError("locator snapshot exceeds admission budget")


def publish_snapshot(
    path: Path, snapshot: SegmentedLocator, *, run_id: str, anchor: bytes,
    key: bytes, expected: bytes | None,
) -> bytes:
    """CAS publication. Caller must certify new rows and hold expected tag externally."""
    _, anchor_hash = _binding(run_id, anchor, key)
    tag = snapshot_tag(snapshot, run_id=run_id, anchor=anchor, key=key)
    wanted = {s.first: (s.last, s.level, s.digest(), s.packed.data) for s in snapshot.segments}
    if expected is not None and (type(expected) is not bytes or len(expected) != 32):
        raise ValueError("invalid prior snapshot tag")
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        if db.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
            raise ValueError("locator snapshot requires DELETE journal")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        try:
            _check_schema(db, initialize=True)
            _bounded(db)
            state = db.execute(
                "SELECT run,through,anchor_hash,tag FROM state WHERE id=1"
            ).fetchone()
            current = state[3] if state is not None else None
            if current != tag and current != expected:
                raise ValueError("stale locator snapshot expectation")
            if state is None and db.execute("SELECT 1 FROM segments LIMIT 1").fetchone():
                raise ValueError("unpublished locator segments")
            if state is not None and (state[0] != run_id or state[1] > snapshot.through):
                raise ValueError("locator snapshot rollback or identity change")
            if state is not None and state[1] == snapshot.through and current != tag:
                raise ValueError("cannot replace a published locator range")
            if current == tag and state != (run_id, snapshot.through, anchor_hash, tag):
                raise ValueError("published locator binding differs")
            existing = set()
            for first, last, level, digest, packed in db.execute(
                "SELECT first,last,level,digest,packed FROM segments ORDER BY first"
            ):
                value = wanted.get(first)
                if value == (last, level, digest, packed):
                    existing.add(first)
                elif current == tag or (value is not None and value[:3] == (last, level, digest)):
                    raise ValueError("published locator segment differs")
            if current == tag and existing != wanted.keys():
                raise ValueError("published locator segments missing")
            if current != tag:
                for (first,) in db.execute("SELECT first FROM segments").fetchall():
                    if first not in existing:
                        db.execute("DELETE FROM segments WHERE first=?", (first,))
                db.executemany(
                    "INSERT INTO segments VALUES (?,?,?,?,?)",
                    ((first, *value) for first, value in wanted.items() if first not in existing),
                )
                db.execute(
                    "INSERT OR REPLACE INTO state VALUES (1,?,?,?,?)",
                    (run_id, snapshot.through, anchor_hash, tag),
                )
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return tag


def load_snapshot(
    path: Path, *, run_id: str, anchor: bytes, key: bytes, expected: bytes,
) -> SegmentedLocator:
    """Authenticate a pinned sidecar snapshot against a caller-held exact tag."""
    _, anchor_hash = _binding(run_id, anchor, key)
    if type(expected) is not bytes or len(expected) != 32:
        raise ValueError("invalid expected locator tag")
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        _check_schema(db, initialize=False)
        _bounded(db)
        state = db.execute("SELECT run,through,anchor_hash,tag FROM state WHERE id=1").fetchone()
        if state is None or state[0] != run_id or state[2:] != (anchor_hash, expected):
            raise ValueError("locator snapshot binding differs")
        segments = []
        for first, last, level, digest, packed in db.execute(
            "SELECT first,last,level,digest,packed FROM segments ORDER BY first"
        ):
            if (
                type(first) is not int or type(last) is not int or type(level) is not int
                or not 1 <= first <= last < 2**63 or not 0 <= level <= 31
            ):
                raise ValueError("invalid persisted locator segment bounds")
            segment = LocatorSegment(first, last, level, PackedLocator.open(packed))
            if segment.digest() != digest:
                raise ValueError("locator segment digest differs")
            segments.append(segment)
        snapshot = SegmentedLocator(tuple(segments))
        if snapshot.through != state[1] or not hmac.compare_digest(
            snapshot_tag(snapshot, run_id=run_id, anchor=anchor, key=key), expected
        ):
            raise ValueError("locator snapshot authentication failed")
        return snapshot
