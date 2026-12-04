"""Boundary checks for the isolated cancel-hash experiment."""

import pytest

from marketworld.storage.cancel_hash_lab import compact_cancel_hashes, expand_cancel_hashes
from marketworld.storage.sealed_range import (
    SealError,
    _compact_submit_order_hex,
    _expand_submit_order_hex,
    _request_hash_for_compact_payload,
)
from marketworld.storage.sqlite import SQLiteStore


def _row(event_type: str = "cancel_order") -> tuple[object, ...]:
    payload = {"action_type": event_type, "order_id": "订单-123", "expected_revision": None}
    blob = SQLiteStore._encode_action_payload(event_type, payload)
    fingerprint = _request_hash_for_compact_payload(event_type, "{}", blob, 4)
    return ("run", 1, 0, event_type, "participant", "action", fingerprint,
            "{}", blob, 1, "{}", None, b"h" * 32, 4, "timestamp")


def test_cancel_hash_roundtrip_and_mismatched_hash_preserved() -> None:
    valid = _row()
    mismatched = (*valid[:6], b"different", *valid[7:])
    submit = _row("submit_order")
    rows = [valid, mismatched, submit]
    compacted, count = compact_cancel_hashes(rows)
    assert count == 1
    assert compacted[0][6] == b"\x03"
    assert compacted[1:] == rows[1:]
    assert expand_cancel_hashes(compacted) == rows


def test_marker_collisions_and_invalid_marked_rows_rejected() -> None:
    row = _row()
    marked = (*row[:6], b"\x03", *row[7:])
    with pytest.raises(SealError, match="collides"):
        compact_cancel_hashes([marked])
    for invalid in (
        (*marked[:3], "submit_order", *marked[4:]),
        (*marked[:13], 3, *marked[14:]),
        (*marked[:8], b"\xff", *marked[9:]),
    ):
        with pytest.raises(SealError):
            expand_cancel_hashes([invalid])


def test_compaction_composes_with_submit_order_transform() -> None:
    submit = _row("submit_order")
    payload = {"action_type": "submit_order", "order_id": "a" * 32}
    blob = SQLiteStore._encode_action_payload("submit_order", payload)
    digest = _request_hash_for_compact_payload("submit_order", "{}", blob, 4)
    submit = (*submit[:6], digest, submit[7], blob, *submit[9:])
    rows = [submit, _row()]
    compacted, submit_count, _ = _compact_submit_order_hex(rows)
    compacted, cancel_count = compact_cancel_hashes(compacted)
    assert (submit_count, cancel_count) == (1, 1)
    assert compacted[0][6] == b"\x02"
    assert compacted[1][6] == b"\x03"
    assert _expand_submit_order_hex(expand_cancel_hashes(compacted))[0] == rows
