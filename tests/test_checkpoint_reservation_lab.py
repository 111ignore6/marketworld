import pytest

from marketworld.runs.checkpoint import CheckpointError
from marketworld.runs.checkpoint_reservation_lab import (
    compact_reservations,
    decode_compact_reservation_checkpoint,
    encode_compact_reservation_checkpoint,
    expand_reservations,
)


def test_reservation_roundtrip_with_partial_buy_and_sell() -> None:
    entries = [
        {"order": {"order_id": "a", "instrument_id": "X", "participant_id": "buyer",
                   "side": "buy", "price_ticks": 100}, "remaining": 2},
        {"order": {"order_id": "b", "instrument_id": "X", "participant_id": "seller",
                   "side": "sell", "price_ticks": 101}, "remaining": 3},
    ]
    reservations = [
        {"order_id": "a", "participant_id": "buyer", "side": "buy", "instrument_id": "X",
         "limit_price_ticks": 100, "remaining_quantity": 2, "cash_reserved_minor": 202},
        {"order_id": "b", "participant_id": "seller", "side": "sell", "instrument_id": "X",
         "limit_price_ticks": 101, "remaining_quantity": 3, "cash_reserved_minor": 0},
    ]
    exchange = {"books": {"X": {"resting_orders": entries}},
                "ledger": {"reservations": reservations}}
    cash = compact_reservations(exchange)
    assert cash == [202, 0]
    assert expand_reservations(exchange, cash) == reservations
    pytest.importorskip("zstandard")
    exchange["live_order_instrument"] = {"a": "X", "b": "X"}
    envelope = {"run_state": {"market": {"exchange": exchange}}}
    blob = encode_compact_reservation_checkpoint(envelope)
    assert decode_compact_reservation_checkpoint(blob) == envelope
    for broken in (blob[:-1], b"bad" + blob, blob + b"x"):
        with pytest.raises(CheckpointError):
            decode_compact_reservation_checkpoint(broken)
    unknown_version = b"MWIDX99\x00" + blob[8:]
    with pytest.raises(CheckpointError, match="invalid reservation checkpoint lab header"):
        decode_compact_reservation_checkpoint(unknown_version)
    reservations[0]["remaining_quantity"] = 1
    with pytest.raises(CheckpointError):
        compact_reservations(exchange)
    reservations[0]["remaining_quantity"] = True
    with pytest.raises(CheckpointError):
        compact_reservations(exchange)
    with pytest.raises(CheckpointError):
        expand_reservations(exchange, [True, 0])
