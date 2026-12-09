import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Order, Side
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun
from marketworld.scenarios.events import (
    ScenarioEvent,
    ScenarioEventError,
    UnknownScenarioEventError,
    default_scenario_event_registry,
)


def make_run() -> ExperimentRun:
    return ExperimentRun(
        ExperimentConfig(
            run_id="scenario-run",
            seed=7,
            instruments=(InstrumentSpec("ACME", "Acme Corp", initial_price_ticks=100),),
            duration_ticks=10,
        )
    )


def halt_event(tick: int = 0) -> ScenarioEvent:
    return ScenarioEvent(
        event_id="halt-acme",
        event_type="market.trading_halt",
        schema_version=1,
        tick=tick,
        payload={
            "instrument_id": "ACME",
            "halted": True,
            "reason": "scheduled pause",
        },
    )


def test_event_payload_is_canonical_and_cannot_be_mutated_by_caller() -> None:
    source = {"instrument_id": "ACME", "halted": True, "reason": "scheduled pause"}
    event = ScenarioEvent("event-1", "market.trading_halt", 1, 0, source)
    source["halted"] = False
    payload = event.payload
    payload["halted"] = False

    assert event.payload["halted"] is True
    assert ScenarioEvent.from_record(event.to_record()) == event


def test_registry_rejects_unknown_event_type_and_schema_version() -> None:
    run = make_run()
    registry = default_scenario_event_registry()

    with pytest.raises(UnknownScenarioEventError, match="not registered"):
        registry.validate(
            run,
            ScenarioEvent(
                "unknown-event",
                "market.unknown",
                1,
                0,
                {"value": "x"},
            ),
        )

    with pytest.raises(UnknownScenarioEventError, match="not registered"):
        registry.validate(
            run,
            ScenarioEvent(
                "future-event",
                "market.trading_halt",
                2,
                0,
                {"instrument_id": "ACME", "halted": True, "reason": "pause"},
            ),
        )


def test_registry_validates_payload_schema_and_instrument() -> None:
    run = make_run()
    registry = default_scenario_event_registry()

    with pytest.raises(ScenarioEventError, match="only reason is optional"):
        registry.validate(
            run,
            ScenarioEvent(
                "extra-field",
                "market.trading_halt",
                1,
                0,
                {
                    "instrument_id": "ACME",
                    "halted": True,
                    "reason": "pause",
                    "unreviewed": True,
                },
            ),
        )

    with pytest.raises(ScenarioEventError, match="unknown instrument"):
        registry.validate(
            run,
            ScenarioEvent(
                "unknown-instrument",
                "market.trading_halt",
                1,
                0,
                {"instrument_id": "MISSING", "halted": True, "reason": "pause"},
            ),
        )


def test_typed_event_runs_before_participant_action_at_same_tick() -> None:
    run = make_run()
    run.register_participant("buyer", cash_minor=1_000)
    run.schedule_scenario_event(halt_event(), default_scenario_event_registry())
    run.start()

    with pytest.raises(ValueError, match="instrument trading is halted"):
        run.submit_order(Order("bid", "buyer", "ACME", Side.BUY, 100, 1, 0))

    snapshot = run.snapshot("ACME")
    assert snapshot.trading_halted is True
    assert snapshot.halt_reason == "scheduled pause"


def test_typed_event_rejects_duplicate_ids_and_events_in_the_past() -> None:
    run = make_run()
    registry = default_scenario_event_registry()
    run.schedule_scenario_event(halt_event(), registry)

    with pytest.raises(ValueError, match="already exists"):
        run.schedule_scenario_event(halt_event(), registry)

    run.start()
    run.advance(until_tick=2)
    with pytest.raises(ValueError, match="past"):
        run.schedule_scenario_event(
            ScenarioEvent(
                "late-event",
                "market.trading_halt",
                1,
                1,
                {"instrument_id": "ACME", "halted": False},
            ),
            registry,
        )


def test_event_envelope_rejects_non_json_payload_and_invalid_tick() -> None:
    with pytest.raises(ScenarioEventError, match="finite JSON"):
        ScenarioEvent("bad-json", "market.trading_halt", 1, 0, {"value": float("nan")})

    with pytest.raises(ScenarioEventError, match="non-negative integer"):
        ScenarioEvent("bad-tick", "market.trading_halt", 1, -1, {})
