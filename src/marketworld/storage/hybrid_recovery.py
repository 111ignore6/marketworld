"""Direct, read-only semantic recovery of isolated hybrid candidates.

The normal RunManager replay and checkpoint validation are reused unchanged.
No rehydrated database, temporary row table or writable V9 service is created.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from threading import RLock
from typing import Any, cast

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.participants.service import RunManager
from marketworld.storage.event_blocks import Row
from marketworld.storage.evidence_reader import (
    LOCATOR_BATCH_ROWS,
    READABLE_VERSIONS,
    EvidenceReader,
)
from marketworld.storage.seal_audit_cache import SealAuditCache
from marketworld.storage.sealed_range import HASHLESS_VERSIONS, SealError
from marketworld.storage.sqlite import SQLiteStore, StorageError
from marketworld.storage.stage_profile import profile_stage, stage_profile_active
from marketworld.storage.wire_schema import TIMELINE

_TIMELINE_NAMES = tuple(name for name, _ in TIMELINE)
MAX_CACHED_REGISTRATIONS = 4096
# Hash validation reads this sequence only; keep the hot-path empty value immutable.
_EMPTY_TRADE_FIELDS: tuple[dict[str, object], ...] = ()


def _project_trade(row: Row) -> dict[str, object]:
    """Project the frozen TRADES wire layout without an intermediate mapping."""
    (
        _, _, _, trade_id, instrument_id, buyer_id, seller_id, price_ticks,
        quantity, buy_order_id, sell_order_id, executed_at,
    ) = row
    return {
        "trade_id": trade_id,
        "instrument_id": instrument_id,
        "buyer_id": buyer_id,
        "seller_id": seller_id,
        "price_ticks": price_ticks,
        "quantity": quantity,
        "buy_order_id": buy_order_id,
        "sell_order_id": sell_order_id,
        "executed_at": executed_at,
    }


class _HybridReadStore(SQLiteStore):
    """Internal adapter used only by the offline recovery entry point."""

    _owns_connection = True
    # Explicit lab opt-in only. A fresh independent recovery always fully audits.
    _seal_audit_cache: SealAuditCache | None = None

    def __init__(self, path: Path, *, snapshot: sqlite3.Connection | None = None) -> None:
        self.path = str(path)
        self._lock = RLock()
        self._closed = False
        self._markers: dict[str, int | None] = {}
        self._admitted_reader: EvidenceReader | None = None
        # One verified run only; never retain a full timeline or fill history.
        self._verified_registrations: tuple[str, tuple[tuple[int, str], ...]] | None = None
        self._owns_connection = snapshot is None
        self._connection = snapshot if snapshot is not None else sqlite3.connect(
            path.resolve(strict=True).as_uri() + "?mode=ro", uri=True,
            isolation_level=None,
        )
        self._connection.row_factory = sqlite3.Row
        try:
            if self._owns_connection:
                self._connection.execute("PRAGMA query_only=ON")
                self._connection.execute("BEGIN")
            elif not self._connection.in_transaction:
                raise StorageError("hybrid recovery requires an active snapshot")
            if self._connection.execute("PRAGMA user_version").fetchone()[0] not in (
                READABLE_VERSIONS
            ):
                raise StorageError(
                    "direct recovery requires an isolated supported hybrid schema"
                )
            database_bytes = 0
            if stage_profile_active() and self.path != ":memory:":
                try:
                    database_bytes = Path(self.path).stat().st_size
                except OSError:
                    pass
            with profile_stage("foreign_key_check") as sample:
                if sample is not None:
                    sample.input_bytes = database_bytes
                if self._connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise StorageError("hybrid foreign key violation")
            with profile_stage("integrity_check") as sample:
                if sample is not None:
                    sample.input_bytes = database_bytes
                if [tuple(row) for row in self._connection.execute("PRAGMA integrity_check")] != [
                    ("ok",)
                ]:
                    raise StorageError("hybrid integrity violation")
        except BaseException:
            if self._owns_connection:
                self._connection.close()
            self._closed = True
            raise

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                if self._owns_connection:
                    self._connection.rollback()
                    self._connection.close()
                self._closed = True

    def _reader(self, run_id: str) -> EvidenceReader:
        self._ensure_open()
        reader = self._admitted_reader
        if reader is not None and reader.run_id == run_id:
            return reader
        return EvidenceReader(self._connection, run_id)

    @staticmethod
    def _event_fields(raw: Row) -> dict[str, Any]:
        return dict(zip(_TIMELINE_NAMES, raw, strict=True))

    def _fill_fields(self, fills: tuple[Row, ...]) -> list[dict[str, object]]:
        return [_project_trade(row) for row in fills]

    def _record(
        self, raw: Row, fills: tuple[Row, ...], previous: bytes | None, include_trades: bool,
        *, event_fields: dict[str, Any] | None = None,
    ) -> dict[str, object]:
        row = self._event_fields(raw) if event_fields is None else event_fields
        result: dict[str, object] = {
            "sequence": row["sequence"],
            "tick": row["tick"],
            "event_type": row["event_type"],
            "participant_id": row["participant_id"],
            "action_id": row["action_id"],
            "request_hash": self._decode_request_hash(row["request_hash"]),
            "payload": self._decode_stored_payload(
                str(row["event_type"]), str(row["payload_json"]),
                row["payload_blob"], int(row["hash_version"]),
            ),
            "accepted": None if row["accepted"] is None else bool(row["accepted"]),
            "response": self._decode_response_value(row["response_json"]),
            "previous_hash": previous,
            "event_hash": bytes(row["event_hash"]),
            "hash_version": row["hash_version"],
        }
        if include_trades:
            result["trades"] = self._fill_fields(fills)
        return result

    def verify_hash_chain(self, run_id: str) -> bool:
        return self._verify_hash_chain(run_id)

    def verify_hash_chain_with_events(
        self,
        run_id: str,
        event_visitor: Callable[[dict[str, object]], None],
        *,
        through_sequence: int | None = None,
    ) -> bool:
        """Visit a verified prefix during the read-only hash-chain scan."""
        if through_sequence is not None and (
            type(through_sequence) is not int or through_sequence < 0
        ):
            raise ValueError("verified event prefix must be a non-negative sequence")
        return self._verify_hash_chain(run_id, event_visitor, through_sequence)

    def _verify_hash_chain(
        self,
        run_id: str,
        event_visitor: Callable[[dict[str, object]], None] | None = None,
        through_sequence: int | None = None,
    ) -> bool:
        input_bytes = 0
        if stage_profile_active() and self.path != ":memory:":
            try:
                input_bytes = Path(self.path).stat().st_size
            except OSError:
                pass
        with profile_stage("hash_verification") as sample:
            if sample is not None:
                sample.input_bytes = input_bytes
            valid = self._verify_hash_chain_impl(run_id, event_visitor, through_sequence)
            return valid

    def _verify_hash_chain_impl(
        self,
        run_id: str,
        event_visitor: Callable[[dict[str, object]], None] | None = None,
        through_sequence: int | None = None,
    ) -> bool:
        with self._lock:
            self._markers.pop(run_id, None)
            self._admitted_reader = None
            self._verified_registrations = None
            try:
                reader = self._reader(run_id)
                # Hashless v2-v4 blocks are decoded into reconstructed event hashes,
                # and decode_range verifies every event plus the block head. The
                # catalog then authenticates the complete sequence of block
                # anchors. Verify that catalog before allowing the scan to rely
                # on those checks.
                reader.verify_range_catalog()
                cache = self._seal_audit_cache if event_visitor is None else None
                hashless_placeholders = ",".join("?" for _ in HASHLESS_VERSIONS)
                hashless_prefix_verified = (
                    cache is None
                    and reader.prefix > 0
                    and self._connection.execute(
                        "SELECT 1 FROM sealed_blocks WHERE run_id=? "
                        f"AND version NOT IN ({hashless_placeholders}) LIMIT 1",
                        (run_id, *HASHLESS_VERSIONS),
                    ).fetchone() is None
                )
                if self._connection.execute(
                    "SELECT 1 FROM timeline WHERE run_id=? AND sequence<=?",
                    (run_id, reader.prefix),
                ).fetchone() is not None:
                    return False
                previous: bytes | None = None
                expected = 1
                locator_count = 0
                marker = None
                registrations: list[tuple[int, str]] | None = []
                sealed_keys: list[tuple[str, str, int]] = []
                hot_keys: list[tuple[str, str, int]] = []
                if cache is not None:
                    def check(raw: Row, fills: tuple[Row, ...], anchor: bytes | None) -> bool:
                        trades = (
                            self._fill_fields(fills) if fills else _EMPTY_TRADE_FIELDS
                        )
                        return self._matches_event_hash(
                            self._event_fields(raw), run_id, anchor,
                            cast(list[dict[str, object]], trades),
                        )

                    for summary in cache.summaries(reader, check):
                        if summary.first != expected:
                            return False
                        expected = summary.last + 1
                        previous = summary.head
                        if summary.marker is not None:
                            marker = summary.marker
                        if registrations is not None:
                            if len(registrations) + len(summary.registrations) > (
                                MAX_CACHED_REGISTRATIONS
                            ):
                                registrations = None
                            else:
                                registrations.extend(summary.registrations)
                        locator_count += len(summary.keys)
                        for key in summary.keys:
                            sealed_keys.append(key)
                            if len(sealed_keys) == LOCATOR_BATCH_ROWS:
                                if not reader.verify_locator_batch(sealed_keys, sealed=True):
                                    return False
                                sealed_keys.clear()
                for raw, fills in reader.events(expected):
                    row = self._event_fields(raw)
                    trades = self._fill_fields(fills) if fills else _EMPTY_TRADE_FIELDS
                    if row["sequence"] != expected or (
                        not (hashless_prefix_verified and expected <= reader.prefix)
                        and not self._matches_event_hash(
                            row, run_id, previous,
                            cast(list[dict[str, object]], trades),
                        )
                    ):
                        return False
                    if row["event_type"] == "checkpoint_created":
                        marker = expected
                    if row["event_type"] == "participant_registered":
                        pid = row["participant_id"]
                        if not isinstance(pid, str) or not pid:
                            return False
                        if registrations is not None:
                            if len(registrations) < MAX_CACHED_REGISTRATIONS:
                                registrations.append((expected, pid))
                            else:
                                registrations = None
                    if row["participant_id"] is not None and row["action_id"] is not None:
                        is_sealed = expected <= reader.prefix
                        keys = sealed_keys if is_sealed else hot_keys
                        keys.append((row["participant_id"], row["action_id"], expected))
                        locator_count += int(is_sealed)
                        if len(keys) == LOCATOR_BATCH_ROWS:
                            if not reader.verify_locator_batch(keys, sealed=is_sealed):
                                return False
                            keys.clear()
                    if event_visitor is not None and (
                        through_sequence is None or expected <= through_sequence
                    ):
                        event_visitor(self._record(
                            raw, fills, previous, False, event_fields=row,
                        ))
                    previous = bytes(row["event_hash"])
                    expected += 1
                if not reader.verify_locator_batch(sealed_keys, sealed=True):
                    return False
                if not reader.verify_locator_batch(hot_keys, sealed=False):
                    return False
                count = reader.locator_count()
                if (
                    expected <= 1 or expected - 1 != reader.head
                    or previous != reader.head_hash or locator_count != count
                ):
                    return False
                reader.verify_locator_collisions()
                if self._connection.execute("PRAGMA query_only").fetchone()[0] == 1:
                    reader.admit_indexed_ranges()
                    self._admitted_reader = reader
                self._markers[run_id] = marker
                if registrations is not None:
                    self._verified_registrations = (run_id, tuple(registrations))
                return True
            except (SealError, StorageError, ValueError, TypeError, sqlite3.Error):
                return False

    def iter_timeline(
        self, run_id: str, batch_size: int = 512, include_trades: bool = False,
        after_sequence: int = 0,
    ) -> Iterator[dict[str, object]]:
        if batch_size <= 0 or after_sequence < 0:
            raise ValueError("invalid timeline iteration bounds")
        with self._lock:
            reader = self._reader(run_id)
            previous: bytes | None = None
            if after_sequence:
                anchor = reader.timeline_at(after_sequence)
                if anchor is None:
                    raise StorageError("timeline replay cursor does not exist")
                previous = cast(bytes, anchor[12])
            events: Iterator[tuple[Row, tuple[Row, ...]]]
            if include_trades:
                events = reader.events(after_sequence + 1)
            else:
                events = ((raw, ()) for raw in reader.timeline(after_sequence + 1))
            for raw, fills in events:
                yield self._record(raw, fills, previous, include_trades)
                previous = cast(bytes, raw[12])

    def timeline_record(
        self, run_id: str, sequence: int, include_trades: bool = True,
    ) -> dict[str, object] | None:
        if sequence <= 0:
            raise ValueError("timeline sequence must be positive")
        with self._lock:
            reader = self._reader(run_id)
            raw = reader.timeline_at(sequence)
            if raw is None:
                return None
            previous = None
            if sequence > 1:
                anchor = reader.timeline_at(sequence - 1)
                if anchor is None:
                    raise StorageError("missing timeline predecessor")
                previous = cast(bytes, anchor[12])
            fills = tuple(reader.trades(sequence, sequence)) if include_trades else ()
            return self._record(raw, fills, previous, include_trades)

    def _action_record_from_reader(
        self, reader: EvidenceReader, participant_id: str, action_id: str,
    ) -> dict[str, object] | None:
        raw = reader.action(participant_id, action_id)
        if raw is None:
            return None
        sequence = cast(int, raw[1])
        previous = None
        if sequence > 1:
            anchor = reader.timeline_at(sequence - 1)
            if anchor is None:
                raise StorageError("missing timeline predecessor")
            previous = cast(bytes, anchor[12])
        record = self._record(raw, tuple(reader.trades(sequence, sequence)), previous, True)
        # Reuse the original evidence row and reader; preserve the V8 receipt contract.
        return {
            "run_id": reader.run_id, **{
                key: value for key, value in record.items()
                if key not in {"previous_hash", "event_hash", "hash_version"}
            },
        }

    def action_record(
        self, run_id: str, participant_id: str, action_id: str,
    ) -> dict[str, object] | None:
        with self._lock:
            return self._action_record_from_reader(
                self._reader(run_id), participant_id, action_id,
            )

    def iter_participant_registration_ids(
        self, run_id: str, through_sequence: int,
    ) -> Iterator[str]:
        with self._lock:
            reader = self._reader(run_id)
            reader._bounds(1, through_sequence)
            cached = self._verified_registrations
            if cached is not None and cached[0] == run_id:
                for sequence, participant_id in cached[1]:
                    if sequence > through_sequence:
                        break
                    yield participant_id
                return
            yield from reader.registration_ids(through_sequence)

    def iter_trade_records(
        self, run_id: str, through_sequence: int,
    ) -> Iterator[dict[str, object]]:
        with self._lock:
            for row in self._reader(run_id).trades(1, through_sequence):
                yield _project_trade(row)

    def iter_checkpoint_journal_trade_fields(
        self, run_id: str, through_sequence: int,
    ) -> Iterator[tuple[object, ...]]:
        """Yield only journal fields from already-normalized trade rows."""
        with self._lock:
            for row in self._reader(run_id).trades(1, through_sequence):
                yield (
                    row[3], row[4], row[5], row[6], row[7], row[8],
                )

    def latest_checkpoint_marker_sequence(self, run_id: str) -> int | None:
        with self._lock:
            if run_id not in self._markers and not self.verify_hash_chain(run_id):
                raise StorageError("cannot locate marker in invalid hybrid history")
            return self._markers[run_id]


def recover_hybrid(path: Path) -> dict[str, Any]:
    """Validate and directly replay V9 into memory; publish only state digests."""
    return _recover_hybrid(path)


def _recover_hybrid(
    path: Path, snapshot: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    store = _HybridReadStore(path, snapshot=snapshot)
    try:
        manager = RunManager(store)
        runs = {}
        for record in store.list_runs():
            run_id = str(record["run_id"])
            run = manager.get_run(run_id)
            runs[run_id] = {
                "status": run.status.value,
                "current_tick": run.current_tick,
                "market_revision": run.market_revision,
                "head_sequence": store.timeline_head_sequence(run_id),
                "state_fingerprint": _state_fingerprint(run.export_state(include_journal=False)),
            }
        if not runs:
            raise StorageError("no runs in hybrid candidate")
        return {"verified": True, "direct_recovery": True, "runs": runs}
    finally:
        store.close()
