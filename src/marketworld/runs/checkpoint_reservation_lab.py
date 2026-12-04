"""Isolated reconstruction of reservation fields from resting orders."""

from __future__ import annotations

from typing import Any

from marketworld.runs.checkpoint import (
    MAX_CHECKPOINT_BYTES,
    ZSTD_CHECKPOINT_COMPRESSION,
    CheckpointError,
    decode_checkpoint,
    encode_checkpoint,
)
from marketworld.runs.checkpoint_index_lab import _derive_live_index, _exchange, expand_live_index

_MAGIC = b"MWIDX02\x00"


def _orders(exchange: dict[str, Any]) -> dict[str, dict[str, Any]]:
    _derive_live_index(exchange)
    return {
        entry["order"]["order_id"]: entry
        for book in exchange["books"].values()
        for entry in book["resting_orders"]
    }


def _reservation(entry: dict[str, Any], cash: int) -> dict[str, Any]:
    try:
        order = entry["order"]
        if type(cash) is not int or cash < 0:
            raise CheckpointError("invalid reserved cash")
        return {
            "order_id": order["order_id"], "participant_id": order["participant_id"],
            "side": order["side"], "instrument_id": order["instrument_id"],
            "limit_price_ticks": order["price_ticks"],
            "remaining_quantity": entry["remaining"], "cash_reserved_minor": cash,
        }
    except (KeyError, TypeError) as exc:
        raise CheckpointError("invalid resting order reservation") from exc


def compact_reservations(exchange: dict[str, Any]) -> list[int]:
    """Return cash values in sorted order after exact reservation comparison."""
    orders = _orders(exchange)
    try:
        reservations = exchange["ledger"]["reservations"]
        if not isinstance(reservations, list) or len(reservations) != len(orders):
            raise CheckpointError("reservation count differs from resting orders")
        cash: list[int] = []
        for order_id, record in zip(sorted(orders), reservations, strict=True):
            value = record["cash_reserved_minor"]
            if record != _reservation(orders[order_id], value):
                raise CheckpointError("reservation differs from resting order")
            cash.append(value)
        return cash
    except (KeyError, TypeError) as exc:
        raise CheckpointError("invalid checkpoint reservations") from exc


def expand_reservations(exchange: dict[str, Any], cash: list[int]) -> list[dict[str, Any]]:
    """Reconstruct sorted reservation records without mutating the input."""
    orders = _orders(exchange)
    if not isinstance(cash, list) or len(cash) != len(orders):
        raise CheckpointError("reservation cash count differs from resting orders")
    return [
        _reservation(orders[key], value)
        for key, value in zip(sorted(orders), cash, strict=True)
    ]


def encode_compact_reservation_checkpoint(envelope: dict[str, Any]) -> bytes:
    """Encode an isolated candidate after validating both derived structures."""
    exchange = _exchange(envelope)
    if exchange.get("live_order_instrument") != _derive_live_index(exchange):
        raise CheckpointError("live-order index does not match resting orders")
    cash = compact_reservations(exchange)
    compact_exchange = dict(exchange)
    del compact_exchange["live_order_instrument"]
    ledger = dict(exchange["ledger"])
    ledger["reservations"] = cash
    compact_exchange["ledger"] = ledger
    compact = dict(envelope)
    state = dict(envelope["run_state"])
    market = dict(state["market"])
    market["exchange"] = compact_exchange
    state["market"] = market
    compact["run_state"] = state
    blob = _MAGIC + encode_checkpoint(compact, ZSTD_CHECKPOINT_COMPRESSION)
    if len(blob) > MAX_CHECKPOINT_BYTES:
        raise CheckpointError("compact checkpoint exceeds the size budget")
    return blob


def decode_compact_reservation_checkpoint(blob: bytes) -> dict[str, Any]:
    """Decode the bounded lab candidate and reconstruct its derived fields."""
    if (not isinstance(blob, bytes) or len(blob) > MAX_CHECKPOINT_BYTES
            or not blob.startswith(_MAGIC)):
        raise CheckpointError("invalid reservation checkpoint lab header")
    envelope = decode_checkpoint(blob[len(_MAGIC):], ZSTD_CHECKPOINT_COMPRESSION)
    exchange = _exchange(envelope)
    try:
        ledger = exchange["ledger"]
        ledger["reservations"] = expand_reservations(exchange, ledger["reservations"])
    except (KeyError, TypeError) as exc:
        raise CheckpointError("invalid reservation checkpoint ledger") from exc
    return expand_live_index(envelope, consume=True)
