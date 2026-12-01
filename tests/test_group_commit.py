"""Group commit atomicity, cross-tier retries, invalidated state and restart."""

import subprocess
import sys
from pathlib import Path

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import AuthenticationError, RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.group_commit import Cancel, Submit, open_group_writer
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.sqlite import SQLiteStore, StorageError

RUN = "group"


def candidate(tmp_path: Path, compact: bool = True):
    source = tmp_path / "initial.sqlite3"
    target = tmp_path / "hybrid.sqlite3"
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.create_run(ExperimentConfig(
            RUN, 42, (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),), 10,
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
def test_group_retry_and_sealed_recovery(tmp_path: Path, compact: bool) -> None:
    path, buyer, seller = candidate(tmp_path, compact)
    ask = Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 2)
    bid = Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
    cancel = Cancel(seller, "cancel", "ask")
    with open_group_writer(path, RUN) as writer:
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

def test_group_conflicting_retry_aborts_all(tmp_path: Path) -> None:
    from marketworld.participants.service import IdempotencyConflictError

    path, buyer, seller = candidate(tmp_path)
    before = recover_hybrid(path)
    ask = Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 2)
    bid = Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
    changed = Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 2)
    with open_group_writer(path, RUN) as writer:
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
