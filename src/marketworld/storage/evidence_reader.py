"""Isolated V9 evidence reader; never used by the production V8 store."""

from __future__ import annotations

import sqlite3
from bisect import bisect_left, bisect_right
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Sequence
from hashlib import sha256
from itertools import groupby
from typing import cast

from marketworld.storage import action_locator
from marketworld.storage.event_blocks import Row, row_input_bytes
from marketworld.storage.kway_locator_store import load_kway_locator
from marketworld.storage.locator_kernel import native_locator_kernel
from marketworld.storage.packed_locator import PackedLocator
from marketworld.storage.sealed_catalog import FIELDS
from marketworld.storage.sealed_range import (
    TIMELINE_SPEC,
    TRADE_SPEC,
    RangeBlock,
    SealError,
    _select_range,
    decode_range,
)
from marketworld.storage.segmented_locator import KWaySegmentedLocator, SegmentedLocator
from marketworld.storage.segmented_locator_store import load_segments

VERSION = 9
SUPPORTED_VERSIONS = (VERSION, action_locator.FINGERPRINT_VERSION)
MIGRATABLE_VERSIONS = (
    *SUPPORTED_VERSIONS, action_locator.SINGLE_RUN_FINGERPRINT_VERSION,
    action_locator.SEGMENTED_SINGLE_RUN_VERSION, action_locator.K_WAY_SINGLE_RUN_VERSION,
    action_locator.RUN_SLOT_LOCATOR_VERSION, action_locator.SINGLE_RUN_ROW_LOCATOR_VERSION,
)
READABLE_VERSIONS = (*MIGRATABLE_VERSIONS, action_locator.PACKED_SINGLE_RUN_FINGERPRINT_VERSION)
WRITABLE_VERSIONS = MIGRATABLE_VERSIONS
# Bound retained decoded input; this is not a process RSS limit.
CACHE_RAW_BYTES = 2 * 1024 * 1024
CACHE_ROWS = 4096
MAX_COLLISION_BUCKET = 64
LOCATOR_BATCH_ROWS = 128
MAX_LOOKUP_BATCH = 512
MAX_LOOKUP_RESULT_BYTES = 16 * 1024 * 1024
MAX_LOOKUP_KEY_BYTES = 4096
MAX_PACKED_LOCATOR_BYTES = 160_262_170


def _locator_query_error(_exc: ValueError) -> SealError:
    return SealError(
        "sealed fingerprint locator exceeded its query safety budget or failed validation",
    )


class ReceiptBlockCache:
    """Small LRU of decoded immutable blocks, not a cached storage snapshot.

    Every lookup must supply the complete current database block. Exact equality
    (including compressed bytes and metadata) is required even across groups.
    Only the owning store's locked action path uses this cache.
    """

    def __init__(self) -> None:
        self._entries: OrderedDict[
            tuple[str, int], tuple[RangeBlock, tuple[list[Row], list[Row]]]
        ] = OrderedDict()
        self._bytes = 0
        self._rows = 0

    @staticmethod
    def _weight(block: RangeBlock) -> tuple[int, int]:
        return (
            block.timeline_raw_bytes + block.trades_raw_bytes
            + len(block.timeline) + len(block.trades),
            block.timeline_count + block.trade_count,
        )

    def _remove(self, key: tuple[str, int]) -> None:
        block, _ = self._entries.pop(key)
        weight, rows = self._weight(block)
        self._bytes -= weight
        self._rows -= rows

    def decode(self, block: RangeBlock) -> tuple[list[Row], list[Row]]:
        key = (block.run_id, block.first_sequence)
        entry = self._entries.get(key)
        if entry is not None:
            if entry[0] == block:
                self._entries.move_to_end(key)
                return entry[1]
            self._remove(key)
        decoded = decode_range(block)
        weight, rows = self._weight(block)
        if weight <= CACHE_RAW_BYTES and rows <= CACHE_ROWS:
            while self._entries and (
                len(self._entries) >= 4 or self._bytes + weight > CACHE_RAW_BYTES
                or self._rows + rows > CACHE_ROWS
            ):
                self._remove(next(iter(self._entries)))
            self._entries[key] = (block, decoded)
            self._bytes += weight
            self._rows += rows
        return decoded


class EvidenceReader:
    """Read one consistent hybrid snapshot; callers own the read transaction."""

    def __init__(
        self, db: sqlite3.Connection, run_id: str,
        *, receipt_cache: ReceiptBlockCache | None = None,
        _segmented_locator_cache: SegmentedLocator | KWaySegmentedLocator | None = None,
    ) -> None:
        if not db.in_transaction:
            raise SealError("evidence reader requires a read transaction")
        # A single VM invocation admits the exact current schema and reads the
        # head/prefix. No layout certificate survives an action or transaction.
        head = db.execute(
            "SELECT r.head_sequence,r.head_hash,p.last_sequence,p.head_hash,"
            "(SELECT user_version FROM pragma_user_version),"
            "(SELECT COUNT(*) FROM sqlite_master WHERE type IN ('table','view') "
            "AND name IN ('sealed_actions','sealed_action_fingerprints','sealed_locator_pack',"
            "'sealed_locator_segments','sealed_locator_kway_segments',"
            "'sealed_action_fingerprint_single')),"
            "(SELECT name FROM sqlite_master WHERE type IN ('table','view') "
            "AND name IN ('sealed_actions','sealed_action_fingerprints','sealed_locator_pack',"
            "'sealed_locator_segments','sealed_locator_kway_segments',"
            "'sealed_action_fingerprint_single') "
            "LIMIT 1),"
            "(SELECT type FROM sqlite_master WHERE type IN ('table','view') "
            "AND name IN ('sealed_actions','sealed_action_fingerprints','sealed_locator_pack',"
            "'sealed_locator_segments','sealed_locator_kway_segments',"
            "'sealed_action_fingerprint_single') "
            "LIMIT 1) "
            "FROM runs r LEFT JOIN sealed_prefix p ON p.run_id=r.run_id WHERE r.run_id=?",
            (run_id,),
        ).fetchone()
        if head is None:
            raise SealError("unknown run")
        self.version: int = head[4]
        if self.version not in READABLE_VERSIONS:
            raise SealError(
                "evidence reader requires an isolated supported hybrid schema"
            )
        expected_locator = {
            VERSION: "sealed_actions",
            action_locator.FINGERPRINT_VERSION: "sealed_action_fingerprints",
            action_locator.SINGLE_RUN_FINGERPRINT_VERSION: "sealed_action_fingerprints",
            action_locator.PACKED_SINGLE_RUN_FINGERPRINT_VERSION: "sealed_locator_pack",
            action_locator.SEGMENTED_SINGLE_RUN_VERSION: "sealed_locator_segments",
            action_locator.K_WAY_SINGLE_RUN_VERSION: "sealed_locator_kway_segments",
            action_locator.RUN_SLOT_LOCATOR_VERSION: "sealed_action_fingerprint_rows",
            action_locator.SINGLE_RUN_ROW_LOCATOR_VERSION: "sealed_action_fingerprint_single",
        }[self.version]
        expected_object_type = (
            "view" if self.version == action_locator.SINGLE_RUN_FINGERPRINT_VERSION else "table"
        )
        if self.version == action_locator.RUN_SLOT_LOCATOR_VERSION:
            slot_object = db.execute(
                "SELECT type FROM sqlite_master WHERE name=?",
                (expected_locator,),
            ).fetchone()
            if head[5] != 0 or slot_object is None or slot_object[0] != "table":
                raise SealError("hybrid action locator layout mismatch")
        elif head[5] != 1 or head[6] != expected_locator or head[7] != expected_object_type:
            raise SealError("hybrid action locator layout mismatch")
        self._locator_table = expected_locator
        self.db = db
        self.run_id = run_id
        self._locator_owner_column: str | None = "run_id"
        self._locator_owner: str | int | None = run_id
        if self.version == action_locator.RUN_SLOT_LOCATOR_VERSION:
            directory_count = int(db.execute(
                "SELECT COUNT(*) FROM sealed_action_fingerprint_runs",
            ).fetchone()[0])
            directory = db.execute(
                "SELECT run_slot FROM sealed_action_fingerprint_runs WHERE run_id=?",
                (run_id,),
            ).fetchone()
            if (
                directory is None or type(directory[0]) is not int or directory[0] <= 0
                or directory_count != int(db.execute(
                    "SELECT COUNT(*) FROM sealed_prefix",
                ).fetchone()[0])
                or int(db.execute(
                    "SELECT COUNT(*) FROM sealed_action_fingerprint_runs d "
                    "LEFT JOIN sealed_prefix p ON p.run_id=d.run_id "
                    "WHERE p.run_id IS NULL",
                ).fetchone()[0]) != 0
            ):
                raise SealError("invalid run-slot locator directory")
            self._locator_table = "sealed_action_fingerprint_rows"
            self._locator_owner_column = "run_slot"
            self._locator_owner = directory[0]
        elif self.version == action_locator.SINGLE_RUN_ROW_LOCATOR_VERSION:
            if (
                int(db.execute("SELECT COUNT(*) FROM runs").fetchone()[0]) != 1
                or tuple(tuple(row) for row in db.execute(
                    "SELECT run_id FROM sealed_prefix LIMIT 2",
                ).fetchall()) != ((run_id,),)
                or tuple(tuple(row) for row in db.execute(
                    "SELECT name,type,wr FROM pragma_table_list "
                    "WHERE name='sealed_action_fingerprint_single'",
                ).fetchall()) != (("sealed_action_fingerprint_single", "table", 1),)
            ):
                raise SealError(
                    "single-run locator requires one run, its sealed prefix, "
                    "and a WITHOUT ROWID table",
                )
            columns = tuple(tuple(row) for row in db.execute(
                'SELECT name,type,"notnull",pk FROM pragma_table_info '
                "('sealed_action_fingerprint_single') ORDER BY cid",
            ).fetchall())
            if columns != (("fingerprint", "BLOB", 1, 1), ("sequence", "INTEGER", 1, 2)):
                raise SealError("single-run locator column layout mismatch")
            self._locator_owner_column = None
            self._locator_owner = None
        self._indexed_ranges = False
        self._receipt_cache = receipt_cache
        self._cached_block: RangeBlock | None = None
        self._cached_rows: tuple[list[Row], list[Row]] | None = None
        self._packed_locator: PackedLocator | None = None
        self._segmented_locator: SegmentedLocator | KWaySegmentedLocator | None = None
        self.head: int = head[0]
        self.head_hash: bytes = head[1]
        self.prefix: int = head[2] if head[2] is not None else 0
        self.prefix_hash: bytes | None = head[3]
        if self.version == action_locator.PACKED_SINGLE_RUN_FINGERPRINT_VERSION:
            self._packed_locator = self._load_packed_locator()
        if self.version in (
            action_locator.SEGMENTED_SINGLE_RUN_VERSION,
            action_locator.K_WAY_SINGLE_RUN_VERSION,
        ):
            if self.db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] != 1:
                raise SealError("segmented locator requires exactly one run")
            if _segmented_locator_cache is not None:
                expected_cache_type = (
                    KWaySegmentedLocator
                    if self.version == action_locator.K_WAY_SINGLE_RUN_VERSION
                    else SegmentedLocator
                )
                if (
                    not isinstance(_segmented_locator_cache, expected_cache_type)
                    or _segmented_locator_cache.through != self.prefix
                ):
                    raise SealError("cached segmented locator does not cover the sealed prefix")
                self._segmented_locator = _segmented_locator_cache
            else:
                try:
                    self._segmented_locator = (
                        load_kway_locator(self.db, self.prefix)
                        if self.version == action_locator.K_WAY_SINGLE_RUN_VERSION else
                        load_segments(self.db, self.prefix)
                    )
                except ValueError as exc:
                    raise SealError("invalid segmented locator") from exc
        elif _segmented_locator_cache is not None:
            raise SealError("segmented locator cache supplied for another schema")
        if (
            not 0 <= self.prefix <= self.head
            or (self.prefix == 0) != (self.prefix_hash is None)
        ):
            raise SealError("invalid sealed prefix boundary")

    def _load_packed_locator(self) -> PackedLocator:
        metadata = self.db.execute(
            "SELECT row_count,maximum_sequence,length(payload),payload_sha256 "
            "FROM sealed_locator_pack WHERE slot=0",
        ).fetchone()
        if (
            metadata is None or type(metadata[0]) is not int or not 0 <= metadata[0] <= 10_000_000
            or type(metadata[1]) is not int or not 0 <= metadata[1] <= (1 << 63) - 1
            or type(metadata[2]) is not int or not 0 <= metadata[2] <= MAX_PACKED_LOCATOR_BYTES
            or not isinstance(metadata[3], bytes) or len(metadata[3]) != 32
            or self.db.execute("SELECT COUNT(*) FROM sealed_locator_pack").fetchone()[0] != 1
        ):
            raise SealError("invalid packed locator metadata")
        payload = self.db.execute(
            "SELECT payload FROM sealed_locator_pack WHERE slot=0",
        ).fetchone()[0]
        if (
            not isinstance(payload, bytes) or len(payload) != metadata[2]
            or sha256(payload).digest() != metadata[3]
        ):
            raise SealError("packed locator digest or length mismatch")
        try:
            locator = PackedLocator.open(payload)
        except ValueError as exc:
            raise SealError("invalid packed locator format") from exc
        if locator.count != metadata[0] or locator.maximum != metadata[1]:
            raise SealError("packed locator dimensions differ from metadata")
        return locator

    def _binary_locator(
        self,
    ) -> PackedLocator | SegmentedLocator | KWaySegmentedLocator | None:
        if self._segmented_locator is not None:
            return self._segmented_locator
        return self._packed_locator

    def _action_fingerprint(self, participant_id: str, action_id: str) -> bytes:
        locator = self._binary_locator()
        digest_size = (
            locator.fingerprint_bytes if locator is not None else
            action_locator.SINGLE_RUN_ROW_FINGERPRINT_BYTES
            if self.version == action_locator.SINGLE_RUN_ROW_LOCATOR_VERSION else 8
        )
        if digest_size == 8:
            return action_locator.action_fingerprint(participant_id, action_id)
        return action_locator.action_fingerprint(
            participant_id, action_id, digest_size=digest_size,
        )

    @property
    def _locator_scope_sql(self) -> str:
        if self._locator_owner_column is None:
            return "1"
        return f"{self._locator_owner_column}=?"

    @property
    def _locator_scope_params(self) -> tuple[str | int, ...]:
        if self._locator_owner_column is None:
            return ()
        if self._locator_owner is None:
            raise SealError("locator owner metadata is missing")
        return (self._locator_owner,)

    def _locator_scope_sql_for(self, alias: str) -> str:
        if self._locator_owner_column is None:
            return "1"
        return f"{alias}.{self._locator_owner_column}=?"

    def admit_indexed_ranges(self) -> None:
        """Validate every range boundary before enabling a primary-key seek.

        Only use in an operator-owned query-only read snapshot. This admission
        checks metadata coverage/anchors, not the semantic hash chain or all
        compressed bytes; every accessed block still undergoes normal decode.
        """
        self._indexed_ranges = False
        if not self.db.in_transaction or self.db.execute("PRAGMA query_only").fetchone()[0] != 1:
            raise SealError("indexed range admission requires a query-only snapshot")
        self.verify_range_catalog()
        self._indexed_ranges = True

    def verify_range_catalog(self) -> None:
        """Verify complete coverage without enabling an indexed read path."""
        if not self.db.in_transaction:
            raise SealError("catalog verification requires a transaction")
        expected = 1
        previous = None
        for first, last, anchor, head in self.db.execute(
            "SELECT first_sequence,last_sequence,previous_hash,head_hash "
            "FROM sealed_blocks WHERE run_id=? ORDER BY first_sequence",
            (self.run_id,),
        ):
            if (
                type(first) is not int or type(last) is not int
                or first != expected or not first <= last <= self.prefix
                or anchor != previous or not isinstance(head, bytes) or len(head) != 32
            ):
                raise SealError("invalid sealed block catalog coverage or anchor")
            expected = last + 1
            previous = head
        if expected != self.prefix + 1 or previous != self.prefix_hash:
            raise SealError("sealed block catalog does not cover the committed prefix")

    def _blocks(self, first: int, last: int) -> Iterator[RangeBlock]:
        if self._indexed_ranges:
            # After complete catalog admission the only overlapping predecessor
            # is MAX(first_sequence <= first); retain exact decoder validation.
            anchor = self.db.execute(
                "SELECT first_sequence FROM sealed_blocks WHERE run_id=? "
                "AND first_sequence<=? ORDER BY first_sequence DESC LIMIT 1",
                (self.run_id, first),
            ).fetchone()
            if anchor is None:
                raise SealError("missing sealed range predecessor")
            cursor = self.db.execute(
                f"SELECT {FIELDS} FROM sealed_blocks WHERE run_id=? "
                "AND first_sequence>=? AND first_sequence<=? ORDER BY first_sequence",
                (self.run_id, anchor[0], last),
            )
        else:
            cursor = self.db.execute(
                f"SELECT {FIELDS} FROM sealed_blocks WHERE run_id=? "
                "AND last_sequence>=? AND first_sequence<=? ORDER BY first_sequence",
                (self.run_id, first, last),
            )
        for row in cursor:
            yield RangeBlock(*row)

    def _decode(self, block: RangeBlock) -> tuple[list[Row], list[Row]]:
        if self._receipt_cache is not None:
            return self._receipt_cache.decode(block)
        # Compare the complete immutable block (metadata and payload), not just
        # its claimed digest. A changed/corrupt block must be validated anew.
        if block == self._cached_block and self._cached_rows is not None:
            return self._cached_rows
        self._cached_block = None
        self._cached_rows = None
        decoded = decode_range(block)
        if (
            block.timeline_raw_bytes + block.trades_raw_bytes <= CACHE_RAW_BYTES
            and block.timeline_count + block.trade_count <= CACHE_ROWS
        ):
            self._cached_block = block
            self._cached_rows = decoded
        return decoded

    def _bounds(self, first: int, last: int | None) -> tuple[int, int]:
        stop = self.head if last is None else last
        if (
            type(first) is not int or type(stop) is not int
            or first < 1 or not 0 <= stop <= self.head
        ):
            raise SealError("invalid evidence range")
        return first, stop

    def timeline(self, first: int = 1, last: int | None = None) -> Iterator[Row]:
        first, stop = self._bounds(first, last)
        if stop < first:
            return
        expected = first
        previous: bytes | None = None
        if first <= self.prefix:
            for block in self._blocks(first, min(stop, self.prefix)):
                if previous is not None and block.previous_hash != previous:
                    raise SealError("sealed block anchor mismatch")
                if block.last_sequence > self.prefix:
                    raise SealError("block extends beyond sealed prefix")
                timeline, _ = self._decode(block)
                for row in timeline:
                    sequence = cast(int, row[1])
                    if not first <= sequence <= stop:
                        continue
                    if sequence != expected:
                        raise SealError("sealed timeline gap or overlap")
                    if sequence == self.head and row[12] != self.head_hash:
                        raise SealError("committed head mismatch")
                    yield row
                    expected += 1
                previous = block.head_hash
            if expected != min(stop, self.prefix) + 1:
                raise SealError("missing sealed timeline")
            if stop >= self.prefix and previous != self.prefix_hash:
                raise SealError("sealed prefix head mismatch")
        for record in _select_range(
            self.db, TIMELINE_SPEC, self.run_id, max(first, self.prefix + 1), stop,
        ):
            row = cast(Row, tuple(record))
            if row[1] != expected:
                raise SealError("hot timeline gap or overlap")
            if expected == self.head and row[12] != self.head_hash:
                raise SealError("committed head mismatch")
            yield row
            expected += 1
        if expected != stop + 1:
            raise SealError("missing timeline suffix")

    def trades(self, first: int = 1, last: int | None = None) -> Iterator[Row]:
        first, stop = self._bounds(first, last)
        if stop < first:
            return
        expected = first
        previous: bytes | None = None
        if first <= self.prefix:
            for block in self._blocks(first, min(stop, self.prefix)):
                if (
                    block.first_sequence > expected or block.last_sequence < expected
                    or block.last_sequence > self.prefix
                    or (previous is not None and (
                        block.first_sequence != expected or block.previous_hash != previous
                    ))
                ):
                    raise SealError("sealed trade range gap or overlap")
                _, trades = self._decode(block)
                # Decoding verifies ascending sequence and contiguous fill indexes.
                # Interior ranges need no search; boundary ranges use binary seeks.
                if first <= block.first_sequence and block.last_sequence <= stop:
                    yield from trades
                else:
                    low = bisect_left(trades, first, key=lambda row: cast(int, row[1]))
                    high = bisect_right(trades, stop, key=lambda row: cast(int, row[1]))
                    yield from trades[low:high]
                expected = block.last_sequence + 1
                previous = block.head_hash
            if expected <= min(stop, self.prefix):
                raise SealError("missing sealed trade range")
            if stop >= self.prefix and previous != self.prefix_hash:
                raise SealError("sealed trade prefix head mismatch")
        for record in _select_range(
            self.db, TRADE_SPEC, self.run_id, max(first, self.prefix + 1), stop,
        ):
            yield cast(Row, tuple(record))

    @staticmethod
    def _join(
        timeline: Iterable[Row], trades: Iterable[Row],
    ) -> Iterator[tuple[Row, tuple[Row, ...]]]:
        cursor = iter(trades)
        trade = next(cursor, None)
        for event in timeline:
            sequence = cast(int, event[1])
            if trade is not None and cast(int, trade[1]) < sequence:
                raise SealError("orphan trade precedes timeline event")
            fills: list[Row] = []
            while trade is not None and trade[1] == sequence:
                if trade[2] != len(fills):
                    raise SealError("trade index gap or overlap")
                fills.append(trade)
                trade = next(cursor, None)
            yield event, tuple(fills)
        if trade is not None:
            raise SealError("orphan trade after timeline")

    def events(
        self, first: int = 1, last: int | None = None,
    ) -> Iterator[tuple[Row, tuple[Row, ...]]]:
        """Merge timeline and fills with one decode per sealed block.

        The reader holds only the current bounded range and one action's fills.
        Exhaust the iterator to enforce all range and committed-head checks.
        """
        first, stop = self._bounds(first, last)
        if stop < first:
            return
        expected = first
        previous: bytes | None = None
        if first <= self.prefix:
            for block in self._blocks(first, min(stop, self.prefix)):
                if (
                    block.first_sequence > expected or block.last_sequence < expected
                    or block.last_sequence > self.prefix
                    or (previous is not None and (
                        block.first_sequence != expected or block.previous_hash != previous
                    ))
                ):
                    raise SealError("sealed event range gap or overlap")
                timeline, trades = self._decode(block)
                # decode_range already validates every row against its block
                # bounds. Only boundary blocks need an additional row filter.
                if first <= block.first_sequence and block.last_sequence <= stop:
                    event_rows: Iterable[Row] = timeline
                    trade_rows: Iterable[Row] = trades
                else:
                    event_rows = (row for row in timeline if first <= cast(int, row[1]) <= stop)
                    trade_rows = (row for row in trades if first <= cast(int, row[1]) <= stop)
                for event, fills in self._join(event_rows, trade_rows):
                    if event[1] != expected:
                        raise SealError("sealed event sequence mismatch")
                    if expected == self.head and event[12] != self.head_hash:
                        raise SealError("committed head mismatch")
                    yield event, fills
                    expected += 1
                previous = block.head_hash
            if expected != min(stop, self.prefix) + 1:
                raise SealError("missing sealed event range")
            if stop >= self.prefix and previous != self.prefix_hash:
                raise SealError("sealed event prefix head mismatch")
        if stop > self.prefix:
            yield from self._join(
                self.timeline(max(first, self.prefix + 1), stop),
                self.trades(max(first, self.prefix + 1), stop),
            )

    def timeline_at(self, sequence: int) -> Row | None:
        if not 1 <= sequence <= self.head:
            return None
        if sequence > self.prefix:
            rows = list(self.timeline(sequence, sequence))
            return rows[0] if rows else None
        blocks = self._blocks(sequence, sequence)
        block = next(blocks, None)
        if block is None or next(blocks, None) is not None:
            raise SealError("missing or overlapping sealed point range")
        if (
            block.last_sequence > self.prefix
            or (block.last_sequence == self.prefix and block.head_hash != self.prefix_hash)
        ):
            raise SealError("sealed point range boundary mismatch")
        timeline, _ = self._decode(block)
        row = timeline[sequence - block.first_sequence]
        if row[1] != sequence or (sequence == self.head and row[12] != self.head_hash):
            raise SealError("sealed point row or committed head mismatch")
        return row

    def locator_count(self) -> int:
        binary_locator = self._binary_locator()
        if binary_locator is not None:
            return binary_locator.count
        row = self.db.execute(
            f"SELECT COUNT(*) FROM {self._locator_table} "
            f"WHERE {self._locator_scope_sql}", self._locator_scope_params,
        ).fetchone()
        return int(row[0])

    def locator_contains(self, participant_id: str, action_id: str, sequence: int) -> bool:
        """Verify an already decoded original key's exact locator mapping."""
        if self.version == VERSION:
            row = self.db.execute(
                "SELECT sequence FROM sealed_actions WHERE run_id=? "
                "AND participant_id=? AND action_id=?",
                (self.run_id, participant_id, action_id),
            ).fetchone()
            return row is not None and row[0] == sequence
        binary_locator = self._binary_locator()
        fingerprint = self._action_fingerprint(participant_id, action_id)
        if binary_locator is not None:
            try:
                if isinstance(binary_locator, (SegmentedLocator, KWaySegmentedLocator)):
                    return binary_locator.contains(
                        fingerprint, sequence, limit=MAX_COLLISION_BUCKET,
                    )
                return sequence in binary_locator.candidates(
                    fingerprint, limit=MAX_COLLISION_BUCKET,
                )
            except ValueError as exc:
                raise _locator_query_error(exc) from exc
        return self.db.execute(
            f"SELECT 1 FROM {self._locator_table} "
            f"WHERE {self._locator_scope_sql} AND fingerprint=? AND sequence=?",
            (*self._locator_scope_params, fingerprint, sequence),
        ).fetchone() is not None

    def verify_locator_batch(
        self, keys: list[tuple[str, str, int]], *, sealed: bool,
    ) -> bool:
        """Verify up to 128 mappings with one indexed SQL probe batch.

        Keys are decoded original event identities from the same read snapshot.
        For hot keys, any candidate fingerprint collision still requires an
        exact original identity comparison. No probabilistic acceptance.
        """
        if not keys:
            return True
        if len(keys) > LOCATOR_BATCH_ROWS:
            raise SealError("locator verification batch exceeds safety budget")
        if any(
            (sequence <= self.prefix) != sealed or not 1 <= sequence <= self.head
            for _, _, sequence in keys
        ):
            raise SealError("locator verification batch crosses storage boundary")
        binary_locator = self._binary_locator()
        if binary_locator is not None:
            if sealed:
                try:
                    if isinstance(binary_locator, (SegmentedLocator, KWaySegmentedLocator)):
                        return all(binary_locator.contains_many(
                            [
                                (self._action_fingerprint(pid, aid), sequence)
                                for pid, aid, sequence in keys
                            ],
                            limit=MAX_COLLISION_BUCKET,
                        ))
                    return all(
                        sequence in binary_locator.candidates(
                            self._action_fingerprint(pid, aid),
                            limit=MAX_COLLISION_BUCKET,
                        )
                        for pid, aid, sequence in keys
                    )
                except ValueError as exc:
                    raise _locator_query_error(exc) from exc
            return all(
                self.sealed_action_sequence(pid, aid) is None
                for pid, aid, _ in keys
            )
        # CROSS JOIN fixes wanted as the outer loop. Without this, SQLite
        # can scan the entire run index for EACH 128-key batch on fresh DBs
        # without ANALYZE statistics (observed at 900k fingerprint rows).
        if self.version == VERSION:
            slots = ",".join("(?,?,?)" for _ in keys)
            params: list[str | int | bytes] = [value for key in keys for value in key]
            params.append(self.run_id)
            constraint = " AND a.sequence=w.sequence" if sealed else ""
            row = self.db.execute(
                f"WITH wanted(pid,aid,sequence) AS (VALUES {slots}) "
                "SELECT COUNT(*) FROM wanted w CROSS JOIN sealed_actions a "
                "ON a.participant_id=w.pid AND a.action_id=w.aid AND a.run_id=?"
                + constraint,
                params,
            ).fetchone()
            return int(row[0]) == (len(keys) if sealed else 0)

        fingerprints = [
            self._action_fingerprint(pid, aid) for pid, aid, _ in keys
        ]
        slots = ",".join("(?,?)" for _ in keys)
        params = []
        for index, ((_, _, sequence), fingerprint) in enumerate(
            zip(keys, fingerprints, strict=True)
        ):
            params.extend((fingerprint, sequence if sealed else index))
        params.extend(self._locator_scope_params)
        if sealed:
            row = self.db.execute(
                f"WITH wanted(fp,sequence) AS (VALUES {slots}) "
                f"SELECT COUNT(*) FROM wanted w CROSS JOIN {self._locator_table} a "
                f"ON a.fingerprint=w.fp AND a.sequence=w.sequence "
                f"AND {self._locator_scope_sql_for('a')}",
                params,
            ).fetchone()
            return int(row[0]) == len(keys)
        candidates = self.db.execute(
            f"WITH wanted(fp,ordinal) AS (VALUES {slots}) "
            f"SELECT DISTINCT w.ordinal FROM wanted w CROSS JOIN {self._locator_table} a "
            f"ON a.fingerprint=w.fp AND {self._locator_scope_sql_for('a')}",
            params,
        )
        for (index,) in candidates:
            pid, aid, _ = keys[int(index)]
            if self.sealed_action_sequence(pid, aid) is not None:
                return False
        return True

    def _sealed_action(self, participant_id: str, action_id: str) -> Row | None:
        """Return the verified original row, avoiding a second point lookup."""
        if self.version == VERSION:
            sealed = self.db.execute(
                "SELECT sequence FROM sealed_actions WHERE run_id=? "
                "AND participant_id=? AND action_id=?",
                (self.run_id, participant_id, action_id),
            ).fetchone()
            if sealed is None:
                return None
            sequence = int(sealed[0])
            if not 1 <= sequence <= self.prefix:
                raise SealError("text locator points outside sealed prefix")
            row = self.timeline_at(sequence)
            if row is None or row[4:6] != (participant_id, action_id):
                raise SealError("action locator differs from original evidence")
            return row
        binary_locator = self._binary_locator()
        fingerprint = self._action_fingerprint(participant_id, action_id)
        if binary_locator is not None:
            try:
                locator_candidates = binary_locator.candidates(
                    fingerprint, limit=MAX_COLLISION_BUCKET,
                )
            except ValueError as exc:
                raise _locator_query_error(exc) from exc
            return self._resolve_fingerprint(
                participant_id, action_id, fingerprint, locator_candidates,
            )
        candidate_rows = self.db.execute(
            f"SELECT sequence FROM {self._locator_table} "
            f"WHERE {self._locator_scope_sql} AND fingerprint=? ORDER BY sequence",
            (*self._locator_scope_params, fingerprint),
        )
        return self._resolve_fingerprint(
            participant_id, action_id, fingerprint, (int(row[0]) for row in candidate_rows),
        )

    def _resolve_fingerprint(
        self, participant_id: str, action_id: str, fingerprint: bytes,
        candidates: Iterable[int],
    ) -> Row | None:
        match: Row | None = None
        for index, sequence in enumerate(candidates):
            if index >= MAX_COLLISION_BUCKET:
                raise SealError("fingerprint collision bucket exceeds safety budget")
            if not 1 <= sequence <= self.prefix:
                raise SealError("fingerprint locator points outside sealed prefix")
            row = self.timeline_at(sequence)
            if row is None or not isinstance(row[4], str) or not isinstance(row[5], str):
                raise SealError("fingerprint locator lacks original action identity")
            candidate_fingerprint = (
                action_locator.action_fingerprint(row[4], row[5])
                if len(fingerprint) == 8 else
                action_locator.action_fingerprint(
                    row[4], row[5], digest_size=len(fingerprint),
                )
            )
            if candidate_fingerprint != fingerprint:
                raise SealError("fingerprint locator differs from original action")
            if row[4:6] == (participant_id, action_id):
                if match is not None:
                    raise SealError("duplicate exact action identity in sealed prefix")
                match = row
        return match

    def sealed_action_sequence(self, participant_id: str, action_id: str) -> int | None:
        # The full verifier only needs existence for hot-tail duplicate checks.
        # V9's text index already carries exact identity and does not decode a block.
        if self.version == VERSION:
            row = self.db.execute(
                "SELECT sequence FROM sealed_actions WHERE run_id=? "
                "AND participant_id=? AND action_id=?",
                (self.run_id, participant_id, action_id),
            ).fetchone()
            return int(row[0]) if row is not None else None
        raw = self._sealed_action(participant_id, action_id)
        return cast(int, raw[1]) if raw is not None else None

    def verify_locator_collisions(self) -> None:
        """Certify uniqueness of original IDs even inside collided buckets."""
        if self.version == VERSION:
            return
        binary_locator = self._binary_locator()
        if binary_locator is not None:
            for fingerprint, group in groupby(
                binary_locator.rows(), key=lambda row: row[0],
            ):
                sequences = [sequence for _, sequence in group]
                if len(sequences) > MAX_COLLISION_BUCKET:
                    raise SealError("fingerprint collision bucket exceeds safety budget")
                if len(sequences) < 2:
                    continue
                self._verify_collision_bucket(fingerprint, sequences, len(sequences))
            return
        for bucket in self.db.execute(
            f"SELECT fingerprint,COUNT(*) FROM {self._locator_table} "
            f"WHERE {self._locator_scope_sql} "
            "GROUP BY fingerprint HAVING COUNT(*)>1",
            self._locator_scope_params,
        ):
            fingerprint, count = bucket
            if count > MAX_COLLISION_BUCKET:
                raise SealError("fingerprint collision bucket exceeds safety budget")
            sql_sequences = (
                int(locator[0])
                for locator in self.db.execute(
                    f"SELECT sequence FROM {self._locator_table} "
                    f"WHERE {self._locator_scope_sql} AND fingerprint=? ORDER BY sequence",
                    (*self._locator_scope_params, fingerprint),
                )
            )
            self._verify_collision_bucket(fingerprint, sql_sequences, int(count))

    def _verify_collision_bucket(
        self, fingerprint: bytes, sequences: Iterable[int], expected_count: int,
    ) -> None:
        seen: set[tuple[str, str]] = set()
        for sequence in sequences:
            if not 1 <= sequence <= self.prefix:
                raise SealError("collision locator outside sealed prefix")
            row = self.timeline_at(sequence)
            if row is None or not isinstance(row[4], str) or not isinstance(row[5], str):
                raise SealError("collision locator lacks original identity")
            key = (row[4], row[5])
            candidate_fingerprint = (
                action_locator.action_fingerprint(*key) if len(fingerprint) == 8 else
                action_locator.action_fingerprint(*key, digest_size=len(fingerprint))
            )
            if key in seen or candidate_fingerprint != fingerprint:
                raise SealError("invalid or duplicate exact collision identity")
            seen.add(key)
        if len(seen) != expected_count:
            raise SealError("collision bucket cardinality mismatch")

    def absent_action_keys(
        self, keys: Sequence[tuple[str, str]],
    ) -> set[tuple[str, str]]:
        """Prove negative keys in the current transaction; positives use exact lookup."""
        if not self.db.in_transaction or len(keys) > LOCATOR_BATCH_ROWS:
            raise SealError("invalid absence probe batch")
        if self.version == VERSION or not keys:
            return set()
        binary_locator = self._binary_locator()
        if binary_locator is not None and native_locator_kernel() is not None:
            return self._absent_binary_batch(binary_locator, keys)
        if binary_locator is not None:
            absent: set[tuple[str, str]] = set()
            for pid, aid in keys:
                if self.sealed_action_sequence(pid, aid) is not None:
                    continue
                hot = self.db.execute(
                    "SELECT 1 FROM timeline WHERE run_id=? AND participant_id=? AND action_id=?",
                    (self.run_id, pid, aid),
                ).fetchone()
                if hot is None:
                    absent.add((pid, aid))
            return absent
        slots = ",".join("(?,?,?)" for _ in keys)
        params: list[str | int | bytes] = []
        for pid, aid in keys:
            params.extend((pid, aid, self._action_fingerprint(pid, aid)))
        params.extend((*self._locator_scope_params, self.run_id))
        rows = self.db.execute(
            f"WITH wanted(pid,aid,fp) AS (VALUES {slots}) "
            "SELECT w.pid,w.aid FROM wanted w "
            f"WHERE NOT EXISTS (SELECT 1 FROM {self._locator_table} a "
            f"WHERE {self._locator_scope_sql_for('a')} AND a.fingerprint=w.fp) "
            "AND NOT EXISTS (SELECT 1 FROM timeline t "
            "WHERE t.run_id=? AND t.participant_id=w.pid AND t.action_id=w.aid)",
            params,
        )
        return {(str(row[0]), str(row[1])) for row in rows}

    def _absent_binary_batch(
        self, binary_locator: PackedLocator | SegmentedLocator | KWaySegmentedLocator,
        keys: Sequence[tuple[str, str]],
    ) -> set[tuple[str, str]]:
        """Exact bounded batch lookup on admitted immutable locator."""
        if not self.db.in_transaction or len(keys) > LOCATOR_BATCH_ROWS:
            raise SealError("invalid binary absence probe batch")
        if not keys:
            return set()
        # The admitted immutable locator already supports bounded batch
        # lookups (native Rust when opted in). Resolve every nonempty
        # fingerprint bucket against original exact identities, never
        # treating a short fingerprint as proof of an action match.
        fingerprints = [self._action_fingerprint(pid, aid) for pid, aid in keys]
        try:
            candidates = binary_locator.candidates_many(
                fingerprints, limit=MAX_COLLISION_BUCKET,
            )
        except ValueError as exc:
            raise _locator_query_error(exc) from exc
        cold_absent = [
            (pid, aid) for (pid, aid), fp, matches in zip(
                keys, fingerprints, candidates, strict=True,
            )
            if self._resolve_fingerprint(pid, aid, fp, matches) is None
        ]
        if not cold_absent:
            return set()
        # One exact SQL indexed existence batch for the remaining hot keys.
        # Same transaction and unchanged committed head; prefetch is still
        # one-shot and confined to its owned action group.
        slots = ",".join("(?,?)" for _ in cold_absent)
        hot_params: list[str] = [
            item for key in cold_absent for item in key
        ]
        hot_params.append(self.run_id)
        rows = self.db.execute(
            f"WITH wanted(pid,aid) AS (VALUES {slots}) "
            "SELECT w.pid,w.aid FROM wanted w "
            "WHERE NOT EXISTS (SELECT 1 FROM timeline t "
            "WHERE t.run_id=? AND t.participant_id=w.pid AND t.action_id=w.aid)",
            hot_params,
        )
        return {(str(row[0]), str(row[1])) for row in rows}

    def action(self, participant_id: str, action_id: str) -> Row | None:
        """Find exact raw receipt evidence, including rejected requests."""
        if self.version == VERSION:
            sealed = self._sealed_action(participant_id, action_id)
            hot = self.db.execute(
                "SELECT sequence FROM timeline WHERE run_id=? "
                "AND participant_id=? AND action_id=?",
                (self.run_id, participant_id, action_id),
            ).fetchone()
            hot_sequence = int(hot[0]) if hot is not None else None
        elif self._binary_locator() is not None:
            sealed = self._sealed_action(participant_id, action_id)
            hot = self.db.execute(
                "SELECT sequence FROM timeline WHERE run_id=? "
                "AND participant_id=? AND action_id=?",
                (self.run_id, participant_id, action_id),
            ).fetchone()
            hot_sequence = int(hot[0]) if hot is not None else None
        else:
            fingerprint = self._action_fingerprint(participant_id, action_id)
            # One SQLite VM invocation for the common absent action. Both arms
            # retain their indexed equality probes and never infer exact identity
            # from a fingerprint alone. The extra two rows expose overflow even
            # when a hot hit is present.
            candidates = self.db.execute(
                f"SELECT 0,sequence FROM {self._locator_table} "
                f"WHERE {self._locator_scope_sql} AND fingerprint=? "
                "UNION ALL SELECT 1,sequence FROM timeline "
                "WHERE run_id=? AND participant_id=? AND action_id=? LIMIT ?",
                (*self._locator_scope_params, fingerprint, self.run_id, participant_id, action_id,
                 MAX_COLLISION_BUCKET + 2),
            ).fetchall()
            if not candidates:
                return None
            cold_sequences: list[int] = []
            hot_sequence = None
            for tier, sequence_value in candidates:
                if tier == 0:
                    cold_sequences.append(int(sequence_value))
                elif hot_sequence is None:
                    hot_sequence = int(sequence_value)
                else:
                    raise SealError("duplicate hot action key")
            sealed = self._resolve_fingerprint(
                participant_id, action_id, fingerprint, cold_sequences,
            )
        if sealed is not None:
            if hot_sequence is not None:
                raise SealError("duplicate action key across sealed and hot storage")
            return sealed
        if hot_sequence is None:
            return None
        sequence = hot_sequence
        if sequence <= self.prefix:
            raise SealError("hot locator points inside sealed prefix")
        row = self.timeline_at(sequence)
        if row is None or row[4:6] != (participant_id, action_id):
            raise SealError("action locator differs from original evidence")
        return row

    def actions(self, keys: Sequence[tuple[str, str]]) -> tuple[Row | None, ...]:
        """Bounded, block-locality-aware lookup in an admitted read snapshot.

        The ordering probe is a hint only. Each key still passes the ordinary
        exact action lookup (including all fingerprint collisions and hot
        duplicate checks). Result order and repeated keys are preserved.
        """
        if (
            not self._indexed_ranges or not self.db.in_transaction
            or self.db.execute("PRAGMA query_only").fetchone()[0] != 1
        ):
            raise SealError("batch lookup requires admitted query-only snapshot")
        if len(keys) > MAX_LOOKUP_BATCH:
            raise SealError("lookup batch exceeds key budget")
        ordered = tuple(keys)
        if len(ordered) > MAX_LOOKUP_BATCH:
            raise SealError("lookup batch exceeds key budget")
        for key in ordered:
            if (
                type(key) is not tuple or len(key) != 2
                or any(type(value) is not str or len(value.encode("utf-8")) > MAX_LOOKUP_KEY_BYTES
                       for value in key)
            ):
                raise SealError("invalid batch action key")
        # Locate each distinct key once for the sort. Never trust this hint as
        # proof of identity, including when the probe returns no candidate.
        positions: dict[tuple[str, str], int] = {}
        for pid, aid in ordered:
            if (pid, aid) in positions:
                continue
            if self.version == VERSION:
                hint = self.db.execute(
                    "SELECT sequence FROM sealed_actions WHERE run_id=? "
                    "AND participant_id=? AND action_id=?",
                    (self.run_id, pid, aid),
                ).fetchone()
            elif self._binary_locator() is not None:
                binary_locator = self._binary_locator()
                assert binary_locator is not None
                try:
                    candidates = binary_locator.candidates(
                        self._action_fingerprint(pid, aid),
                        limit=MAX_COLLISION_BUCKET,
                    )
                except ValueError as exc:
                    raise _locator_query_error(exc) from exc
                hint_sequence = min(candidates, default=self.head + 1)
                positions[(pid, aid)] = hint_sequence
                continue
            else:
                hint = self.db.execute(
                    f"SELECT sequence FROM {self._locator_table} "
                    f"WHERE {self._locator_scope_sql} AND fingerprint=? "
                    "ORDER BY sequence LIMIT 1",
                    (*self._locator_scope_params, self._action_fingerprint(pid, aid)),
                ).fetchone()
            positions[(pid, aid)] = int(hint[0]) if hint is not None else self.head + 1
        found: dict[tuple[str, str], Row | None] = {}
        used = 0
        for key in sorted(positions, key=positions.__getitem__):
            row = self.action(*key)
            if row is not None:
                used += row_input_bytes(row)
                if used > MAX_LOOKUP_RESULT_BYTES:
                    raise SealError("lookup batch exceeds result byte budget")
            found[key] = row
        # Duplicate positions share the immutable row, not duplicate payloads.
        return tuple(found[key] for key in ordered)

    def registration_ids(self, through_sequence: int) -> Iterator[str]:
        for row in self.timeline(1, through_sequence):
            if row[3] == "participant_registered":
                if not isinstance(row[4], str) or not row[4]:
                    raise SealError("invalid participant registration")
                yield row[4]
