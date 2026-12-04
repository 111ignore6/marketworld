"""Regressions for the compact V5 sealed-range representation."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.hybrid_advanced import RUN_ID
from marketworld.benchmarks.online_storage_certification import _generate_reference
from marketworld.storage.event_blocks import encode_rows
from marketworld.storage.sealed_range import (
    COMPACT_ACTION_HEX_VERSION,
    RUN_ID_ELIDED_VERSION,
    SealError,
    _decode_trade_references,
    _read_uvarint,
    _write_uvarint,
    build_range,
    decode_range,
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


@pytest.mark.parametrize(
    ("omit_run_id", "expected_version"),
    [(False, COMPACT_ACTION_HEX_VERSION), (True, RUN_ID_ELIDED_VERSION)],
)
def test_resting_ranges_compact_submit_ids_without_trades(
    tmp_path: Path, omit_run_id: bool, expected_version: int,
) -> None:
    source = tmp_path / "resting-long-ids.sqlite3"
    generated = _generate_reference(
        source, pairs=64, identifiers="long", workload="resting",
    )
    head = int(generated["head_sequence"])

    with closing(sqlite3.connect(source)) as db:
        db.execute("BEGIN")
        baseline = build_range(
            db, RUN_ID, 1, head, codec="zstd-5",
            omit_chain_hashes=True, compact_hex_identifiers=True,
            omit_run_id=omit_run_id,
        )
        compacted = build_range(
            db, RUN_ID, 1, head, codec="zstd-5",
            omit_chain_hashes=True, compact_hex_identifiers=True,
            reference_trade_order_ids=True, omit_run_id=omit_run_id,
        )

        assert compacted.trade_count == 0
        assert compacted.version == expected_version
        assert len(compacted.timeline) < len(baseline.timeline)
        assert decode_range(compacted) == decode_range(baseline)
        stored = db.execute(
            "SELECT * FROM timeline WHERE run_id=? ORDER BY sequence", (RUN_ID,),
        ).fetchall()
        assert decode_range(compacted)[0] == [tuple(row) for row in stored]
