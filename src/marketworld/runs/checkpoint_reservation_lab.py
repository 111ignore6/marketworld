"""Isolated reconstruction of reservation fields from resting orders."""

from __future__ import annotations

import importlib
from collections.abc import Iterable
from typing import Any

from marketworld.runs.checkpoint import (
    _ZSTD_CHECKPOINT_HEADER,
    _ZSTD_CHECKPOINT_MAGIC,
    MAX_CHECKPOINT_BYTES,
    RESERVATION_HISTORY_CHECKPOINT_MAGIC,
    ZSTD_CHECKPOINT_COMPRESSION,
    CheckpointError,
    decode_checkpoint,
    encode_checkpoint,
)
from marketworld.runs.checkpoint_index_lab import _derive_live_index, _exchange, expand_live_index

_MAGIC = b"MWIDX02\x00"
_HISTORY_MAGIC = RESERVATION_HISTORY_CHECKPOINT_MAGIC


def compact_reservation_checkpoint_json(blob: bytes) -> bytes:
    """Extract bounded canonical JSON bytes without materializing an envelope."""
    if (not isinstance(blob, bytes) or len(blob) > MAX_CHECKPOINT_BYTES
            or not blob.startswith(_MAGIC)):
        raise CheckpointError("invalid reservation checkpoint lab header")
    encoded = blob[len(_MAGIC):]
    if len(encoded) < _ZSTD_CHECKPOINT_HEADER.size:
        raise CheckpointError("reservation checkpoint frame is truncated")
    try:
        magic, expected = _ZSTD_CHECKPOINT_HEADER.unpack_from(encoded)
        frame = encoded[_ZSTD_CHECKPOINT_HEADER.size:]
        if magic != _ZSTD_CHECKPOINT_MAGIC or not 0 < expected <= MAX_CHECKPOINT_BYTES:
            raise CheckpointError("invalid reservation checkpoint frame header")
        module = importlib.import_module("zstandard")
        if module.get_frame_parameters(frame).window_size > MAX_CHECKPOINT_BYTES:
            raise CheckpointError("reservation checkpoint exceeds the window budget")
        raw = bytes(module.ZstdDecompressor(
            max_window_size=MAX_CHECKPOINT_BYTES // 1024,
        ).decompress(frame, max_output_size=expected, allow_extra_data=False))
    except ImportError as exc:
        raise CheckpointError("Zstandard support is unavailable") from exc
    except CheckpointError:
        raise
    except Exception as exc:
        raise CheckpointError("reservation checkpoint frame is corrupt") from exc
    if len(raw) != expected:
        raise CheckpointError("reservation checkpoint size mismatch")
    return raw


def _exact_typed_value(left: Any, right: Any) -> bool:
    """Compare JSON values without Python's bool/int equality coercion."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _exact_typed_value(left[key], right[key]) for key in left
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _exact_typed_value(a, b) for a, b in zip(left, right, strict=True)
        )
    return bool(left == right)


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
            if not _exact_typed_value(record, _reservation(orders[order_id], value)):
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


def compact_reservation_envelope(
    envelope: dict[str, Any], *, externalize_seen_order_ids: bool = False,
) -> dict[str, Any]:
    """Build the compact lab representation without changing the caller's tree."""
    if type(externalize_seen_order_ids) is not bool:
        raise CheckpointError("externalize_seen_order_ids must be boolean")
    exchange = _exchange(envelope)
    live_index = _derive_live_index(exchange)
    if exchange.get("live_order_instrument") != live_index:
        raise CheckpointError("live-order index does not match resting orders")
    cash = compact_reservations(exchange)
    compact_exchange = dict(exchange)
    del compact_exchange["live_order_instrument"]
    if externalize_seen_order_ids:
        seen_order_ids = exchange.get("seen_order_ids")
        if (
            not isinstance(seen_order_ids, list)
            or any(not isinstance(item, str) or not item for item in seen_order_ids)
            or len(set(seen_order_ids)) != len(seen_order_ids)
            or not set(live_index).issubset(seen_order_ids)
        ):
            raise CheckpointError("invalid historical order-id checkpoint index")
        del compact_exchange["seen_order_ids"]
        compact_exchange["seen_order_ids_externalized"] = True
    ledger = dict(exchange["ledger"])
    ledger["reservations"] = cash
    compact_exchange["ledger"] = ledger
    compact = dict(envelope)
    state = dict(envelope["run_state"])
    market = dict(state["market"])
    market["exchange"] = compact_exchange
    state["market"] = market
    compact["run_state"] = state
    return compact


def expand_compact_reservation_envelope(
    envelope: dict[str, Any],
) -> dict[str, Any]:
    """Rebuild omitted state fields from the compact lab representation."""
    exchange = _exchange(envelope)
    externalized = exchange.get("seen_order_ids_externalized")
    if externalized is not None and type(externalized) is not bool:
        raise CheckpointError("invalid externalized order-id checkpoint marker")
    if externalized is True:
        if "seen_order_ids" in exchange:
            raise CheckpointError("externalized order-id checkpoint retains its index")
        exchange["seen_order_ids"] = sorted(_derive_live_index(exchange))
    try:
        ledger = exchange["ledger"]
        if not isinstance(ledger, dict):
            raise TypeError
        ledger["reservations"] = expand_reservations(
            exchange, ledger["reservations"],
        )
    except (KeyError, TypeError) as exc:
        raise CheckpointError("invalid reservation checkpoint ledger") from exc
    return expand_live_index(envelope, consume=True)


def encode_compact_reservation_checkpoint(
    envelope: dict[str, Any], *, externalize_seen_order_ids: bool = False,
) -> bytes:
    """Encode an isolated candidate after validating both derived structures."""
    compact = compact_reservation_envelope(
        envelope, externalize_seen_order_ids=externalize_seen_order_ids,
    )
    magic = _HISTORY_MAGIC if externalize_seen_order_ids else _MAGIC
    blob = magic + encode_checkpoint(compact, ZSTD_CHECKPOINT_COMPRESSION)
    if len(blob) > MAX_CHECKPOINT_BYTES:
        raise CheckpointError("compact checkpoint exceeds the size budget")
    return blob


def decode_compact_reservation_checkpoint(
    blob: bytes, *, seen_order_ids: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Decode the bounded lab candidate and reconstruct its derived fields."""
    if not isinstance(blob, bytes) or len(blob) > MAX_CHECKPOINT_BYTES:
        raise CheckpointError("invalid reservation checkpoint lab header")
    if blob.startswith(_HISTORY_MAGIC):
        magic = _HISTORY_MAGIC
    elif blob.startswith(_MAGIC):
        magic = _MAGIC
    else:
        raise CheckpointError("invalid reservation checkpoint lab header")
    envelope = decode_checkpoint(blob[len(magic):], ZSTD_CHECKPOINT_COMPRESSION)
    expanded = expand_compact_reservation_envelope(envelope)
    exchange = _exchange(expanded)
    if exchange.get("seen_order_ids_externalized") is True and seen_order_ids is not None:
        try:
            recovered = list(seen_order_ids)
            if (
                any(not isinstance(item, str) or not item for item in recovered)
                or len(set(recovered)) != len(recovered)
                or not set(_derive_live_index(exchange)).issubset(recovered)
            ):
                raise CheckpointError("invalid reconstructed order-id index")
            exchange["seen_order_ids"] = recovered
            del exchange["seen_order_ids_externalized"]
        except TypeError as exc:
            raise CheckpointError("invalid reconstructed order-id index") from exc
    return expanded
