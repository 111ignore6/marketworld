"""Reusing verified content never accepts changed bytes or stale locators."""

from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.market.models import Side
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage import seal_audit_cache
from marketworld.storage.seal_audit_cache import SealAuditCache


@pytest.mark.parametrize("compact", [False, True])
def test_sealed_audit_cache_rechecks_content_and_index(tmp_path: Path, compact: bool) -> None:
    path, buyer, seller = candidate(tmp_path, compact)
    with open_group_writer(path, RUN) as writer:
        commands = (
            Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
            Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
        )
        receipts = writer.commit(commands)
        head = writer.checkpoint()
        store = writer._store
        cache = SealAuditCache()
        store._seal_audit_cache = cache
        writer.seal(through_sequence=head, block_rows=2, hot_preflight=True)
        before = recover_hybrid(path)
        verified = cache.verified_rows
        with store.snapshot():
            assert store.verify_hash_chain(RUN)
            assert cache.verified_rows == verified
            assert cache.reused_rows == head
        # Retain a valid claimed digest but change compressed bytes.
        with pytest.raises(RuntimeError, match="rollback"):
            with store.action_group():
                db = store._connection
                data = db.execute(
                    "SELECT timeline FROM sealed_blocks WHERE first_sequence=1",
                ).fetchone()[0]
                db.execute("UPDATE sealed_blocks SET timeline=? WHERE first_sequence=1",
                           (data[:-1] + bytes([data[-1] ^ 1]),))
                assert not store.verify_hash_chain(RUN)
                raise RuntimeError("rollback")
        # A verified content summary does not certify the current locator table.
        with pytest.raises(RuntimeError, match="rollback"):
            with store.action_group():
                db = store._connection
                table = "sealed_action_fingerprints" if compact else "sealed_actions"
                db.execute(f"DELETE FROM {table} WHERE sequence=?", (head - 1,))
                assert not store.verify_hash_chain(RUN)
                raise RuntimeError("rollback")
        with store.snapshot():
            assert store.verify_hash_chain(RUN)
        assert writer.commit(commands) == receipts
    assert recover_hybrid(path) == before


@pytest.mark.parametrize("budget", ["blocks", "rows", "bytes"])
def test_sealed_audit_cache_saturation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, budget: str,
) -> None:
    path, buyer, seller = candidate(tmp_path, True)
    if budget == "blocks":
        monkeypatch.setattr(seal_audit_cache, "MAX_SUMMARIES", 1)
    elif budget == "rows":
        monkeypatch.setattr(seal_audit_cache, "MAX_SUMMARY_ROWS", 2)
    else:
        monkeypatch.setattr(seal_audit_cache, "MAX_SUMMARY_BYTES", 0)
    cache = SealAuditCache()
    with open_group_writer(path, RUN) as writer:
        receipts = writer.commit((
            Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
            Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
        ))
        head = writer.checkpoint()
        store = writer._store
        store._seal_audit_cache = cache
        writer.seal(through_sequence=head, block_rows=2, hot_preflight=True)
        assert len(cache._entries) <= seal_audit_cache.MAX_SUMMARIES
        assert cache.rows <= seal_audit_cache.MAX_SUMMARY_ROWS
        assert cache.bytes <= seal_audit_cache.MAX_SUMMARY_BYTES
        assert cache.rows < head
        admitted = dict(cache._entries)
        verified = cache.verified_rows
        reused = cache.reused_rows
        with store.snapshot():
            assert store.verify_hash_chain(RUN)
        assert cache._entries == admitted
        assert cache.verified_rows - verified == head - cache.rows
        assert cache.reused_rows - reused == cache.rows
        assert all(receipt.accepted for receipt in receipts)
        before = recover_hybrid(path)
    assert recover_hybrid(path) == before
