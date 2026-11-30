from pathlib import Path

import pytest

from marketworld.evaluation.metrics import EquityPoint, evaluate_equity_curve
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import MissingMarkError
from marketworld.market.models import Order, Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun
from marketworld.storage.sqlite import SQLiteStore


def config() -> ExperimentConfig:
    return ExperimentConfig(
        run_id="valuation",
        seed=42,
        instruments=(
            InstrumentSpec("ACME", "Acme", initial_price_ticks=100),
            InstrumentSpec("BETA", "Beta", initial_price_ticks=40),
            InstrumentSpec("UNMARKED", "Unmarked"),
        ),
        duration_ticks=10,
        fee_bps=100,
    )


def test_valuation_includes_reserved_resources_and_settled_fees() -> None:
    run = ExperimentRun(config())
    run.register_participant("buyer", cash_minor=1000, positions={"BETA": 3})
    run.register_participant("seller", positions={"ACME": 5})
    initial_tick, initial = run.value_portfolio("buyer")
    assert initial_tick == 0
    assert initial.equity_minor == 1120
    assert initial.positions[0].mark_source == "initial"
    assert initial.positions[0].mark_tick is None
    assert initial.mark_policy_version == "last-trade-or-initial-v1"
    assert initial.price_unit_version == "one-minor-unit-per-tick-v1"

    run.start()
    run.submit_order(Order("ask", "seller", "ACME", Side.SELL, 120, 2, 0))
    assert run.value_portfolio("seller")[1].equity_minor == 500
    run.submit_order(Order("resting", "buyer", "BETA", Side.BUY, 20, 1, 0))
    assert run.value_portfolio("buyer")[1].equity_minor == 1120
    run.advance(5)
    run.submit_order(Order("bid", "buyer", "ACME", Side.BUY, 130, 2, 5))
    tick, final = run.value_portfolio("buyer")
    assert tick == 5
    assert final.cash_minor == 758
    assert final.equity_minor == 1118
    assert final.market_revision == run.market_revision
    assert final.positions[0].mark_source == "last_trade"
    assert final.positions[0].mark_tick == 5
    assert final.positions[0].value_minor == 240
    assert final.positions[1].value_minor == 120
    assert run.value_portfolio("seller")[1].equity_minor == 598
    result = evaluate_equity_curve(
        [EquityPoint(initial_tick, initial.equity_minor), EquityPoint(tick, final.equity_minor)]
    )
    assert result.total_return == pytest.approx(-2 / 1120)


def test_missing_mark_fails_closed_but_zero_position_does_not() -> None:
    run = ExperimentRun(config())
    run.register_participant("cash", cash_minor=100, positions={"UNMARKED": 0})
    run.register_participant("unpriced", positions={"UNMARKED": 1})
    assert run.value_portfolio("cash")[1].equity_minor == 100
    with pytest.raises(MissingMarkError, match="UNMARKED"):
        run.value_portfolio("unpriced")


def test_halt_does_not_erase_last_trade_mark() -> None:
    run = ExperimentRun(config())
    run.register_participant("buyer", cash_minor=1000)
    run.register_participant("seller", positions={"ACME": 5})
    run.start()
    run.submit_order(Order("ask", "seller", "ACME", Side.SELL, 120, 2, 0))
    run.submit_order(Order("bid", "buyer", "ACME", Side.BUY, 120, 1, 0))
    before = run.value_portfolio("buyer")[1]
    run.set_trading_halt("ACME", True, "stress")
    after = run.value_portfolio("buyer")[1]
    assert after.market_revision > before.market_revision
    assert after.positions == before.positions
    assert after.equity_minor == before.equity_minor


def test_valuation_is_identical_after_durable_replay(tmp_path: Path) -> None:
    path = tmp_path / "valuation.sqlite3"
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        run = manager.create_run(config())
        buyer_token = manager.register_participant("valuation", "buyer", cash_minor=1000)
        seller_token = manager.register_participant("valuation", "seller", positions={"ACME": 5})
        manager.start_run("valuation")
        seller = manager.authenticate("valuation", seller_token)
        buyer = manager.authenticate("valuation", buyer_token)
        assert manager.submit_order(
            seller, "sell", "ask", "ACME", Side.SELL, 120, 2
        ).accepted
        assert manager.submit_order(
            buyer, "buy", "bid", "ACME", Side.BUY, 120, 2
        ).accepted
        manager.advance_run("valuation", until_tick=5)
        expected = run.value_portfolio("buyer")
    finally:
        store.close()

    reopened = SQLiteStore(path)
    try:
        recovered = RunManager(reopened).get_run("valuation")
        assert recovered.value_portfolio("buyer") == expected
        assert reopened.verify_hash_chain("valuation")
    finally:
        reopened.close()
