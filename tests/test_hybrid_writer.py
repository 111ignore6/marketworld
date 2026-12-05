"""Independent hybrid append, sealed head, replay and cross-tier idempotency."""

import sqlite3
import subprocess
import sys
from collections.abc import Iterator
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


@pytest.mark.parametrize("locator_layout", ["text", "fingerprint", "segmented"])
def test_independent_append_and_restart(tmp_path: Path, locator_layout: str) -> None:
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
    segmented = locator_layout == "segmented"
    build_hybrid_direct(
        source, candidate, RUN, through_sequence=head,
        compact=locator_layout != "text", omit_chain_hashes=segmented,
        compact_hex_identifiers=segmented, segmented_locator=segmented,
    )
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


def test_segmented_locator_cache_reuses_snapshot_and_detects_external_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage import evidence_reader, hybrid_writer

    source, candidate = tmp_path / "source.sqlite3", tmp_path / "candidate.sqlite3"
    from marketworld.benchmarks.profile import run_profile

    run_id = "profile-persisted"
    run_profile(source, pairs=8, workload="multi")
    source_store = SQLiteStore(source)
    try:
        head = source_store.timeline_head_sequence(run_id)
    finally:
        source_store.close()
    build_hybrid_direct(
        source, candidate, run_id, through_sequence=head, block_rows=4,
        compact=True, omit_chain_hashes=True, compact_hex_identifiers=True,
        segmented_locator=True,
    )

    loads = 0
    original = evidence_reader.load_segments

    def count_loads(*args, **kwargs):
        nonlocal loads
        loads += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(evidence_reader, "load_segments", count_loads)
    with hybrid_writer._operator_store(candidate) as store:
        assert loads == 1
        with store.snapshot():
            first = store._reader(run_id)
            second = store._reader(run_id)
            assert first._segmented_locator is second._segmented_locator
            assert loads == 1

        with closing(sqlite3.connect(candidate)) as db:
            db.execute("UPDATE sealed_locator_segments SET digest=zeroblob(32)")
            db.commit()

        with store.snapshot(), pytest.raises(SealError, match="invalid segmented locator"):
            store._reader(run_id)
        assert loads == 2


def test_checkpoint_journal_trade_rows_reader_uses_writer_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.benchmarks.profile import run_profile
    from marketworld.storage import hybrid_writer
    from marketworld.storage.event_blocks import Row
    from marketworld.storage.evidence_reader import EvidenceReader
    from marketworld.storage.wire_schema import TRADES

    source, candidate = tmp_path / "source.sqlite3", tmp_path / "candidate.sqlite3"
    run_profile(source, pairs=8, workload="matched")
    source_store = SQLiteStore(source)
    try:
        head = source_store.timeline_head_sequence("profile-persisted")
    finally:
        source_store.close()
    build_hybrid_direct(source, candidate, "profile-persisted", through_sequence=head)

    original_trades = EvidenceReader.trades
    yielded_rows: list[Row] = []

    def capture_trade_rows(
        self: EvidenceReader, first: int = 1, last: int | None = None,
    ) -> Iterator[Row]:
        for raw_row in original_trades(self, first, last):
            yielded_rows.append(raw_row)
            yield raw_row

    with hybrid_writer._operator_store(candidate) as store:
        observed = 0
        with monkeypatch.context() as scoped_patch:
            scoped_patch.setattr(EvidenceReader, "trades", capture_trade_rows)
            for row in store.iter_checkpoint_journal_trade_rows(
                "profile-persisted", head,
            ):
                assert row is yielded_rows[observed]
                observed += 1
                assert len(row) == len(TRADES)
                assert store._connection.in_transaction
                assert store._connection.execute("PRAGMA query_only").fetchone()[0] == 1
        assert observed == 8
        assert not store._connection.in_transaction
        assert store._connection.execute("PRAGMA query_only").fetchone()[0] == 0


def test_operator_store_closes_sqlite_and_releases_lock_after_body_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.benchmarks.profile import run_profile
    from marketworld.storage import hybrid_writer

    source, candidate = tmp_path / "source.sqlite3", tmp_path / "candidate.sqlite3"
    run_profile(source, pairs=4, workload="matched")
    store = SQLiteStore(source)
    try:
        head = store.timeline_head_sequence("profile-persisted")
    finally:
        store.close()
    build_hybrid_direct(source, candidate, "profile-persisted", through_sequence=head)

    closed: list[hybrid_writer._HybridWriteStore] = []
    original_close = hybrid_writer._HybridWriteStore.close

    def observe_close(selected: hybrid_writer._HybridWriteStore) -> None:
        closed.append(selected)
        original_close(selected)

    monkeypatch.setattr(hybrid_writer._HybridWriteStore, "close", observe_close)
    selected: hybrid_writer._HybridWriteStore | None = None
    with pytest.raises(RuntimeError, match="body failed"):
        with hybrid_writer._operator_store(candidate) as active:
            selected = active
            raise RuntimeError("body failed")
    assert closed == [selected]
    assert selected is not None and selected._closed
    with hybrid_writer._operator_store(candidate):
        pass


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


def test_segmented_locator_publication_rolls_back_with_sealed_ranges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.benchmarks.profile import run_profile
    from marketworld.storage import hybrid_writer

    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    run_profile(source, pairs=16)
    build_hybrid_direct(
        source, candidate, "profile-persisted", through_sequence=8, block_rows=4,
        compact=True, omit_chain_hashes=True, compact_hex_identifiers=True,
        segmented_locator=True,
    )
    state = recover_hybrid(candidate)
    with closing(sqlite3.connect(candidate)) as db:
        before_segments = db.execute(
            "SELECT first_sequence,last_sequence,level,digest,payload "
            "FROM sealed_locator_segments ORDER BY first_sequence",
        ).fetchall()
    original = hybrid_writer.build_hot_range

    def fail_second(db, run_id, first, last, **kwargs):
        if first > 9:
            raise SealError("injected after the first locator segment was prepared")
        return original(db, run_id, first, last, **kwargs)

    monkeypatch.setattr(hybrid_writer, "build_hot_range", fail_second)
    with pytest.raises(SealError, match="first locator segment"):
        hybrid_writer.seal_hybrid_hot(
            candidate, "profile-persisted", through_sequence=20, block_rows=4,
        )
    assert recover_hybrid(candidate) == state
    with closing(sqlite3.connect(candidate)) as db:
        after_segments = db.execute(
            "SELECT first_sequence,last_sequence,level,digest,payload "
            "FROM sealed_locator_segments ORDER BY first_sequence",
        ).fetchall()
    assert after_segments == before_segments

def test_standalone_seal_and_token_publication_survive_process_exit(tmp_path: Path) -> None:
    from marketworld.benchmarks.profile import run_profile
    from marketworld.storage.anchor_state import load_anchor, publish_anchor

    run_id = "profile-persisted"
    key = b"v" * 32
    source, candidate = tmp_path / "source.db", tmp_path / "candidate.db"
    state = tmp_path / "state.db"
    run_profile(source, pairs=16)
    build_hybrid_direct(source, candidate, run_id, through_sequence=8, compact=True)
    initial = create_incremental_anchor(source, candidate, run_id, key=key)
    source.rename(tmp_path / "retained.db")
    publish_anchor(state, initial, expected=None, key=key)
    original = recover_hybrid(candidate)
    child = """
import os
import sqlite3
import sys
from pathlib import Path

from marketworld.storage import anchor_state, hybrid_writer

candidate, state = map(Path, sys.argv[1:3])
phase = sys.argv[3]
key = b"v" * 32
old = anchor_state.load_anchor(state, key=key)
if phase == "candidate_before":
    original_advance = hybrid_writer._advance_seal_anchor
    def advance_then_exit(*args):
        original_advance(*args)
        os._exit(73)
    hybrid_writer._advance_seal_anchor = advance_then_exit

report = hybrid_writer.seal_hybrid_hot(
    candidate, "profile-persisted", through_sequence=20, block_rows=4,
    anchor_token=old, key=key,
)
if phase == "candidate_after":
    os._exit(73)

class ExitAtCommit(sqlite3.Connection):
    def __exit__(self, exc_type, exc, tb):
        if exc_type is None and phase == "publication_before":
            os._exit(73)
        result = super().__exit__(exc_type, exc, tb)
        if exc_type is None and phase == "publication_after":
            os._exit(73)
        return result

connect = sqlite3.connect
sqlite3.connect = lambda *args, **kwargs: connect(*args, factory=ExitAtCommit, **kwargs)
anchor_state.publish_anchor(state, report["anchor_token"], expected=old, key=key)
"""
    for phase, prefix in (
        ("candidate_before", 8), ("candidate_after", 20),
        ("publication_before", 20), ("publication_after", 20),
    ):
        result = subprocess.run(
            [sys.executable, "-c", child, str(candidate), str(state), phase],
            check=False, timeout=30,
        )
        assert result.returncode == 73
        if phase == "candidate_before":
            # SQLite rolls back the interrupted transaction and the OS releases
            # the process-owned lock, so a fresh operator can recover normally.
            from marketworld.storage.hybrid_writer import _operator_store

            with _operator_store(candidate):
                pass
        with closing(sqlite3.connect(candidate)) as db:
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert db.execute("SELECT last_sequence FROM sealed_prefix").fetchone() == (prefix,)
        assert recover_hybrid(candidate) == original
        token = load_anchor(state, key=key)
        if phase != "publication_after":
            assert token == initial
        else:
            assert decode_anchor(token, key).through_sequence == 20
            assert build_append_consistency(
                build_proof_nodes(candidate, token, key=key), initial, token, key=key,
            )


@pytest.mark.parametrize("compact", [False, True])
def test_seal_recovers_and_verifies_in_same_write_transaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, compact: bool,
) -> None:
    from marketworld.benchmarks.profile import run_profile
    from marketworld.storage import hybrid_writer
    from marketworld.storage.incremental_anchor import audit_incremental_anchor

    run_id = "profile-persisted"
    source, candidate = tmp_path / "source.db", tmp_path / "candidate.db"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, run_id, through_sequence=8, compact=compact)
    key = b"t" * 32
    old = create_incremental_anchor(source, candidate, run_id, key=key)
    before = recover_hybrid(candidate)
    checked = []
    store_type = hybrid_writer._HybridWriteStore
    original = store_type.verify_hash_chain

    def observe(self, checked_run):
        db = self._connection
        assert db.in_transaction
        checked.append((db.execute("PRAGMA query_only").fetchone()[0],
                        db.execute("SELECT last_sequence FROM sealed_prefix").fetchone()[0]))
        # The recovery phase is already inside BEGIN IMMEDIATE; even an
        # uncooperative raw SQLite writer cannot change the verified snapshot.
        with closing(sqlite3.connect(candidate, timeout=0)) as other:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                other.execute("BEGIN IMMEDIATE")
        return original(self, checked_run)

    monkeypatch.setattr(store_type, "verify_hash_chain", observe)
    report = seal_hybrid_hot(candidate, run_id, through_sequence=20, block_rows=4,
                             anchor_token=old, key=key)
    assert checked == [(1, 8), (0, 20)]
    monkeypatch.setattr(store_type, "verify_hash_chain", original)
    assert recover_hybrid(candidate) == before
    token = report["anchor_token"]
    assert isinstance(token, bytes)
    assert audit_incremental_anchor(source, candidate, run_id, token, key=key)["verified"]


def test_seal_recovery_failure_leaves_prefix_and_evidence_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.benchmarks.profile import run_profile
    from marketworld.storage import hybrid_writer

    run_id = "profile-persisted"
    source, candidate = tmp_path / "source.db", tmp_path / "candidate.db"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, run_id, through_sequence=8, compact=True)
    before = recover_hybrid(candidate)
    original = hybrid_writer._HybridWriteStore.verify_hash_chain

    def reject(self, checked_run):
        assert self._connection.in_transaction
        assert self._connection.execute("PRAGMA query_only").fetchone()[0] == 1
        assert original(self, checked_run)
        return False

    monkeypatch.setattr(hybrid_writer._HybridWriteStore, "verify_hash_chain", reject)
    with pytest.raises(StorageError, match="hash chain"):
        seal_hybrid_hot(candidate, run_id, through_sequence=20)
    monkeypatch.setattr(hybrid_writer._HybridWriteStore, "verify_hash_chain", original)
    with closing(sqlite3.connect(candidate)) as db:
        assert db.execute("SELECT last_sequence FROM sealed_prefix").fetchone() == (8,)
    assert recover_hybrid(candidate) == before
    assert not candidate.with_name(candidate.name + ".writer-lock").exists()
