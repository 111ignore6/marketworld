import json
import sqlite3

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig, RunStatus
from marketworld.scenarios.events import ScenarioEvent
from marketworld.storage.sqlite import SQLiteStore, StorageError


def make_config() -> ExperimentConfig:
    return ExperimentConfig(
        run_id="durable-run",
        seed=2026,
        instruments=(InstrumentSpec("ACME", "Acme Corp", initial_price_ticks=100),),
        duration_ticks=100,
    )


def test_run_state_receipts_and_credentials_recover_after_restart(tmp_path) -> None:
    path = tmp_path / "marketworld.sqlite3"
    first_store = SQLiteStore(path)
    first_manager = RunManager(first_store)
    first_manager.create_run(make_config())
    buyer_token = first_manager.register_participant(
        "durable-run", "buyer", cash_minor=10_000
    )
    seller_token = first_manager.register_participant(
        "durable-run", "seller", positions={"ACME": 5}
    )
    first_manager.start_run("durable-run")

    seller = first_manager.authenticate("durable-run", seller_token)
    ask_receipt = first_manager.submit_order(
        seller, "ask-action", "ask-1", "ACME", Side.SELL, 105, 2
    )
    buyer = first_manager.authenticate("durable-run", buyer_token)
    bid_receipt = first_manager.submit_order(
        buyer, "bid-action", "bid-1", "ACME", Side.BUY, 110, 1
    )
    first_manager.advance_run("durable-run", until_tick=5)
    first_manager.pause_run("durable-run")
    first_store.close()

    recovered_store = SQLiteStore(path)
    recovered_manager = RunManager(recovered_store)
    recovered_run = recovered_manager.get_run("durable-run")
    recovered_buyer = recovered_manager.authenticate("durable-run", buyer_token)
    observation = recovered_manager.observation(recovered_buyer)
    recovered_receipt = recovered_manager.receipt(recovered_buyer, "bid-action")
    retry_receipt = recovered_manager.submit_order(
        recovered_buyer, "bid-action", "bid-1", "ACME", Side.BUY, 110, 1
    )

    assert ask_receipt.accepted is True
    assert bid_receipt.accepted is True
    assert recovered_run.status is RunStatus.PAUSED
    assert recovered_run.current_tick == 5
    assert recovered_run.market_revision == 2
    assert observation.account.positions[0].quantity == 1
    assert observation.account.cash_minor == 9_895
    assert recovered_receipt == bid_receipt
    assert retry_receipt == bid_receipt
    assert recovered_store.verify_hash_chain("durable-run") is True
    recovered_store.close()


def test_rejected_action_receipt_is_durable_and_does_not_change_market(tmp_path) -> None:
    path = tmp_path / "marketworld.sqlite3"
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    token = manager.register_participant("durable-run", "poor-buyer", cash_minor=0)
    manager.start_run("durable-run")
    principal = manager.authenticate("durable-run", token)

    receipt = manager.submit_order(
        principal, "rejected-action", "bid-1", "ACME", Side.BUY, 100, 1
    )
    assert receipt.accepted is False
    assert receipt.error_code == "insufficientfundserror"
    assert manager.get_run("durable-run").market_revision == 0
    store.close()

    reopened = SQLiteStore(path)
    recovered = RunManager(reopened)
    recovered_principal = recovered.authenticate("durable-run", token)
    recovered_receipt = recovered.receipt(recovered_principal, "rejected-action")

    assert recovered_receipt == receipt
    assert recovered.get_run("durable-run").market_revision == 0
    assert reopened.verify_hash_chain("durable-run") is True
    reopened.close()


def test_tampered_timeline_is_rejected_during_recovery(tmp_path) -> None:
    path = tmp_path / "marketworld.sqlite3"
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    manager.register_participant("durable-run", "buyer", cash_minor=1000)
    manager.start_run("durable-run")
    store.close()

    import sqlite3

    connection = sqlite3.connect(path)
    connection.execute(
        "UPDATE timeline SET payload_json = ? WHERE run_id = ? AND sequence = 1",
        ('{"tampered":true}', "durable-run"),
    )
    connection.commit()
    connection.close()

    reopened = SQLiteStore(path)
    try:
        RunManager(reopened)
        raise AssertionError("tampered timeline unexpectedly recovered")
    except StorageError as exc:
        assert "hash chain" in str(exc)
    finally:
        reopened.close()


def test_participant_allocation_is_checked_against_registration_evidence(tmp_path) -> None:
    path = tmp_path / "marketworld.sqlite3"
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    manager.register_participant("durable-run", "buyer", cash_minor=1000)
    store.close()

    connection = sqlite3.connect(path)
    connection.execute(
        "UPDATE participants SET initial_cash_minor = 2000 WHERE participant_id = ?",
        ("buyer",),
    )
    connection.commit()
    connection.close()

    reopened = SQLiteStore(path)
    try:
        RunManager(reopened)
        raise AssertionError("tampered participant allocation unexpectedly recovered")
    except StorageError as exc:
        assert "allocation evidence mismatch" in str(exc)
    finally:
        reopened.close()


def test_run_configuration_is_checked_against_creation_evidence(tmp_path) -> None:
    path = tmp_path / "marketworld.sqlite3"
    store = SQLiteStore(path)
    store.create_run(
        "durable-run",
        {
            "run_id": "durable-run",
            "seed": 2026,
            "duration_ticks": 100,
            "fee_bps": 0,
            "instruments": [
                {
                    "instrument_id": "ACME",
                    "name": "Acme Corp",
                    "lot_size": 1,
                    "min_price_ticks": 1,
                    "max_price_ticks": 100000,
                    "initial_price_ticks": 100,
                }
            ],
        },
    )
    store.close()

    connection = sqlite3.connect(path)
    row = connection.execute(
        "SELECT config_json FROM runs WHERE run_id = ?", ("durable-run",)
    ).fetchone()
    config_data = json.loads(row[0])
    config_data["seed"] = 99
    connection.execute(
        "UPDATE runs SET config_json = ? WHERE run_id = ?",
        (json.dumps(config_data, sort_keys=True, separators=(",", ":")), "durable-run"),
    )
    connection.commit()
    connection.close()

    reopened = SQLiteStore(path)
    try:
        RunManager(reopened)
        raise AssertionError("tampered run configuration unexpectedly recovered")
    except StorageError as exc:
        assert "configuration evidence mismatch" in str(exc)
    finally:
        reopened.close()



def test_typed_scenario_event_is_durable_and_replayed_after_restart(tmp_path) -> None:
    path = tmp_path / "marketworld.sqlite3"
    first_store = SQLiteStore(path)
    first_manager = RunManager(first_store)
    first_manager.create_run(make_config())
    buyer_token = first_manager.register_participant(
        "durable-run", "buyer", cash_minor=10_000
    )
    first_manager.schedule_scenario_event(
        "durable-run",
        ScenarioEvent(
            event_id="halt-acme-001",
            event_type="market.trading_halt",
            schema_version=1,
            tick=5,
            payload={
                "instrument_id": "ACME",
                "halted": True,
                "reason": "scheduled volatility pause",
            },
        ),
    )
    first_manager.start_run("durable-run")
    first_manager.advance_run("durable-run", until_tick=5)
    before_restart = first_manager.get_run("durable-run").snapshot("ACME")
    assert before_restart.trading_halted is True
    assert before_restart.revision == 1
    assert first_store.verify_hash_chain("durable-run") is True
    first_store.close()

    recovered_store = SQLiteStore(path)
    recovered_manager = RunManager(recovered_store)
    recovered_run = recovered_manager.get_run("durable-run")
    after_restart = recovered_run.snapshot("ACME")
    assert recovered_run.current_tick == 5
    assert recovered_run.status is RunStatus.RUNNING
    assert after_restart.trading_halted is True
    assert after_restart.halt_reason == "scheduled volatility pause"
    assert after_restart.revision == 1

    buyer = recovered_manager.authenticate("durable-run", buyer_token)
    blocked_receipt = recovered_manager.submit_order(
        buyer, "blocked-after-restart", "blocked-bid", "ACME", Side.BUY, 99, 1
    )
    assert blocked_receipt.accepted is False
    assert blocked_receipt.error_message == (
        "instrument trading is halted: scheduled volatility pause"
    )
    assert recovered_store.verify_hash_chain("durable-run") is True
    recovered_store.close()



def test_same_tick_scenario_event_triggered_by_rejected_action_replays_after_restart(
    tmp_path,
) -> None:
    path = tmp_path / "marketworld.sqlite3"
    first_store = SQLiteStore(path)
    first_manager = RunManager(first_store)
    first_manager.create_run(make_config())
    token = first_manager.register_participant(
        "durable-run", "buyer", cash_minor=10_000
    )
    first_manager.schedule_scenario_event(
        "durable-run",
        ScenarioEvent(
            event_id="halt-at-opening",
            event_type="market.trading_halt",
            schema_version=1,
            tick=0,
            payload={
                "instrument_id": "ACME",
                "halted": True,
                "reason": "opening event",
            },
        ),
    )
    first_manager.start_run("durable-run")
    principal = first_manager.authenticate("durable-run", token)
    receipt = first_manager.submit_order(
        principal, "opening-bid", "bid-1", "ACME", Side.BUY, 100, 1
    )

    assert receipt.accepted is False
    assert receipt.market_revision == 1
    assert first_manager.get_run("durable-run").snapshot("ACME").trading_halted is True
    first_store.close()

    recovered_store = SQLiteStore(path)
    recovered_manager = RunManager(recovered_store)
    recovered_run = recovered_manager.get_run("durable-run")
    assert recovered_run.snapshot("ACME").trading_halted is True
    assert recovered_run.market_revision == 1
    recovered_principal = recovered_manager.authenticate("durable-run", token)
    recovered_receipt = recovered_manager.receipt(recovered_principal, "opening-bid")
    assert recovered_receipt == receipt
    assert recovered_store.verify_hash_chain("durable-run") is True
    recovered_store.close()



def test_recovery_does_not_query_or_cache_every_historical_receipt(
    tmp_path, monkeypatch
) -> None:
    path = tmp_path / "marketworld.sqlite3"
    first_store = SQLiteStore(path)
    first_manager = RunManager(first_store)
    first_manager.create_run(make_config())
    buyer_token = first_manager.register_participant(
        "durable-run", "buyer", cash_minor=10_000
    )
    seller_token = first_manager.register_participant(
        "durable-run", "seller", positions={"ACME": 2}
    )
    first_manager.start_run("durable-run")
    seller = first_manager.authenticate("durable-run", seller_token)
    buyer = first_manager.authenticate("durable-run", buyer_token)
    first_manager.submit_order(
        seller, "ask-action", "ask-1", "ACME", Side.SELL, 100, 1
    )
    expected_receipt = first_manager.submit_order(
        buyer, "bid-action", "bid-1", "ACME", Side.BUY, 100, 1
    )
    first_store.close()

    recovered_store = SQLiteStore(path)
    original_action_record = SQLiteStore.action_record

    def unexpected_action_record(
        self: SQLiteStore, run_id: str, participant_id: str, action_id: str
    ) -> dict[str, object] | None:
        raise AssertionError("recovery must not issue one receipt query per timeline action")

    with monkeypatch.context() as patch:
        patch.setattr(SQLiteStore, "action_record", unexpected_action_record)
        recovered_manager = RunManager(recovered_store)

    assert recovered_manager._receipts == {}
    recovered_buyer = recovered_manager.authenticate("durable-run", buyer_token)
    assert recovered_manager.receipt(recovered_buyer, "bid-action") == expected_receipt
    assert original_action_record is SQLiteStore.action_record
    recovered_store.close()



def test_recovered_receipts_use_compact_response_and_normalized_timeline_fields(
    tmp_path,
) -> None:
    path = tmp_path / "marketworld.sqlite3"
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    buyer_token = manager.register_participant(
        "durable-run", "buyer", cash_minor=10_000
    )
    seller_token = manager.register_participant(
        "durable-run", "seller", positions={"ACME": 1}
    )
    manager.start_run("durable-run")
    seller = manager.authenticate("durable-run", seller_token)
    buyer = manager.authenticate("durable-run", buyer_token)
    manager.submit_order(
        seller, "ask-action", "ask-1", "ACME", Side.SELL, 100, 1
    )
    expected = manager.submit_order(
        buyer, "bid-action", "bid-1", "ACME", Side.BUY, 100, 1
    )

    record = store.action_record("durable-run", "buyer", "bid-action")
    assert record is not None
    assert record["action_id"] == "bid-action"
    assert record["participant_id"] == "buyer"
    response = record["response"]
    assert isinstance(response, dict)
    assert set(response) == {"market_revision"}
    assert manager.receipt(buyer, "bid-action") == expected
    store.close()

    recovered_store = SQLiteStore(path)
    recovered_manager = RunManager(recovered_store)
    recovered_buyer = recovered_manager.authenticate("durable-run", buyer_token)
    assert recovered_manager.receipt(recovered_buyer, "bid-action") == expected
    assert recovered_store.verify_hash_chain("durable-run") is True
    recovered_store.close()



def test_rejected_cross_participant_cancel_replays_without_changing_order(tmp_path) -> None:
    path = tmp_path / "marketworld.sqlite3"
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    buyer_token = manager.register_participant("durable-run", "buyer", cash_minor=1000)
    seller_token = manager.register_participant("durable-run", "seller")
    manager.start_run("durable-run")
    buyer = manager.authenticate("durable-run", buyer_token)
    seller = manager.authenticate("durable-run", seller_token)
    assert manager.submit_order(buyer, "place", "bid", "ACME", Side.BUY, 100, 2).accepted
    rejected = manager.cancel_order(seller, "deny", "bid")
    assert rejected.accepted is False
    store.close()

    reopened = SQLiteStore(path)
    recovered = RunManager(reopened)
    buyer = recovered.authenticate("durable-run", buyer_token)
    seller = recovered.authenticate("durable-run", seller_token)
    assert recovered.receipt(seller, "deny") == rejected
    assert recovered.observation(buyer).account.reserved_cash_minor == 200
    assert recovered.cancel_order(buyer, "allow", "bid").accepted
    reopened.close()


def test_durable_receipt_queries_and_retries_do_not_grow_cache(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "cache.sqlite3")
    manager = RunManager(store)
    manager.create_run(make_config())
    token = manager.register_participant("durable-run", "buyer", cash_minor=10000)
    buyer = manager.authenticate("durable-run", token)
    manager.start_run("durable-run")
    for index in range(20):
        action = f"action-{index}"
        order = f"bid-{index}"
        receipt = manager.submit_order(buyer, action, order, "ACME", Side.BUY, 100, 1)
        assert receipt.accepted
        assert manager.receipt(buyer, action) == receipt
        assert manager.submit_order(buyer, action, order, "ACME", Side.BUY, 100, 1) == receipt
    assert manager._receipts == {}
    store.close()


@pytest.mark.parametrize("after_commit", [False, True])
def test_uncertain_action_commit_quarantines_until_restart(
    tmp_path, monkeypatch, after_commit: bool
) -> None:
    path = tmp_path / "fault.sqlite3"
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    token = manager.register_participant("durable-run", "buyer", cash_minor=1000)
    buyer = manager.authenticate("durable-run", token)
    manager.start_run("durable-run")
    original = store.record_action

    def fail(*args, **kwargs):
        if after_commit:
            original(*args, **kwargs)
        raise OSError("injected persistence error")

    with monkeypatch.context() as patch:
        patch.setattr(store, "record_action", fail)
        with pytest.raises(StorageError, match="failed to persist action"):
            manager.submit_order(buyer, "action", "bid", "ACME", Side.BUY, 100, 1)
        with pytest.raises(StorageError, match="quarantined"):
            manager.observation(buyer)
        with pytest.raises(StorageError, match="quarantined"):
            manager.submit_order(buyer, "other", "bid2", "ACME", Side.BUY, 100, 1)
    store.close()

    reopened = SQLiteStore(path)
    recovered = RunManager(reopened)
    buyer = recovered.authenticate("durable-run", token)
    expected = 100 if after_commit else 0
    assert recovered.observation(buyer).account.reserved_cash_minor == expected
    receipt = recovered.submit_order(buyer, "action", "bid", "ACME", Side.BUY, 100, 1)
    assert receipt.accepted
    assert recovered.observation(buyer).account.reserved_cash_minor == 100
    assert reopened.verify_hash_chain("durable-run")
    reopened.close()
