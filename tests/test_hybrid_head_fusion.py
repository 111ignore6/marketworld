"""Fused head and anchor reads preserve original append fences."""

import sqlite3
from collections import Counter
from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.market.models import Side
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import _HybridWriteStore
from marketworld.storage.sqlite import StaleRunError, StorageError


@pytest.mark.parametrize("hot", [False, True])
def test_fused_head_and_actual_anchor(tmp_path: Path, hot: bool) -> None:
    path, buyer, _ = candidate(tmp_path)
    with open_group_writer(path, RUN) as writer:
        if hot:
            assert writer.commit((
                Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
            ))[0].accepted
        store = writer._store
        with store.snapshot():
            db = store._connection
            head, digest = db.execute(
                "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (RUN,),
            ).fetchone()
            reader = EvidenceReader(db, RUN)
            assert reader.head == head
            assert reader.head_hash == digest
            assert (reader.prefix < head) == hot
            assert store._next_timeline_position(db, RUN, head) == (head + 1, digest)
            with pytest.raises(StaleRunError):
                store._next_timeline_position(db, RUN, head - 1)
            with pytest.raises(StorageError, match="unknown hybrid run"):
                store._next_timeline_position(db, "missing")
        with pytest.raises(StorageError, match="append anchor"):
            with store.action_group():
                db = store._connection
                db.execute("UPDATE runs SET head_hash=? WHERE run_id=?", (b"x" * 32, RUN))
                store._next_timeline_position(db, RUN, head)
        with store.snapshot():
            assert store._next_timeline_position(store._connection, RUN, head) == (
                head + 1, digest,
            )


def test_group_reuses_transaction_head_and_rechecks_sqlite_before_commit(
    tmp_path: Path,
) -> None:
    path, buyer, seller = candidate(tmp_path)
    commands = tuple(
        command
        for index in range(5)
        for command in (
            Submit(seller, f"ask-{index}", f"ask-{index}", "ACME", Side.SELL, 100, 1),
            Submit(buyer, f"bid-{index}", f"bid-{index}", "ACME", Side.BUY, 100, 1),
        )
    )
    statement_counts: Counter[str] = Counter()
    with open_group_writer(path, RUN) as writer:
        writer._batch_absence = True
        db = writer._store._connection

        def trace(sql: str) -> None:
            normalized = " ".join(sql.split())
            if normalized.startswith("SELECT r.head_sequence,r.head_hash"):
                statement_counts["fused_head"] += 1
            if normalized.startswith("INSERT INTO timeline (run_id, sequence"):
                statement_counts["timeline_rows"] = max(
                    statement_counts["timeline_rows"], normalized.count("),(") + 1,
                )

        db.set_trace_callback(trace)
        receipts = writer.commit(commands)
        db.set_trace_callback(None)
        assert all(receipt.accepted for receipt in receipts)
    # One reader admission and one true head read at both the group boundary
    # and its final commit fence; no per-action head query is needed.
    assert statement_counts["fused_head"] == 3
    assert statement_counts["timeline_rows"] == len(commands)
    assert recover_hybrid(path)["verified"] is True


def test_group_rejects_out_of_band_same_transaction_head_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, buyer, _ = candidate(tmp_path)
    before = recover_hybrid(path)
    original = _HybridWriteStore._flush_group_actions

    def corrupt_after_flush(self) -> None:
        original(self)
        self._connection.execute(
            "UPDATE runs SET head_sequence=head_sequence+1 WHERE run_id=?", (RUN,),
        )

    monkeypatch.setattr(_HybridWriteStore, "_flush_group_actions", corrupt_after_flush)
    command = Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
    with open_group_writer(path, RUN) as writer:
        with pytest.raises((StaleRunError, StorageError, sqlite3.Error)):
            writer.commit((command,))
        with pytest.raises(StorageError, match="invalidated"):
            writer.commit((command,))
    assert recover_hybrid(path) == before
