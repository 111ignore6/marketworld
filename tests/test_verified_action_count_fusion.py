"""Exact same-snapshot action count fusion; no reduction of recovery checks."""
from __future__ import annotations

import hashlib
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import EQUITY_HISTORY_CHECKPOINT_COMPRESSION as LAYOUT
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest, initialize_v10

RUN = "count-fixture"
PARTICIPANTS = frozenset(("buyer", "seller", "entrant"))


@pytest.fixture
def mixed_fixture(tmp_path: Path) -> tuple[Path, str]:
    db = tmp_path / "counts.sqlite3"
    manifest = InitManifest.model_validate({
        "run_id": RUN, "seed": 42, "duration_ticks": 5, "fee_bps": 5,
        "equity_sample_interval_ticks": 1,
        "instruments": [{"instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100}],
        "participants": [
            {"participant_id": "buyer", "cash_minor": 10000},
            {"participant_id": "seller", "positions": {"ACME": 10}},
            {"participant_id": "entrant", "cash_minor": 10000},
        ],
    })
    init = initialize_v10(db, manifest, engine="v14-lab", codec="zstd-9", checkpoint_layout=LAYOUT)
    tokens = init["participant_tokens"]
    with open_hybrid_manager(db, checkpoint_layout=LAYOUT, checkpoint_interval_events=None) as mgr:
        b, s, e = (mgr.authenticate(RUN, tokens[pid]) for pid in ("buyer", "seller", "entrant"))
        mgr.advance_run(RUN, 1)
        assert mgr.submit_order(s, "s1", "as1", "ACME", Side.SELL, 100, 1).accepted
        assert len(mgr.submit_order(b, "b1", "bd1", "ACME", Side.BUY, 100, 1).trades) == 1
        mgr.advance_run(RUN, 2)
        assert mgr.submit_order(b, "b2", "bd2", "ACME", Side.BUY, 99, 1).accepted
        assert mgr.cancel_order(b, "c2", "bd2").accepted
        middle = mgr.checkpoint_run(RUN)
        mgr.advance_run(RUN, 3)
        assert mgr.submit_order(s, "s3", "as3", "ACME", Side.SELL, 100, 1).accepted
        assert len(mgr.submit_order(e, "e3", "be3", "ACME", Side.BUY, 100, 1).trades) == 1
        assert mgr.submit_order(b, "b3", "bd3", "ACME", Side.BUY, 98, 1).accepted
        assert mgr.cancel_order(b, "c3", "bd3").accepted
        assert not mgr.cancel_order(b, "c3-reject", "missing").accepted
        assert not mgr.submit_order(b, "b3-reject", "bad", "ACME", Side.BUY, 100000, 1).accepted
        mgr.checkpoint_run(RUN)
        mgr.advance_run(RUN, 5)
        mgr.checkpoint_run(RUN)
        fingerprint = stream_state_fingerprint(mgr.get_run(RUN), include_journal=True)
    seal_hybrid_hot(
        db, RUN, through_sequence=middle, codec="zstd-9",
        omit_chain_hashes=True, compact_hex_identifiers=True, reference_trade_order_ids=True,
    )
    return db, fingerprint


def old_counts(store: _HybridReadStore, cutoff: int) -> dict[str, tuple]:
    counts = defaultdict(lambda: [0, 0, 0, 0, 0])
    for pid in PARTICIPANTS:
        counts[pid]
    for record in store.iter_timeline(RUN, include_trades=True):
        if record["event_type"] not in ("submit_order", "cancel_order"):
            continue
        pid = record["participant_id"]
        if cutoff and record["tick"] <= cutoff:
            assert pid != "entrant"
            continue
        index = 0 if record["event_type"] == "submit_order" else 2
        counts[pid][index] += 1
        counts[pid][index + 1] += int(record["accepted"] is True)
        counts[pid][4] += len(record["trades"])
    return {pid: tuple(c) for pid, c in counts.items()}


@pytest.mark.parametrize("cutoff", [0, 1, 2])
@pytest.mark.parametrize("fallback", ["checkpoint", "older", "genesis"])
def test_counts_exact_mixed_sealed_hot_with_all_restore_paths(
    mixed_fixture: tuple[Path, str], cutoff: int, fallback: str,
) -> None:
    db, fingerprint = mixed_fixture
    if fallback != "checkpoint":
        with sqlite3.connect(db) as conn:
            if fallback == "older":
                conn.execute(
                    "UPDATE checkpoints SET state_blob=x'00' WHERE sequence="
                    "(SELECT MAX(sequence) FROM checkpoints)",
                )
            else:
                conn.execute("DELETE FROM checkpoints")
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    with closing(_HybridReadStore(db)) as store:
        expected = old_counts(store, cutoff)
        store.arm_verified_action_counts(RUN, PARTICIPANTS, "entrant", formal_tick_offset=cutoff)
        run = RunManager(store).get_run(RUN)
        assert stream_state_fingerprint(run, include_journal=True) == fingerprint
        got = store.take_verified_action_counts(RUN)
        assert got == expected
        assert got["entrant"].fills == 1 and got["entrant"].submitted == 1
        assert got["buyer"].cancelled >= 2
        assert got["buyer"].accepted < got["buyer"].submitted
        if cutoff == 2:
            assert got["buyer"].cancelled == 2
            assert got["buyer"].submitted == 2
            assert got["seller"].submitted == 1
        # Same proof cannot be consumed twice.
        with pytest.raises(StorageError, match="absent or stale"):
            store.take_verified_action_counts(RUN)
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


def test_audit_cannot_cross_transaction_boundary(mixed_fixture: tuple[Path, str]) -> None:
    db, _ = mixed_fixture
    with closing(_HybridReadStore(db)) as store:
        store.arm_verified_action_counts(RUN, PARTICIPANTS, "entrant")
        assert store.verify_hash_chain(RUN)
        with pytest.raises(sqlite3.DatabaseError):
            store._connection.execute("ROLLBACK")
        with pytest.raises(sqlite3.DatabaseError):
            store._connection.execute("SAVEPOINT forbidden")
        assert store._connection.in_transaction
        assert store.take_verified_action_counts(RUN)["entrant"].fills == 1
        # Transaction guard is released after consumption.
        store._connection.execute("ROLLBACK")
        with pytest.raises(StorageError, match="absent or stale"):
            store.take_verified_action_counts(RUN)


def test_audit_rejects_changed_snapshot_even_if_head_same(mixed_fixture: tuple[Path, str]) -> None:
    db, _ = mixed_fixture
    with closing(_HybridReadStore(db)) as store:
        store.arm_verified_action_counts(RUN, PARTICIPANTS, "entrant")
        assert store.verify_hash_chain(RUN)
        # Deliberately bypass the private guard to demonstrate the independent
        # data-version check against a different snapshot, even with same head.
        store._connection.set_authorizer(None)
        store._connection.execute("ROLLBACK")
        with sqlite3.connect(db) as writer:
            writer.execute("UPDATE runs SET updated_at='changed' WHERE run_id=?", (RUN,))
        store._connection.execute("BEGIN")
        with pytest.raises(StorageError, match="absent or stale"):
            store.take_verified_action_counts(RUN)


def test_no_audit_before_complete_chain_and_no_unknown_participant(
    mixed_fixture: tuple[Path, str],
) -> None:
    db, _ = mixed_fixture
    with closing(_HybridReadStore(db)) as store:
        store.arm_verified_action_counts(RUN, PARTICIPANTS, "entrant")
        with pytest.raises(StorageError, match="absent or stale"):
            store.take_verified_action_counts(RUN)
        store.arm_verified_action_counts(RUN, frozenset(("buyer", "entrant")), "entrant")
        assert not store.verify_hash_chain(RUN)
        with pytest.raises(StorageError, match="absent or stale"):
            store.take_verified_action_counts(RUN)
    with closing(_HybridReadStore(db)) as store:
        store.arm_verified_action_counts(RUN, PARTICIPANTS, "entrant", formal_tick_offset=3)
        assert not store.verify_hash_chain(RUN)  # actual entrant action at cutoff tick
        with pytest.raises(StorageError, match="absent or stale"):
            store.take_verified_action_counts(RUN)


def test_corrupt_hot_action_cannot_publish_verified_counts(mixed_fixture: tuple[Path, str]) -> None:
    db, _ = mixed_fixture
    with sqlite3.connect(db) as conn:
        cursor = conn.execute(
            "UPDATE timeline SET payload_blob=x'00' WHERE sequence=("
            "SELECT MIN(sequence) FROM timeline WHERE event_type='submit_order')",
        )
        assert cursor.rowcount == 1
    with closing(_HybridReadStore(db)) as store:
        store.arm_verified_action_counts(RUN, PARTICIPANTS, "entrant")
        with pytest.raises(StorageError):
            RunManager(store)
        with pytest.raises(StorageError, match="absent or stale"):
            store.take_verified_action_counts(RUN)


@pytest.mark.parametrize("target", ["locator", "range"])
def test_corrupt_sealed_evidence_cannot_publish_verified_counts(
    mixed_fixture: tuple[Path, str], target: str,
) -> None:
    db, _ = mixed_fixture
    with sqlite3.connect(db) as conn:
        if target == "locator":
            cursor = conn.execute(
                "UPDATE sealed_locator_kway_segments SET digest=zeroblob(32) "
                "WHERE first_sequence=(SELECT MIN(first_sequence) FROM "
                "sealed_locator_kway_segments)",
            )
        else:
            cursor = conn.execute(
                "UPDATE sealed_blocks SET digest=zeroblob(32) "
                "WHERE first_sequence=(SELECT MIN(first_sequence) FROM sealed_blocks)",
            )
        assert cursor.rowcount == 1
    with closing(_HybridReadStore(db)) as store:
        store.arm_verified_action_counts(RUN, PARTICIPANTS, "entrant")
        assert not store.verify_hash_chain(RUN)
        with pytest.raises(StorageError, match="absent or stale"):
            store.take_verified_action_counts(RUN)


def test_verified_audit_refuses_external_snapshot(mixed_fixture: tuple[Path, str]) -> None:
    db, _ = mixed_fixture
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")
        with closing(_HybridReadStore(db, snapshot=conn)) as store:
            with pytest.raises(StorageError, match="owned read-only"):
                store.arm_verified_action_counts(RUN, PARTICIPANTS, "entrant")
        assert conn.in_transaction
        conn.rollback()
