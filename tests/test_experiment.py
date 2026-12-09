import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Order, Side
from marketworld.runs.experiment import (
    ExperimentConfig,
    ExperimentRun,
    RunStatus,
)


def make_run(duration: int = 10) -> ExperimentRun:
    return ExperimentRun(
        ExperimentConfig(
            run_id="run-001",
            seed=2026,
            instruments=(InstrumentSpec("ACME", "Acme Corp", initial_price_ticks=100),),
            duration_ticks=duration,
        )
    )


def test_run_state_machine_and_participant_actions() -> None:
    run = make_run()
    run.register_participant("buyer", cash_minor=10_000)
    run.register_participant("seller", positions={"ACME": 5})

    with pytest.raises(RuntimeError, match="run status running"):
        run.submit_order(Order("bid", "buyer", "ACME", Side.BUY, 110, 1, 0))

    run.start()
    run.submit_order(Order("ask", "seller", "ACME", Side.SELL, 105, 2, 0))
    trades = run.submit_order(Order("bid", "buyer", "ACME", Side.BUY, 110, 1, 0))
    assert len(trades) == 1
    assert run.snapshot("ACME").last_price_ticks == 105

    result = run.advance(until_tick=10)
    assert result.status is RunStatus.COMPLETED
    assert result.current_tick == 10
    assert run.status is RunStatus.COMPLETED


def test_participants_are_frozen_when_run_starts() -> None:
    run = make_run()
    run.start()
    with pytest.raises(RuntimeError, match="run status created"):
        run.register_participant("late-joiner", cash_minor=100)


def test_order_timestamp_must_match_simulation_time() -> None:
    run = make_run()
    run.register_participant("buyer", cash_minor=1_000)
    run.start()
    with pytest.raises(ValueError, match="current simulation tick"):
        run.submit_order(Order("bid", "buyer", "ACME", Side.BUY, 100, 1, 1))


def test_advance_event_limit_does_not_skip_pending_events() -> None:
    run = make_run()
    seen: list[str] = []
    run.schedule_event(2, "first", lambda _: seen.append("first"))
    run.schedule_event(3, "second", lambda _: seen.append("second"))
    run.start()

    first = run.advance(until_tick=10, max_events=1)
    assert first.current_tick == 2
    assert first.events_executed == 1
    assert first.pending_events == 1
    assert first.status is RunStatus.RUNNING

    second = run.advance(until_tick=10)
    assert second.current_tick == 10
    assert second.events_executed == 1
    assert second.status is RunStatus.COMPLETED
    assert seen == ["first", "second"]


def test_run_does_not_complete_with_due_events_remaining_at_end_tick() -> None:
    run = make_run()
    seen: list[int] = []
    for index in range(3):
        run.schedule_event(10, f"end-{index}", lambda _: seen.append(1))
    run.start()

    first = run.advance(until_tick=10, max_events=1)
    assert first.current_tick == 10
    assert first.pending_events == 2
    assert first.status is RunStatus.RUNNING

    second = run.advance(until_tick=10, max_events=1)
    assert second.pending_events == 1
    assert second.status is RunStatus.RUNNING

    third = run.advance(until_tick=10)
    assert third.pending_events == 0
    assert third.status is RunStatus.COMPLETED
    assert len(seen) == 3


def test_invalid_advance_request_does_not_fail_the_run() -> None:
    run = make_run()
    run.start()

    with pytest.raises(ValueError, match="backwards"):
        run.advance(until_tick=-1)
    with pytest.raises(ValueError, match="max_events"):
        run.advance(until_tick=1, max_events=-1)

    assert run.status is RunStatus.RUNNING


def test_due_scenario_events_at_current_tick_run_before_participant_action() -> None:
    run = make_run()
    run.register_participant("buyer", cash_minor=1_000)
    seen: list[str] = []
    run.schedule_event(0, "opening-event", lambda _: seen.append("opening"))
    run.start()

    run.submit_order(Order("bid", "buyer", "ACME", Side.BUY, 100, 1, 0))

    assert seen == ["opening"]
    assert run.snapshot("ACME").best_bid == (100, 1)


def test_due_scenario_event_failure_prevents_action_and_fails_run() -> None:
    run = make_run()
    run.register_participant("buyer", cash_minor=1_000)

    def fail(_: ExperimentRun) -> None:
        raise RuntimeError("scenario failed")

    run.schedule_event(0, "broken-opening", fail)
    run.start()

    with pytest.raises(RuntimeError, match="scenario failed"):
        run.submit_order(Order("bid", "buyer", "ACME", Side.BUY, 100, 1, 0))

    assert run.status is RunStatus.FAILED
    assert run.account("buyer").reserved_cash_minor == 0


def test_event_can_schedule_same_tick_follow_up_deterministically() -> None:
    run = make_run()
    seen: list[str] = []

    def first(current: ExperimentRun) -> None:
        seen.append("first")
        current.schedule_event(1, "second", lambda _: seen.append("second"))

    run.schedule_event(1, "first", first)
    run.start()
    result = run.advance(until_tick=1)

    assert result.events_executed == 2
    assert seen == ["first", "second"]


def test_event_failure_moves_run_to_failed_state() -> None:
    run = make_run()

    def fail(_: ExperimentRun) -> None:
        raise RuntimeError("boom")

    run.schedule_event(1, "broken", fail)
    run.start()

    with pytest.raises(RuntimeError, match="boom"):
        run.advance(until_tick=1)

    assert run.status is RunStatus.FAILED
    assert run.failure_reason == "RuntimeError: boom"


def test_run_random_streams_are_repeatable() -> None:
    first = make_run()
    second = make_run()
    assert [first.random_stream("scenario.news").random() for _ in range(3)] == [
        second.random_stream("scenario.news").random() for _ in range(3)
    ]
