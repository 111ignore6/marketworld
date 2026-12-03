"""Regressions for the compact V5 sealed-range representation."""

import pytest

from marketworld.storage.event_blocks import encode_rows
from marketworld.storage.sealed_range import (
    SealError,
    _decode_trade_references,
    _read_uvarint,
    _write_uvarint,
)
from marketworld.storage.wire_schema import TRADES


def test_v5_trade_id_counter_can_exceed_reference_offset_limit() -> None:
    counter = 40_000
    encoded_counter = bytearray()
    _write_uvarint(encoded_counter, counter)
    encoded_trade = (
        None, 0, None, b"\x01" + bytes(encoded_counter), "ACME", "buyer",
        "seller", 100, 1, "buy-order", "sell-order", None,
    )
    raw = b"\x00" + encode_rows(
        [encoded_trade], "column", len(TRADES), compact_hex_identifiers=True,
    )
    timeline = [(
        "run", 1, 77, "observe", None, None, None, "{}", b"", None,
        None, None, b"\x00" * 32, 4, "1970-01-01T00:00:00Z",
    )]

    restored = _decode_trade_references(
        raw, timeline, 1, 1, v5=True, run_id="run",
    )

    assert restored == [(
        "run", 1, 0, "ACME-40000", "ACME", "buyer", "seller", 100, 1,
        "buy-order", "sell-order", 77,
    )]


def test_v5_trade_reference_varints_keep_the_small_bound() -> None:
    encoded = bytearray()
    _write_uvarint(encoded, 40_000)

    assert _read_uvarint(bytes(encoded), 0) == (40_000, len(encoded))
    with pytest.raises(SealError, match="noncanonical"):
        _read_uvarint(bytes(encoded), 0, max_value=32_766)
