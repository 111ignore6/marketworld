"""V14 k-way locator online storage and recovery tests."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.market.models import Side
from marketworld.storage.action_locator import K_WAY_SINGLE_RUN_VERSION
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.hybrid_candidate import rehydrate_hybrid
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.segmented_locator import KWaySegmentedLocator
from marketworld.storage.sqlite import SQLiteStore


@pytest.mark.parametrize("fanout", [4, 8, 16])
@pytest.mark.parametrize("prepared", [False, True])
def test_v14_kway_locator_online_append_seal_and_restore(
    tmp_path: Path, fanout: int, prepared: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline, buyer, seller = candidate(tmp_path)
    source = tmp_path / "initial.sqlite3"
    target = tmp_path / f"v14-f{fanout}.sqlite3"
    store = SQLiteStore(source)
    try:
        through = store.timeline_head_sequence(RUN)
    finally:
        store.close()
    original_source = source.read_bytes()
    built = build_hybrid_direct(
        source, target, RUN, through_sequence=through, block_rows=2,
        codec="zstd-19", compact=True, omit_chain_hashes=True,
        compact_hex_identifiers=True, reference_trade_order_ids=True,
        kway_locator_fanout=fanout,
    )
    assert built["version"] == K_WAY_SINGLE_RUN_VERSION
    assert built["kway_locator_fanout"] == fanout
    assert built["segmented_locator"] is False
    assert built["locator_fingerprint_bits"] == 32
    assert recover_hybrid(target) == recover_hybrid(baseline)
    assert source.read_bytes() == original_source

    ask = Submit(seller, "ask-v14", "ask-v14", "ACME", Side.SELL, 100, 2)
    bid = Submit(buyer, "bid-v14", "bid-v14", "ACME", Side.BUY, 100, 1)
    with open_group_writer(target, RUN, required_version=K_WAY_SINGLE_RUN_VERSION) as writer:
        receipts = writer.commit((ask, bid, bid))
        assert receipts[1] == receipts[2]
        assert len(receipts[1].trades) == 1
        head = writer.checkpoint()
        before_seal = recover_hybrid(target)
        if prepared:
            plan = writer.prepare_seal(
                through_sequence=head, block_rows=2, codec="zstd-19",
                omit_chain_hashes=True, compact_hex_identifiers=True,
                reference_trade_order_ids=True,
            )
            report = writer.publish_prepared(plan)
        else:
            report = writer.seal(
                through_sequence=head, block_rows=2, codec="zstd-19",
                omit_chain_hashes=True, compact_hex_identifiers=True,
                reference_trade_order_ids=True,
            )
        assert report["verified"] is True
        assert report["locator_fingerprint_bits"] == 32
        assert writer.commit((ask, bid)) == receipts[:2]

    assert recover_hybrid(target) == before_seal
    assert rehydrate_hybrid(target, tmp_path / f"restored-f{fanout}.sqlite3")[
        "verified"
    ] is True
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (K_WAY_SINGLE_RUN_VERSION,)
        assert db.execute(
            "SELECT fanout FROM sealed_locator_kway_config WHERE slot=0",
        ).fetchone() == (fanout,)
        assert db.execute("SELECT COUNT(*) FROM sealed_locator_kway_segments").fetchone()[0] > 0
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        db.execute("BEGIN")
        reader = EvidenceReader(db, RUN)
        assert reader.action("buyer", "bid-v14") is not None
        assert reader.action("buyer", "missing-v14") is None
        assert reader.locator_count() > 0
        reader.verify_locator_collisions()
        found = reader.action("buyer", "bid-v14")
        assert found is not None
        sequence = int(found[1])

        def reject_full_scan(*args: object, **kwargs: object) -> tuple[int, ...]:
            raise AssertionError("known-sequence checks must use segment-directed lookup")

        monkeypatch.setattr(KWaySegmentedLocator, "candidates", reject_full_scan)
        assert reader.locator_contains("buyer", "bid-v14", sequence)
        assert reader.verify_locator_batch(
            [("buyer", "bid-v14", sequence)], sealed=True,
        )
        db.rollback()
