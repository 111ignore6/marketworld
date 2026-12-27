from pathlib import Path

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig, RunStatus
from marketworld.storage.sqlite import SQLiteStore, StaleRunError, StorageError


def config() -> ExperimentConfig:
    return ExperimentConfig(
        run_id="fenced",
        seed=42,
        instruments=(InstrumentSpec("ACME", "Acme", initial_price_ticks=100),),
        duration_ticks=10,
    )


def test_stale_manager_cannot_commit_actions_or_corrupt_timeline(tmp_path: Path) -> None:
    path = tmp_path / "market.sqlite3"
    first = SQLiteStore(path)
    second = None
    try:
        leader = RunManager(first)
        leader.create_run(config())
        token = leader.register_participant("fenced", "buyer", cash_minor=1000)
        leader.start_run("fenced")
        second = SQLiteStore(path)
        stale = RunManager(second)
        buyer = leader.authenticate("fenced", token)
        stale_buyer = stale.authenticate("fenced", token)

        assert leader.submit_order(buyer, "a", "bid-a", "ACME", Side.BUY, 100, 6).accepted
        head = first.timeline_head_sequence("fenced")
        # A stale process would believe it can still spend all 1000.
        with pytest.raises(StorageError, match="failed to persist action"):
            stale.submit_order(stale_buyer, "b", "bid-b", "ACME", Side.BUY, 100, 6)
        assert first.timeline_head_sequence("fenced") == head
        assert first.action_record("fenced", "buyer", "b") is None
        assert leader.observation(buyer).account.reserved_cash_minor == 600
        with pytest.raises(StorageError, match="quarantined"):
            stale.observation(stale_buyer)
        assert first.verify_hash_chain("fenced")
    finally:
        if second is not None:
            second.close()
        first.close()

    reopened = SQLiteStore(path)
    try:
        recovered = RunManager(reopened)
        principal = recovered.authenticate("fenced", token)
        assert recovered.observation(principal).account.reserved_cash_minor == 600
        assert not recovered.submit_order(
            principal, "b", "bid-b", "ACME", Side.BUY, 100, 6
        ).accepted
    finally:
        reopened.close()


def test_stale_registration_rolls_back_all_rows(tmp_path: Path) -> None:
    first = SQLiteStore(tmp_path / "market.sqlite3")
    second = None
    try:
        leader = RunManager(first)
        leader.create_run(config())
        second = SQLiteStore(first.path)
        stale = RunManager(second)
        leader.start_run("fenced")
        with pytest.raises(StaleRunError, match="stale timeline head"):
            stale.register_participant("fenced", "late", cash_minor=1000)
        assert first.participants_for_run("fenced") == ()
        assert first.verify_hash_chain("fenced")
        assert leader.get_run("fenced").status is RunStatus.RUNNING
    finally:
        if second is not None:
            second.close()
        first.close()


def test_stale_observation_and_clock_advance_are_fenced(tmp_path: Path) -> None:
    first = SQLiteStore(tmp_path / "market.sqlite3")
    second = None
    third = None
    try:
        leader = RunManager(first)
        leader.create_run(config())
        leader.start_run("fenced")
        second = SQLiteStore(first.path)
        third = SQLiteStore(first.path)
        stale_reader = RunManager(second)
        stale_writer = RunManager(third)
        leader.advance_run("fenced", 5)
        with pytest.raises(StaleRunError, match="stale timeline head"):
            stale_reader.get_run("fenced")
        with pytest.raises(StorageError, match="failed to persist run transition"):
            stale_writer.advance_run("fenced", 2)
        assert leader.get_run("fenced").current_tick == 5
        assert first.verify_hash_chain("fenced")
    finally:
        if third is not None:
            third.close()
        if second is not None:
            second.close()
        first.close()


def test_expected_head_check_precedes_action_idempotency(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "market.sqlite3")
    try:
        manager = RunManager(store)
        manager.create_run(config())
        token = manager.register_participant("fenced", "buyer", cash_minor=1000)
        manager.start_run("fenced")
        principal = manager.authenticate("fenced", token)
        previous = store.timeline_head_sequence("fenced")
        receipt = manager.submit_order(principal, "a", "bid", "ACME", Side.BUY, 100, 1)
        assert receipt.accepted
        record = store.action_record("fenced", "buyer", "a")
        assert record is not None
        with pytest.raises(StaleRunError):
            store.record_action(
                "fenced", "buyer", "a", "submit_order", 0,
                str(record["request_hash"]), {}, True, {}, expected_head=previous,
            )
        assert manager.submit_order(principal, "a", "bid", "ACME", Side.BUY, 100, 1) == receipt
        assert store.timeline_head_sequence("fenced") == previous + 1
    finally:
        store.close()


def test_bounded_private_order_pairs_retain_owner_scope_and_freshness(tmp_path: Path) -> None:
    from dataclasses import replace

    from marketworld.participants.service import AuthorizationError

    first = SQLiteStore(tmp_path / "market.sqlite3")
    second = None
    try:
        leader = RunManager(first)
        leader.create_run(config())
        buyer_token = leader.register_participant("fenced", "buyer", cash_minor=1000)
        other_token = leader.register_participant("fenced", "other", cash_minor=1000)
        leader.start_run("fenced")
        buyer = leader.authenticate("fenced", buyer_token)
        other = leader.authenticate("fenced", other_token)
        assert leader.submit_order(buyer, "a", "bid-a", "ACME", Side.BUY, 100, 1).accepted
        assert leader.submit_order(buyer, "b", "bid-b", "ACME", Side.BUY, 100, 1).accepted
        assert leader._own_live_order_pairs("fenced", (
            (other, "bid-a"), (buyer, "bid-b"), (buyer, "missing"), (buyer, "bid-a"),
        )) == ((buyer, "bid-b"), (buyer, "bid-a"))
        with pytest.raises(AuthorizationError, match="required scope"):
            leader._own_live_order_pairs("fenced", (
                (replace(buyer, scopes=frozenset()), "bid-a"),
            ))
        with pytest.raises(AuthorizationError, match="run mismatch"):
            leader._own_live_order_pairs("fenced", ((replace(buyer, run_id="other"), "bid-a"),))
        with pytest.raises(ValueError, match="group bounds"):
            leader._own_live_order_pairs("fenced", ((buyer, "bid-a"),) * 193)
        second = SQLiteStore(first.path)
        stale = RunManager(second)
        stale_buyer = stale.authenticate("fenced", buyer_token)
        assert leader.cancel_order(buyer, "cancel", "bid-a").accepted
        with pytest.raises(StaleRunError, match="stale timeline head"):
            stale._own_live_order_pairs("fenced", ((stale_buyer, "bid-a"),))
    finally:
        if second is not None:
            second.close()
        first.close()
