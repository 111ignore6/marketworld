from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig, RunStatus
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
