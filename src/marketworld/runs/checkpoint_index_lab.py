"""Isolated reversible checkpoint index compaction experiment."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from marketworld.runs.checkpoint import CheckpointError


def _exchange(envelope: dict[str, Any]) -> dict[str, Any]:
    try:
        exchange = envelope["run_state"]["market"]["exchange"]
        if not isinstance(exchange, dict):
            raise TypeError
        return exchange
    except (KeyError, TypeError) as exc:
        raise CheckpointError("invalid checkpoint exchange") from exc


def _derive_live_index(exchange: dict[str, Any]) -> dict[str, str]:
    result: dict[str, str] = {}
    try:
        books = exchange["books"]
        if not isinstance(books, dict):
            raise TypeError
        for instrument, book in books.items():
            if not isinstance(instrument, str) or not instrument:
                raise TypeError
            for entry in book["resting_orders"]:
                order = entry["order"]
                order_id = order["order_id"]
                if (not isinstance(order_id, str) or not order_id
                        or order["instrument_id"] != instrument or order_id in result):
                    raise CheckpointError("invalid or duplicate resting order")
                result[order_id] = instrument
    except (KeyError, TypeError) as exc:
        raise CheckpointError("invalid checkpoint books") from exc
    return result


def compact_live_index(envelope: dict[str, Any]) -> dict[str, Any]:
    """Return a copy without a redundant index after an exact comparison."""
    result = deepcopy(envelope)
    exchange = _exchange(result)
    if exchange.get("live_order_instrument") != _derive_live_index(exchange):
        raise CheckpointError("live-order index does not match resting orders")
    del exchange["live_order_instrument"]
    return result


def expand_live_index(envelope: dict[str, Any]) -> dict[str, Any]:
    """Return a copy with its live index reconstructed from the books."""
    result = deepcopy(envelope)
    exchange = _exchange(result)
    if "live_order_instrument" in exchange:
        raise CheckpointError("compact checkpoint already contains live-order index")
    exchange["live_order_instrument"] = _derive_live_index(exchange)
    return result
