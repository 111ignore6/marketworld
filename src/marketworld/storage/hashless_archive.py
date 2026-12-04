"""Rebuild omitted, deterministic timeline chain fields during archive restore."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping

from marketworld.storage.event_blocks import Row
from marketworld.storage.sqlite import SQLiteStore, StorageError
from marketworld.storage.wire_schema import TIMELINE, TRADES

TIMELINE_NAMES = tuple(name for name, _ in TIMELINE)
TRADE_NAMES = tuple(name for name, _ in TRADES)
TRADE_PAYLOAD_NAMES = TRADE_NAMES[3:]
BATCH_ROWS = 512


def _event_hash(
    row: Mapping[str, object], run_id: str, previous: bytes | None,
    trades: list[dict[str, object]],
) -> bytes:
    sequence = row["sequence"]
    tick = row["tick"]
    version = row["hash_version"]
    event_type = row["event_type"]
    if type(sequence) is not int or type(tick) is not int or type(version) is not int:
        raise StorageError("invalid timeline fields while rebuilding chain")
    if not isinstance(event_type, str):
        raise StorageError("invalid event type while rebuilding chain")
    accepted = row["accepted"]
    if accepted is not None and type(accepted) is not int:
        raise StorageError("invalid acceptance field while rebuilding chain")
    is_action = event_type in {"submit_order", "cancel_order"}
    if trades and not is_action:
        raise StorageError("non-action event has trade rows")
    trade_json = (SQLiteStore._canonical_json(trades) if trades else "[]") if is_action else None

    if version == 1:
        payload = row["payload_json"]
        if not isinstance(payload, str):
            raise StorageError("invalid legacy payload while rebuilding chain")
        return SQLiteStore._event_hash(
            previous, sequence, tick, event_type, payload, accepted,
            row["response_json"] if isinstance(row["response_json"], str) else None,
        )

    if version in (2, 3):
        payload = row["payload_json"]
        if not isinstance(payload, str):
            raise StorageError("invalid payload while rebuilding chain")
        digest = SQLiteStore._event_hash_v2(
            previous, sequence, tick, event_type, payload, accepted,
            row["response_json"] if isinstance(row["response_json"], str) else None,
            trade_json,
        )
        if version == 2:
            return digest
        request_hash = SQLiteStore._decode_request_hash(row["request_hash"])
        participant_id, action_id = row["participant_id"], row["action_id"]
        if (
            not is_action or not request_hash
            or not isinstance(participant_id, str) or not participant_id
            or not isinstance(action_id, str) or not action_id
        ):
            raise StorageError("invalid v3 action identity while rebuilding chain")
        return SQLiteStore._action_hash_v3(
            digest, run_id, participant_id, action_id, request_hash,
        )

    if version == 4:
        payload_blob = row["payload_blob"]
        request_hash_blob = row["request_hash"]
        participant_id, action_id = row["participant_id"], row["action_id"]
        if (
            not is_action or row["payload_json"] != ""
            or not isinstance(payload_blob, bytes) or not payload_blob
            or not isinstance(request_hash_blob, bytes)
            or not isinstance(participant_id, str) or not participant_id
            or not isinstance(action_id, str) or not action_id
        ):
            raise StorageError("invalid compact v4 action while rebuilding chain")
        try:
            response_json = SQLiteStore._decode_response_json(row["response_json"])
        except (StorageError, TypeError, ValueError) as exc:
            raise StorageError("invalid compact v4 response while rebuilding chain") from exc
        digest = SQLiteStore._event_hash_compact_v4(
            previous, sequence, tick, event_type, payload_blob, accepted,
            response_json, trade_json,
        )
        return SQLiteStore._action_hash_v4(
            digest, run_id, participant_id, action_id, request_hash_blob,
        )
    raise StorageError("unsupported event hash version in hashless archive")


def rebuild_hashless_range(
    run_id: str, first_sequence: int, previous: bytes | None,
    timeline: list[Row], trades: list[Row],
) -> tuple[list[Row], bytes]:
    """Materialize omitted chain fields for one bounded sealed range."""
    restored: list[Row] = []
    trade_index = 0
    for offset, raw in enumerate(timeline):
        row = dict(zip(TIMELINE_NAMES, raw, strict=True))
        sequence = first_sequence + offset
        if row["run_id"] != run_id or row["sequence"] != sequence:
            raise StorageError("invalid timeline key in hashless range")
        marker = row["previous_hash"]
        if marker not in (None, b"") or row["event_hash"] is not None:
            raise StorageError("invalid omitted hash fields in hashless range")
        if marker == b"" and previous is None:
            raise StorageError("genesis row cannot mark a stored previous hash")
        fills: list[dict[str, object]] = []
        key = (run_id, sequence)
        while trade_index < len(trades):
            trade = trades[trade_index]
            trade_key = (trade[0], trade[1])
            if trade_key < key:
                raise StorageError("orphan trade row in hashless range")
            if trade_key > key:
                break
            fills.append(dict(zip(TRADE_PAYLOAD_NAMES, trade[3:], strict=True)))
            trade_index += 1
        digest = _event_hash(row, run_id, previous, fills)
        restored_previous = previous if marker == b"" else None
        restored.append((*raw[:11], restored_previous, digest, *raw[13:]))
        previous = digest
    if trade_index != len(trades):
        raise StorageError("orphan trade rows in hashless range")
    if previous is None:
        raise StorageError("empty hashless timeline range")
    return restored, previous


def rebuild_hashless_timeline(connection: sqlite3.Connection) -> None:
    """Restore previous_hash markers and event_hash values in one ordered pass.

    The caller owns the restore transaction. The temporary expected_heads table
    retains the archived run anchors until every row has been reconstructed.
    """
    if not connection.in_transaction:
        raise StorageError("hashless timeline rebuild requires restore transaction")
    timeline_sql = "SELECT " + ",".join(TIMELINE_NAMES) + " FROM timeline"
    trade_sql = "SELECT " + ",".join(TRADE_NAMES) + (
        " FROM action_trades ORDER BY run_id,sequence,trade_index"
    )
    trade_cursor = iter(connection.execute(trade_sql))
    next_trade = next(trade_cursor, None)
    run_heads: dict[str, tuple[int, bytes]] = {}
    current_run: str | None = None
    previous: bytes | None = None
    expected_sequence = 1
    updates: list[tuple[bytes | None, bytes, str, int]] = []

    def flush() -> None:
        if updates:
            connection.executemany(
                "UPDATE timeline SET previous_hash=?,event_hash=? "
                "WHERE run_id=? AND sequence=?",
                updates,
            )
            updates.clear()

    last_key: tuple[str, int] | None = None
    while True:
        if last_key is None:
            query = connection.execute(
                timeline_sql + " ORDER BY run_id,sequence LIMIT ?", (BATCH_ROWS,),
            )
        else:
            query = connection.execute(
                timeline_sql + " WHERE (run_id,sequence)>(?,?) "
                "ORDER BY run_id,sequence LIMIT ?",
                (*last_key, BATCH_ROWS),
            )
        batch = query.fetchall()
        if not batch:
            break
        for raw in batch:
            row = dict(zip(TIMELINE_NAMES, tuple(raw), strict=True))
            run_id = row["run_id"]
            sequence = row["sequence"]
            if not isinstance(run_id, str) or type(sequence) is not int:
                raise StorageError("invalid timeline key while rebuilding chain")
            if run_id != current_run:
                if current_run is not None:
                    run_heads[current_run] = (expected_sequence - 1, previous or b"")
                current_run = run_id
                previous = None
                expected_sequence = 1
            if sequence != expected_sequence:
                raise StorageError("timeline sequence gap in hashless archive")
            stored_previous = row["previous_hash"]
            if stored_previous not in (None, b""):
                raise StorageError("invalid previous-hash marker in hashless archive")
            if stored_previous == b"" and previous is None:
                raise StorageError("genesis row cannot mark a stored previous hash")

            key = (run_id, sequence)
            fills: list[dict[str, object]] = []
            while next_trade is not None:
                trade = tuple(next_trade)
                trade_run = trade[0]
                trade_sequence = trade[1]
                if not isinstance(trade_run, str) or type(trade_sequence) is not int:
                    raise StorageError("invalid trade key while rebuilding chain")
                trade_key = (trade_run, trade_sequence)
                if trade_key < key:
                    raise StorageError("orphan trade row in hashless archive")
                if trade_key > key:
                    break
                fills.append(dict(zip(TRADE_PAYLOAD_NAMES, trade[3:], strict=True)))
                next_trade = next(trade_cursor, None)

            digest = _event_hash(row, run_id, previous, fills)
            restored_previous = previous if stored_previous == b"" else None
            updates.append((restored_previous, digest, run_id, sequence))
            previous = digest
            expected_sequence += 1
        last = batch[-1]
        last_key = (str(last[0]), int(last[1]))
        flush()

    if current_run is not None:
        run_heads[current_run] = (expected_sequence - 1, previous or b"")
        flush()
    if next_trade is not None:
        raise StorageError("orphan trade rows in hashless archive")

    expected = connection.execute(
        "SELECT run_id,sequence,hash FROM expected_heads ORDER BY run_id"
    )
    for run_id, sequence, head_hash in expected:
        if not isinstance(run_id, str) or type(sequence) is not int:
            raise StorageError("invalid archived run head")
        actual = run_heads.get(run_id)
        if actual != (sequence, bytes(head_hash)):
            raise StorageError("rebuilt timeline does not match archived run head")
        connection.execute(
            "UPDATE runs SET head_sequence=?,head_hash=? WHERE run_id=?",
            (sequence, head_hash, run_id),
        )
