"""Transactional shadow catalog for sealed history ranges.

The catalog is a disposable candidate outside the authoritative V8 database.
Publication is atomic within this catalog; no cross-file atomicity is claimed.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from marketworld.storage.archive import _destination, _publish
from marketworld.storage.sealed_range import (
    RangeBlock,
    SealError,
    build_range,
    decode_range,
    verify_range_source,
)

SCHEMA = """
CREATE TABLE catalog (
    run_id TEXT PRIMARY KEY,
    last_sequence INTEGER NOT NULL CHECK(last_sequence >= 0),
    head_hash BLOB
) WITHOUT ROWID;
CREATE TABLE blocks (
    run_id TEXT NOT NULL REFERENCES catalog(run_id),
    first_sequence INTEGER NOT NULL,
    last_sequence INTEGER NOT NULL CHECK(last_sequence >= first_sequence),
    version INTEGER NOT NULL,
    previous_hash BLOB,
    head_hash BLOB NOT NULL,
    codec TEXT NOT NULL,
    timeline_count INTEGER NOT NULL,
    trade_count INTEGER NOT NULL,
    timeline_raw_bytes INTEGER NOT NULL,
    trades_raw_bytes INTEGER NOT NULL,
    timeline BLOB NOT NULL,
    trades BLOB NOT NULL,
    digest BLOB NOT NULL,
    PRIMARY KEY(run_id, first_sequence)
) WITHOUT ROWID;
PRAGMA user_version=1;
"""

FIELDS = (
    "version, run_id, first_sequence, last_sequence, previous_hash, head_hash, "
    "codec, timeline_count, trade_count, timeline_raw_bytes, trades_raw_bytes, "
    "timeline, trades, digest"
)


@contextmanager
def _transaction(db: sqlite3.Connection) -> Iterator[None]:
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize_catalog(path: Path) -> None:
    """Create an explicitly new scratch database; never open an existing source."""
    path = path.absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb"):
        pass
    with closing(sqlite3.connect(path)) as db:
        db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA + "\nCOMMIT;")


def _catalog_schema(db: sqlite3.Connection) -> None:
    tables = {
        row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    if db.execute("PRAGMA user_version").fetchone()[0] != 1 or tables != {
        "catalog", "blocks",
    }:
        raise SealError("not a sealed-range shadow catalog")


def append_block(db: sqlite3.Connection, block: RangeBlock) -> None:
    """Publish one already verified contiguous block in an atomic catalog transaction."""
    _catalog_schema(db)
    decode_range(block)
    with _transaction(db):
        db.execute(
            "INSERT OR IGNORE INTO catalog(run_id,last_sequence,head_hash) VALUES (?,0,NULL)",
            (block.run_id,),
        )
        head = db.execute(
            "SELECT last_sequence,head_hash FROM catalog WHERE run_id=?",
            (block.run_id,),
        ).fetchone()
        if head is None or head[0] + 1 != block.first_sequence or head[1] != block.previous_hash:
            raise SealError("sealed range is not the next contiguous prefix")
        db.execute(
            f"INSERT INTO blocks ({FIELDS}) VALUES ({','.join('?' for _ in range(14))})",
            (
                block.version, block.run_id, block.first_sequence, block.last_sequence,
                block.previous_hash, block.head_hash, block.codec, block.timeline_count,
                block.trade_count, block.timeline_raw_bytes, block.trades_raw_bytes,
                block.timeline, block.trades, block.digest,
            ),
        )
        changed = db.execute(
            "UPDATE catalog SET last_sequence=?,head_hash=? "
            "WHERE run_id=? AND last_sequence=? AND head_hash IS ?",
            (block.last_sequence, block.head_hash, block.run_id, head[0], head[1]),
        )
        if changed.rowcount != 1:
            raise SealError("sealed prefix head changed during publication")


def verify_catalog(
    source: sqlite3.Connection, catalog: sqlite3.Connection, run_id: str,
) -> int:
    """Verify every published block against one authoritative source snapshot."""
    if not source.in_transaction or not catalog.in_transaction:
        raise SealError("both verification snapshots must be in transactions")
    _catalog_schema(catalog)
    if source.execute("PRAGMA user_version").fetchone()[0] != 8:
        raise SealError("verification requires authoritative schema v8")
    head = catalog.execute(
        "SELECT last_sequence,head_hash FROM catalog WHERE run_id=?", (run_id,),
    ).fetchone()
    if head is None:
        raise SealError("unknown sealed run")
    last = 0
    previous = None
    for row in catalog.execute(
        f"SELECT {FIELDS} FROM blocks WHERE run_id=? ORDER BY first_sequence", (run_id,),
    ):
        block = RangeBlock(*row)
        if block.first_sequence != last + 1 or block.previous_hash != previous:
            raise SealError("catalog range gap or overlap")
        verify_range_source(source, block)
        last, previous = block.last_sequence, block.head_hash
    if (last, previous) != tuple(head):
        raise SealError("catalog head does not match blocks")
    return last


def _build_staged_shadow(
    source_path: Path,
    catalog_path: Path,
    run_id: str,
    *,
    through_sequence: int,
    block_rows: int = 1024,
    codec: str = "deflate",
) -> dict[str, int | str | bool]:
    """Build an immutable candidate prefix from an offline/read-only V8 snapshot."""
    if type(through_sequence) is not int or through_sequence < 1:
        raise ValueError("through_sequence must be positive")
    if type(block_rows) is not int or not 1 <= block_rows <= 16384:
        raise ValueError("invalid block_rows")
    source_path = source_path.resolve(strict=True)
    # Exclusive destination creation means source files cannot be overwritten.
    initialize_catalog(catalog_path)
    with (
        closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source,
        closing(sqlite3.connect(catalog_path, isolation_level=None)) as catalog,
    ):
        catalog.execute("PRAGMA foreign_keys=ON")
        source.execute("BEGIN")
        head = source.execute(
            "SELECT head_sequence FROM runs WHERE run_id=?", (run_id,),
        ).fetchone()
        if head is None or through_sequence > head[0]:
            raise SealError("requested prefix exceeds committed source head")
        count = 0
        payload_bytes = 0
        first = 1
        while first <= through_sequence:
            last = min(first + block_rows - 1, through_sequence)
            block = build_range(source, run_id, first, last, codec=codec)
            append_block(catalog, block)
            count += 1
            payload_bytes += len(block.timeline) + len(block.trades)
            first = last + 1
        catalog.execute("BEGIN")
        if verify_catalog(source, catalog, run_id) != through_sequence:
            raise SealError("incomplete shadow prefix")
        catalog.rollback()
        source.rollback()
    return {
        "run_id": run_id,
        "through_sequence": through_sequence,
        "blocks": count,
        "compressed_payload_bytes": payload_bytes,
        "catalog_database_bytes": catalog_path.stat().st_size,
        "verified": True,
        "source_rows_retained": True,
    }


def build_shadow(
    source_path: Path,
    catalog_path: Path,
    run_id: str,
    *,
    through_sequence: int,
    block_rows: int = 1024,
    codec: str = "deflate",
) -> dict[str, int | str | bool]:
    """Publish a new verified shadow file, leaving no public partial catalog on failure."""
    catalog_path = _destination(catalog_path)
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(catalog_path) + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise FileExistsError(f"refusing existing SQLite sidecar {sidecar}")
    with TemporaryDirectory(prefix=".mw-seal-", dir=catalog_path.parent) as directory:
        staged = Path(directory) / "shadow.sqlite3"
        result = _build_staged_shadow(
            source_path, staged, run_id, through_sequence=through_sequence,
            block_rows=block_rows, codec=codec,
        )
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = Path(str(catalog_path) + suffix)
            if sidecar.exists() or sidecar.is_symlink():
                raise FileExistsError(f"refusing existing SQLite sidecar {sidecar}")
        _publish(staged, catalog_path)
    return result
