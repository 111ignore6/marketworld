from pathlib import Path

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig, RunStatus
from marketworld.storage.sqlite import SQLiteStore


def make_config(run_id: str = "scheduled-checkpoint") -> ExperimentConfig:
    return ExperimentConfig(
        run_id=run_id,
        seed=20261201,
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
    )


def test_automatic_checkpoint_waits_for_advance_boundary_and_resumes_after_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "scheduled-checkpoint.sqlite3"
    store = SQLiteStore(database)
    manager = RunManager(store, checkpoint_interval_events=4)
    manager.create_run(make_config())
    manager.register_participant(
        "scheduled-checkpoint", "buyer", cash_minor=10_000
    )
    seller_token = manager.register_participant(
        "scheduled-checkpoint", "seller", positions={"ACME": 2}
    )
    manager.start_run("scheduled-checkpoint")
    seller = manager.authenticate("scheduled-checkpoint", seller_token)

    def unexpected_snapshot(_envelope: dict[str, object]) -> bytes:
        raise AssertionError("participant actions must not serialize checkpoints")

    with monkeypatch.context() as patch:
        patch.setattr(
            "marketworld.participants.service.encode_checkpoint", unexpected_snapshot
        )
        manager.submit_order(
            seller, "ask-before-auto-checkpoint", "ask-1", "ACME", Side.SELL, 100, 1
        )
    pending = manager.checkpoint_status("scheduled-checkpoint")
    assert pending["due"] is True
    assert pending["events_since_checkpoint"] == 4
    assert pending["trigger_boundary"] == "after_advance"
    # Participant order submission must not synchronously serialize a snapshot.
    assert store.latest_checkpoint("scheduled-checkpoint") is None

    manager.advance_run("scheduled-checkpoint", until_tick=1)
    first = store.latest_checkpoint("scheduled-checkpoint")
    assert first is not None and first["valid"] is True
    first_sequence = int(first["sequence"])
    after_first = manager.checkpoint_status("scheduled-checkpoint")
    assert after_first["last_checkpoint_sequence"] == first_sequence
    assert after_first["events_since_checkpoint"] == 0
    assert after_first["due"] is False
    assert store.verify_hash_chain("scheduled-checkpoint") is True
    store.close()

    reopened = SQLiteStore(database)
    try:
        recovered = RunManager(reopened, checkpoint_interval_events=4)
        resumed_status = recovered.checkpoint_status("scheduled-checkpoint")
        assert resumed_status["last_checkpoint_sequence"] == first_sequence
        assert resumed_status["events_since_checkpoint"] == 0

        # Three durable records after the checkpoint are not enough. The
        # fourth (advance) reaches the next safe boundary and creates a snapshot.
        recovered.pause_run("scheduled-checkpoint")
        recovered.resume_run("scheduled-checkpoint")
        recovered_seller = recovered.authenticate("scheduled-checkpoint", seller_token)
        recovered.cancel_order(
            recovered_seller, "cancel-after-auto-checkpoint", "ask-1"
        )
        assert recovered.checkpoint_status("scheduled-checkpoint")["due"] is False
        recovered.advance_run("scheduled-checkpoint", until_tick=2)

        second = reopened.latest_checkpoint("scheduled-checkpoint")
        assert second is not None and second["valid"] is True
        assert int(second["sequence"]) > first_sequence
        recovered_status = recovered.checkpoint_status("scheduled-checkpoint")
        assert recovered_status["events_since_checkpoint"] == 0
        assert reopened.verify_hash_chain("scheduled-checkpoint") is True
    finally:
        reopened.close()


def test_automatic_checkpoint_can_be_disabled(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "checkpoint-disabled.sqlite3")
    try:
        manager = RunManager(store, checkpoint_interval_events=None)
        manager.create_run(make_config("checkpoint-disabled"))
        manager.register_participant("checkpoint-disabled", "trader")
        manager.start_run("checkpoint-disabled")
        manager.advance_run("checkpoint-disabled", until_tick=1)

        status = manager.checkpoint_status("checkpoint-disabled")
        assert status["enabled"] is False
        assert status["due"] is False
        assert store.latest_checkpoint("checkpoint-disabled") is None
    finally:
        store.close()


def test_checkpoint_serialization_failure_is_deferred_without_failing_committed_advance(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = SQLiteStore(tmp_path / "checkpoint-deferred.sqlite3")
    try:
        manager = RunManager(store, checkpoint_interval_events=2)
        manager.create_run(make_config("checkpoint-deferred"))
        manager.register_participant("checkpoint-deferred", "trader")
        manager.start_run("checkpoint-deferred")
        run = manager.get_run("checkpoint-deferred")
        run.schedule_event(5, "opaque-test-callback", lambda _: None)

        result = manager.advance_run("checkpoint-deferred", until_tick=1)
        assert result.current_tick == 1
        assert result.status is RunStatus.RUNNING
        status = manager.checkpoint_status("checkpoint-deferred")
        assert status["due"] is True
        assert "opaque callback" in str(status["last_error"])
        assert store.latest_checkpoint("checkpoint-deferred") is None

        # Once the unsupported callback has executed and left the pending queue,
        # the next safe boundary retries and successfully writes the checkpoint.
        manager.advance_run("checkpoint-deferred", until_tick=5)
        checkpoint = store.latest_checkpoint("checkpoint-deferred")
        assert checkpoint is not None and checkpoint["valid"] is True
        assert manager.checkpoint_status("checkpoint-deferred")["last_error"] is None
        assert "automatic checkpoint deferred" in caplog.text
    finally:
        store.close()


def test_checkpoint_interval_validation() -> None:
    for invalid in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="checkpoint_interval_events"):
            RunManager(checkpoint_interval_events=invalid)  # type: ignore[arg-type]
