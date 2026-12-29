"""Experimental single-run V9/V10 append authority; never auto-migrate V8."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import astuple
from pathlib import Path
from threading import RLock
from typing import cast

from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import (
    DEFAULT_CHECKPOINT_INTERVAL_EVENTS,
    DEFAULT_CHECKPOINT_LAYOUT,
)
from marketworld.storage import action_locator
from marketworld.storage.event_blocks import Row, row_input_bytes
from marketworld.storage.evidence_reader import (
    LOCATOR_BATCH_ROWS,
    VERSION,
    WRITABLE_VERSIONS,
    EvidenceReader,
    ReceiptBlockCache,
)
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.incremental_anchor import (
    PrefixAnchor,
    _frontier_root,
    _scan_verified_frontier,
    decode_anchor,
    encode_anchor,
)
from marketworld.storage.kway_locator_store import persist_kway_locator
from marketworld.storage.operator_lock import operator_lock
from marketworld.storage.prepared_seal import PreparedSeal, admit_prepared, verify_prepared_block
from marketworld.storage.sealed_catalog import FIELDS
from marketworld.storage.sealed_range import (
    COMPACT_ACTION_HEX_VERSION,
    TRADE_REFERENCE_VERSION,
    SealError,
    build_hot_range,
)
from marketworld.storage.segmented_locator import KWaySegmentedLocator, SegmentedLocator
from marketworld.storage.segmented_locator_store import persist_segments
from marketworld.storage.sqlite import StaleRunError, StorageError
from marketworld.storage.stage_profile import (
    add_sql_transaction_bytes,
    profile_stage,
    stage_profile_active,
)
from marketworld.storage.wire_schema import TRADES


def _profiled_database_bytes(path: str) -> int:
    if not stage_profile_active():
        return 0
    try:
        return Path(path).stat().st_size
    except OSError:
        return 0


class _HybridWriteStore(_HybridReadStore):
    """One cooperative writer; only exact decoded content survives snapshots."""

    def __init__(self, path: Path) -> None:
        self.path = str(path)
        self._lock = RLock()
        self._closed = False
        self._markers = {}
        self._admitted_reader = None
        self._verified_registrations = None
        self._group_active = False
        self._group_failed = False
        self._group_absent: set[tuple[str, str, str]] = set()
        self._group_probe_head: int | None = None
        self._group_run_status: dict[str, tuple[str, int]] = {}
        self._group_heads: dict[str, tuple[int, bytes | None]] = {}
        self._group_timeline_rows: list[tuple[object, ...]] = []
        self._group_trade_actions: list[
            tuple[str, int, Sequence[Mapping[str, object]]]
        ] = []
        self._group_action_records: dict[
            tuple[str, str, str],
            tuple[tuple[object, ...], Sequence[Mapping[str, object]]],
        ] = {}
        self._absent_probe: tuple[str, str, str, int] | None = None
        self._group_action_reader: EvidenceReader | None = None
        self._receipt_cache: ReceiptBlockCache | None = ReceiptBlockCache()
        self._segment_locator_cache: SegmentedLocator | KWaySegmentedLocator | None = None
        self._segment_locator_data_version: int | None = None
        self._segment_locator_invalidated = False
        self._connection = sqlite3.connect(
            path.as_uri() + "?mode=rw", uri=True, timeout=5.0,
            isolation_level=None, check_same_thread=False,
        )
        self._connection.row_factory = sqlite3.Row
        try:
            db = self._connection
            if db.execute("PRAGMA user_version").fetchone()[0] not in WRITABLE_VERSIONS:
                raise StorageError("group writer requires an isolated writable hybrid candidate")
            if db.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
                raise StorageError("experimental writer requires DELETE journal")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA busy_timeout=5000")
            with self.snapshot():
                rows = db.execute("SELECT run_id FROM runs LIMIT 2").fetchall()
                if len(rows) != 1:
                    raise StorageError("experimental writer requires exactly one run")
                reader = self._reader(str(rows[0][0]))
                if not reader.prefix:
                    raise StorageError("experimental writer requires a sealed prefix")
                with profile_stage("foreign_key_check") as sample:
                    if sample is not None:
                        sample.input_bytes = _profiled_database_bytes(self.path)
                    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                        raise StorageError("hybrid foreign key violation")
                with profile_stage("integrity_check") as sample:
                    if sample is not None:
                        sample.input_bytes = _profiled_database_bytes(self.path)
                    if [tuple(row) for row in db.execute("PRAGMA integrity_check")] != [
                        ("ok",)
                    ]:
                        raise StorageError("hybrid integrity violation")
        except BaseException:
            self.close()
            raise

    def _clear_read_caches(self) -> None:
        self._absent_probe = None
        self._group_action_reader = None
        self._admitted_reader = None
        self._markers.clear()
        self._verified_registrations = None

    def _invalidate_segment_locator_cache(self) -> None:
        self._segment_locator_cache = None
        self._segment_locator_data_version = None
        self._segment_locator_invalidated = True

    def _reader(self, run_id: str) -> EvidenceReader:
        """Reuse a fully admitted immutable locator until a commit can change it."""
        self._ensure_open()
        reader = self._admitted_reader
        if reader is not None and reader.run_id == run_id:
            return reader
        db = self._connection
        data_version = int(db.execute("PRAGMA data_version").fetchone()[0])
        if self._segment_locator_data_version != data_version:
            self._segment_locator_cache = None
            self._segment_locator_data_version = None
        cached = (
            self._segment_locator_cache
            if self._segment_locator_data_version == data_version else None
        )
        reader = EvidenceReader(
            db, run_id, receipt_cache=self._receipt_cache,
            _segmented_locator_cache=cached,
        )
        if reader.version in (
            action_locator.SEGMENTED_SINGLE_RUN_VERSION,
            action_locator.K_WAY_SINGLE_RUN_VERSION,
        ) and cached is None:
            self._segment_locator_cache = reader._segmented_locator
            self._segment_locator_data_version = data_version
        return reader

    @contextmanager
    def snapshot(self) -> Iterator[None]:
        with self._lock:
            self._ensure_open()
            if self._connection.in_transaction:
                yield
                return
            self._clear_read_caches()
            self._connection.execute("PRAGMA query_only=ON")
            try:
                self._connection.execute("BEGIN")
                yield
            finally:
                self._connection.rollback()
                self._clear_read_caches()
                self._connection.execute("PRAGMA query_only=OFF")

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._clear_read_caches()
            try:
                if self._group_active:
                    if not self._connection.in_transaction or self._group_failed:
                        raise StorageError("invalid group transaction")
                    try:
                        yield self._connection
                    except BaseException:
                        self._group_failed = True
                        raise
                else:
                    with super().transaction() as db:
                        yield db
            finally:
                if self._segment_locator_invalidated:
                    # data_version deliberately ignores this connection's own
                    # commits. Discard even on rollback so uncommitted segments
                    # can never survive into the next independent snapshot.
                    self._segment_locator_cache = None
                    self._segment_locator_data_version = None
                    self._segment_locator_invalidated = False
                self._clear_read_caches()

    @contextmanager
    def action_group(self) -> Iterator[None]:
        """Internal transaction boundary; caller must discard manager on failure."""
        with self._lock:
            if self._group_active or self._connection.in_transaction:
                raise StorageError("nested action groups are forbidden")
            self._clear_read_caches()
            self._group_absent.clear()
            self._group_probe_head = None
            self._group_run_status.clear()
            self._group_heads.clear()
            self._group_timeline_rows.clear()
            self._group_trade_actions.clear()
            self._group_action_records.clear()
            try:
                with super().transaction():
                    self._group_active = True
                    self._group_failed = False
                    yield
                    if self._group_failed or not self._connection.in_transaction:
                        raise StorageError("group transaction failed")
                    self._flush_group_actions()
                    self._verify_group_heads()
                    self._flush_group_run_status()
            finally:
                self._group_active = False
                self._group_failed = False
                self._group_absent.clear()
                self._group_probe_head = None
                self._group_run_status.clear()
                self._group_heads.clear()
                self._group_timeline_rows.clear()
                self._group_trade_actions.clear()
                self._group_action_records.clear()
                self._clear_read_caches()

    def _stage_group_action(
        self, timeline_values: tuple[object, ...], trades: Sequence[Mapping[str, object]],
    ) -> bool:
        if not self._group_active or not self._connection.in_transaction:
            return False
        run_id = cast(str, timeline_values[0])
        sequence = cast(int, timeline_values[1])
        participant_id = cast(str, timeline_values[4])
        action_id = cast(str, timeline_values[5])
        self._group_timeline_rows.append(timeline_values)
        if trades:
            self._group_trade_actions.append((run_id, sequence, trades))
        self._group_action_records[(run_id, participant_id, action_id)] = (
            timeline_values, trades,
        )
        return True

    def _flush_group_actions(self) -> None:
        """Insert ordered timeline rows in bounded multi-row statements and batch fills."""
        with profile_stage("sqlite_write") as sample:
            input_bytes = self._flush_group_actions_profiled(sample)
            if sample is not None:
                sample.input_bytes = input_bytes
                sample.output_bytes = input_bytes
            add_sql_transaction_bytes(input_bytes)

    def _flush_group_actions_profiled(self, sample: object) -> int:
        db = self._connection
        input_bytes = 0
        if sample is not None:
            input_bytes += sum(
                row_input_bytes(cast(tuple[int | str | bytes | None, ...], row))
                for row in self._group_timeline_rows
            )
        columns = (
            "run_id, sequence, tick, event_type, participant_id, action_id, "
            "request_hash, payload_json, payload_blob, accepted, response_json, "
            "event_hash, hash_version, created_at"
        )
        for offset in range(0, len(self._group_timeline_rows), 64):
            rows = self._group_timeline_rows[offset:offset + 64]
            row_slots = "(" + ",".join("?" for _ in range(14)) + ")"
            values_sql = ",".join(row_slots for _ in rows)
            params = tuple(value for row in rows for value in row)
            db.execute(f"INSERT INTO timeline ({columns}) VALUES {values_sql}", params)

        insert_trade = (
            "INSERT INTO action_trades("
            "run_id, sequence, trade_index, trade_id, instrument_id, buyer_id, seller_id, "
            "price_ticks, quantity, buy_order_id, sell_order_id, executed_at"
            ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
        )
        trade_batch: list[tuple[object, ...]] = []
        for run_id, sequence, trades in self._group_trade_actions:
            for index, trade in enumerate(trades):
                trade_row = (
                    run_id, sequence, index, trade["trade_id"], trade["instrument_id"],
                    trade["buyer_id"], trade["seller_id"], trade["price_ticks"],
                    trade["quantity"], trade["buy_order_id"], trade["sell_order_id"],
                    trade["executed_at"],
                )
                if sample is not None:
                    input_bytes += row_input_bytes(
                        cast(tuple[int | str | bytes | None, ...], trade_row)
                    )
                trade_batch.append(trade_row)
                if len(trade_batch) == 512:
                    db.executemany(insert_trade, trade_batch)
                    trade_batch.clear()
        if trade_batch:
            db.executemany(insert_trade, trade_batch)
        return input_bytes

    def _group_action_record(
        self, key: tuple[str, str, str],
    ) -> dict[str, object] | None:
        staged = self._group_action_records.get(key)
        if staged is None:
            return None
        row, trades = staged
        return {
            "run_id": key[0],
            "sequence": row[1],
            "tick": row[2],
            "event_type": row[3],
            "participant_id": row[4],
            "action_id": row[5],
            "request_hash": self._decode_request_hash(row[6]),
            "payload": self._decode_stored_payload(
                str(row[3]), str(row[7]), row[8], cast(int, row[12]),
            ),
            "accepted": bool(row[9]),
            "response": cast(dict[str, object], self._decode_response_value(row[10])),
            "trades": [dict(trade) for trade in trades],
        }

    def _verify_group_heads(self) -> None:
        """Recheck each cached append tail against SQLite before commit."""
        for run_id, (head, digest) in self._group_heads.items():
            actual = self._read_next_timeline_position(
                self._connection, run_id, expected_head=head,
            )
            if actual != (head + 1, digest):
                raise StorageError("transaction-local append head differs from SQLite")

    def _timeline_event_inserted(
        self, run_id: str, sequence: int, event_hash: bytes,
    ) -> None:
        if self._group_active and self._connection.in_transaction:
            self._group_heads[run_id] = (sequence, event_hash)

    def _flush_group_run_status(self) -> None:
        """Persist final run status once after all timeline actions in the group."""
        if not self._group_run_status:
            return
        now = self._now()
        for run_id, (status, tick) in self._group_run_status.items():
            cursor = self._connection.execute(
                """
                UPDATE runs SET status = ?, current_tick = ?, updated_at = ?
                WHERE run_id = ?
                """,
                (status, tick, now, run_id),
            )
            if cursor.rowcount != 1:
                raise StorageError(f"run not found: {run_id}")

    def prefetch_absent_actions(
        self, run_id: str, keys: Sequence[tuple[str, str]],
    ) -> None:
        """One-shot negative probes, confined to an owned append-only action group."""
        if not self._group_active or self._group_failed or self._group_absent:
            raise StorageError("invalid action group prefetch")
        reader = self._reader(run_id)
        self._group_probe_head = reader.head
        for offset in range(0, len(keys), LOCATOR_BATCH_ROWS):
            self._group_absent.update(
                (run_id, pid, aid)
                for pid, aid in reader.absent_action_keys(keys[offset:offset + LOCATOR_BATCH_ROWS])
            )

    def create_run(self, run_id: str, config: Mapping[str, object]) -> None:
        raise StorageError("create runs in V8 before building an experimental candidate")

    def _next_timeline_position(
        self, connection: sqlite3.Connection, run_id: str, expected_head: int | None = None,
    ) -> tuple[int, bytes | None]:
        if self._group_active and connection is self._connection and connection.in_transaction:
            cached = self._group_heads.get(run_id)
            if cached is not None:
                head, digest = cached
                if expected_head is not None and head != expected_head:
                    raise StaleRunError("stale transaction-local hybrid head")
                return head + 1, digest
            position = self._read_next_timeline_position(connection, run_id, expected_head)
            self._group_heads[run_id] = (position[0] - 1, position[1])
            return position
        return self._read_next_timeline_position(connection, run_id, expected_head)

    @staticmethod
    def _read_next_timeline_position(
        connection: sqlite3.Connection, run_id: str, expected_head: int | None = None,
    ) -> tuple[int, bytes | None]:
        # Fetch the declared head and actual tail anchor in one indexed statement.
        # Prefer the hot tail when present; never trust the declared head alone.
        row = connection.execute(
            """
            SELECT r.head_sequence,r.head_hash,
                   CASE WHEN t.sequence IS NOT NULL THEN t.sequence ELSE p.last_sequence END,
                   CASE WHEN t.sequence IS NOT NULL THEN t.event_hash ELSE p.head_hash END
            FROM runs r
            LEFT JOIN timeline t ON t.run_id=r.run_id AND t.sequence=(
                SELECT sequence FROM timeline WHERE run_id=r.run_id
                ORDER BY sequence DESC LIMIT 1
            )
            LEFT JOIN sealed_prefix p ON p.run_id=r.run_id
            WHERE r.run_id=?
            """, (run_id,),
        ).fetchone()
        if row is None:
            raise StorageError("unknown hybrid run")
        head = int(row[0])
        digest = bytes(row[1])
        if expected_head is not None and head != expected_head:
            raise StaleRunError("stale hybrid timeline head")
        if (row[2], row[3]) != (head, digest):
            raise StorageError("hybrid append anchor differs from committed head")
        return head + 1, digest

    def _existing_action(
        self, connection: sqlite3.Connection, run_id: str, participant_id: str, action_id: str,
    ) -> tuple[int, object] | None:
        staged = self._group_action_records.get((run_id, participant_id, action_id))
        if staged is not None:
            return cast(int, staged[0][1]), staged[0][6]
        reader = self._reader(run_id)
        raw = reader.action(participant_id, action_id)
        return (cast(int, raw[1]), raw[6]) if raw is not None else None

    def record_action(
        self, run_id: str, participant_id: str, action_id: str, action_type: str,
        tick: int, request_hash: str, payload: Mapping[str, object], accepted: bool,
        response: Mapping[str, object], trades: Sequence[Mapping[str, object]] = (),
        run_status: str | None = None, *, expected_head: int | None = None,
        known_absent: bool = False,
    ) -> int:
        # The hot UNIQUE index alone cannot enforce uniqueness against sealed history.
        # Only an exact, single-use lookup in this same write group can skip the probe.
        if known_absent and expected_head is None:
            raise ValueError("known-absent action requires an expected head")
        with self._lock:
            proof = self._absent_probe
            self._absent_probe = None
            self._group_absent.discard((run_id, participant_id, action_id))
            admitted = (
                known_absent and self._group_active and not self._group_failed
                and self._connection.in_transaction
                and proof == (run_id, participant_id, action_id, expected_head)
            )
            # The base writer still compares the expected head and actual tail anchor;
            # a changed head cannot consume an old absence proof.
            defer_run_status = self._group_active and run_status is not None
            sequence = super().record_action(
                run_id, participant_id, action_id, action_type, tick, request_hash,
                payload, accepted, response, trades,
                None if defer_run_status else run_status,
                expected_head=expected_head, known_absent=admitted,
            )
            if (
                defer_run_status
                and run_status is not None
                and expected_head is not None
                and sequence == expected_head + 1
            ):
                self._group_run_status[run_id] = (run_status, tick)
            if self._group_probe_head is not None:
                if admitted and expected_head == self._group_probe_head:
                    self._group_probe_head = sequence
                else:
                    self._group_absent.clear()
                    self._group_probe_head = None
            return sequence

    def verify_hash_chain(self, run_id: str) -> bool:
        with self.snapshot():
            return super().verify_hash_chain(run_id)

    def iter_timeline(
        self, run_id: str, batch_size: int = 512, include_trades: bool = False,
        after_sequence: int = 0,
    ) -> Iterator[dict[str, object]]:
        with self.snapshot():
            yield from super().iter_timeline(run_id, batch_size, include_trades, after_sequence)

    def iter_checkpoint_history_markers(
        self, run_id: str, through_sequence: int,
    ) -> Iterator[dict[str, object]]:
        with self.snapshot():
            yield from super().iter_checkpoint_history_markers(run_id, through_sequence)

    def timeline_record(
        self, run_id: str, sequence: int, include_trades: bool = True,
    ) -> dict[str, object] | None:
        with self.snapshot():
            return super().timeline_record(run_id, sequence, include_trades)

    def action_record(
        self, run_id: str, participant_id: str, action_id: str,
    ) -> dict[str, object] | None:
        with self.snapshot():
            self._absent_probe = None
            key = (run_id, participant_id, action_id)
            staged = self._group_action_record(key)
            if staged is not None:
                return staged
            if (
                self._group_active and not self._group_failed
                and self._group_probe_head is not None and key in self._group_absent
            ):
                self._group_absent.remove(key)
                self._absent_probe = (*key, self._group_probe_head)
                return None
            reader = self._group_action_reader
            if reader is None or reader.run_id != run_id:
                reader = self._reader(run_id)
                if self._group_active and not self._group_failed:
                    # Reuse only in the pinned transaction until the next mutation.
                    # Every nested transaction clears the reader before and after writes.
                    self._group_action_reader = reader
            record = self._action_record_from_reader(reader, participant_id, action_id)
            if record is None and self._group_active and not self._group_failed:
                current_head = self._group_heads.get(run_id, (reader.head, None))[0]
                self._absent_probe = (run_id, participant_id, action_id, current_head)
            return record

    def iter_participant_registration_ids(
        self, run_id: str, through_sequence: int,
    ) -> Iterator[str]:
        with self.snapshot():
            yield from super().iter_participant_registration_ids(run_id, through_sequence)

    def iter_trade_records(
        self, run_id: str, through_sequence: int,
    ) -> Iterator[dict[str, object]]:
        with self.snapshot():
            yield from super().iter_trade_records(run_id, through_sequence)

    def iter_checkpoint_journal_trade_rows(
        self, run_id: str, through_sequence: int,
    ) -> Iterator[Row]:
        with self.snapshot():
            yield from super().iter_checkpoint_journal_trade_rows(
                run_id, through_sequence,
            )

    def latest_checkpoint_marker_sequence(self, run_id: str) -> int | None:
        with self.snapshot():
            return super().latest_checkpoint_marker_sequence(run_id)

    def participant_fill_rows(
        self, run_id: str, participant_id: str, first: int, trade_index: int,
        through: int, limit: int,
    ) -> list[dict[str, object]]:
        if (
            type(first) is not int or type(trade_index) is not int
            or type(through) is not int or type(limit) is not int
            or not 1 <= first <= through + 1 or not 0 <= trade_index <= 2**63 - 1
            or through > 2**63 - 2 or through - first >= 2048
            or not 1 <= limit <= 257
        ):
            raise ValueError("invalid fill range")
        with self.snapshot():
            reader = self._reader(run_id)
            if first > reader.prefix:
                return super().participant_fill_rows(
                    run_id, participant_id, first, trade_index, through, limit,
                )
            result: list[dict[str, object]] = []
            for row in reader.trades(first, through):
                if (row[1] == first and cast(int, row[2]) < trade_index) or (
                    participant_id not in (row[5], row[6])
                ):
                    continue
                result.append(dict(zip((name for name, _ in TRADES), row, strict=True)))
                if len(result) == limit:
                    break
            return result


@contextmanager
def _operator_store(path: Path) -> Iterator[_HybridWriteStore]:
    path = path.resolve(strict=True)
    with operator_lock(path):
        store = _HybridWriteStore(path)
        try:
            yield store
        finally:
            store.close()


@contextmanager
def open_hybrid_manager(
    path: Path, *, checkpoint_layout: str = DEFAULT_CHECKPOINT_LAYOUT,
    checkpoint_interval_events: int | None = DEFAULT_CHECKPOINT_INTERVAL_EVENTS,
    checkpoint_zstd_buffered: bool = False,
) -> Iterator[RunManager]:
    """Recover once, then accept writes without a V8 source or replica sync.

    The checkpoint_layout option selects only the format used for new
    checkpoints. Existing checkpoint blobs remain self-describing and readable
    regardless of the selected writer layout. The opt-in equity-history layout
    cannot be mixed with other checkpoint layouts within a run. The opt-in
    buffered Zstd encoder preserves exact checkpoint bytes and format.
    Caller must exclude ALL other writers including offline seal/sync and raw
    SQLite tools. The lock prevents other cooperative sessions only.
    """
    with _operator_store(path) as store:
        with store.snapshot():
            manager = RunManager(
                store, checkpoint_layout=checkpoint_layout,
                checkpoint_interval_events=checkpoint_interval_events,
                checkpoint_zstd_buffered=checkpoint_zstd_buffered,
            )
        yield manager


def _advance_seal_anchor(db: sqlite3.Connection, reader: EvidenceReader,
                         old: PrefixAnchor, key: bytes) -> bytes:
    if (
        (reader.run_id, reader.version) != (old.run_id, old.version)
        or reader.prefix_hash is None or reader.prefix < old.through_sequence
        or reader.head < old.source_head_sequence or reader.head_hash is None
    ):
        raise SealError("standalone candidate does not extend the external anchor")
    record = reader.timeline_at(old.source_head_sequence)
    if record is None or record[12] != old.source_head_hash:
        raise SealError("standalone candidate changed the anchored head")
    # The caller has verified the complete chain in the same write transaction.
    # Do not transfer compressed history into Python a second time.
    frontier, count = _scan_verified_frontier(
        db, reader.run_id, reader.version, reader.prefix, reader.prefix_hash, old=old,
    )
    return encode_anchor(PrefixAnchor(
        reader.run_id, reader.version, reader.prefix, reader.prefix_hash, count,
        tuple(frontier), _frontier_root(frontier, count), reader.head, reader.head_hash,
    ), key)


def _recover_seal_start(store: _HybridWriteStore, db: sqlite3.Connection, run_id: str) -> None:
    """Recover and verify the original evidence inside the mutation transaction.

    RunManager recovery verifies the full chain/locators before semantic replay.
    Keep the same BEGIN IMMEDIATE transaction until sealing commits, so that
    no second pre-mutation chain scan is necessary. Preserve the query-only
    reader's indexed admission during recovery; discard its caches before writes.
    """
    if not db.in_transaction or db.execute("PRAGMA query_only").fetchone()[0] != 0:
        raise StorageError("seal recovery requires an active writable transaction")
    if [tuple(row) for row in db.execute("SELECT run_id FROM runs LIMIT 2")] != [(run_id,)]:
        raise SealError("standalone seal requires exactly one matching run")
    db.execute("PRAGMA query_only=ON")
    try:
        RunManager(store)
    finally:
        store._clear_read_caches()
        db.execute("PRAGMA query_only=OFF")


def _verify_hot_preflight(
    store: _HybridWriteStore, db: sqlite3.Connection, run_id: str,
) -> int:
    """Check original mutable evidence before rewriting it.

    This is not a full-chain certificate. The caller MUST retain the complete
    post-rewrite verification, including old blocks, locators and collisions,
    within this same transaction before any commit. No historical cache trust.
    """
    if not db.in_transaction:
        raise StorageError("hot preflight requires an active transaction")
    reader = store._reader(run_id)
    for table in ("timeline", "action_trades"):
        for operator, bound in (("<=", reader.prefix), (">", reader.head)):
            if db.execute(
                f"SELECT 1 FROM {table} WHERE run_id=? AND sequence{operator}? LIMIT 1",
                (run_id, bound),
            ).fetchone() is not None:
                raise SealError("mutable evidence outside committed hot range")
    previous = reader.prefix_hash
    expected = reader.prefix + 1
    keys: list[tuple[str, str, int]] = []
    for raw, fills in reader.events(expected):
        row = store._event_fields(raw)
        if row["sequence"] != expected or not store._matches_event_hash(
            row, run_id, previous, store._fill_fields(fills),
        ):
            raise SealError("invalid hot evidence chain")
        if row["participant_id"] is not None and row["action_id"] is not None:
            keys.append((row["participant_id"], row["action_id"], expected))
            if len(keys) == LOCATOR_BATCH_ROWS:
                if not reader.verify_locator_batch(keys, sealed=False):
                    raise SealError("hot identity overlaps sealed history")
                keys.clear()
        previous = bytes(row["event_hash"])
        expected += 1
    if (expected != reader.head + 1 or previous != reader.head_hash
            or not reader.verify_locator_batch(keys, sealed=False)):
        raise SealError("invalid hot head or identity")
    return reader.head - reader.prefix


def _seal_in_transaction(
    store: _HybridWriteStore, db: sqlite3.Connection, run_id: str, *,
    through_sequence: int, block_rows: int, codec: str,
    old: PrefixAnchor | None, key: bytes | None,
    omit_chain_hashes: bool = False,
    compact_hex_identifiers: bool = False,
    reference_trade_order_ids: bool = False,
    prepared: PreparedSeal | None = None,
) -> dict[str, int | bool | bytes]:
    """Rewrite verified evidence inside the caller's fenced write transaction."""
    if not db.in_transaction or db.execute("PRAGMA query_only").fetchone()[0] != 0:
        raise StorageError("seal requires an active writable transaction")
    if (type(omit_chain_hashes) is not bool
            or type(compact_hex_identifiers) is not bool
            or type(reference_trade_order_ids) is not bool):
        raise SealError("invalid seal encoding settings")
    reader = store._reader(run_id)
    if action_locator.locator_uses_run_id_elided_ranges(reader.version):
        # V15/V16 fix one compact event representation and one locator layout
        # so callers cannot accidentally publish mixed row layouts.
        omit_chain_hashes = True
        compact_hex_identifiers = True
    if compact_hex_identifiers and not omit_chain_hashes:
        raise SealError("compact identifiers require hashless ranges")
    if reference_trade_order_ids and not compact_hex_identifiers:
        raise SealError("trade order references require compact identifiers")
    prefix, head = reader.prefix, reader.head
    retry = old is not None and old.through_sequence < prefix == through_sequence
    if not retry and not prefix < through_sequence <= head:
        raise SealError("seal must advance the prefix within the committed head")
    if prepared is not None:
        if (prepared.through, prepared.block_rows, prepared.codec) != (
            through_sequence, block_rows, codec,
        ) or prepared.omit_chain_hashes != omit_chain_hashes or (
            prepared.compact_hex_identifiers != compact_hex_identifiers
        ) or prepared.reference_trade_order_ids != reference_trade_order_ids:
            raise SealError("prepared seal settings differ")
        admit_prepared(prepared, reader)
    blocks = 0
    range_block_version_4_count = 0
    range_block_version_5_count = 0
    range_block_version_6_count = 0
    locator_bytes_written = 0
    previous_locator = reader._segmented_locator
    locator_snapshot: SegmentedLocator | KWaySegmentedLocator | None = previous_locator
    for first in range(prefix + 1, through_sequence + 1, block_rows):
        last = min(first + block_rows - 1, through_sequence)
        if prepared is None:
            keys: list[tuple[str, str, str, int]] = []
            block = build_hot_range(
                db, run_id, first, last, codec=codec, identity_sink=keys,
                omit_chain_hashes=omit_chain_hashes,
                compact_hex_identifiers=compact_hex_identifiers,
                reference_trade_order_ids=reference_trade_order_ids,
                omit_run_id=action_locator.locator_uses_run_id_elided_ranges(
                    reader.version,
                ),
            )
        else:
            block = prepared.blocks[blocks]
            keys = verify_prepared_block(db, block)
        range_block_version_4_count += int(block.version == TRADE_REFERENCE_VERSION)
        range_block_version_5_count += int(block.version == COMPACT_ACTION_HEX_VERSION)
        range_block_version_6_count += int(block.version == 6)
        with profile_stage("sqlite_write") as sample:
            block_values = astuple(block)
            db.execute(
                f"INSERT INTO sealed_blocks ({FIELDS}) VALUES ({','.join('?' * 14)})",
                block_values,
            )
            write_bytes = row_input_bytes(block_values)
            if reader.version == VERSION:
                db.executemany("INSERT INTO sealed_actions VALUES (?,?,?,?)", keys)
            elif reader.version == action_locator.SINGLE_RUN_FINGERPRINT_VERSION:
                db.executemany(
                    "INSERT INTO sealed_action_fingerprint_rows VALUES (?,?)",
                    ((action_locator.action_fingerprint(pid, aid), seq)
                     for _, pid, aid, seq in keys),
                )
            elif reader.version in (
                action_locator.SEGMENTED_SINGLE_RUN_VERSION,
                action_locator.K_WAY_SINGLE_RUN_VERSION,
            ):
                if locator_snapshot is None:
                    raise SealError("segmented locator snapshot is missing")
                with profile_stage("locator_key_build") as locator_sample:
                    locator_rows = sorted(
                        (action_locator.action_fingerprint(
                            pid, aid, digest_size=locator_snapshot.fingerprint_bytes,
                        ), sequence)
                        for _, pid, aid, sequence in keys
                    )
                    if locator_sample is not None:
                        locator_sample.input_bytes = sum(
                            row_input_bytes(key) for key in keys
                        )
                        locator_sample.output_bytes = len(locator_rows) * (
                            locator_snapshot.fingerprint_bytes + 8
                        )
                locator_snapshot, written = locator_snapshot.append(
                    last, locator_rows, count=len(locator_rows),
                )
                locator_bytes_written += written
            elif reader.version == action_locator.RUN_SLOT_LOCATOR_VERSION:
                db.executemany(
                    "INSERT INTO sealed_action_fingerprint_rows VALUES (?,?,?)",
                    ((reader._locator_owner, action_locator.action_fingerprint(pid, aid), seq)
                     for _, pid, aid, seq in keys),
                )
            elif reader.version == action_locator.SINGLE_RUN_ROW_LOCATOR_VERSION:
                db.executemany(
                    "INSERT INTO sealed_action_fingerprint_single VALUES (?,?)",
                    ((action_locator.action_fingerprint(
                        pid, aid,
                        digest_size=action_locator.SINGLE_RUN_ROW_FINGERPRINT_BYTES,
                    ), seq)
                     for _, pid, aid, seq in keys),
                )
            else:
                db.executemany(
                    "INSERT INTO sealed_action_fingerprints VALUES (?,?,?)",
                    ((rid, action_locator.action_fingerprint(pid, aid), seq)
                     for rid, pid, aid, seq in keys),
                )
            removed = db.execute(
                "DELETE FROM timeline WHERE run_id=? AND sequence BETWEEN ? AND ?",
                (run_id, first, last),
            ).rowcount
            if removed != last - first + 1:
                raise SealError("unexpected hot row removal count")
            db.execute(
                "UPDATE sealed_prefix SET last_sequence=?,head_hash=? WHERE run_id=?",
                (last, block.head_hash, run_id),
            )
            if sample is not None:
                sample.input_bytes = write_bytes
                sample.output_bytes = write_bytes
            add_sql_transaction_bytes(write_bytes)
        blocks += 1
    if reader.version in (
        action_locator.SEGMENTED_SINGLE_RUN_VERSION,
        action_locator.K_WAY_SINGLE_RUN_VERSION,
    ):
        if previous_locator is None or locator_snapshot is None:
            raise SealError("segmented locator snapshot is missing")
        try:
            with profile_stage("sqlite_write") as sample:
                if reader.version == action_locator.K_WAY_SINGLE_RUN_VERSION:
                    if not isinstance(previous_locator, KWaySegmentedLocator) or not isinstance(
                        locator_snapshot, KWaySegmentedLocator,
                    ):
                        raise SealError("k-way locator snapshot is invalid")
                    persist_kway_locator(db, previous_locator, locator_snapshot)
                else:
                    if not isinstance(previous_locator, SegmentedLocator) or not isinstance(
                        locator_snapshot, SegmentedLocator,
                    ):
                        raise SealError("binary-carry locator snapshot is invalid")
                    persist_segments(db, previous_locator, locator_snapshot)
                written_bytes = locator_snapshot.bytes
                if sample is not None:
                    sample.input_bytes = written_bytes
                    sample.output_bytes = written_bytes
                add_sql_transaction_bytes(written_bytes)
        except ValueError as exc:
            raise SealError("could not publish segmented locator") from exc
        store._invalidate_segment_locator_cache()
    if db.execute(
        "SELECT 1 FROM action_trades WHERE run_id=? AND sequence<=?",
        (run_id, through_sequence),
    ).fetchone() is not None:
        raise SealError("sealed trade rows were not removed")
    if not store.verify_hash_chain(run_id):
        raise SealError("sealed hybrid evidence did not verify")
    with profile_stage("foreign_key_check") as sample:
        if sample is not None:
            sample.input_bytes = _profiled_database_bytes(store.path)
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise SealError("hybrid foreign key violation")
    with profile_stage("integrity_check") as sample:
        if sample is not None:
            sample.input_bytes = _profiled_database_bytes(store.path)
        if [tuple(row) for row in db.execute("PRAGMA integrity_check")] != [("ok",)]:
            raise SealError("hybrid integrity violation")
    after = store._reader(run_id)
    if after.head != head or after.head_hash != reader.head_hash:
        raise SealError("sealing changed committed head")
    next_token = (
        _advance_seal_anchor(db, after, old, key)
        if old is not None and key is not None else None
    )
    free = int(db.execute("PRAGMA freelist_count").fetchone()[0])
    size = int(db.execute("PRAGMA page_size").fetchone()[0])
    report: dict[str, int | bool | bytes] = {
        "previous_prefix": prefix, "sealed_through": through_sequence,
        "head_sequence": head, "new_blocks": blocks,
        "reusable_free_page_bytes": free * size, "verified": True,
        "omitted_chain_hashes": omit_chain_hashes,
        "locator_segment_count": (
            len(locator_snapshot.segments) if locator_snapshot is not None else 0
        ),
        "locator_payload_bytes": (
            locator_snapshot.bytes if locator_snapshot is not None else 0
        ),
        "locator_fingerprint_bits": (
            locator_snapshot.fingerprint_bytes * 8
            if locator_snapshot is not None else
            64 if reader.version == action_locator.RUN_SLOT_LOCATOR_VERSION else
            action_locator.SINGLE_RUN_ROW_FINGERPRINT_BYTES * 8
            if reader.version == action_locator.SINGLE_RUN_ROW_LOCATOR_VERSION else 0
        ),
        "locator_segment_bytes_written": locator_bytes_written,
        "range_block_version_4_count": range_block_version_4_count,
        "range_block_version_5_count": range_block_version_5_count,
        "range_block_version_6_count": range_block_version_6_count,
    }
    if next_token is not None:
        report["anchor_token"] = next_token
    return report


def _validate_seal_request(
    through_sequence: int, block_rows: int, anchor_token: bytes | None, key: bytes | None,
) -> PrefixAnchor | None:
    if (
        type(through_sequence) is not int or through_sequence < 1
        or type(block_rows) is not int or not 1 <= block_rows <= 16384
    ):
        raise ValueError("invalid seal range")
    if (anchor_token is None) != (key is None):
        raise ValueError("anchor token and key must be supplied together")
    if anchor_token is not None and key is not None:
        return decode_anchor(anchor_token, key)
    return None


def seal_hybrid_hot(
    path: Path, run_id: str, *, through_sequence: int,
    block_rows: int = 1024, codec: str = "deflate",
    anchor_token: bytes | None = None, key: bytes | None = None,
    omit_chain_hashes: bool = False,
    compact_hex_identifiers: bool = False,
    reference_trade_order_ids: bool = False,
) -> dict[str, int | bool | bytes]:
    """Seal a standalone candidate's hot suffix, without a V8 source.

    Separate offline operator session, full semantic recovery (including chain
    and locator verification) and post-seal full verification in the same
    transaction. All compressed blocks are byte-exact; no VACUUM or full clone.
    """
    old = _validate_seal_request(through_sequence, block_rows, anchor_token, key)
    with _operator_store(path) as store:
        with store.transaction() as db:
            _recover_seal_start(store, db, run_id)
            report = _seal_in_transaction(
                store, db, run_id, through_sequence=through_sequence,
                block_rows=block_rows, codec=codec,
                omit_chain_hashes=omit_chain_hashes,
                compact_hex_identifiers=compact_hex_identifiers,
                reference_trade_order_ids=reference_trade_order_ids,
                old=old, key=key,
            )
        return report
