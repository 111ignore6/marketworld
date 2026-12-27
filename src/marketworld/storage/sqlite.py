"""Compact SQLite persistence for runs, participants, timeline, receipts, and checkpoints."""

import json
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from json.encoder import encode_basestring
from pathlib import Path
from threading import RLock
from typing import Any, cast

from marketworld.storage.stage_profile import (
    profile_stage,
    sql_transaction_bytes,
    sql_transaction_profile,
    stage_profile_active,
)

DEFAULT_CHECKPOINT_RETENTION = 2

# JSONEncoder.encode creates its traversal state per call. Keep configuration
# fixed and share the encoder instead of allocating a new one for every event.
_CANONICAL_ENCODER = json.JSONEncoder(
    sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
)


class StorageError(RuntimeError):
    """Base class for persistence errors."""


class StorageConflictError(StorageError):
    """A durable idempotency key conflicts with an earlier request."""


class StaleRunError(StorageConflictError):
    """The caller's recovered timeline head no longer matches durable state."""


class SQLiteStore:
    """Single-writer SQLite store with WAL and hash-chained timeline events.

    The store avoids duplicating full market snapshots per action. Requests and
    receipts are compact JSON, fills are normalized rows, and periodic state
    checkpoints are stored separately as compressed opaque blobs.
    """

    SCHEMA_VERSION = 8

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._closed = False
        self._connection = sqlite3.connect(
            self.path, timeout=5.0, isolation_level=None, check_same_thread=False
        )
        self._connection.row_factory = sqlite3.Row
        try:
            # Refuse future schemas before changing persistent journal settings.
            version = int(self._connection.execute("PRAGMA user_version").fetchone()[0])
            if version > self.SCHEMA_VERSION:
                raise StorageError(
                    f"database schema {version} is newer than supported "
                    f"schema {self.SCHEMA_VERSION}"
                )
            self._configure()
            self._migrate()
        except BaseException:
            self._connection.close()
            self._closed = True
            raise

    def _configure(self) -> None:
        connection = self._connection
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA temp_store = MEMORY")
        connection.execute("PRAGMA cache_size = -32000")
        connection.execute("PRAGMA journal_size_limit = 67108864")
        connection.execute("PRAGMA wal_autocheckpoint = 1000")
        connection.execute("PRAGMA auto_vacuum = INCREMENTAL")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")

    def _migrate(self) -> None:
        with self._lock:
            version = int(self._connection.execute("PRAGMA user_version").fetchone()[0])
            if version > self.SCHEMA_VERSION:
                raise StorageError(
                    f"database schema {version} is newer than supported "
                    f"schema {self.SCHEMA_VERSION}"
                )
            if version == 0:
                script = """
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    config_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    current_tick INTEGER NOT NULL CHECK (current_tick >= 0),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    head_sequence INTEGER NOT NULL DEFAULT 0,
                    head_hash BLOB
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS participants (
                    run_id TEXT NOT NULL,
                    participant_id TEXT NOT NULL,
                    token_hash BLOB NOT NULL UNIQUE,
                    scopes_json TEXT NOT NULL,
                    initial_cash_minor INTEGER NOT NULL CHECK (initial_cash_minor >= 0),
                    initial_positions_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, participant_id),
                    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS timeline (
                    run_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL CHECK (sequence > 0),
                    tick INTEGER NOT NULL CHECK (tick >= 0),
                    event_type TEXT NOT NULL,
                    participant_id TEXT,
                    action_id TEXT,
                    request_hash BLOB,
                    payload_json TEXT NOT NULL,
                    payload_blob BLOB,
                    accepted INTEGER CHECK (accepted IN (0, 1) OR accepted IS NULL),
                    response_json TEXT,
                    previous_hash BLOB,
                    event_hash BLOB NOT NULL,
                    hash_version INTEGER NOT NULL DEFAULT 2,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, sequence),
                    UNIQUE (run_id, participant_id, action_id),
                    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS action_trades (
                    run_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    trade_index INTEGER NOT NULL CHECK (trade_index >= 0),
                    trade_id TEXT NOT NULL,
                    instrument_id TEXT NOT NULL,
                    buyer_id TEXT NOT NULL,
                    seller_id TEXT NOT NULL,
                    price_ticks INTEGER NOT NULL CHECK (price_ticks > 0),
                    quantity INTEGER NOT NULL CHECK (quantity > 0),
                    buy_order_id TEXT NOT NULL,
                    sell_order_id TEXT NOT NULL,
                    executed_at INTEGER NOT NULL CHECK (executed_at >= 0),
                    PRIMARY KEY (run_id, sequence, trade_index),
                    FOREIGN KEY (run_id, sequence)
                        REFERENCES timeline(run_id, sequence) ON DELETE CASCADE
                ) WITHOUT ROWID;

                CREATE TABLE IF NOT EXISTS checkpoints (
                    run_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL CHECK (sequence >= 0),
                    tick INTEGER NOT NULL CHECK (tick >= 0),
                    compression TEXT NOT NULL,
                    state_blob BLOB NOT NULL,
                    state_hash BLOB NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, sequence),
                    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
                ) WITHOUT ROWID;

                CREATE TRIGGER timeline_anchor_after_insert
                AFTER INSERT ON timeline
                BEGIN
                    UPDATE runs
                    SET head_sequence = NEW.sequence, head_hash = NEW.event_hash
                    WHERE run_id = NEW.run_id AND head_sequence = NEW.sequence - 1;
                    SELECT CASE WHEN changes() != 1
                        THEN RAISE(ABORT, 'timeline head sequence mismatch') END;
                END;
                CREATE TABLE IF NOT EXISTS archived_runs (
                    run_id TEXT PRIMARY KEY,
                    head_sequence INTEGER NOT NULL,
                    head_hash BLOB NOT NULL,
                    archive_sha256 TEXT NOT NULL,
                    archive_path TEXT NOT NULL,
                    backup_path TEXT NOT NULL,
                    reclaimed_at TEXT NOT NULL
                ) WITHOUT ROWID;

                CREATE TRIGGER IF NOT EXISTS prevent_archived_run_reuse
                BEFORE INSERT ON runs
                WHEN EXISTS (SELECT 1 FROM archived_runs WHERE run_id = NEW.run_id)
                BEGIN
                    SELECT RAISE(ABORT, 'archived run id cannot be reused');
                END;
                PRAGMA user_version = 8;
                COMMIT;
                """
                try:
                    self._connection.executescript(script)
                except Exception:
                    if self._connection.in_transaction:
                        self._connection.rollback()
                    raise
            elif version == 1:
                with self.transaction() as connection:
                    connection.execute(
                        "ALTER TABLE timeline ADD COLUMN hash_version INTEGER NOT NULL DEFAULT 1"
                    )
                    connection.execute("PRAGMA user_version = 2")
                version = 2

            if version == 2:
                with self.transaction() as connection:
                    # UNIQUE(run_id, participant_id, action_id) already creates
                    # the exact index needed by idempotency lookups.
                    connection.execute("DROP INDEX IF EXISTS timeline_by_action")
                    connection.execute("PRAGMA user_version = 3")
                self._connection.execute("PRAGMA incremental_vacuum")
                version = 3

            if version == 3:
                with self.transaction() as connection:
                    connection.execute(
                        "ALTER TABLE runs ADD COLUMN head_sequence INTEGER NOT NULL DEFAULT 0"
                    )
                    connection.execute("ALTER TABLE runs ADD COLUMN head_hash BLOB")
                    connection.execute(
                        """
                        UPDATE runs SET
                            head_sequence = COALESCE((
                                SELECT MAX(sequence) FROM timeline
                                WHERE timeline.run_id = runs.run_id
                            ), 0),
                            head_hash = (
                                SELECT event_hash FROM timeline
                                WHERE timeline.run_id = runs.run_id
                                ORDER BY sequence DESC LIMIT 1
                            )
                        """
                    )
                    connection.execute(
                        """CREATE TRIGGER timeline_anchor_after_insert
                        AFTER INSERT ON timeline
                        BEGIN
                            UPDATE runs
                            SET head_sequence = NEW.sequence, head_hash = NEW.event_hash
                            WHERE run_id = NEW.run_id AND head_sequence = NEW.sequence - 1;
                            SELECT CASE WHEN changes() != 1
                                THEN RAISE(ABORT, 'timeline head sequence mismatch') END;
                        END"""
                    )
                    connection.execute("PRAGMA user_version = 4")
                version = 4

            if version == 4:
                # These secondary indexes have no read path in the current
                # application. Keep the primary/idempotency indexes only;
                # add a workload-specific index when a real query requires it.
                with self.transaction() as connection:
                    connection.execute("DROP INDEX IF EXISTS timeline_by_tick")
                    connection.execute("DROP INDEX IF EXISTS trades_by_instrument")
                    connection.execute("PRAGMA user_version = 5")
                version = 5

            if version == 5:
                with self.transaction() as connection:
                    connection.execute("ALTER TABLE timeline ADD COLUMN payload_blob BLOB")
                    connection.execute("PRAGMA user_version = 6")
                version = 6

            if version == 6:
                # The response_json column accepts both legacy TEXT and compact BLOBs.
                # Bump the schema so older readers cannot silently misinterpret them.
                with self.transaction() as connection:
                    connection.execute("PRAGMA user_version = 7")
                version = 7

            if version == 7:
                with self.transaction() as connection:
                    connection.execute("""CREATE TABLE IF NOT EXISTS archived_runs (
                    run_id TEXT PRIMARY KEY,
                    head_sequence INTEGER NOT NULL,
                    head_hash BLOB NOT NULL,
                    archive_sha256 TEXT NOT NULL,
                    archive_path TEXT NOT NULL,
                    backup_path TEXT NOT NULL,
                    reclaimed_at TEXT NOT NULL
                ) WITHOUT ROWID;""")
                    connection.execute("""CREATE TRIGGER IF NOT EXISTS prevent_archived_run_reuse
                BEFORE INSERT ON runs
                WHEN EXISTS (SELECT 1 FROM archived_runs WHERE run_id = NEW.run_id)
                BEGIN
                    SELECT RAISE(ABORT, 'archived run id cannot be reused');
                END;""")
                    connection.execute("PRAGMA user_version = 8")

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        # Keep the lock and SQLite phases separate in opt-in profiles. The
        # profiler records timings only; it never captures SQL or bound values.
        lock_acquired = False
        try:
            with profile_stage("sqlite_store_lock_wait"):
                self._lock.acquire()
                lock_acquired = True
            self._ensure_open()
            with sql_transaction_profile():
                with profile_stage("sqlite_begin_immediate"):
                    self._connection.execute("BEGIN IMMEDIATE")
                try:
                    with profile_stage("sqlite_transaction_body"):
                        yield self._connection
                    with profile_stage("sqlite_commit_sync") as sample:
                        written_bytes = sql_transaction_bytes()
                        if sample is not None:
                            sample.input_bytes = written_bytes
                        self._connection.commit()
                        if sample is not None:
                            sample.output_bytes = written_bytes
                except BaseException:
                    if self._connection.in_transaction:
                        self._connection.rollback()
                    raise
        finally:
            if lock_acquired:
                self._lock.release()

    def create_run(self, run_id: str, config: Mapping[str, object]) -> None:
        now = self._now()
        config_json = self._canonical_json(config)
        try:
            with self.transaction() as connection:
                connection.execute(
                    """
                    INSERT INTO runs(
                        run_id, config_json, status, current_tick, created_at, updated_at
                    )
                    VALUES (?, ?, 'created', 0, ?, ?)
                    """,
                    (run_id, config_json, now, now),
                )
                event_hash = self._event_hash_v2(
                    None, 1, 0, "run_created", config_json, None, None, None
                )
                connection.execute(
                    """
                    INSERT INTO timeline(
                        run_id, sequence, tick, event_type, payload_json,
                        previous_hash, event_hash, hash_version, created_at
                    ) VALUES (?, 1, 0, 'run_created', ?, NULL, ?, 2, ?)
                    """,
                    (run_id, config_json, event_hash, self._timeline_now()),
                )
        except sqlite3.IntegrityError as exc:
            raise StorageConflictError(f"run already exists: {run_id}") from exc

    def register_participant(
        self,
        run_id: str,
        participant_id: str,
        token_hash: bytes,
        scopes: Sequence[str],
        initial_cash_minor: int,
        initial_positions: Mapping[str, int],
        *,
        expected_head: int | None = None,
    ) -> int:
        now = self._now()
        scope_values = list(scopes)
        position_values = dict(initial_positions)
        payload = {
            "participant_id": participant_id,
            "token_hash": token_hash.hex(),
            "scopes": scope_values,
            "initial_cash_minor": initial_cash_minor,
            "initial_positions": position_values,
        }
        payload_json = self._canonical_json(payload)
        try:
            with self.transaction() as connection:
                connection.execute(
                    """
                    INSERT INTO participants(
                        run_id, participant_id, token_hash, scopes_json,
                        initial_cash_minor, initial_positions_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id, participant_id, token_hash,
                        self._canonical_json(scope_values), initial_cash_minor,
                        self._canonical_json(position_values), now
                    ),
                )
                sequence, previous_hash = self._next_timeline_position(
                    connection, run_id, expected_head
                )
                event_hash = self._event_hash_v2(
                    previous_hash, sequence, 0, "participant_registered",
                    payload_json, None, None, None
                )
                connection.execute(
                    """
                    INSERT INTO timeline(
                        run_id, sequence, tick, event_type, participant_id,
                        payload_json, event_hash, hash_version, created_at
                    ) VALUES (?, ?, 0, 'participant_registered', ?, ?, ?, 2, ?)
                    """,
                    (
                        run_id, sequence, participant_id, payload_json,
                        event_hash, self._timeline_now()
                    ),
                )
                return sequence
        except sqlite3.IntegrityError as exc:
            raise StorageConflictError(
                f"participant or credential already exists: {participant_id}"
            ) from exc

    def participant_by_token_hash(self, token_hash: bytes) -> dict[str, object] | None:
        with self._lock:
            self._ensure_open()
            row = self._connection.execute(
                """
                SELECT run_id, participant_id, token_hash, scopes_json,
                       initial_cash_minor, initial_positions_json
                FROM participants WHERE token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
        if row is None:
            return None
        return {
            "run_id": row["run_id"],
            "participant_id": row["participant_id"],
            "token_hash": bytes(row["token_hash"]),
            "scopes": json.loads(row["scopes_json"]),
            "initial_cash_minor": row["initial_cash_minor"],
            "initial_positions": json.loads(row["initial_positions_json"]),
        }

    def participants_for_run(self, run_id: str) -> tuple[dict[str, object], ...]:
        with self._lock:
            self._ensure_open()
            rows = self._connection.execute(
                """
                SELECT run_id, participant_id, token_hash, scopes_json,
                       initial_cash_minor, initial_positions_json
                FROM participants WHERE run_id = ? ORDER BY participant_id
                """,
                (run_id,),
            ).fetchall()
        return tuple(
            {
                "run_id": row["run_id"],
                "participant_id": row["participant_id"],
                "token_hash": bytes(row["token_hash"]),
                "scopes": json.loads(row["scopes_json"]),
                "initial_cash_minor": row["initial_cash_minor"],
                "initial_positions": json.loads(row["initial_positions_json"]),
            }
            for row in rows
        )

    def _existing_action(
        self, connection: sqlite3.Connection, run_id: str, participant_id: str, action_id: str,
    ) -> tuple[int, object] | None:
        row = connection.execute(
            "SELECT sequence,request_hash FROM timeline "
            "WHERE run_id=? AND participant_id=? AND action_id=?",
            (run_id, participant_id, action_id),
        ).fetchone()
        return (int(row[0]), row[1]) if row is not None else None

    def record_action(
        self,
        run_id: str,
        participant_id: str,
        action_id: str,
        action_type: str,
        tick: int,
        request_hash: str,
        payload: Mapping[str, object],
        accepted: bool,
        response: Mapping[str, object],
        trades: Sequence[Mapping[str, object]] = (),
        run_status: str | None = None,
        *,
        expected_head: int | None = None,
        known_absent: bool = False,
    ) -> int:
        """Persist an action; the gateway may skip a redundant identity probe.

        known_absent is an internal fast path after the gateway has checked
        action_record under its lock. A committed-head fence and SQLite's
        existing UNIQUE constraint still reject conflicting concurrent writes.
        Ordinary callers retain the full idempotent lookup contract.
        """
        if known_absent and expected_head is None:
            raise ValueError("known-absent action requires an expected head")
        with self.transaction() as connection:
            position = (
                self._next_timeline_position(connection, run_id, expected_head)
                if expected_head is not None else None
            )
            if not known_absent:
                existing = self._existing_action(connection, run_id, participant_id, action_id)
                if existing is not None:
                    if self._decode_request_hash(existing[1]) != request_hash:
                        raise StorageConflictError(
                            "Idempotency-Key was already used with a different request"
                        )
                    return existing[0]

            sequence, previous_hash = (
                position if position is not None
                else self._next_timeline_position(connection, run_id)
            )
            payload_blob = self._encode_action_payload(action_type, payload)
            request_hash_blob = self._encode_request_hash(request_hash)
            # Preserve byte-for-byte hash JSON while avoiding the generic
            # encoder on the overwhelmingly common revision-only receipt.
            stored_response = self._encode_action_response(response, "")
            if isinstance(stored_response, bytes):
                revision = response.get("market_revision")
                # The encoder accepted exactly one nonnegative integer
                # revision. For ordinary built-in ints write its canonical
                # JSON directly; readers still validate stored varints.
                response_json = (
                    f'{{"market_revision":{revision}}}' if type(revision) is int
                    else self._decode_response_json(stored_response)
                )
            else:
                response_json = self._canonical_json(response)
                stored_response = response_json
            trades_json = self._canonical_json(list(trades)) if trades else "[]"
            event_hash = self._action_hash_v4(
                self._event_hash_compact_v4(
                    previous_hash, sequence, tick, action_type, payload_blob,
                    int(accepted), response_json, trades_json
                ),
                run_id, participant_id, action_id, request_hash_blob,
            )
            timeline_values = (
                run_id, sequence, tick, action_type, participant_id, action_id,
                request_hash_blob, "", payload_blob,
                int(accepted), stored_response, event_hash, 4, self._timeline_now(),
            )
            staged = bool(
                getattr(self, "_group_active", False)
                and self._stage_group_action(timeline_values, trades)
            )
            if not staged:
                connection.execute(
                    """
                    INSERT INTO timeline(
                        run_id, sequence, tick, event_type, participant_id, action_id,
                        request_hash, payload_json, payload_blob, accepted, response_json,
                        event_hash, hash_version, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    timeline_values,
                )
            if getattr(self, "_group_active", False):
                self._timeline_event_inserted(run_id, sequence, event_hash)
            if trades and not staged:
                connection.executemany(
                    """
                    INSERT INTO action_trades(
                        run_id, sequence, trade_index, trade_id, instrument_id,
                        buyer_id, seller_id, price_ticks, quantity, buy_order_id,
                        sell_order_id, executed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        (
                            run_id, sequence, index, trade["trade_id"], trade["instrument_id"],
                            trade["buyer_id"], trade["seller_id"], trade["price_ticks"],
                            trade["quantity"], trade["buy_order_id"], trade["sell_order_id"],
                            trade["executed_at"]
                        )
                        for index, trade in enumerate(trades)
                    ),
                )
            if run_status is not None:
                cursor = connection.execute(
                    """
                    UPDATE runs SET status = ?, current_tick = ?, updated_at = ?
                    WHERE run_id = ?
                    """,
                    (run_status, tick, self._now(), run_id),
                )
                if cursor.rowcount != 1:
                    raise StorageError(f"run not found: {run_id}")
            return sequence

    def record_event(
        self,
        run_id: str,
        tick: int,
        event_type: str,
        payload: Mapping[str, object],
        response: Mapping[str, object] | None = None,
        run_status: str | None = None,
        *,
        expected_head: int | None = None,
    ) -> int:
        with self.transaction() as connection:
            sequence, previous_hash = self._next_timeline_position(
                connection, run_id, expected_head
            )
            payload_json = self._canonical_json(payload)
            response_json = None if response is None else self._canonical_json(response)
            event_hash = self._event_hash_v2(
                previous_hash, sequence, tick, event_type, payload_json,
                None, response_json, None
            )
            connection.execute(
                """
                INSERT INTO timeline(
                    run_id, sequence, tick, event_type, payload_json,
                    response_json, event_hash, hash_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id, sequence, tick, event_type, payload_json, response_json,
                    event_hash, 2, self._timeline_now()
                ),
            )
            if getattr(self, "_group_active", False):
                self._timeline_event_inserted(run_id, sequence, event_hash)
            if run_status is not None:
                cursor = connection.execute(
                    """
                    UPDATE runs SET status = ?, current_tick = ?, updated_at = ?
                    WHERE run_id = ?
                    """,
                    (run_status, tick, self._now(), run_id),
                )
                if cursor.rowcount != 1:
                    raise StorageError(f"run not found: {run_id}")
            return sequence

    def save_run_state(self, run_id: str, status: str, current_tick: int) -> None:
        with self.transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE runs SET status = ?, current_tick = ?, updated_at = ?
                WHERE run_id = ?
                """,
                (status, current_tick, self._now(), run_id),
            )
            if cursor.rowcount != 1:
                raise StorageError(f"run not found: {run_id}")

    def run_record(self, run_id: str) -> dict[str, object] | None:
        with self._lock:
            self._ensure_open()
            row = self._connection.execute(
                """
                SELECT run_id, config_json, status, current_tick, created_at, updated_at
                FROM runs WHERE run_id = ?
                """,
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "run_id": row["run_id"],
            "config": json.loads(row["config_json"]),
            "status": row["status"],
            "current_tick": row["current_tick"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_runs(self) -> tuple[dict[str, object], ...]:
        with self._lock:
            self._ensure_open()
            rows = self._connection.execute(
                """
                SELECT run_id, config_json, status, current_tick, created_at, updated_at,
                       head_sequence
                FROM runs ORDER BY created_at, run_id
                """
            ).fetchall()
        return tuple(
            {
                "run_id": row["run_id"],
                "config": json.loads(row["config_json"]),
                "status": row["status"],
                "current_tick": row["current_tick"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "head_sequence": row["head_sequence"],
            }
            for row in rows
        )

    def timeline_head_sequence(self, run_id: str) -> int:
        """Read the durable run head without materializing its history."""
        with self._lock:
            self._ensure_open()
            row = self._connection.execute(
                "SELECT head_sequence FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if row is None:
                raise StorageError(f"run not found: {run_id}")
            return int(row["head_sequence"])

    def latest_checkpoint_marker_sequence(self, run_id: str) -> int | None:
        """Return the newest checkpoint marker, even if its snapshot blob was pruned."""
        with self._lock:
            self._ensure_open()
            row = self._connection.execute(
                """
                SELECT MAX(sequence) AS sequence FROM timeline
                WHERE run_id = ? AND event_type = 'checkpoint_created'
                """,
                (run_id,),
            ).fetchone()
        if row is None or row["sequence"] is None:
            return None
        return int(row["sequence"])

    def action_record(
        self, run_id: str, participant_id: str, action_id: str
    ) -> dict[str, object] | None:
        with self._lock:
            self._ensure_open()
            row = self._connection.execute(
                """
                SELECT sequence, tick, event_type, participant_id, action_id,
                       request_hash, payload_json, payload_blob, accepted, response_json,
                       hash_version
                FROM timeline
                WHERE run_id = ? AND participant_id = ? AND action_id = ?
                """,
                (run_id, participant_id, action_id),
            ).fetchone()
            if row is None:
                return None
            trade_rows = self._connection.execute(
                """
                SELECT trade_id, instrument_id, buyer_id, seller_id, price_ticks,
                       quantity, buy_order_id, sell_order_id, executed_at
                FROM action_trades WHERE run_id = ? AND sequence = ?
                ORDER BY trade_index
                """,
                (run_id, row["sequence"]),
            ).fetchall()
        return {
            "run_id": run_id,
            "sequence": row["sequence"],
            "tick": row["tick"],
            "event_type": row["event_type"],
            "participant_id": row["participant_id"],
            "action_id": row["action_id"],
            "request_hash": self._decode_request_hash(row["request_hash"]),
            "payload": self._decode_stored_payload(
                str(row["event_type"]), str(row["payload_json"]),
                row["payload_blob"], int(row["hash_version"])
            ),
            "accepted": bool(row["accepted"]),
            "response": json.loads(self._decode_response_json(row["response_json"])),
            "trades": [dict(trade_row) for trade_row in trade_rows],
        }

    def iter_timeline(
        self,
        run_id: str,
        batch_size: int = 512,
        include_trades: bool = False,
        after_sequence: int = 0,
    ) -> Iterator[dict[str, object]]:
        """Yield timeline records in bounded batches.

        When include_trades is true, normalized trade rows are merged from an
        ordered cursor. Memory use is bounded by the fetch batch and the fills
        attached to a single action, rather than the full run history.
        """
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        if after_sequence < 0:
            raise ValueError("after_sequence must be non-negative")
        with self._lock:
            self._ensure_open()
            timeline_cursor = self._connection.execute(
                """
                SELECT sequence, tick, event_type, participant_id, action_id,
                       request_hash, payload_json, payload_blob, accepted, response_json,
                       previous_hash, event_hash, hash_version
                FROM timeline WHERE run_id = ? AND sequence > ? ORDER BY sequence
                """,
                (run_id, after_sequence),
            )
            trade_cursor: sqlite3.Cursor | None = None
            next_trade: sqlite3.Row | None = None
            if include_trades:
                trade_cursor = self._connection.execute(
                    """
                    SELECT sequence, trade_id, instrument_id, buyer_id, seller_id,
                           price_ticks, quantity, buy_order_id, sell_order_id, executed_at
                    FROM action_trades WHERE run_id = ? AND sequence > ?
                    ORDER BY sequence, trade_index
                    """,
                    (run_id, after_sequence),
                )
                next_trade = trade_cursor.fetchone()

            previous_hash: bytes | None = None
            if after_sequence:
                anchor = self._connection.execute(
                    "SELECT event_hash FROM timeline WHERE run_id = ? AND sequence = ?",
                    (run_id, after_sequence),
                ).fetchone()
                if anchor is None:
                    raise StorageError("timeline replay cursor does not exist")
                previous_hash = bytes(anchor["event_hash"])
            while rows := timeline_cursor.fetchmany(batch_size):
                for row in rows:
                    sequence = int(row["sequence"])
                    trades: list[dict[str, object]] = []
                    if trade_cursor is not None:
                        while (
                            next_trade is not None
                            and int(next_trade["sequence"]) < sequence
                        ):
                            raise StorageError("orphan trade row precedes its timeline action")
                        while (
                            next_trade is not None
                            and int(next_trade["sequence"]) == sequence
                        ):
                            trades.append(self._trade_record(next_trade))
                            next_trade = trade_cursor.fetchone()

                    record: dict[str, object] = {
                        "sequence": sequence,
                        "tick": row["tick"],
                        "event_type": row["event_type"],
                        "participant_id": row["participant_id"],
                        "action_id": row["action_id"],
                        "request_hash": self._decode_request_hash(row["request_hash"]),
                        "payload": self._decode_stored_payload(
                            str(row["event_type"]), str(row["payload_json"]),
                            row["payload_blob"], int(row["hash_version"])
                        ),
                        "accepted": (
                            None if row["accepted"] is None else bool(row["accepted"])
                        ),
                        "response": self._decode_response_value(row["response_json"]),
                        "previous_hash": previous_hash,
                        "event_hash": bytes(row["event_hash"]),
                        "hash_version": row["hash_version"],
                    }
                    if include_trades:
                        record["trades"] = trades
                    previous_hash = bytes(row["event_hash"])
                    yield record

            if next_trade is not None:
                raise StorageError("orphan trade row has no matching timeline action")

    def iter_participant_registration_ids(
        self, run_id: str, through_sequence: int
    ) -> Iterator[str]:
        """Yield participant IDs in their original registration order."""
        if through_sequence < 0:
            raise ValueError("registration sequence bound must be non-negative")
        with self._lock:
            self._ensure_open()
            cursor = self._connection.execute(
                """
                SELECT participant_id FROM timeline
                WHERE run_id = ? AND sequence <= ?
                  AND event_type = 'participant_registered'
                ORDER BY sequence
                """,
                (run_id, through_sequence),
            )
            for row in cursor:
                participant_id = row["participant_id"]
                if not isinstance(participant_id, str) or not participant_id:
                    raise StorageError("participant registration is missing its participant ID")
                yield participant_id

    def participant_fill_rows(
        self, run_id: str, participant_id: str, first: int, trade_index: int,
        through: int, limit: int,
    ) -> list[dict[str, object]]:
        """Read a bounded timeline range using the existing trade primary key."""
        if (
            type(first) is not int or type(trade_index) is not int
            or type(through) is not int or type(limit) is not int
            or not 1 <= first <= through + 1 or not 0 <= trade_index <= 2**63 - 1
            or through > 2**63 - 2 or through - first >= 2048
            or not 1 <= limit <= 257
        ):
            raise ValueError("invalid fill range")
        with self._lock:
            self._ensure_open()
            rows = self._connection.execute(
                """
                SELECT sequence, trade_index, trade_id, instrument_id,
                       buyer_id, seller_id, price_ticks, quantity,
                       buy_order_id, sell_order_id, executed_at
                FROM action_trades
                WHERE run_id=? AND sequence>=? AND sequence<=?
                  AND (sequence>? OR trade_index>=?)
                  AND (buyer_id=? OR seller_id=?)
                ORDER BY sequence, trade_index LIMIT ?
                """,
                (run_id, first, through, first, trade_index,
                 participant_id, participant_id, limit),
            )
            return [dict(row) for row in rows]

    def iter_trade_records(
        self, run_id: str, through_sequence: int
    ) -> Iterator[dict[str, object]]:
        """Stream normalized trades through a committed timeline sequence."""
        if through_sequence < 0:
            raise ValueError("trade sequence bound must be non-negative")
        with self._lock:
            self._ensure_open()
            cursor = self._connection.execute(
                """
                SELECT sequence, trade_id, instrument_id, buyer_id, seller_id,
                       price_ticks, quantity, buy_order_id, sell_order_id, executed_at
                FROM action_trades
                WHERE run_id = ? AND sequence <= ?
                ORDER BY sequence, trade_index
                """,
                (run_id, through_sequence),
            )
            for row in cursor:
                yield self._trade_record(row)

    def timeline(self, run_id: str) -> tuple[dict[str, object], ...]:
        """Materialize the timeline for small callers; use iter_timeline for large runs."""
        return tuple(self.iter_timeline(run_id))

    @staticmethod
    def _trade_record(row: sqlite3.Row | dict[str, Any]) -> dict[str, object]:
        return {
            "trade_id": row["trade_id"],
            "instrument_id": row["instrument_id"],
            "buyer_id": row["buyer_id"],
            "seller_id": row["seller_id"],
            "price_ticks": row["price_ticks"],
            "quantity": row["quantity"],
            "buy_order_id": row["buy_order_id"],
            "sell_order_id": row["sell_order_id"],
            "executed_at": row["executed_at"],
        }

    def save_checkpoint(
        self, run_id: str, sequence: int, tick: int, compression: str, state_blob: bytes
    ) -> None:
        state_hash = sha256(state_blob).digest()
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO checkpoints(
                    run_id, sequence, tick, compression, state_blob, state_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, sequence, tick, compression, state_blob, state_hash, self._now()),
            )

    def record_checkpoint(
        self,
        run_id: str,
        tick: int,
        run_status: str,
        compression: str,
        state_blob: bytes,
        *,
        expected_head: int,
        retain_latest: int = DEFAULT_CHECKPOINT_RETENTION,
        equity_history: Mapping[str, object] | None = None,
    ) -> int:
        """Atomically append a checkpoint and retain only the newest state blobs."""
        if tick < 0 or not compression or not state_blob:
            raise ValueError("checkpoint metadata and state blob must be non-empty")
        if (
            isinstance(retain_latest, bool)
            or not isinstance(retain_latest, int)
            or retain_latest < 1
        ):
            raise ValueError("retain_latest must be a positive integer")
        state_hash = sha256(state_blob).digest()
        with self.transaction() as connection:
            sequence, previous_hash = self._next_timeline_position(
                connection, run_id, expected_head
            )
            run_row = connection.execute(
                "SELECT status, current_tick FROM runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if run_row is None:
                raise StorageError(f"run not found: {run_id}")
            if run_row["status"] != run_status or int(run_row["current_tick"]) != tick:
                raise StaleRunError("checkpoint state does not match the durable run state")
            base_hash = b"" if previous_hash is None else previous_hash
            payload: dict[str, object] = {
                "base_sequence": sequence - 1,
                "base_hash": base_hash.hex(),
                "tick": tick,
                "run_status": run_status,
                "compression": compression,
                "state_hash": state_hash.hex(),
                "state_size_bytes": len(state_blob),
            }
            if equity_history is not None:
                if compression != "lab-equity-history-v1":
                    raise ValueError("external equity marker requires its versioned checkpoint")
                payload["equity_history"] = dict(equity_history)
            elif compression == "lab-equity-history-v1":
                raise ValueError("external equity checkpoint requires its marker delta")
            response = {
                "checkpoint_sequence": sequence,
                "state_hash": state_hash.hex(),
            }
            payload_json = self._canonical_json(payload)
            response_json = self._canonical_json(response)
            event_hash = self._event_hash_v2(
                previous_hash,
                sequence,
                tick,
                "checkpoint_created",
                payload_json,
                None,
                response_json,
                None,
            )
            now = self._now()
            connection.execute(
                """
                INSERT INTO timeline(
                    run_id, sequence, tick, event_type, payload_json,
                    response_json, event_hash, hash_version, created_at
                ) VALUES (?, ?, ?, 'checkpoint_created', ?, ?, ?, 2, ?)
                """,
                (
                    run_id, sequence, tick, payload_json, response_json,
                    event_hash, self._timeline_now()
                ),
            )
            if getattr(self, "_group_active", False):
                self._timeline_event_inserted(run_id, sequence, event_hash)
            connection.execute(
                """
                INSERT INTO checkpoints(
                    run_id, sequence, tick, compression, state_blob, state_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, sequence, tick, compression, state_blob, state_hash, now),
            )
            # Timeline checkpoint markers remain immutable audit evidence. Only
            # obsolete state blobs are pruned, in the same transaction as insert.
            connection.execute(
                """
                DELETE FROM checkpoints
                WHERE run_id = ? AND sequence NOT IN (
                    SELECT sequence FROM checkpoints
                    WHERE run_id = ? ORDER BY sequence DESC LIMIT ?
                )
                """,
                (run_id, run_id, retain_latest),
            )
            connection.execute(
                "UPDATE runs SET updated_at = ? WHERE run_id = ?",
                (now, run_id),
            )
            return sequence

    def timeline_record(
        self, run_id: str, sequence: int, include_trades: bool = True
    ) -> dict[str, object] | None:
        """Fetch one timeline record by its exact sequence number."""
        if sequence <= 0:
            raise ValueError("timeline sequence must be positive")
        record = next(
            self.iter_timeline(
                run_id,
                batch_size=1,
                include_trades=include_trades,
                after_sequence=sequence - 1,
            ),
            None,
        )
        if record is None or record["sequence"] != sequence:
            return None
        return record

    def latest_checkpoint(self, run_id: str) -> dict[str, object] | None:
        """Return the newest retained checkpoint blob, whether valid or corrupt."""
        sequences = self.recent_checkpoint_sequences(run_id, limit=1)
        return self.checkpoint_record(run_id, sequences[0]) if sequences else None

    def recent_checkpoint_sequences(
        self, run_id: str, limit: int = 2
    ) -> tuple[int, ...]:
        """Return only recent checkpoint sequence numbers, newest first."""
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("checkpoint limit must be a positive integer")
        with self._lock:
            self._ensure_open()
            rows = self._connection.execute(
                """
                SELECT sequence FROM checkpoints
                WHERE run_id = ? ORDER BY sequence DESC LIMIT ?
                """,
                (run_id, limit),
            ).fetchall()
        return tuple(int(row["sequence"]) for row in rows)

    def checkpoint_record(
        self, run_id: str, sequence: int
    ) -> dict[str, object] | None:
        """Fetch and validate one checkpoint blob without retaining other snapshots."""
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence <= 0:
            raise ValueError("checkpoint sequence must be a positive integer")
        with self._lock:
            self._ensure_open()
            row = self._connection.execute(
                """
                SELECT sequence, tick, compression, state_blob, state_hash
                FROM checkpoints WHERE run_id = ? AND sequence = ?
                """,
                (run_id, sequence),
            ).fetchone()
        if row is None:
            return None
        blob = bytes(row["state_blob"])
        state_hash = bytes(row["state_hash"])
        return {
            "sequence": row["sequence"],
            "tick": row["tick"],
            "compression": row["compression"],
            "state_blob": blob,
            "state_hash": state_hash,
            "valid": sha256(blob).digest() == state_hash,
        }

    def iter_recent_checkpoints(
        self, run_id: str, limit: int = 2
    ) -> Iterator[dict[str, object]]:
        """Yield recent checkpoint blobs newest-first, loading one blob per iteration."""
        for sequence in self.recent_checkpoint_sequences(run_id, limit=limit):
            checkpoint = self.checkpoint_record(run_id, sequence)
            if checkpoint is not None:
                yield checkpoint

    def recent_checkpoints(
        self, run_id: str, limit: int = 2
    ) -> tuple[dict[str, object], ...]:
        """Return recent checkpoint blobs newest-first for bounded operator use."""
        return tuple(self.iter_recent_checkpoints(run_id, limit=limit))

    def _legacy_compact_hash_matches(
        self, row: sqlite3.Row | dict[str, Any], run_id: str, previous_hash: bytes | None,
        trades: list[dict[str, object]], actual: bytes,
    ) -> bool:
        try:
            participant_id, action_id = row["participant_id"], row["action_id"]
            if (
                row["event_type"] not in {"submit_order", "cancel_order"}
                or not isinstance(participant_id, str) or not participant_id
                or not isinstance(action_id, str) or not action_id
                or not isinstance(row["response_json"], str)
                or row["payload_json"] != ""
            ):
                return False
            event_type = str(row["event_type"])
            payload = self._decode_action_payload(event_type, row["payload_blob"])
            request_hash = self._decode_request_hash(row["request_hash"])
            if (
                not request_hash
                or self._encode_action_payload(event_type, payload) != row["payload_blob"]
                or self._encode_request_hash(request_hash) != row["request_hash"]
            ):
                return False
            digest = self._event_hash_v2(
                previous_hash, int(row["sequence"]), int(row["tick"]), event_type,
                self._canonical_json(payload), row["accepted"], row["response_json"],
                self._canonical_json(trades),
            )
            return self._action_hash_v3(
                digest, run_id, participant_id, action_id, request_hash
            ) == actual
        except (StorageError, TypeError, ValueError, OverflowError):
            return False

    def _matches_event_hash(
        self, row: sqlite3.Row | dict[str, Any], run_id: str, previous_hash: bytes | None,
        trades: list[dict[str, object]],
    ) -> bool:
        """Shared exact legacy/compact event-hash contract for V8 and V9 readers."""
        sequence = int(row["sequence"])
        # Older schema-v2/v3 rows stored this redundant value. Verify it
        # when present; new rows omit it and derive it from the prior hash.
        stored_previous = (
            None if row["previous_hash"] is None else bytes(row["previous_hash"])
        )
        if stored_previous is not None and stored_previous != previous_hash:
            return False

        event_type = str(row["event_type"])
        accepted = None if row["accepted"] is None else int(row["accepted"])
        is_action = event_type in {"submit_order", "cancel_order"}
        if not is_action and trades:
            return False

        if int(row["hash_version"]) == 1:
            expected = self._event_hash(
                previous_hash,
                sequence,
                int(row["tick"]),
                event_type,
                str(row["payload_json"]),
                accepted,
                row["response_json"],
            )
        elif int(row["hash_version"]) in (2, 3, 4):
            trades_json = (self._canonical_json(trades) if trades else "[]") if is_action else None
            hash_version = int(row["hash_version"])
            if hash_version == 4:
                payload_blob = row["payload_blob"]
                request_hash_blob = row["request_hash"]
                if (
                    not is_action
                    or row["payload_json"] != ""
                    or not isinstance(payload_blob, bytes)
                    or not payload_blob
                    or not isinstance(request_hash_blob, bytes)
                ):
                    return False
                try:
                    response_json = self._decode_response_json(row["response_json"])
                except (StorageError, TypeError, ValueError):
                    return False
                expected = self._action_hash_v4(
                    self._event_hash_compact_v4(
                        previous_hash, sequence, int(row["tick"]), event_type,
                        payload_blob, accepted, response_json, trades_json
                    ),
                    run_id, row["participant_id"], row["action_id"],
                    request_hash_blob,
                )
            else:
                payload_json = str(row["payload_json"])
                expected = self._event_hash_v2(
                    previous_hash,
                    sequence,
                    int(row["tick"]),
                    event_type,
                    payload_json,
                    accepted,
                    row["response_json"],
                    trades_json,
                )
                if hash_version == 3:
                    request_hash_value = self._decode_request_hash(row["request_hash"])
                    if (
                        not is_action
                        or not isinstance(row["participant_id"], str)
                        or not row["participant_id"]
                        or not isinstance(row["action_id"], str)
                        or not row["action_id"]
                        or not isinstance(request_hash_value, str)
                        or not request_hash_value
                    ):
                        return False
                    expected = self._action_hash_v3(
                        expected, run_id, row["participant_id"],
                        row["action_id"], request_hash_value,
                    )
        else:
            return False

        actual = bytes(row["event_hash"])
        if expected != actual:
            # Early schema-v6 builds used hash_version=4 with the
            # v3 logical JSON hash, before compact byte hashing.
            # Only the original canonical representation qualifies.
            if int(row["hash_version"]) != 4 or not self._legacy_compact_hash_matches(
                row, run_id, previous_hash, trades, actual
            ):
                return False
        return True

    def verify_hash_chain(self, run_id: str) -> bool:
        input_bytes = 0
        if stage_profile_active() and self.path != ":memory:":
            try:
                input_bytes = Path(self.path).stat().st_size
            except OSError:
                pass
        with profile_stage("hash_verification") as sample:
            if sample is not None:
                sample.input_bytes = input_bytes
            valid = self._verify_hash_chain(run_id)
            if sample is not None:
                sample.output_bytes = 0
            return valid

    def _verify_hash_chain(self, run_id: str) -> bool:
        """Verify the timeline, normalized fills, and local committed head."""
        with self._lock:
            self._ensure_open()
            anchor = self._connection.execute(
                "SELECT head_sequence, head_hash FROM runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if anchor is None:
                return False
            timeline_cursor = self._connection.execute(
                """
                SELECT sequence, tick, event_type, payload_json, accepted,
                       response_json, previous_hash, event_hash, hash_version,
                       participant_id, action_id, request_hash, payload_blob
                FROM timeline WHERE run_id = ? ORDER BY sequence
                """,
                (run_id,),
            )
            trade_cursor = self._connection.execute(
                """
                SELECT sequence, trade_id, instrument_id, buyer_id, seller_id,
                       price_ticks, quantity, buy_order_id, sell_order_id, executed_at
                FROM action_trades WHERE run_id = ?
                ORDER BY sequence, trade_index
                """,
                (run_id,),
            )
            next_trade = trade_cursor.fetchone()
            previous_hash: bytes | None = None
            expected_sequence = 1

            for row in timeline_cursor:
                sequence = int(row["sequence"])
                if sequence != expected_sequence:
                    return False
                expected_sequence += 1
                trades: list[dict[str, object]] = []
                while next_trade is not None and int(next_trade["sequence"]) < sequence:
                    return False
                while next_trade is not None and int(next_trade["sequence"]) == sequence:
                    trades.append(self._trade_record(next_trade))
                    next_trade = trade_cursor.fetchone()

                if not self._matches_event_hash(row, run_id, previous_hash, trades):
                    return False
                previous_hash = bytes(row["event_hash"])

            return (
                next_trade is None
                and expected_sequence > 1
                and int(anchor["head_sequence"]) == expected_sequence - 1
                and anchor["head_hash"] == previous_hash
            )

    def verify_hash_chain_with_events(
        self,
        run_id: str,
        event_visitor: Callable[[dict[str, object]], None],
        *,
        through_sequence: int | None = None,
    ) -> bool:
        """Verify evidence, then visit a bounded prefix while holding the store lock.

        Storage adapters with a fused verifier can override this to reuse the
        verified scan. The base SQLite implementation preserves the same
        snapshot boundary by holding its lock across verification and iteration.
        """
        if through_sequence is not None and (
            type(through_sequence) is not int or through_sequence < 0
        ):
            raise ValueError("verified event prefix must be a non-negative sequence")
        with self._lock:
            self._ensure_open()
            if not self.verify_hash_chain(run_id):
                return False
            for event in self.iter_timeline(run_id):
                if (
                    through_sequence is not None
                    and cast(int, event["sequence"]) > through_sequence
                ):
                    break
                event_visitor(event)
            return True

    def database_stats(self) -> dict[str, int | str]:
        with self._lock:
            self._ensure_open()
            page_count = int(self._connection.execute("PRAGMA page_count").fetchone()[0])
            page_size = int(self._connection.execute("PRAGMA page_size").fetchone()[0])
            freelist_count = int(
                self._connection.execute("PRAGMA freelist_count").fetchone()[0]
            )
            journal_mode = str(
                self._connection.execute("PRAGMA journal_mode").fetchone()[0]
            )
            user_version = int(
                self._connection.execute("PRAGMA user_version").fetchone()[0]
            )
            cache_size_pages = int(
                self._connection.execute("PRAGMA cache_size").fetchone()[0]
            )
            mmap_size_row = self._connection.execute(
                "PRAGMA mmap_size"
            ).fetchone()
            # SQLite may return no row for an in-memory database or a build
            # where this pragma is unavailable. Treat that as zero mapped bytes.
            mmap_size_value = None if mmap_size_row is None else mmap_size_row[0]
            mmap_size_bytes = 0 if mmap_size_value is None else int(mmap_size_value)
            temp_store = int(
                self._connection.execute("PRAGMA temp_store").fetchone()[0]
            )
            if self.path == ":memory:":
                database_file_bytes = 0
                wal_file_bytes = 0
                shm_file_bytes = 0
            else:
                database_file_bytes = self._file_size(Path(self.path))
                wal_file_bytes = self._file_size(Path(f"{self.path}-wal"))
                shm_file_bytes = self._file_size(Path(f"{self.path}-shm"))
        return {
            "page_count": page_count,
            "page_size": page_size,
            "allocated_bytes": page_count * page_size,
            "freelist_count": freelist_count,
            "freelist_bytes": freelist_count * page_size,
            "database_file_bytes": database_file_bytes,
            "wal_file_bytes": wal_file_bytes,
            "shm_file_bytes": shm_file_bytes,
            "total_file_bytes": (
                database_file_bytes + wal_file_bytes + shm_file_bytes
            ),
            "journal_mode": journal_mode,
            "schema_version": user_version,
            "cache_size_pages": cache_size_pages,
            "mmap_size_bytes": mmap_size_bytes,
            "temp_store": temp_store,
        }

    def storage_object_bytes(self) -> dict[str, int]:
        """Return SQLite table/index page usage when the dbstat module is available."""
        with self._lock:
            self._ensure_open()
            try:
                rows = self._connection.execute(
                    """
                    SELECT name, SUM(pgsize) AS bytes
                    FROM dbstat
                    GROUP BY name
                    ORDER BY name
                    """
                ).fetchall()
            except sqlite3.OperationalError:
                # Some platform SQLite builds omit SQLITE_ENABLE_DBSTAT_VTAB.
                return {}
        return {str(row["name"]): int(row["bytes"]) for row in rows}

    @staticmethod
    def _file_size(path: Path) -> int:
        try:
            return path.stat().st_size
        except FileNotFoundError:
            return 0

    def checkpoint_wal(self, mode: str = "PASSIVE") -> tuple[int, int, int]:
        if mode not in {"PASSIVE", "FULL", "RESTART", "TRUNCATE"}:
            raise ValueError("unsupported WAL checkpoint mode")
        with self._lock:
            self._ensure_open()
            row = self._connection.execute(f"PRAGMA wal_checkpoint({mode})").fetchone()
        return int(row[0]), int(row[1]), int(row[2])

    def optimize(self) -> None:
        with self._lock:
            self._ensure_open()
            self._connection.execute("PRAGMA optimize")
            # Each pragma yields a row per reclaimed page. Drain the cursor and
            # repeat bounded batches until no further pages can be reclaimed.
            while True:
                before = int(self._connection.execute("PRAGMA freelist_count").fetchone()[0])
                if before == 0:
                    break
                self._connection.execute("PRAGMA incremental_vacuum(2000)").fetchall()
                after = int(self._connection.execute("PRAGMA freelist_count").fetchone()[0])
                if after >= before:
                    break
            self._connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self._connection.close()
            self._closed = True

    def _ensure_open(self) -> None:
        if self._closed:
            raise StorageError("database connection is closed")

    @staticmethod
    def _canonical_json(value: Mapping[str, object] | Sequence[object]) -> str:
        return _CANONICAL_ENCODER.encode(value)

    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat(timespec="seconds")

    @staticmethod
    def _timeline_now() -> str:
        """Compact ISO-8601 basic UTC timestamp for append-only timeline rows."""
        now = datetime.now(UTC)
        return (
            f"{now.year:04d}{now.month:02d}{now.day:02d}T"
            f"{now.hour:02d}{now.minute:02d}{now.second:02d}Z"
        )

    @staticmethod
    def _encode_request_hash(value: str) -> bytes:
        """Store SHA-256 hex digests as 32 bytes; preserve nonstandard legacy values."""
        try:
            digest = bytes.fromhex(value)
        except ValueError:
            return b"\x00" + value.encode("utf-8")
        if len(digest) == 32 and digest.hex() == value:
            return b"\x01" + digest
        return b"\x00" + value.encode("utf-8")

    @staticmethod
    def _decode_request_hash(value: object) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            return value
        if not isinstance(value, bytes):
            raise StorageError("stored request hash has an unsupported type")
        if len(value) == 33 and value[:1] == b"\x01":
            return value[1:].hex()
        if value[:1] == b"\x00":
            try:
                return value[1:].decode("utf-8")
            except UnicodeDecodeError as exc:
                raise StorageError("stored request hash is not valid UTF-8") from exc
        raise StorageError("stored request hash has an unknown binary encoding")

    @staticmethod
    def _encode_uvarint(value: int) -> bytes:
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 2**63:
            raise ValueError("compact action integer is outside the supported range")
        # Most order quantities, string lengths and small revisions occupy
        # one or two bytes. Avoid a temporary mutable buffer for those values.
        if type(value) is int:
            if value < 0x80:
                return bytes((value,))
            if value < 0x4000:
                return bytes(((value & 0x7F) | 0x80, value >> 7))
        encoded = bytearray()
        while value >= 0x80:
            encoded.append((value & 0x7F) | 0x80)
            value >>= 7
        encoded.append(value)
        return bytes(encoded)

    @staticmethod
    def _decode_uvarint(data: memoryview, offset: int) -> tuple[int, int]:
        value = 0
        shift = 0
        for _ in range(9):
            if offset >= len(data):
                raise StorageError("compact action payload ended inside an integer")
            byte = data[offset]
            offset += 1
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                return value, offset
            shift += 7
        raise StorageError("compact action integer exceeds the supported width")

    @classmethod
    def _encode_action_payload(
        cls, event_type: str, payload: Mapping[str, object]
    ) -> bytes:
        """Encode common order actions without repeated JSON field names."""
        # The economic matching path repeatedly constructs these exact two
        # mappings, normally with no explicit optimistic revision. Match the
        # complete shape and built-in types before emitting the same v1 flag
        # bytes as the general encoder. Unusual payloads retain that encoder.
        if type(payload) is dict and type(event_type) is str:
            order_id = payload.get("order_id")
            action = payload.get("action_type")
            if (
                type(order_id) is str and type(action) is str and action == event_type
                and "expected_revision" in payload and payload["expected_revision"] is None
            ):
                if event_type == "cancel_order" and len(payload) == 3:
                    order = order_id.encode("utf-8")
                    return b"".join((b"\x01\x43", cls._encode_uvarint(len(order)), order, b"\x00"))
                if event_type == "submit_order" and len(payload) == 7:
                    instrument_id = payload.get("instrument_id")
                    side = payload.get("side")
                    price = payload.get("price_ticks")
                    quantity = payload.get("quantity")
                    if (
                        type(instrument_id) is str and type(side) is str
                        and side in ("buy", "sell") and type(price) is int
                        and type(quantity) is int and 0 <= price < 2**63
                        and 0 <= quantity < 2**63
                    ):
                        order = order_id.encode("utf-8")
                        instrument = instrument_id.encode("utf-8")
                        return b"".join((
                            b"\x01\x7f", cls._encode_uvarint(len(order)), order,
                            cls._encode_uvarint(len(instrument)), instrument,
                            b"\x00" if side == "buy" else b"\x01",
                            cls._encode_uvarint(price), cls._encode_uvarint(quantity), b"\x00",
                        ))
        return cls._encode_action_payload_generic(event_type, payload)

    @classmethod
    def _encode_action_payload_generic(
        cls, event_type: str, payload: Mapping[str, object],
    ) -> bytes:
        """Reference v1 compact encoding for arbitrary admitted payloads."""
        allowed = {
            "action_type", "order_id", "instrument_id", "side",
            "price_ticks", "quantity", "expected_revision",
        }
        if event_type not in {"submit_order", "cancel_order"} or not set(payload).issubset(allowed):
            return b"\x00" + cls._canonical_json(payload).encode("utf-8")
        if "action_type" in payload and payload["action_type"] != event_type:
            return b"\x00" + cls._canonical_json(payload).encode("utf-8")

        flags = 0
        body = bytearray()
        if "action_type" in payload:
            flags |= 0x01
        for key, flag in (("order_id", 0x02), ("instrument_id", 0x04)):
            if key in payload:
                value = payload[key]
                if not isinstance(value, str):
                    return b"\x00" + cls._canonical_json(payload).encode("utf-8")
                raw = value.encode("utf-8")
                flags |= flag
                body.extend(cls._encode_uvarint(len(raw)))
                body.extend(raw)
        if "side" in payload:
            side = payload["side"]
            if not isinstance(side, str) or side not in {"buy", "sell"}:
                return b"\x00" + cls._canonical_json(payload).encode("utf-8")
            flags |= 0x08
            body.append(0 if side == "buy" else 1)
        for key, flag in (("price_ticks", 0x10), ("quantity", 0x20)):
            if key in payload:
                value = payload[key]
                if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 2**63:
                    return b"\x00" + cls._canonical_json(payload).encode("utf-8")
                flags |= flag
                body.extend(cls._encode_uvarint(value))
        if "expected_revision" in payload:
            revision = payload["expected_revision"]
            if revision is None:
                encoded_revision = 0
            elif (
                isinstance(revision, bool)
                or not isinstance(revision, int)
                or revision < 0
                or revision >= 2**63 - 1
            ):
                return b"\x00" + cls._canonical_json(payload).encode("utf-8")
            else:
                encoded_revision = revision + 1
            flags |= 0x40
            body.extend(cls._encode_uvarint(encoded_revision))
        return b"\x01" + bytes((flags,)) + bytes(body)

    @classmethod
    def _decode_action_payload(cls, event_type: str, blob: bytes) -> dict[str, object]:
        """Decode v1 compact action payloads or the canonical-JSON fallback."""
        if not blob:
            raise StorageError("compact action payload is empty")
        if blob[0] == 0:
            value = json.loads(blob[1:].decode("utf-8"))
            if not isinstance(value, dict):
                raise StorageError("compact action JSON fallback is not an object")
            return value
        if blob[0] != 1 or len(blob) < 2:
            raise StorageError("compact action payload has an unknown codec")
        if event_type not in {"submit_order", "cancel_order"}:
            raise StorageError("compact action payload is attached to a non-action event")
        data = memoryview(blob)
        flags = data[1]
        if flags & 0x80:
            raise StorageError("compact action payload contains unknown field flags")
        offset = 2
        payload: dict[str, object] = {}
        if flags & 0x01:
            payload["action_type"] = event_type
        for key, flag in (("order_id", 0x02), ("instrument_id", 0x04)):
            if flags & flag:
                length, offset = cls._decode_uvarint(data, offset)
                end = offset + length
                if end > len(data):
                    raise StorageError("compact action string exceeds payload bounds")
                try:
                    payload[key] = bytes(data[offset:end]).decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise StorageError("compact action string is not valid UTF-8") from exc
                offset = end
        if flags & 0x08:
            if offset >= len(data) or data[offset] not in (0, 1):
                raise StorageError("compact action side code is invalid")
            payload["side"] = "buy" if data[offset] == 0 else "sell"
            offset += 1
        for key, flag in (("price_ticks", 0x10), ("quantity", 0x20)):
            if flags & flag:
                payload[key], offset = cls._decode_uvarint(data, offset)
        if flags & 0x40:
            revision, offset = cls._decode_uvarint(data, offset)
            payload["expected_revision"] = None if revision == 0 else revision - 1
        if offset != len(data):
            raise StorageError("compact action payload contains trailing bytes")
        return payload

    @classmethod
    def _decode_stored_payload(
        cls, event_type: str, payload_json: str, payload_blob: object, hash_version: int
    ) -> dict[str, object]:
        if hash_version == 4:
            if not isinstance(payload_blob, bytes):
                raise StorageError("compact action payload blob is missing")
            return cls._decode_action_payload(event_type, payload_blob)
        value = json.loads(payload_json)
        if not isinstance(value, dict):
            raise StorageError("timeline payload is not an object")
        return value

    @classmethod
    def _encode_action_response(
        cls, response: Mapping[str, object], canonical: str
    ) -> str | bytes:
        """Use a tagged varint for the common revision-only receipt."""
        revision = response.get("market_revision")
        if (
            len(response) == 1
            and isinstance(revision, int)
            and not isinstance(revision, bool)
            and 0 <= revision < 2**63
        ):
            return b"\x01" + cls._encode_uvarint(revision)
        return canonical

    @classmethod
    def _decode_compact_revision(cls, stored: object) -> int:
        if not isinstance(stored, bytes) or stored[:1] != b"\x01":
            raise StorageError("unsupported compact receipt encoding")
        revision, end = cls._decode_uvarint(memoryview(stored), 1)
        if end != len(stored) or (end > 2 and stored[-1] == 0):
            raise StorageError("noncanonical compact receipt encoding")
        return revision

    @classmethod
    def _decode_response_value(cls, stored: object) -> object:
        if stored is None:
            return None
        if isinstance(stored, bytes):
            return {"market_revision": cls._decode_compact_revision(stored)}
        return json.loads(cls._decode_response_json(stored))

    @classmethod
    def _decode_response_json(cls, stored: object) -> str:
        """Rebuild the exact canonical JSON used by the existing v4 hash."""
        if isinstance(stored, str):
            return stored
        return f'{{"market_revision":{cls._decode_compact_revision(stored)}}}'

    def _timeline_event_inserted(
        self, run_id: str, sequence: int, event_hash: bytes,
    ) -> None:
        """Hook for transaction-scoped writers that track their own appends."""
        del run_id, sequence, event_hash

    def _stage_group_action(
        self, timeline_values: tuple[object, ...], trades: Sequence[Mapping[str, object]],
    ) -> bool:
        """Optional hook for a transaction-scoped action buffer."""
        del timeline_values, trades
        return False

    def _next_timeline_position(
        self, connection: sqlite3.Connection, run_id: str, expected_head: int | None = None
    ) -> tuple[int, bytes | None]:
        """Read the next sequence and previous hash with one primary-key lookup."""
        row = connection.execute(
            """
            SELECT sequence, event_hash FROM timeline
            WHERE run_id = ? ORDER BY sequence DESC LIMIT 1
            """,
            (run_id,),
        ).fetchone()
        actual = 0 if row is None else int(row["sequence"])
        if expected_head is not None and actual != expected_head:
            raise StaleRunError(
                f"stale timeline head for {run_id}: expected {expected_head}, found {actual}"
            )
        if row is None:
            return 1, None
        return actual + 1, bytes(row["event_hash"])

    @staticmethod
    def _event_hash(
        previous_hash: bytes | None,
        sequence: int,
        tick: int,
        event_type: str,
        payload_json: str,
        accepted: int | None,
        response_json: str | None,
    ) -> bytes:
        """Legacy v1 event hash retained for schema migration compatibility."""
        parts = (
            b"marketworld-timeline-v1",
            previous_hash or b"",
            str(sequence).encode("ascii"),
            str(tick).encode("ascii"),
            event_type.encode("utf-8"),
            payload_json.encode("utf-8"),
            b"" if accepted is None else str(accepted).encode("ascii"),
            (response_json or "").encode("utf-8"),
        )
        return sha256(b"\x00".join(parts)).digest()

    @staticmethod
    def _event_hash_v2(
        previous_hash: bytes | None,
        sequence: int,
        tick: int,
        event_type: str,
        payload_json: str,
        accepted: int | None,
        response_json: str | None,
        trades_json: str | None,
    ) -> bytes:
        parts = (
            b"marketworld-timeline-v2",
            previous_hash or b"",
            str(sequence).encode("ascii"),
            str(tick).encode("ascii"),
            event_type.encode("utf-8"),
            payload_json.encode("utf-8"),
            b"" if accepted is None else str(accepted).encode("ascii"),
            (response_json or "").encode("utf-8"),
            (trades_json or "").encode("utf-8"),
        )
        return sha256(b"\x00".join(parts)).digest()

    @staticmethod
    def _event_hash_compact_v4(
        previous_hash: bytes | None,
        sequence: int,
        tick: int,
        event_type: str,
        payload_blob: bytes,
        accepted: int | None,
        response_json: str | None,
        trades_json: str | None,
    ) -> bytes:
        """Hash the exact compact payload bytes without rebuilding its JSON form."""
        parts = (
            b"marketworld-timeline-v4",
            previous_hash or b"",
            str(sequence).encode("ascii"),
            str(tick).encode("ascii"),
            event_type.encode("utf-8"),
            payload_blob,
            b"" if accepted is None else str(accepted).encode("ascii"),
            (response_json or "").encode("utf-8"),
            (trades_json or "").encode("utf-8"),
        )
        return sha256(b"\x00".join(parts)).digest()

    @staticmethod
    def _action_hash_v4(
        event_digest: bytes,
        run_id: str,
        participant_id: str,
        action_id: str,
        request_hash_blob: bytes,
    ) -> bytes:
        """Bind action identity and the compact request fingerprint bytes."""
        # The hot path is a fixed JSON array of three strings. Reuse the
        # standard C string escaper (same Unicode/control escaping) rather
        # than instantiate a general JSON traversal. Retain the old path for
        # non-string legacy values and malformed evidence.
        if type(run_id) is str and type(participant_id) is str and type(action_id) is str:
            identity = (
                "[" + encode_basestring(run_id) + "," + encode_basestring(participant_id)
                + "," + encode_basestring(action_id) + "]"
            ).encode("utf-8")
        else:
            identity = SQLiteStore._canonical_json(
                [run_id, participant_id, action_id]
            ).encode("utf-8")
        return sha256(
            b"marketworld-action-v4\x00" + event_digest + identity
            + b"\x00" + request_hash_blob
        ).digest()

    @staticmethod
    def _action_hash_v3(
        event_digest: bytes,
        run_id: str,
        participant_id: str,
        action_id: str,
        request_hash: str,
    ) -> bytes:
        """Bind normalized action identity without storing duplicate receipt fields."""
        identity = SQLiteStore._canonical_json(
            [run_id, participant_id, action_id, request_hash]
        ).encode("utf-8")
        return sha256(b"marketworld-action-v3\x00" + event_digest + identity).digest()
