import copy

import pytest

from marketworld.runs.checkpoint import CheckpointError
from marketworld.runs.checkpoint_index_lab import (
    compact_live_index,
    decode_compact_checkpoint,
    encode_compact_checkpoint,
    expand_live_index,
)


def test_live_index_roundtrip_and_input_unchanged() -> None:
    exchange = {"books": {"a": {"resting_orders": [
        {"order": {"order_id": "x", "instrument_id": "a"}}
    ]}}, "live_order_instrument": {"x": "a"}}
    envelope = {"run_state": {"market": {"exchange": exchange}}}
    original = copy.deepcopy(envelope)
    compact = compact_live_index(envelope)
    assert envelope == original
    assert expand_live_index(compact) == original
    with pytest.raises(CheckpointError):
        expand_live_index(original)


def test_rejects_index_mismatch_and_duplicate_orders() -> None:
    order = {"order": {"order_id": "x", "instrument_id": "a"}}
    exchange = {"books": {"a": {"resting_orders": [order]}},
                "live_order_instrument": {"x": "wrong"}}
    envelope = {"run_state": {"market": {"exchange": exchange}}}
    with pytest.raises(CheckpointError):
        compact_live_index(envelope)
    exchange["live_order_instrument"] = {"x": "a"}
    exchange["books"]["a"]["resting_orders"].append(order)
    with pytest.raises(CheckpointError):
        compact_live_index(envelope)


def test_consumed_tree_roundtrips_and_rejection_is_atomic() -> None:
    exchange = {"books": {"a": {"resting_orders": [
        {"order": {"order_id": "x", "instrument_id": "a"}}
    ]}}, "live_order_instrument": {"x": "a"}}
    envelope = {"run_state": {"market": {"exchange": exchange}}}
    original = copy.deepcopy(envelope)
    assert compact_live_index(envelope, consume=True) is envelope
    assert expand_live_index(envelope, consume=True) is envelope
    assert envelope == original
    exchange["live_order_instrument"] = {"x": "wrong"}
    invalid = copy.deepcopy(envelope)
    with pytest.raises(CheckpointError):
        compact_live_index(envelope, consume=True)
    assert envelope == invalid


def test_versioned_lab_codec_roundtrip_and_corruption() -> None:
    pytest.importorskip("zstandard")
    envelope = {"run_state": {"market": {"exchange": {
        "books": {"a": {"resting_orders": [
            {"order": {"order_id": "x", "instrument_id": "a"}}
        ]}}, "live_order_instrument": {"x": "a"},
    }}}}
    blob = encode_compact_checkpoint(envelope)
    assert decode_compact_checkpoint(blob) == envelope
    assert envelope["run_state"]["market"]["exchange"]["live_order_instrument"] == {"x": "a"}
    for damaged in (blob[:-1], b"BADHDR!!" + blob[8:], blob + b"x"):
        with pytest.raises(CheckpointError):
            decode_compact_checkpoint(damaged)


@pytest.mark.parametrize("orders", ["", {}, None, 0])
def test_rejects_non_array_order_collection(orders: object) -> None:
    envelope = {"run_state": {"market": {"exchange": {
        "books": {"a": {"resting_orders": orders}}, "live_order_instrument": {},
    }}}}
    with pytest.raises(CheckpointError):
        compact_live_index(envelope)


def test_lab_header_counts_toward_blob_budget(monkeypatch) -> None:
    pytest.importorskip("zstandard")
    import marketworld.runs.checkpoint_index_lab as lab

    envelope = {"run_state": {"market": {"exchange": {
        "books": {}, "live_order_instrument": {},
    }}}}
    blob = encode_compact_checkpoint(envelope)
    monkeypatch.setattr(lab, "MAX_CHECKPOINT_BYTES", len(blob) - 1)
    with pytest.raises(CheckpointError, match="budget"):
        encode_compact_checkpoint(envelope)
    with pytest.raises(CheckpointError):
        decode_compact_checkpoint(blob)
