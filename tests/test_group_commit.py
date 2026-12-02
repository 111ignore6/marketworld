"""Group commit atomicity, cross-tier retries, invalidated state and restart."""

import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import AuthenticationError, RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.anchor_state import load_anchor, publish_anchor
from marketworld.storage.group_commit import Cancel, Submit, open_group_writer
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.incremental_anchor import create_incremental_anchor, decode_anchor
from marketworld.storage.sealed_range import SealError
from marketworld.storage.sqlite import SQLiteStore, StorageError

RUN = "group"


def candidate(tmp_path: Path, compact: bool = True, *, sampling_interval: int | None = None):
    source = tmp_path / "initial.sqlite3"
    target = tmp_path / "hybrid.sqlite3"
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.create_run(ExperimentConfig(
            RUN, 42, (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),), 10,
            equity_sample_interval_ticks=sampling_interval,
        ))
        buyer = manager.register_participant(RUN, "buyer", cash_minor=10000)
        seller = manager.register_participant(RUN, "seller", positions={"ACME": 10})
        manager.start_run(RUN)
        head = manager.checkpoint_run(RUN)
    finally:
        store.close()
    build_hybrid_direct(source, target, RUN, through_sequence=head, compact=compact)
    return target, buyer, seller


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("batch_absence", [False, True])
def test_group_retry_and_sealed_recovery(
    tmp_path: Path, compact: bool, batch_absence: bool,
) -> None:
    path, buyer, seller = candidate(tmp_path, compact)
    ask = Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 2)
    bid = Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
    cancel = Cancel(seller, "cancel", "ask")
    with open_group_writer(path, RUN) as writer:
        writer._batch_absence = batch_absence
        first = writer.commit((ask, bid, cancel, bid))
        assert all(r.accepted for r in first)
        assert first[1] == first[3] and len(first[1].trades) == 1
        head = writer.checkpoint()
    before = recover_hybrid(path)
    seal_hybrid_hot(path, RUN, through_sequence=head)
    with open_group_writer(path, RUN) as writer:
        assert writer.commit((ask, bid, cancel)) == first[:3]
    assert recover_hybrid(path) == before


def test_mid_group_exception_rolls_back_and_invalidates(tmp_path: Path) -> None:
    path, buyer, seller = candidate(tmp_path)
    before = recover_hybrid(path)
    ask = Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1)
    bid = Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
    with open_group_writer(path, RUN) as writer:
        with pytest.raises(AuthenticationError):
            writer.commit((ask, bid, Cancel("bad-token", "bad", "ask")))
        with pytest.raises(StorageError, match="invalidated"):
            writer.commit((ask,))
    assert recover_hybrid(path) == before
    with open_group_writer(path, RUN) as writer:
        receipts = writer.commit((ask, bid))
        assert all(r.accepted for r in receipts)
    with open_hybrid_manager(path) as manager:
        principal = manager.authenticate(RUN, buyer)
        assert manager.submit_order(principal, "bid", "bid", "ACME", Side.BUY, 100, 1) == (
            receipts[1]
        )


def test_group_coalesces_run_status_update_and_recovers_exactly(tmp_path: Path) -> None:
    path, buyer, seller = candidate(tmp_path)
    commands = (
        Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 4),
        *(Submit(buyer, f"bid-{i}", f"bid-{i}", "ACME", Side.BUY, 100, 1) for i in range(4)),
    )
    statements: list[str] = []
    with open_group_writer(path, RUN) as writer:
        writer._store._connection.set_trace_callback(statements.append)
        receipts = writer.commit(commands)
        writer._store._connection.set_trace_callback(None)

    status_updates = [
        statement for statement in statements
        if statement.lstrip().upper().startswith("UPDATE RUNS SET STATUS")
    ]
    assert len(status_updates) == 1
    assert all(receipt.accepted for receipt in receipts)
    assert sum(len(receipt.trades) for receipt in receipts) == 4
    assert recover_hybrid(path)["verified"] is True

@pytest.mark.parametrize("batch_absence", [False, True])
def test_group_conflicting_retry_aborts_all(tmp_path: Path, batch_absence: bool) -> None:
    from marketworld.participants.service import IdempotencyConflictError

    path, buyer, seller = candidate(tmp_path)
    before = recover_hybrid(path)
    ask = Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 2)
    bid = Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
    changed = Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 2)
    with open_group_writer(path, RUN) as writer:
        writer._batch_absence = batch_absence
        with pytest.raises(IdempotencyConflictError):
            writer.commit((ask, bid, changed))
        with pytest.raises(StorageError, match="invalidated"):
            writer.checkpoint()
    assert recover_hybrid(path) == before


def test_group_comparison_smoke(tmp_path: Path) -> None:
    from marketworld.benchmarks.group_commit_compare import compare

    report = compare(tmp_path / "lab", pairs=128, repeats=1)
    assert report["exact_recovered_state_match"] is True
    assert report["samples"][1][0]["group_transactions"] == 256
    assert report["samples"][256][0]["group_transactions"] == 1

@pytest.mark.parametrize("after_commit", [False, True])
def test_process_exit_at_group_commit_boundary(tmp_path: Path, after_commit: bool) -> None:
    path, buyer, seller = candidate(tmp_path)
    before = recover_hybrid(path)
    script = """
import os
import sys
from pathlib import Path
from marketworld.market.models import Side
from marketworld.storage.group_commit import Submit, open_group_writer

path, buyer, seller, mode = sys.argv[1:]
with open_group_writer(Path(path), "group") as writer:
    if mode == "before":
        original = writer._manager.submit_order
        def exit_after_first(*args, **kwargs):
            original(*args, **kwargs)
            os._exit(71)
        writer._manager.submit_order = exit_after_first
    writer.commit((
        Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
        Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
    ))
    os._exit(72)
"""
    # Credentials are fresh synthetic test tokens, never production secrets.
    result = subprocess.run(
        [sys.executable, "-c", script, str(path), buyer, seller,
         "after" if after_commit else "before"],
        timeout=30, check=False, capture_output=True,
    )
    assert result.returncode == (72 if after_commit else 71), result.stderr
    # The child is known to have exited. Simulate explicit stale-lock recovery.
    path.with_name(path.name + ".writer-lock").rmdir()
    with open_hybrid_manager(path) as manager:
        principal = manager.authenticate(RUN, buyer)
        page = manager.fills(principal)
        assert len(page.fills) == int(after_commit)
    state = recover_hybrid(path)
    if not after_commit:
        assert state == before
    else:
        assert state["runs"][RUN]["head_sequence"] == before["runs"][RUN]["head_sequence"] + 2
    with open_group_writer(path, RUN) as writer:
        receipts = writer.commit((
            Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
            Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
        ))
        assert all(r.accepted for r in receipts)
    if after_commit:
        assert recover_hybrid(path) == state


@pytest.mark.parametrize("compact", [False, True])
def test_persistent_writer_seals_and_retries_across_tiers(tmp_path: Path, compact: bool) -> None:
    path, buyer, seller = candidate(tmp_path, compact)
    source = tmp_path / "initial.sqlite3"
    key = b"s" * 32
    token = create_incremental_anchor(source, path, RUN, key=key)
    anchor_path = tmp_path / "anchor.db"
    publish_anchor(anchor_path, token, expected=None, key=key)
    source.unlink()
    ask = Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1)
    bid = Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
    with open_group_writer(path, RUN) as writer:
        receipts = writer.commit((ask, bid))
        head = writer.checkpoint()
        report = writer.seal(through_sequence=head, block_rows=2, anchor_token=token, key=key)
        next_token = report["anchor_token"]
        assert isinstance(next_token, bytes)
        assert decode_anchor(next_token, key).through_sequence == head
        # Lost external publication: retry within the live session.
        assert writer.seal(through_sequence=head, block_rows=2,
                           anchor_token=token, key=key)["anchor_token"] == next_token
        publish_anchor(anchor_path, next_token, expected=token, key=key)
        assert writer.commit((ask, bid)) == receipts
        second = writer.commit((
            Submit(seller, "ask2", "ask2", "ACME", Side.SELL, 100, 1),
            Submit(buyer, "bid2", "bid2", "ACME", Side.BUY, 100, 1),
        ))
        assert all(receipt.accepted for receipt in second)
        head = writer.checkpoint()
        report = writer.seal(through_sequence=head, anchor_token=next_token, key=key)
        final_token = report["anchor_token"]
        assert isinstance(final_token, bytes)
        publish_anchor(anchor_path, final_token, expected=next_token, key=key)
    assert load_anchor(anchor_path, key=key) == final_token
    before = recover_hybrid(path)
    assert before["runs"][RUN]["head_sequence"] == head
    with open_group_writer(path, RUN) as writer:
        assert writer.commit((ask, bid)) == receipts
    assert recover_hybrid(path) == before


@pytest.mark.parametrize("operation", ["commit", "checkpoint", "seal"])
def test_live_writer_rejects_external_commit(tmp_path: Path, operation: str) -> None:
    path, buyer, seller = candidate(tmp_path)
    ask = Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1)
    with open_group_writer(path, RUN) as writer:
        writer.commit((ask,))
        # Commit from a second connection without changing the event head.
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE runs SET updated_at='external' WHERE run_id=?", (RUN,))
        with pytest.raises(StorageError, match="external database commit"):
            if operation == "commit":
                writer.commit((Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),))
            elif operation == "checkpoint":
                writer.checkpoint()
            else:
                writer.seal(through_sequence=writer._manager._heads[RUN])
        with pytest.raises(StorageError, match="invalidated"):
            writer.checkpoint()


def test_live_seal_rolls_back_and_invalidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage import hybrid_writer

    path, buyer, seller = candidate(tmp_path)
    with open_group_writer(path, RUN) as writer:
        writer.commit((
            Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
            Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
        ))
        head = writer.checkpoint()
        before = recover_hybrid(path)
        verify = hybrid_writer._HybridWriteStore.verify_hash_chain
        calls = 0

        def reject_second(self, run_id):
            nonlocal calls
            calls += 1
            return verify(self, run_id) and calls == 1

        monkeypatch.setattr(hybrid_writer._HybridWriteStore, "verify_hash_chain", reject_second)
        with pytest.raises(SealError, match="sealed hybrid evidence"):
            writer.seal(through_sequence=head, block_rows=1)
        assert calls == 2
        with pytest.raises(StorageError, match="invalidated"):
            writer.checkpoint()
    assert recover_hybrid(path) == before


def test_persistent_writer_comparison_smoke(tmp_path: Path) -> None:
    from marketworld.benchmarks.persistent_writer_compare import compare

    result = compare(tmp_path / "persistent-lab", pairs=4, cycles=2, repeats=1)
    assert result["exact_recovered_state_match"] is True
    assert result["samples"]["offline"][0]["writer_open_count"] == 2
    assert result["samples"]["persistent"][0]["writer_open_count"] == 1


@pytest.mark.parametrize("compact", [False, True])
def test_hot_preflight_exact_seal_and_anchor(tmp_path: Path, compact: bool) -> None:
    path, buyer, seller = candidate(tmp_path, compact)
    key = b"p" * 32
    token = create_incremental_anchor(tmp_path / "initial.sqlite3", path, RUN, key=key)
    with open_group_writer(path, RUN) as writer:
        writer.commit((
            Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
            Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
        ))
        head = writer.checkpoint()
    other = tmp_path / "hot.db"
    shutil.copyfile(path, other)
    with open_group_writer(path, RUN) as writer:
        reference = writer.seal(through_sequence=head, block_rows=2,
                                anchor_token=token, key=key)
    with open_group_writer(other, RUN) as writer:
        actual = writer.seal(through_sequence=head, block_rows=2,
                             anchor_token=token, key=key, hot_preflight=True)
        assert actual.pop("hot_preflight_rows") == head - decode_anchor(token, key).through_sequence
        assert actual == reference
        retry = writer.seal(through_sequence=head, block_rows=2,
                            anchor_token=token, key=key, hot_preflight=True)
        assert retry["hot_preflight_rows"] == 0
        assert retry["anchor_token"] == reference["anchor_token"]
    assert recover_hybrid(path) == recover_hybrid(other)
    with closing(sqlite3.connect(path)) as a, closing(sqlite3.connect(other)) as b:
        for table, order in (
            ("sealed_blocks", "run_id,first_sequence"),
            ("timeline", "run_id,sequence"),
            ("action_trades", "run_id,sequence,trade_index"),
            ("sealed_prefix", "run_id"),
            ("sealed_action_fingerprints" if compact else "sealed_actions", "1,2,3"),
        ):
            sql = f"SELECT * FROM {table} ORDER BY {order}"
            assert a.execute(sql).fetchall() == b.execute(sql).fetchall()


@pytest.mark.parametrize("corrupt", ["hot", "old"])
def test_hot_preflight_corruption_fails_before_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, corrupt: str,
) -> None:
    from marketworld.storage import hybrid_writer

    path, buyer, seller = candidate(tmp_path)
    with open_group_writer(path, RUN) as writer:
        writer.commit((
            Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
            Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
        ))
        head = writer.checkpoint()
        before = recover_hybrid(path)
        verify = hybrid_writer._HybridWriteStore.verify_hash_chain
        original = hybrid_writer._verify_hot_preflight
        calls = 0

        def counted(self, run_id):
            nonlocal calls
            calls += 1
            return verify(self, run_id)

        def inject(store, db, run_id):
            # Same-connection injection in the mutation transaction, so the
            # session's external-commit guard cannot mask the verification test.
            if corrupt == "hot":
                db.execute("UPDATE timeline SET event_hash=? WHERE sequence=?",
                           (b"x" * 32, head - 1))
            else:
                db.execute("UPDATE sealed_blocks SET digest=? WHERE first_sequence=1",
                           (b"x" * 32,))
            return original(store, db, run_id)

        monkeypatch.setattr(hybrid_writer._HybridWriteStore, "verify_hash_chain", counted)
        # GroupWriter imports the helper directly.
        from marketworld.storage import group_commit
        monkeypatch.setattr(group_commit, "_verify_hot_preflight", inject)
        with pytest.raises(SealError):
            writer.seal(through_sequence=head, block_rows=1, hot_preflight=True)
        assert calls == (0 if corrupt == "hot" else 1)
        with pytest.raises(StorageError, match="invalidated"):
            writer.checkpoint()
    assert recover_hybrid(path) == before


def test_hot_preflight_uses_one_complete_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage import hybrid_writer

    path, buyer, seller = candidate(tmp_path)
    with open_group_writer(path, RUN) as writer:
        writer.commit((
            Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
            Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
        ))
        head = writer.checkpoint()
        verify = hybrid_writer._HybridWriteStore.verify_hash_chain
        calls = []

        def counted(self, run_id):
            calls.append(run_id)
            return verify(self, run_id)

        monkeypatch.setattr(hybrid_writer._HybridWriteStore, "verify_hash_chain", counted)
        report = writer.seal(through_sequence=head, hot_preflight=True)
        assert report["hot_preflight_rows"] == 3
        assert calls == [RUN]
    assert recover_hybrid(path)["verified"] is True
