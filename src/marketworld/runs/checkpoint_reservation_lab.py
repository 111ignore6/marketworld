"""Isolated reconstruction of reservation fields from resting orders."""

from __future__ import annotations

from typing import Any

from marketworld.runs.checkpoint import CheckpointError
from marketworld.runs.checkpoint_index_lab import _derive_live_index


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
