"""Prepared seal is a bounded proposal, never a trusted snapshot."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest
from test_group_commit import RUN, candidate

from marketworld.benchmarks.wal_budget_compare import lab_writer
from marketworld.market.models import Side
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sealed_range import SealError


def test_prepared_seal_allows_later_append(tmp_path: Path) -> None:
    path, buyer, seller = candidate(tmp_path)
    with open_group_writer(path, RUN) as writer:
        commands = (
            Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
            Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
        )
        receipts = writer.commit(commands)
        head = writer.checkpoint()
        plan = writer.prepare_seal(through_sequence=head, block_rows=2)
        later = Submit(buyer, "later", "later", "ACME", Side.BUY, 100, 1)
        extra = writer.commit((later,))
        assert extra[0].accepted
        before = recover_hybrid(path)
        result = writer.publish_prepared(plan)
        assert result["sealed_through"] == head
        assert result["head_sequence"] == head + 1
        assert writer.commit(commands) == receipts
        assert writer.commit((later,)) == extra
    assert recover_hybrid(path) == before


@pytest.mark.parametrize("prepared", [False, True])
@pytest.mark.parametrize("compact_hex", [False, True])
def test_v10_hashless_online_seal_recovers_exactly(
    tmp_path: Path, prepared: bool, compact_hex: bool,
) -> None:
    import sqlite3
    from contextlib import closing

    path, buyer, _ = candidate(tmp_path)
    with closing(sqlite3.connect(path)) as db:
        old_prefix = db.execute("SELECT last_sequence FROM sealed_prefix").fetchone()[0]
    with open_group_writer(path, RUN) as writer:
        writer.commit(tuple(
            Submit(buyer, f"bid-{i}", f"bid-{i}", "ACME", Side.BUY, 100, 1)
            for i in range(4)
        ))
        head = writer.checkpoint()
        before = recover_hybrid(path)
        if prepared:
            plan = writer.prepare_seal(
                through_sequence=head, block_rows=2, omit_chain_hashes=True,
                compact_hex_identifiers=compact_hex,
            )
            assert plan.omit_chain_hashes is True
            report = writer.publish_prepared(plan)
        else:
            report = writer.seal(
                through_sequence=head, block_rows=2, omit_chain_hashes=True,
                compact_hex_identifiers=compact_hex,
            )
        assert report["omitted_chain_hashes"] is True
    with closing(sqlite3.connect(path)) as db:
        assert db.execute(
            "SELECT DISTINCT version FROM sealed_blocks WHERE first_sequence>?",
            (old_prefix,),
        ).fetchall() == [(3 if compact_hex else 2,)]
    assert recover_hybrid(path) == before


def test_prepared_v5_compact_order_references_publish_exactly(tmp_path: Path) -> None:
    path, buyer, seller = candidate(tmp_path)
    with open_group_writer(path, RUN) as writer:
        ask_id = "a" * 128
        bid_id = "b" * 128
        writer.commit((
            Submit(seller, ask_id, ask_id, "ACME", Side.SELL, 100, 1),
            Submit(buyer, bid_id, bid_id, "ACME", Side.BUY, 100, 1),
        ))
        head = writer.checkpoint()
        before = recover_hybrid(path)
        plan = writer.prepare_seal(
            through_sequence=head, block_rows=16, omit_chain_hashes=True,
            compact_hex_identifiers=True, reference_trade_order_ids=True,
        )
        assert plan.reference_trade_order_ids is True
        report = writer.publish_prepared(plan)
        assert report["range_block_version_5_count"] > 0
    assert recover_hybrid(path) == before


@pytest.mark.parametrize("kind", ["digest", "prefix", "source"])
def test_prepared_publish_rejects_stale_or_tampered(
    tmp_path: Path, kind: str,
) -> None:
    path, buyer, _ = candidate(tmp_path)
    with open_group_writer(path, RUN) as writer:
        writer.commit((Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),))
        head = writer.checkpoint()
        plan = writer.prepare_seal(through_sequence=head, block_rows=1)
        if kind == "digest":
            plan = replace(plan, blocks=plan.blocks[:-1] + (
                replace(plan.blocks[-1], digest=b"x" * 32),
            ))
        elif kind == "prefix":
            writer.seal(through_sequence=head)
        else:
            plan = replace(plan, source_hash=b"x" * 32)
        before = recover_hybrid(path)
        with pytest.raises(SealError):
            writer.publish_prepared(plan)
    assert recover_hybrid(path) == before


def test_publish_exact_source_check_rolls_back_even_after_first_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage import hybrid_writer

    path, buyer, _ = candidate(tmp_path)
    with open_group_writer(path, RUN) as writer:
        writer.commit(tuple(
            Submit(buyer, f"bid-{i}", f"bid-{i}", "ACME", Side.BUY, 100, 1)
            for i in range(3)
        ))
        head = writer.checkpoint()
        plan = writer.prepare_seal(through_sequence=head, block_rows=1)
        before = recover_hybrid(path)
        original = hybrid_writer.verify_prepared_block

        def inject(db, block):
            if block.first_sequence == plan.prefix + 2:
                # Metadata is outside the event hash; exact row comparison
                # must reject this change even when semantic hash is intact.
                db.execute("UPDATE timeline SET created_at=? WHERE sequence=?",
                           ("changed", block.first_sequence))
            return original(db, block)

        monkeypatch.setattr(hybrid_writer, "verify_prepared_block", inject)
        with pytest.raises(SealError, match="differs from current source"):
            writer.publish_prepared(plan)
    assert recover_hybrid(path) == before
    with open_group_writer(path, RUN) as writer:
        with writer._store.snapshot():
            db = writer._store._connection
            assert db.execute("SELECT last_sequence FROM sealed_prefix").fetchone()[0] == (
                plan.prefix
            )
            assert db.execute(
                "SELECT COUNT(*) FROM timeline WHERE created_at='changed'",
            ).fetchone()[0] == 0


def test_wal_prepare_snapshot_does_not_hold_writer_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage import prepared_seal

    path, buyer, _ = candidate(tmp_path)
    entered, release = Event(), Event()
    original = prepared_seal._encode_range

    def paused(*args, **kwargs):
        entered.set()
        if not release.wait(15):
            raise RuntimeError("test did not release preparation")
        return original(*args, **kwargs)

    monkeypatch.setattr(prepared_seal, "_encode_range", paused)
    with lab_writer(path, RUN, 256) as writer:
        first = Submit(buyer, "first", "first", "ACME", Side.BUY, 100, 1)
        assert writer.commit((first,))[0].accepted
        head = writer.checkpoint()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(writer.prepare_seal, through_sequence=head, block_rows=2)
            try:
                assert entered.wait(5)
                # Preparation has an open read snapshot and is deliberately
                # blocked. An independent writer commit must still complete.
                later = Submit(buyer, "later", "later", "ACME", Side.BUY, 100, 1)
                assert writer.commit((later,))[0].accepted
                assert not future.done()
            finally:
                release.set()
            plan = future.result(timeout=10)
        result = writer.publish_prepared(plan)
        assert result["sealed_through"] == head
        assert result["head_sequence"] == head + 1
    assert recover_hybrid(path)["runs"][RUN]["head_sequence"] == head + 1
