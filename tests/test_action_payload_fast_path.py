"""Byte-exact compact order fast path and strict reference fallback."""
from __future__ import annotations

from random import Random
from types import MappingProxyType

import pytest

from marketworld.storage.sqlite import SQLiteStore


def test_common_compact_order_shapes_match_reference() -> None:
    random = Random(40)
    values = (0, 1, 127, 128, 129, 16383, 16384, 2**32, 2**63 - 1)
    names = ("simple", "中文🐉", 'quote"\\\n', "x" * 127, "y" * 128)
    for _ in range(1000):
        order = random.choice(names)
        instrument = random.choice(names)
        for event_type, payload in (
            ("cancel_order", {
                "action_type": "cancel_order", "order_id": order, "expected_revision": None,
            }),
            ("submit_order", {
                "action_type": "submit_order", "order_id": order, "instrument_id": instrument,
                "side": random.choice(("buy", "sell")), "price_ticks": random.choice(values),
                "quantity": random.choice(values), "expected_revision": None,
            }),
        ):
            fast = SQLiteStore._encode_action_payload(event_type, payload)
            assert fast == SQLiteStore._encode_action_payload_generic(event_type, payload)
            assert SQLiteStore._decode_action_payload(event_type, fast) == payload
            # Exotic mapping uses old general branch, preserving key ordering.
            assert fast == SQLiteStore._encode_action_payload(event_type, MappingProxyType(payload))


@pytest.mark.parametrize("change", [
    {"expected_revision": 1}, {"expected_revision": True}, {"expected_revision": -1},
    {"quantity": True}, {"quantity": -1}, {"price_ticks": 2**63},
    {"side": "unknown"}, {"side": None}, {"order_id": 1}, {"instrument_id": None},
    {"action_type": "cancel_order"}, {"extra": "unknown"},
])
def test_noncommon_shape_preserves_reference(change) -> None:
    payload = {
        "action_type": "submit_order", "order_id": "ord", "instrument_id": "firm",
        "side": "buy", "price_ticks": 200, "quantity": 1, "expected_revision": None,
    }
    payload.update(change)
    expected = SQLiteStore._encode_action_payload_generic("submit_order", payload)
    assert SQLiteStore._encode_action_payload("submit_order", payload) == expected


def test_missing_revision_or_replaced_required_key_is_not_fast_shape() -> None:
    cancel = {"action_type": "cancel_order", "order_id": "x", "extra": None}
    submit = {
        "action_type": "submit_order", "order_id": "ord", "instrument_id": "firm",
        "side": "buy", "price_ticks": 200, "quantity": 1, "extra": None,
    }
    for event_type, payload in (("cancel_order", cancel), ("submit_order", submit)):
        assert SQLiteStore._encode_action_payload(event_type, payload) == (
            SQLiteStore._encode_action_payload_generic(event_type, payload)
        )


def _reference_varint(value: int) -> bytes:
    body = bytearray()
    while value >= 0x80:
        body.append((value & 0x7f) | 0x80)
        value >>= 7
    body.append(value)
    return bytes(body)


def test_varint_exact_reference_all_small_and_random_large() -> None:
    random = Random(71)
    for value in [*range(2**14), *(random.randrange(2**63) for _ in range(2000))]:
        assert SQLiteStore._encode_uvarint(value) == _reference_varint(value)
    for bad in (True, -1, 2**63, 1.5):
        with pytest.raises(ValueError):
            SQLiteStore._encode_uvarint(bad)
