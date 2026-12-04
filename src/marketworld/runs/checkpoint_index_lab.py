"""Isolated reversible checkpoint index compaction experiment."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from marketworld.runs.checkpoint import (
    MAX_CHECKPOINT_BYTES,
    ZSTD_CHECKPOINT_COMPRESSION,
    CheckpointError,
    decode_checkpoint,
    encode_checkpoint,
)

_LAB_MAGIC = b"MWIDX01\x00"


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
            if not isinstance(book, dict) or not isinstance(book.get("resting_orders"), list):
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


def compact_live_index(envelope: dict[str, Any], *, consume: bool = False) -> dict[str, Any]:
    """Omit the verified index; consume transfers ownership of the input tree."""
    if type(consume) is not bool:
        raise CheckpointError("consume must be boolean")
    result = envelope if consume else deepcopy(envelope)
    exchange = _exchange(result)
    if exchange.get("live_order_instrument") != _derive_live_index(exchange):
        raise CheckpointError("live-order index does not match resting orders")
    del exchange["live_order_instrument"]
    return result


def expand_live_index(envelope: dict[str, Any], *, consume: bool = False) -> dict[str, Any]:
    """Rebuild the index; consume transfers ownership of the input tree."""
    if type(consume) is not bool:
        raise CheckpointError("consume must be boolean")
    result = envelope if consume else deepcopy(envelope)
    exchange = _exchange(result)
    if "live_order_instrument" in exchange:
        raise CheckpointError("compact checkpoint already contains live-order index")
    exchange["live_order_instrument"] = _derive_live_index(exchange)
    return result


def encode_compact_checkpoint(envelope: dict[str, Any]) -> bytes:
    """Encode an isolated, version-tagged candidate without mutating the input."""
    # Copy only the dictionaries on the edited path; all other values are
    # read-only during encoding and remain owned by the caller.
    exchange = _exchange(envelope)
    if exchange.get("live_order_instrument") != _derive_live_index(exchange):
        raise CheckpointError("live-order index does not match resting orders")
    compact_exchange = dict(exchange)
    del compact_exchange["live_order_instrument"]
    compact = dict(envelope)
    run_state = dict(envelope["run_state"])
    market = dict(run_state["market"])
    market["exchange"] = compact_exchange
    run_state["market"] = market
    compact["run_state"] = run_state
    encoded = _LAB_MAGIC + encode_checkpoint(compact, ZSTD_CHECKPOINT_COMPRESSION)
    if len(encoded) > MAX_CHECKPOINT_BYTES:
        raise CheckpointError("compact checkpoint exceeds the size budget")
    return encoded


def decode_compact_checkpoint(blob: bytes) -> dict[str, Any]:
    """Decode the isolated candidate with the normal bounded Zstandard reader."""
    if (not isinstance(blob, bytes) or len(blob) > MAX_CHECKPOINT_BYTES
            or not blob.startswith(_LAB_MAGIC)):
        raise CheckpointError("invalid compact checkpoint lab header")
    compact = decode_checkpoint(blob[len(_LAB_MAGIC):], ZSTD_CHECKPOINT_COMPRESSION)
    return expand_live_index(compact, consume=True)
