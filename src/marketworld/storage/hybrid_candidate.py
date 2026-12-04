"""Offline V9 hybrid candidate with real removal of duplicated candidate rows.

Never migrate a user's V8 source in place. Only publish a new, verified file.
The production SQLiteStore/RunManager does not open this candidate.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import astuple
from itertools import zip_longest
from pathlib import Path
from tempfile import TemporaryDirectory

from marketworld.storage import action_locator
from marketworld.storage.archive import _destination, _publish, _verify_database
from marketworld.storage.archive_next import (
    INSERT_BATCH_BYTES,
    INSERT_BATCH_ROWS,
    _check_schema,
    _logical_summary,
)
from marketworld.storage.event_blocks import Row, row_input_bytes
from marketworld.storage.evidence_reader import (
    LOCATOR_BATCH_ROWS,
    READABLE_VERSIONS,
    VERSION,
    EvidenceReader,
)
from marketworld.storage.sealed_catalog import FIELDS
from marketworld.storage.sealed_range import (
    TIMELINE_SPEC,
    TRADE_SPEC,
    SealError,
    _select_range,
    build_range,
)
from marketworld.storage.wire_schema import TableSpec

DDL = (
    """CREATE TABLE sealed_prefix (
        run_id TEXT PRIMARY KEY REFERENCES runs(run_id) ON DELETE CASCADE,
        last_sequence INTEGER NOT NULL CHECK(last_sequence > 0),
        head_hash BLOB NOT NULL
    ) WITHOUT ROWID""",
    """CREATE TABLE sealed_blocks (
        run_id TEXT NOT NULL REFERENCES sealed_prefix(run_id) ON DELETE CASCADE,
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
    ) WITHOUT ROWID""",
    """CREATE TABLE sealed_actions (
        run_id TEXT NOT NULL REFERENCES sealed_prefix(run_id) ON DELETE CASCADE,
        participant_id TEXT NOT NULL,
        action_id TEXT NOT NULL,
        sequence INTEGER NOT NULL CHECK(sequence > 0),
        PRIMARY KEY(run_id, participant_id, action_id)
    ) WITHOUT ROWID""",
)


def _seal(db: sqlite3.Connection, run_id: str, through: int,
          block_rows: int, codec: str, *, compact: bool = False) -> int:
    """One candidate transaction: publish blocks, locators and remove duplicate rows."""
    db.execute("BEGIN IMMEDIATE")
    try:
        _check_schema(db)
        head = db.execute(
            "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (run_id,),
        ).fetchone()
        if head is None or not 1 <= through <= head[0]:
            raise SealError("requested prefix exceeds committed source head")
        anchor = db.execute(
            "SELECT event_hash FROM timeline WHERE run_id=? AND sequence=?", (run_id, through),
        ).fetchone()
        if anchor is None:
            raise SealError("missing seal boundary")
        for statement in DDL[:2]:
            db.execute(statement)
        if compact:
            from marketworld.storage.compact_locator import DDL as FINGERPRINT_DDL

            db.execute(FINGERPRINT_DDL)
        else:
            db.execute(DDL[2])
        db.execute("INSERT INTO sealed_prefix VALUES (?,?,?)", (run_id, through, anchor[0]))
        count = 0
        for first in range(1, through + 1, block_rows):
            block = build_range(
                db, run_id, first, min(first + block_rows - 1, through), codec=codec,
            )
            db.execute(
                f"INSERT INTO sealed_blocks ({FIELDS}) VALUES ({','.join('?' for _ in range(14))})",
                astuple(block),
            )
            count += 1
        # Preserve exact original key equality/collation, including rejected actions.
        if compact:
            keys = db.execute(
                "SELECT run_id,participant_id,action_id,sequence FROM timeline "
                "WHERE run_id=? AND sequence<=? "
                "AND participant_id IS NOT NULL AND action_id IS NOT NULL",
                (run_id, through),
            )
            db.executemany(
                "INSERT INTO sealed_action_fingerprints VALUES (?,?,?)",
                ((rid, action_locator.action_fingerprint(pid, aid), seq)
                 for rid, pid, aid, seq in keys),
            )
        else:
            db.execute(
                "INSERT INTO sealed_actions SELECT run_id,participant_id,action_id,sequence "
                "FROM timeline WHERE run_id=? AND sequence<=? "
                "AND participant_id IS NOT NULL AND action_id IS NOT NULL",
                (run_id, through),
            )
        # V8 action_trades references timeline ON DELETE CASCADE. Delete only in
        # the isolated copy after all blocks and locators have been written.
        removed = db.execute(
            "DELETE FROM timeline WHERE run_id=? AND sequence<=?", (run_id, through),
        )
        if removed.rowcount != through:
            raise SealError("unexpected removed timeline row count")
        if db.execute(
            "SELECT 1 FROM action_trades WHERE run_id=? AND sequence<=?", (run_id, through),
        ).fetchone() is not None:
            raise SealError("sealed trade rows were not removed")
        current = db.execute(
            "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (run_id,),
        ).fetchone()
        if current != head:
            raise SealError("sealing changed committed run head")
        version = action_locator.FINGERPRINT_VERSION if compact else 9
        db.execute(f"PRAGMA user_version={version}")
        db.commit()
        return count
    except BaseException:
        db.rollback()
        raise


def _verify(
    source: sqlite3.Connection, candidate: sqlite3.Connection, run_id: str,
    *, within_transaction: bool = False,
) -> int:
    """Compare full raw timeline/trades and the sealed action locator to V8."""
    if within_transaction:
        if not candidate.in_transaction:
            raise SealError("verification requires active candidate transaction")
    else:
        candidate.execute("BEGIN")
    try:
        reader = EvidenceReader(candidate, run_id)
        reader.verify_range_catalog()
        source_head = source.execute(
            "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (run_id,),
        ).fetchone()
        if source_head != (reader.head, reader.head_hash):
            raise SealError("hybrid committed head differs from source")
        if candidate.execute(
            "SELECT 1 FROM timeline WHERE run_id=? AND sequence<=?",
            (run_id, reader.prefix),
        ).fetchone() is not None:
            raise SealError("duplicate hot records inside sealed prefix")
        original_events = _select_range(source, TIMELINE_SPEC, run_id, 1, reader.head)
        original_fills = iter(_select_range(source, TRADE_SPEC, run_id, 1, reader.head))

        def exact(left: object, right: Row) -> bool:
            return (
                isinstance(left, tuple) and left == right
                and tuple(map(type, left)) == tuple(map(type, right))
            )

        for left, merged in zip_longest(original_events, reader.events()):
            if merged is None or not exact(left, merged[0]):
                raise SealError("hybrid timeline differs from source")
            for fill in merged[1]:
                if not exact(next(original_fills, None), fill):
                    raise SealError("hybrid fills differ from source")
        if next(original_fills, None) is not None:
            raise SealError("hybrid fills missing from candidate")
        expected = source.execute(
            "SELECT participant_id,action_id,sequence FROM timeline WHERE run_id=? "
            "AND sequence<=? AND participant_id IS NOT NULL AND action_id IS NOT NULL "
            "ORDER BY participant_id,action_id", (run_id, reader.prefix),
        )
        count = 0
        if reader.version == VERSION:
            actual = candidate.execute(
                "SELECT participant_id,action_id,sequence FROM sealed_actions WHERE run_id=? "
                "ORDER BY participant_id,action_id", (run_id,),
            )
            for left, right in zip_longest(expected, actual):
                if left is None or right is None or left != right:
                    raise SealError("hybrid action locator differs from source")
                count += 1
        else:
            keys: list[tuple[str, str, int]] = []
            for pid, aid, sequence in expected:
                keys.append((pid, aid, sequence))
                count += 1
                if len(keys) == LOCATOR_BATCH_ROWS:
                    if not reader.verify_locator_batch(keys, sealed=True):
                        raise SealError("compact action locator differs from source")
                    keys.clear()
            if not reader.verify_locator_batch(keys, sealed=True):
                raise SealError("compact action locator differs from source")
            if reader.locator_count() != count:
                raise SealError("compact action locator cardinality differs from source")
            reader.verify_locator_collisions()
        if candidate.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise SealError("candidate foreign key violation")
        if candidate.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise SealError("candidate integrity violation")
        return count
    finally:
        if not within_transaction:
            candidate.rollback()


def build_hybrid(
    source_path: Path, output: Path, run_id: str, *, through_sequence: int,
    block_rows: int = 1024, codec: str = "deflate",
) -> dict[str, int | str | bool]:
    """Create a fenced, compacted candidate from one consistent offline snapshot."""
    if (
        type(through_sequence) is not int or through_sequence < 1
        or type(block_rows) is not int or not 1 <= block_rows <= 16384
    ):
        raise ValueError("invalid hybrid range")
    source_path = source_path.resolve(strict=True)
    output = _destination(output)
    for suffix in ("-wal", "-shm", "-journal"):
        if Path(str(output) + suffix).exists() or Path(str(output) + suffix).is_symlink():
            raise FileExistsError("existing output sidecar")
    with TemporaryDirectory(prefix=".mw-hybrid-", dir=output.parent) as directory:
        staged = Path(directory) / "candidate.sqlite3"
        with (
            closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(staged, isolation_level=None)) as candidate,
        ):
            source.execute("BEGIN")
            _check_schema(source)
            source.backup(candidate)
            candidate.execute("PRAGMA journal_mode=DELETE")
            candidate.execute("PRAGMA foreign_keys=ON")
            before = staged.stat().st_size
            blocks = _seal(candidate, run_id, through_sequence, block_rows, codec)
            # Physical compaction is offline and can require a second DB-sized
            # temporary file. It is not part of a live sealing transaction.
            candidate.execute("VACUUM")
            locators = _verify(source, candidate, run_id)
            after = staged.stat().st_size
            source.rollback()
        for suffix in ("-wal", "-shm", "-journal"):
            if Path(str(output) + suffix).exists() or Path(str(output) + suffix).is_symlink():
                raise FileExistsError("existing output sidecar")
        _publish(staged, output)
    return {
        "run_id": run_id, "sealed_through": through_sequence, "blocks": blocks,
        "action_locators": locators, "removed_candidate_timeline_rows": through_sequence,
        "source_snapshot_bytes": before, "candidate_database_bytes": after,
        "candidate_bytes_saved": before - after, "exact_raw_evidence_match": True,
        "source_retained": True, "production_compatible": False,
    }


def _insert_sql(spec: TableSpec) -> str:
    table, columns, _ = spec
    names = ", ".join(name for name, _ in columns)
    slots = ", ".join("?" for _ in columns)
    return f"INSERT INTO {table} ({names}) VALUES ({slots})"


def _restore_events(target: sqlite3.Connection, reader: EvidenceReader) -> None:
    """Restore event/fill batches in FK-safe order without a second block scan."""
    if not target.in_transaction:
        raise SealError("event restore requires an active target transaction")
    timeline_sql = _insert_sql(TIMELINE_SPEC)
    trade_sql = _insert_sql(TRADE_SPEC)
    events: list[Row] = []
    trades: list[Row] = []
    buffered_bytes = 0

    def flush() -> None:
        nonlocal buffered_bytes
        if events:
            target.executemany(timeline_sql, events)
        if trades:
            target.executemany(trade_sql, trades)
        events.clear()
        trades.clear()
        buffered_bytes = 0

    for event, fills in reader.events():
        size = row_input_bytes(event) + sum(map(row_input_bytes, fills))
        count = 1 + len(fills)
        if (
            len(events) + len(trades) + count > INSERT_BATCH_ROWS
            or buffered_bytes + size > INSERT_BATCH_BYTES
        ):
            flush()
        # An individual large action already exists in the authoritative input.
        # Do not duplicate its fill collection into the batch or split its event.
        if count > INSERT_BATCH_ROWS or size > INSERT_BATCH_BYTES:
            target.execute(timeline_sql, event)
            target.executemany(trade_sql, fills)
            continue
        events.append(event)
        trades.extend(fills)
        buffered_bytes += size
    flush()


def rehydrate_hybrid(source_path: Path, output: Path) -> dict[str, object]:
    """Rebuild a new V8 DB from V9 evidence, then run the original recovery engine.

    This offline bridge proves reversibility; it is not an online hybrid replay path.
    """
    source_path = source_path.resolve(strict=True)
    output = _destination(output)
    suffixes = ("-wal", "-shm", "-journal")
    for suffix in suffixes:
        sidecar = Path(str(output) + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise FileExistsError("existing output sidecar")
    with TemporaryDirectory(prefix=".mw-rehydrate-", dir=output.parent) as directory:
        staged = Path(directory) / "restored.sqlite3"
        with (
            closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(staged, isolation_level=None)) as target,
        ):
            source.execute("BEGIN")
            version = int(source.execute("PRAGMA user_version").fetchone()[0])
            if version not in READABLE_VERSIONS:
                raise SealError(
                    "rehydration requires an isolated supported hybrid schema"
                )
            if source.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise SealError("hybrid source foreign key violation")
            if source.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise SealError("hybrid source integrity violation")
            run_ids = [
                row[0] for row in source.execute("SELECT run_id FROM sealed_prefix ORDER BY run_id")
            ]
            if not run_ids:
                raise SealError("hybrid source has no sealed prefix")
            source.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
            target.execute("PRAGMA foreign_keys=ON")
            target.execute("BEGIN IMMEDIATE")
            try:
                for run_id in run_ids:
                    reader = EvidenceReader(source, run_id)
                    if source.execute(
                        "SELECT 1 FROM timeline WHERE run_id=? AND sequence<=?",
                        (run_id, reader.prefix),
                    ).fetchone() is not None:
                        raise SealError("duplicate hot records inside sealed prefix")
                    target.execute("DELETE FROM timeline WHERE run_id=?", (run_id,))
                    target.execute(
                        "UPDATE runs SET head_sequence=0,head_hash=NULL WHERE run_id=?",
                        (run_id,),
                    )
                    _restore_events(target, reader)
                    actual = target.execute(
                        "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (run_id,),
                    ).fetchone()
                    if actual != (reader.head, reader.head_hash):
                        raise SealError("rehydration changed original timeline head")
                if version == action_locator.SINGLE_RUN_FINGERPRINT_VERSION:
                    target.execute("DROP VIEW sealed_action_fingerprints")
                    target.execute("DROP TABLE sealed_action_fingerprint_rows")
                elif version == action_locator.PACKED_SINGLE_RUN_FINGERPRINT_VERSION:
                    target.execute("DROP TABLE sealed_locator_pack")
                elif version == action_locator.SEGMENTED_SINGLE_RUN_VERSION:
                    target.execute("DROP TABLE sealed_locator_segments")
                elif version == action_locator.K_WAY_SINGLE_RUN_VERSION:
                    target.execute("DROP TABLE sealed_locator_kway_segments")
                    target.execute("DROP TABLE sealed_locator_kway_config")
                elif version == action_locator.RUN_SLOT_LOCATOR_VERSION:
                    target.execute("DROP TABLE sealed_action_fingerprint_rows")
                    target.execute("DROP TABLE sealed_action_fingerprint_runs")
                elif version == action_locator.SINGLE_RUN_ROW_LOCATOR_VERSION:
                    target.execute("DROP TABLE sealed_action_fingerprint_single")
                else:
                    locator = "sealed_actions" if version == VERSION else (
                        "sealed_action_fingerprints"
                    )
                    target.execute(f"DROP TABLE {locator}")
                for table in ("sealed_blocks", "sealed_prefix"):
                    target.execute(f"DROP TABLE {table}")
                target.execute("PRAGMA user_version=8")
                _check_schema(target)
                target.commit()
            except BaseException:
                target.rollback()
                raise
            original = _logical_summary(target)
            source.rollback()
        runs = _verify_database(staged)
        with closing(sqlite3.connect(staged.as_uri() + "?mode=ro", uri=True)) as verified:
            if _logical_summary(verified) != original:
                raise SealError("semantic recovery changed reconstructed evidence")
        for suffix in suffixes:
            sidecar = Path(str(output) + suffix)
            if sidecar.exists() or sidecar.is_symlink():
                raise FileExistsError("existing output sidecar")
        _publish(staged, output)
    return {
        "database_path": str(output), "database_bytes": output.stat().st_size,
        "runs": runs, "tables": original, "verified": True,
        "source_retained": True,
    }
