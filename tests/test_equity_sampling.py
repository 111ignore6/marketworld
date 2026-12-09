from pathlib import Path

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import MissingMarkError
from marketworld.market.models import Order, Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun, RunStatus
from marketworld.storage.sqlite import SQLiteStore


def config(interval: int | None = 2) -> ExperimentConfig:
    return ExperimentConfig(
        run_id="sampling",
        seed=42,
        instruments=(
            InstrumentSpec("ACME", "Acme", initial_price_ticks=100),
            InstrumentSpec("UNMARKED", "Unmarked"),
        ),
        duration_ticks=6,
        equity_sample_interval_ticks=interval,
    )


def test_closed_tick_sampling_handles_skipped_ticks_and_orders() -> None:
    run = ExperimentRun(config())
    run.register_participant("buyer", cash_minor=1000)
    run.register_participant("seller", positions={"ACME": 5})
    run.start()
    run.advance(2)
    assert [s.point.tick for s in run.equity_samples("seller")] == [0]
    run.submit_order(Order("ask", "seller", "ACME", Side.SELL, 120, 1, 2))
    run.submit_order(Order("bid", "buyer", "ACME", Side.BUY, 120, 1, 2))
    with pytest.raises(RuntimeError, match="completed"):
        run.evaluate_participant("seller")
    run.advance(6)
    samples = run.equity_samples("seller")
    assert [s.point.tick for s in samples] == [0, 2, 4, 6]
    assert [s.point.equity_minor for s in samples] == [500, 600, 600, 600]
    assert [s.market_revision for s in samples] == [0, 2, 2, 2]
    assert run.evaluate_participant("seller").total_return == pytest.approx(0.2)


def test_event_limit_does_not_close_tick_with_pending_events() -> None:
    run = ExperimentRun(config())
    run.register_participant("buyer", cash_minor=1000)
    run.schedule_event(2, "halt", lambda r: r.set_trading_halt("ACME", True, "test"))
    run.schedule_event(2, "resume", lambda r: r.set_trading_halt("ACME", False))
    run.schedule_event(6, "terminal", lambda r: r.set_trading_halt("ACME", True, "end"))
    run.start()
    assert run.advance(6, max_events=1).current_tick == 2
    assert [s.point.tick for s in run.equity_samples("buyer")] == [0]
    run.advance(6, max_events=1)
    assert [s.point.tick for s in run.equity_samples("buyer")] == [0]
    assert run.advance(6).status is RunStatus.COMPLETED
    assert [s.market_revision for s in run.equity_samples("buyer")] == [0, 2, 2, 3]


def test_invalid_schedule_and_missing_initial_mark_are_rejected() -> None:
    for interval in (0, -1, 4):
        with pytest.raises(ValueError, match="sampling interval"):
            config(interval)
    run = ExperimentRun(config())
    run.register_participant("unpriced", positions={"UNMARKED": 1})
    with pytest.raises(MissingMarkError):
        run.start()
    assert run.status is RunStatus.CREATED
    assert run.equity_samples("unpriced") == ()
    disabled = ExperimentRun(config(None))
    with pytest.raises(ValueError, match="disabled"):
        disabled.equity_samples("any")


def test_sampling_reconstructs_across_multiple_restarts(tmp_path: Path) -> None:
    path = tmp_path / "sampling.sqlite3"
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        manager.create_run(config())
        buyer_token = manager.register_participant("sampling", "buyer", cash_minor=1000)
        seller_token = manager.register_participant("sampling", "seller", positions={"ACME": 5})
        manager.start_run("sampling")
        manager.advance_run("sampling", 2)
        buyer = manager.authenticate("sampling", buyer_token)
        seller = manager.authenticate("sampling", seller_token)
        assert manager.submit_order(seller, "sell", "ask", "ACME", Side.SELL, 120, 1).accepted
        assert manager.submit_order(buyer, "buy", "bid", "ACME", Side.BUY, 120, 1).accepted
    finally:
        store.close()

    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        run = manager.get_run("sampling")
        assert [s.point.tick for s in run.equity_samples("seller")] == [0]
        manager.advance_run("sampling", 6)
        expected = run.equity_samples("seller")
        result = run.evaluate_participant("seller")
    finally:
        store.close()

    store = SQLiteStore(path)
    try:
        run = RunManager(store).get_run("sampling")
        assert run.equity_samples("seller") == expected
        assert run.evaluate_participant("seller") == result
        assert result.total_return == pytest.approx(0.2)
        assert store.verify_hash_chain("sampling")
    finally:
        store.close()
