from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import ActionReceipt, RunManager
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun, RunStatus, StartPlan
from marketworld.scenarios.events import ScenarioEvent, ScenarioEventRegistry
from marketworld.storage.sqlite import SQLiteStore, StorageError


def config() -> ExperimentConfig:
    return ExperimentConfig(
        run_id="replay",
        seed=42,
        instruments=(InstrumentSpec("ACME", "Acme", initial_price_ticks=100),),
        duration_ticks=20,
    )


@pytest.mark.parametrize("difference", ["fill", "cancel", "rejection"])
def test_replay_refuses_changed_action_semantics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, difference: str
) -> None:
    path = tmp_path / "replay.sqlite3"
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        manager.create_run(config())
        buyer_token = manager.register_participant("replay", "buyer", cash_minor=1000)
        seller_token = manager.register_participant("replay", "seller", positions={"ACME": 5})
        buyer = manager.authenticate("replay", buyer_token)
        seller = manager.authenticate("replay", seller_token)
        manager.start_run("replay")
        manager.submit_order(seller, "ask", "ask", "ACME", Side.SELL, 100, 2)
        manager.submit_order(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
        manager.cancel_order(seller, "cancel", "ask")
        rejected = manager.submit_order(buyer, "poor", "poor", "ACME", Side.BUY, 100, 100)
        assert not rejected.accepted
        assert store.verify_hash_chain("replay")
    finally:
        store.close()

    original = RunManager._execute_action

    def changed(self: RunManager, *args: Any, **kwargs: Any) -> ActionReceipt:
        receipt = original(self, *args, **kwargs)
        if difference == "fill" and receipt.trades:
            return replace(
                receipt, trades=(replace(receipt.trades[0], price_ticks=101),)
            )
        if difference == "cancel" and receipt.action_type == "cancel_order":
            return replace(receipt, remaining_quantity=99)
        if difference == "rejection" and not receipt.accepted:
            return replace(receipt, error_code="wrong_reason")
        return receipt

    monkeypatch.setattr(RunManager, "_execute_action", changed)
    reopened = SQLiteStore(path)
    try:
        assert reopened.verify_hash_chain("replay")
        with pytest.raises(StorageError, match="replayed action receipt mismatch"):
            RunManager(reopened)
    finally:
        reopened.close()


def test_hash_valid_but_wrong_advance_result_is_rejected(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "replay.sqlite3")
    try:
        manager = RunManager(store)
        manager.create_run(config())
        manager.start_run("replay")
        store.record_event(
            "replay", 5, "advance", {"until_tick": 5, "max_events": None},
            {
                "current_tick": 5, "events_executed": 99,
                "pending_events": 0, "status": "running",
            },
            run_status="running",
        )
        assert store.verify_hash_chain("replay")
        with pytest.raises(StorageError, match="advance evidence mismatch"):
            RunManager(store)
    finally:
        store.close()


@pytest.mark.parametrize("after_commit", [False, True])
@pytest.mark.parametrize("command", ["pause", "resume"])
def test_lifecycle_write_failure_recovers_committed_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, after_commit: bool, command: str
) -> None:
    path = tmp_path / "lifecycle.sqlite3"
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        manager.create_run(config())
        manager.start_run("replay")
        before = RunStatus.RUNNING
        after = RunStatus.PAUSED
        if command == "resume":
            manager.pause_run("replay")
            before, after = after, before
        original = store.record_event

        def fail(*args: Any, **kwargs: Any) -> int:
            if after_commit:
                original(*args, **kwargs)
            raise OSError("injected")

        with monkeypatch.context() as patch:
            patch.setattr(store, "record_event", fail)
            operation = manager.pause_run if command == "pause" else manager.resume_run
            with pytest.raises(StorageError, match="failed to persist run transition"):
                operation("replay")
            with pytest.raises(StorageError, match="quarantined"):
                manager.get_run("replay")
    finally:
        store.close()

    reopened = SQLiteStore(path)
    try:
        run = RunManager(reopened).get_run("replay")
        assert run.status is (after if after_commit else before)
        assert reopened.verify_hash_chain("replay")
    finally:
        reopened.close()


def test_partial_event_failure_restores_only_last_committed_prefix(tmp_path: Path) -> None:
    registry = ScenarioEventRegistry()

    def validate(run: ExperimentRun, payload: Mapping[str, object]) -> None:
        pass

    def fail(run: ExperimentRun, payload: Mapping[str, object]) -> None:
        run.set_trading_halt("ACME", True, "uncommitted")
        raise ValueError("injected scenario failure")

    registry.register("test.failure", 1, validate, fail)
    path = tmp_path / "failure.sqlite3"
    store = SQLiteStore(path)
    try:
        manager = RunManager(store, scenario_registry=registry)
        manager.create_run(config())
        manager.schedule_scenario_event(
            "replay", ScenarioEvent("broken", "test.failure", 1, 5, {})
        )
        manager.start_run("replay")
        manager.advance_run("replay", 2)
        with pytest.raises(ValueError, match="injected scenario failure"):
            manager.advance_run("replay", 10)
        assert store.verify_hash_chain("replay")
        with pytest.raises(StorageError, match="quarantined"):
            manager.get_run("replay")
        evidence = store.timeline("replay")[-1]
        assert evidence["tick"] == 2
        assert evidence["payload"] == {
            "reason": "ValueError: injected scenario failure",
            "attempted_tick": 5,
            "failure_policy": "last-committed-prefix-v1",
        }
    finally:
        store.close()

    reopened = SQLiteStore(path)
    try:
        run = RunManager(reopened, scenario_registry=registry).get_run("replay")
        assert run.status is RunStatus.FAILED
        assert run.current_tick == 2
        assert not run.snapshot("ACME").trading_halted
        assert run.failure_reason == "ValueError: injected scenario failure"
    finally:
        reopened.close()


@pytest.mark.parametrize("after_commit", [False, True])
def test_start_failure_recovers_initial_equity_exactly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, after_commit: bool
) -> None:
    path = tmp_path / "start.sqlite3"
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        manager.create_run(replace(config(), equity_sample_interval_ticks=5))
        manager.register_participant("replay", "buyer", cash_minor=1000)
        original = store.record_event

        def fail(*args: Any, **kwargs: Any) -> int:
            if after_commit:
                original(*args, **kwargs)
            raise OSError("injected start failure")

        with monkeypatch.context() as patch:
            patch.setattr(store, "record_event", fail)
            with pytest.raises(StorageError, match="failed to persist run transition"):
                manager.start_run("replay")
    finally:
        store.close()
    reopened = SQLiteStore(path)
    try:
        run = RunManager(reopened).get_run("replay")
        if after_commit:
            assert run.status is RunStatus.RUNNING
            assert run.equity_samples("buyer")[0].point.equity_minor == 1000
        else:
            assert run.status is RunStatus.CREATED
            assert run.equity_samples("buyer") == ()
    finally:
        reopened.close()


def test_recorded_start_can_recover_after_apply_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "start.sqlite3"
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        manager.create_run(config())

        def fail(self: ExperimentRun, plan: StartPlan) -> None:
            raise OSError("injected apply failure")

        with monkeypatch.context() as patch:
            patch.setattr(ExperimentRun, "apply_start", fail)
            with pytest.raises(StorageError, match="failed to apply recorded"):
                manager.start_run("replay")
            with pytest.raises(StorageError, match="quarantined"):
                manager.get_run("replay")
    finally:
        store.close()
    reopened = SQLiteStore(path)
    try:
        assert RunManager(reopened).get_run("replay").status is RunStatus.RUNNING
        assert reopened.verify_hash_chain("replay")
    finally:
        reopened.close()


def test_registration_order_is_preserved_during_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "registration.sqlite3"
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        manager.create_run(config())
        manager.register_participant("replay", "z-first", cash_minor=1000)
        manager.register_participant("replay", "a-second", cash_minor=1000)
        manager.start_run("replay")
    finally:
        store.close()

    seen: list[str] = []
    original = ExperimentRun.register_participant

    def record(
        self: ExperimentRun, participant_id: str, cash_minor: int = 0,
        positions: dict[str, int] | None = None,
    ) -> None:
        seen.append(participant_id)
        original(self, participant_id, cash_minor, positions)

    monkeypatch.setattr(ExperimentRun, "register_participant", record)
    reopened = SQLiteStore(path)
    try:
        RunManager(reopened)
        assert seen == ["z-first", "a-second"]
    finally:
        reopened.close()
