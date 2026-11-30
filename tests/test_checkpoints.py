from copy import deepcopy

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Order, Side
from marketworld.runs.checkpoint import (
    CheckpointError,
    decode_checkpoint,
    encode_checkpoint,
    restore_run_state,
)
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun
from marketworld.scenarios.events import (
    ScenarioEvent,
    ScenarioEventRegistry,
    default_scenario_event_registry,
)


def make_config() -> ExperimentConfig:
    return ExperimentConfig(
        run_id="checkpoint-run",
        seed=20261201,
        instruments=(
            InstrumentSpec(
                instrument_id="ACME",
                name="Acme Corp",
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


def make_running_run() -> tuple[ExperimentRun, ScenarioEventRegistry]:
    registry = default_scenario_event_registry()
    run = ExperimentRun(make_config())
    run.register_participant("buyer", cash_minor=10_000)
    run.register_participant("seller", positions={"ACME": 3})
    run.schedule_scenario_event(
        ScenarioEvent(
            event_id="halt-at-six",
            event_type="market.trading_halt",
            schema_version=1,
            tick=6,
            payload={
                "instrument_id": "ACME",
                "halted": True,
                "reason": "scheduled checkpoint test",
            },
        ),
        registry,
    )
    run.start()
    run.random_stream("scenario.price").random()
    run.random_stream("scenario.price").randrange(1, 100)
    run.random_stream("news").getrandbits(64)
    run.submit_order(Order("ask-1", "seller", "ACME", Side.SELL, 100, 2, 0))
    run.submit_order(Order("bid-1", "buyer", "ACME", Side.BUY, 100, 1, 0))
    run.advance(4)
    return run, registry


def test_checkpoint_round_trip_preserves_state_and_future_behavior() -> None:
    original, registry = make_running_run()
    state = original.export_state()
    encoded = encode_checkpoint(state)
    restored = type(original).from_state(
        original.config, decode_checkpoint(encoded), registry
    )

    assert restored.export_state() == state
    assert restored.snapshot("ACME") == original.snapshot("ACME")
    assert restored.account("buyer") == original.account("buyer")
    assert restored.account("seller") == original.account("seller")
    assert restored._market.journal == original._market.journal
    assert restored.equity_samples("buyer") == original.equity_samples("buyer")
    assert restored.equity_samples("seller") == original.equity_samples("seller")
    assert restored._market.journal == original._market.journal
    assert restored.random_stream("scenario.price").random() == (
        original.random_stream("scenario.price").random()
    )
    assert restored.random_stream("news").getrandbits(64) == (
        original.random_stream("news").getrandbits(64)
    )

    original_cancel = original.cancel_order("ask-1", participant_id="seller")
    restored_cancel = restored.cancel_order("ask-1", participant_id="seller")
    assert restored_cancel == original_cancel
    assert restored.advance(10) == original.advance(10)
    assert restored.snapshot("ACME") == original.snapshot("ACME")
    assert restored.account("buyer") == original.account("buyer")
    assert restored.account("seller") == original.account("seller")
    assert restored.equity_samples("buyer") == original.equity_samples("buyer")
    assert restored.equity_samples("seller") == original.equity_samples("seller")


def test_checkpoint_is_deterministic_and_rejects_opaque_pending_callbacks() -> None:
    run, _ = make_running_run()
    first = encode_checkpoint(run.export_state())
    second = encode_checkpoint(run.export_state())
    assert first == second

    run.schedule_event(12, "non-durable-test-callback", lambda _: None)
    with pytest.raises(CheckpointError, match="opaque callback"):
        run.export_state()


def test_checkpoint_rejects_configuration_and_state_tampering() -> None:
    run, registry = make_running_run()
    state = run.export_state()

    wrong_config = ExperimentConfig(
        run_id="checkpoint-run",
        seed=20261202,
        instruments=run.config.instruments,
        duration_ticks=20,
        fee_bps=100,
        equity_sample_interval_ticks=2,
    )
    with pytest.raises(CheckpointError, match="configuration"):
        ExperimentRun.from_state(wrong_config, state, registry)

    tampered = deepcopy(state)
    market = tampered["market"]
    assert isinstance(market, dict)
    exchange = market["exchange"]
    assert isinstance(exchange, dict)
    ledger = exchange["ledger"]
    assert isinstance(ledger, dict)
    accounts = ledger["accounts"]
    assert isinstance(accounts, list)
    buyer = next(item for item in accounts if item["account_id"] == "buyer")
    buyer["cash_minor"] += 1
    with pytest.raises(CheckpointError, match="cash balance does not reconcile"):
        ExperimentRun.from_state(run.config, tampered, registry)


def test_checkpoint_rejects_unknown_schema_and_corrupt_compressed_data() -> None:
    run, registry = make_running_run()
    state = run.export_state()
    state["schema_version"] = 99
    with pytest.raises(CheckpointError, match="schema version"):
        ExperimentRun.from_state(run.config, state, registry)

    encoded = encode_checkpoint(run.export_state())
    with pytest.raises(CheckpointError):
        decode_checkpoint(encoded[:-2])


def test_checkpoint_rejects_mismatched_live_order_and_reservation() -> None:
    run, registry = make_running_run()
    state = run.export_state()
    tampered = deepcopy(state)
    market = tampered["market"]
    assert isinstance(market, dict)
    exchange = market["exchange"]
    assert isinstance(exchange, dict)
    ledger = exchange["ledger"]
    assert isinstance(ledger, dict)
    reservations = ledger["reservations"]
    assert isinstance(reservations, list)
    reservations[0]["remaining_quantity"] += 1
    with pytest.raises(
        CheckpointError,
        match="reservations do not reconcile|reservation does not match",
    ):
        ExperimentRun.from_state(run.config, tampered, registry)


def test_checkpoint_restore_consumes_decoded_records_without_changing_state() -> None:
    original, registry = make_running_run()
    expected = original.export_state()
    decoded = decode_checkpoint(encode_checkpoint(expected))

    restored = restore_run_state(
        ExperimentRun,
        original.config,
        decoded,
        registry,
        consume_state=True,
    )

    assert restored.export_state() == expected
    assert decoded == {}


def test_externalized_journal_checkpoint_rebuilds_and_verifies_from_source() -> None:
    original, registry = make_running_run()
    expected = original.export_state()
    externalized = original.export_state(include_journal=False)
    market = externalized["market"]
    assert isinstance(market, dict)
    exchange = market["exchange"]
    assert isinstance(exchange, dict)
    ledger = exchange["ledger"]
    assert isinstance(ledger, dict)
    assert ledger["journal_externalized"] is True
    assert "journal" not in ledger

    with pytest.raises(CheckpointError, match="reconstruction source"):
        restore_run_state(
            ExperimentRun,
            original.config,
            deepcopy(externalized),
            registry,
            consume_state=True,
        )

    restored = restore_run_state(
        ExperimentRun,
        original.config,
        deepcopy(externalized),
        registry,
        consume_state=True,
        journal_source=iter(original._market.journal),
    )
    assert restored.export_state() == expected
    assert restored._market.journal == original._market.journal

    tampered = deepcopy(externalized)
    tampered_market = tampered["market"]
    assert isinstance(tampered_market, dict)
    tampered_exchange = tampered_market["exchange"]
    assert isinstance(tampered_exchange, dict)
    tampered_ledger = tampered_exchange["ledger"]
    assert isinstance(tampered_ledger, dict)
    tampered_ledger["journal_digest"] = "0" * 64
    with pytest.raises(CheckpointError, match="fingerprint"):
        restore_run_state(
            ExperimentRun,
            original.config,
            tampered,
            registry,
            consume_state=True,
            journal_source=iter(original._market.journal),
        )


def test_checkpoint_rejects_ledger_fee_policy_mismatch() -> None:
    run, registry = make_running_run()
    tampered = deepcopy(run.export_state())
    market = tampered["market"]
    assert isinstance(market, dict)
    exchange = market["exchange"]
    assert isinstance(exchange, dict)
    ledger = exchange["ledger"]
    assert isinstance(ledger, dict)
    ledger["fee_bps"] = 0

    with pytest.raises(CheckpointError, match="fee rate"):
        ExperimentRun.from_state(run.config, tampered, registry)
