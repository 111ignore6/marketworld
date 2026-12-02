"""Independent hybrid append, sealed head, replay and cross-tier idempotency."""

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import IdempotencyConflictError, RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.anchor_proof import build_append_consistency, build_proof_nodes
from marketworld.storage.hybrid_candidate import rehydrate_hybrid
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.incremental_anchor import (
    create_incremental_anchor,
    decode_anchor,
    encode_anchor,
)
from marketworld.storage.sealed_range import SealError
from marketworld.storage.sqlite import SQLiteStore, StorageError

RUN = "writer-test"


@pytest.mark.parametrize("compact", [False, True])
def test_independent_append_and_restart(tmp_path: Path, compact: bool) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.create_run(ExperimentConfig(
            RUN, 42, (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),), 10,
        ))
        buyer_token = manager.register_participant(RUN, "buyer", cash_minor=10000)
        seller_token = manager.register_participant(RUN, "seller", positions={"ACME": 10})
        buyer = manager.authenticate(RUN, buyer_token)
        seller = manager.authenticate(RUN, seller_token)
        manager.start_run(RUN)
        ask = manager.submit_order(seller, "ask", "ask", "ACME", Side.SELL, 100, 3)
        first = manager.submit_order(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
        assert ask.accepted and first.accepted
        manager.checkpoint_run(RUN)
        head = store.timeline_head_sequence(RUN)
    finally:
        store.close()
    build_hybrid_direct(source, candidate, RUN, through_sequence=head, compact=compact)
    key = b"v" * 32
    original_token = create_incremental_anchor(source, candidate, RUN, key=key)
    source.rename(tmp_path / "retained-source.sqlite3")
    with open_hybrid_manager(candidate) as manager:
        with pytest.raises(StorageError, match="lock"):
            with open_hybrid_manager(candidate):
                pass
        buyer = manager.authenticate(RUN, buyer_token)
        seller = manager.authenticate(RUN, seller_token)
        assert manager.submit_order(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1) == first
        with pytest.raises(IdempotencyConflictError):
            manager.submit_order(buyer, "bid", "bid", "ACME", Side.BUY, 100, 2)
        second = manager.submit_order(buyer, "bid2", "bid2", "ACME", Side.BUY, 100, 1)
        assert second.accepted and len(second.trades) == 1
        assert manager.cancel_order(seller, "cancel", "ask").accepted
        page = manager.fills(seller)
        assert len(page.fills) == 2
        assert all(fill.order_id == "ask" for fill in page.fills)
        manager.advance_run(RUN, 3)
        manager.checkpoint_run(RUN)
    after = recover_hybrid(candidate)
    final_head = after["runs"][RUN]["head_sequence"]
    invalid_token = encode_anchor(
        replace(decode_anchor(original_token, key), source_head_hash=bytes(32)), key,
    )
    with pytest.raises(SealError, match="changed the anchored head"):
        seal_hybrid_hot(candidate, RUN, through_sequence=final_head, block_rows=2,
                        anchor_token=invalid_token, key=key)
    with closing(sqlite3.connect(candidate)) as db:
        assert db.execute("SELECT last_sequence FROM sealed_prefix").fetchone()[0] == head
    seal = seal_hybrid_hot(candidate, RUN, through_sequence=final_head, block_rows=2,
                           anchor_token=original_token, key=key)
    token = seal["anchor_token"]
    assert isinstance(token, bytes)
    nodes = build_proof_nodes(candidate, token, key=key)
    assert build_append_consistency(nodes, original_token, token, key=key)
    retry = seal_hybrid_hot(candidate, RUN, through_sequence=final_head, block_rows=2,
                            anchor_token=original_token, key=key)
    assert retry["new_blocks"] == 0
    assert retry["anchor_token"] == token
    assert seal["verified"] is True
    assert recover_hybrid(candidate) == after
    with open_hybrid_manager(candidate) as manager:
        buyer = manager.authenticate(RUN, buyer_token)
        assert manager.submit_order(buyer, "bid2", "bid2", "ACME", Side.BUY, 100, 1) == second
        assert manager.get_run(RUN).current_tick == 3
        manager.checkpoint_run(RUN)
    assert recover_hybrid(candidate)["runs"][RUN]["state_fingerprint"] == (
        after["runs"][RUN]["state_fingerprint"]
    )
    assert rehydrate_hybrid(candidate, tmp_path / "restored.sqlite3")["verified"] is True


def test_standalone_seal_rolls_back_after_deleting_first_range(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.benchmarks.profile import run_profile
    from marketworld.storage import hybrid_writer

    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    run_profile(source, pairs=16)
    build_hybrid_direct(source, candidate, "profile-persisted", through_sequence=8)
    state = recover_hybrid(candidate)
    before = candidate.read_bytes()
    original = hybrid_writer.build_hot_range

    def fail_second(db, run_id, first, last, **kwargs):
        if first > 9:
            raise SealError("injected after first range reclaimed")
        return original(db, run_id, first, last, **kwargs)

    monkeypatch.setattr(hybrid_writer, "build_hot_range", fail_second)
    with pytest.raises(SealError, match="injected"):
        seal_hybrid_hot(candidate, "profile-persisted", through_sequence=20, block_rows=4)
    assert recover_hybrid(candidate) == state
    with closing(sqlite3.connect(candidate)) as db:
        assert db.execute("SELECT last_sequence FROM sealed_prefix").fetchone()[0] == 8
    # SQLite may change header bookkeeping, so compare logical state as above.
    assert len(candidate.read_bytes()) == len(before)
