"""Fast canonical request fingerprints remain byte-identical to the reference."""

import hashlib
import json
from unittest.mock import patch

import pytest

from marketworld.participants.service import RunManager


@pytest.mark.parametrize(
    "payload",
    [
        {
            "action_type": "submit_order",
            "order_id": "order-1",
            "instrument_id": "ACME",
            "side": "buy",
            "price_ticks": 101,
            "quantity": 7,
            "expected_revision": None,
        },
        {
            "action_type": "submit_order",
            "order_id": "订单\"\n\\😀",
            "instrument_id": "证券/一",
            "side": "sell",
            "price_ticks": -1,
            "quantity": 2**100,
            "expected_revision": 0,
        },
        {
            "action_type": "submit_order",
            "order_id": "boolean-values",
            "instrument_id": "ACME",
            "side": "buy",
            "price_ticks": True,
            "quantity": False,
            "expected_revision": True,
        },
        {
            "action_type": "cancel_order",
            "order_id": "撤单-一",
            "expected_revision": 2**63,
        },
        {
            "action_type": "cancel_order",
            "order_id": "cancel-2",
            "expected_revision": False,
        },
    ],
)
def test_fast_fingerprint_matches_canonical_json(payload: dict[str, object]) -> None:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    expected = hashlib.sha256(encoded).hexdigest()
    assert RunManager._request_fingerprint(payload) == expected


@pytest.mark.parametrize(
    "payload",
    [
        {"action_type": "submit_order", "order_id": "x"},
        {
            "action_type": "submit_order",
            "order_id": "x",
            "instrument_id": "ACME",
            "side": "buy",
            "price_ticks": 1.5,
            "quantity": 1,
            "expected_revision": None,
        },
        {"action_type": "custom", "value": "é"},
    ],
)
def test_nonstandard_payload_uses_canonical_reference(payload: dict[str, object]) -> None:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    assert RunManager._request_fingerprint(payload) == hashlib.sha256(encoded).hexdigest()


def test_standard_submit_and_cancel_shapes_skip_generic_json() -> None:
    payloads = (
        {
            "action_type": "submit_order", "order_id": "order", "instrument_id": "ACME",
            "side": "buy", "price_ticks": 1, "quantity": 1, "expected_revision": None,
        },
        {"action_type": "cancel_order", "order_id": "order", "expected_revision": None},
    )
    with patch("marketworld.participants.service.json.dumps", side_effect=AssertionError):
        for payload in payloads:
            assert len(RunManager._request_fingerprint(payload)) == 64


def test_string_subclass_cannot_impersonate_a_fastpath_action_type() -> None:
    class SpoofedActionType(str):
        def __eq__(self, other: object) -> bool:
            return other == "submit_order" or super().__eq__(other)

        __hash__ = str.__hash__

    payload = {
        "action_type": SpoofedActionType("other"),
        "order_id": "order",
        "instrument_id": "ACME",
        "side": "buy",
        "price_ticks": 1,
        "quantity": 1,
        "expected_revision": None,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    expected = hashlib.sha256(encoded).hexdigest()
    assert RunManager._request_fingerprint(payload) == expected
