import sqlite3
from pathlib import Path

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig, RunStatus
from marketworld.scenarios.events import ScenarioEvent
from marketworld.storage.sqlite import SQLiteStore


def make_config() -> ExperimentConfig:
    return ExperimentConfig(
        run_id="checkpoint-durable",
        seed=712,
        instruments=(
            InstrumentSpec(
                instrument_id="ACME",
                name="Acme",
                lot_size=1,
                min_price_ticks=1,
                max_price_ticks=10_000,
                initial_price_ticks=100,
            ),
        ),
        duration_ticks=20,
        fee_bps=100,
        equity_sample_interval_ticks=2,
    )


def prepare_checkpointed_run(path: Path) -> tuple[dict[str, str], dict[str, object]]:
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    tokens = {
        "buyer": manager.register_participant("checkpoint-durable", "buyer", cash_minor=10_000),
        "seller": manager.register_participant(
            "checkpoint-durable", "seller", positions={"ACME": 3}
        ),
    }
    manager.schedule_scenario_event(
        "checkpoint-durable",
        ScenarioEvent(
            event_id="halt-at-six",
            event_type="market.trading_halt",
            schema_version=1,
            tick=6,
            payload={
                "instrument_id": "ACME",
                "halted": True,
                "reason": "durable checkpoint test",
            },
        ),
    )
    manager.start_run("checkpoint-durable")
    buyer = manager.authenticate("checkpoint-durable", tokens["buyer"])
    seller = manager.authenticate("checkpoint-durable", tokens["seller"])
    manager.submit_order(
        seller, "ask-before-checkpoint", "ask-1", "ACME", Side.SELL, 100, 2
    )
    manager.submit_order(
        buyer, "bid-before-checkpoint", "bid-1", "ACME", Side.BUY, 100, 1
    )
    manager.advance_run("checkpoint-durable", until_tick=4)
    checkpoint_sequence = manager.checkpoint_run("checkpoint-durable")
    assert checkpoint_sequence == store.timeline_head_sequence("checkpoint-durable")
    checkpoint = store.latest_checkpoint("checkpoint-durable")
    assert checkpoint is not None and checkpoint["valid"] is True
    seller = manager.authenticate("checkpoint-durable", tokens["seller"])
    manager.cancel_order(seller, "cancel-after-checkpoint", "ask-1")
    manager.advance_run("checkpoint-durable", until_tick=10)
    run = manager.get_run("checkpoint-durable")
    expected: dict[str, object] = {
        "snapshot": run.snapshot("ACME"),
        "buyer": run.account("buyer"),
        "seller": run.account("seller"),
        "journal": run._market.journal,
        "buyer_curve": run.equity_samples("buyer"),
        "seller_curve": run.equity_samples("seller"),
        "tick": run.current_tick,
        "status": run.status,
        "revision": run.market_revision,
    }
    store.close()
    return tokens, expected


def test_restart_uses_checkpoint_and_replays_only_the_suffix(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "checkpoint.sqlite3"
    tokens, expected = prepare_checkpointed_run(path)
    replayed_actions: list[str] = []
    original = RunManager._execute_action

    def track(self, run, principal, action_id, payload):
        replayed_actions.append(action_id)
        return original(self, run, principal, action_id, payload)

    monkeypatch.setattr(RunManager, "_execute_action", track)
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        run = manager.get_run("checkpoint-durable")
        assert replayed_actions == ["cancel-after-checkpoint"]
        assert run.snapshot("ACME") == expected["snapshot"]
        assert run.account("buyer") == expected["buyer"]
        assert run.account("seller") == expected["seller"]
        assert run._market.journal == expected["journal"]
        assert run.equity_samples("buyer") == expected["buyer_curve"]
        assert run.equity_samples("seller") == expected["seller_curve"]
        assert run.current_tick == expected["tick"]
        assert run.status is expected["status"] is RunStatus.RUNNING
        assert run.market_revision == expected["revision"]
        buyer = manager.authenticate("checkpoint-durable", tokens["buyer"])
        assert manager.receipt(buyer, "bid-before-checkpoint").accepted is True
        assert store.verify_hash_chain("checkpoint-durable")
    finally:
        store.close()


def test_corrupt_checkpoint_falls_back_to_verified_full_replay(tmp_path: Path) -> None:
    path = tmp_path / "checkpoint-corrupt.sqlite3"
    _, expected = prepare_checkpointed_run(path)
    connection = sqlite3.connect(path)
    connection.execute(
        "UPDATE checkpoints SET state_blob = ? WHERE run_id = ?",
        (b"corrupt-checkpoint", "checkpoint-durable"),
    )
    connection.commit()
    connection.close()

    store = SQLiteStore(path)
    try:
        checkpoint = store.latest_checkpoint("checkpoint-durable")
        assert checkpoint is not None and checkpoint["valid"] is False
        manager = RunManager(store)
        run = manager.get_run("checkpoint-durable")
        assert run.snapshot("ACME") == expected["snapshot"]
        assert run.account("buyer") == expected["buyer"]
        assert run.account("seller") == expected["seller"]
        assert run.current_tick == expected["tick"]
        assert run.status is RunStatus.RUNNING
        assert store.verify_hash_chain("checkpoint-durable")
    finally:
        store.close()


def test_checkpoint_before_registration_can_replay_later_participants(tmp_path: Path) -> None:
    path = tmp_path / "checkpoint-before-registration.sqlite3"
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    checkpoint_sequence = manager.checkpoint_run("checkpoint-durable")
    token = manager.register_participant(
        "checkpoint-durable", "late-buyer", cash_minor=5_000
    )
    manager.start_run("checkpoint-durable")
    store.close()

    reopened = SQLiteStore(path)
    try:
        recovered = RunManager(reopened)
        run = recovered.get_run("checkpoint-durable")
        assert checkpoint_sequence == 2
        assert run.status is RunStatus.RUNNING
        assert run.account("late-buyer").cash_minor == 5_000
        principal = recovered.authenticate("checkpoint-durable", token)
        assert recovered.observation(principal).current_tick == 0
    finally:
        reopened.close()
