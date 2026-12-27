"""Exact terminal counterfactuals and invariance against actual settlement."""
from __future__ import annotations

from dataclasses import asdict

import pytest

from marketworld.evaluation.liquidation import evaluate_terminal_liquidation
from marketworld.market.exchange import use_compact_backends
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Order, Side
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun
from marketworld.runs.state_stream import stream_state_fingerprint


def world(*, mark=100, lot=1, sample=1, inventory=7, cash=100, fee=100) -> ExperimentRun:
    run = ExperimentRun(ExperimentConfig(
        "liquidation", 12, (InstrumentSpec("A", "A", lot_size=lot, initial_price_ticks=mark),),
        10, fee_bps=fee, equity_sample_interval_ticks=sample,
    ))
    run.register_participant("entrant", cash_minor=cash, positions={"A": inventory})
    run.register_participant("provider", cash_minor=1_000_000)
    run.register_participant("provider2", cash_minor=1_000_000)
    run.start()
    return run


def bid(run, order_id, owner, price, quantity):
    return run.submit_order(Order(order_id, owner, "A", Side.BUY, price, quantity, 0))


@pytest.mark.parametrize("compact", [False, True])
def test_actual_depth_own_quote_reserved_inventory_fee_and_partial(compact):
    use_compact_backends(compact)
    try:
        run = world()
        bid(run, "own", "entrant", 99, 1)
        # Three independently rounded fills, not a hypothetical aggregate quote.
        bid(run, "p1", "provider", 98, 1)
        bid(run, "p2", "provider2", 98, 2)
        bid(run, "p3", "provider", 90, 2)
        run.submit_order(Order("ask", "entrant", "A", Side.SELL, 110, 2, 0))
        run.advance(10)
        before = stream_state_fingerprint(run)
        result = evaluate_terminal_liquidation(run, "entrant")
        assert result.positions[0].reserved_sell_quantity == 2
        assert result.reserved_cash_minor == 99
        assert result.gross_proceeds_minor == 474
        # floor(.98)+floor(1.96)+floor(1.8)=2, not floor(4.74).
        assert result.fees_minor == 2
        assert result.partial_liquidation_cash_minor == 572
        assert result.terminal_marked_equity_minor == 800
        assert result.positions[0].executable_quantity == 5
        assert result.positions[0].residual_quantity == 2
        assert result.residual_marked_value_minor == 200
        assert result.positions[0].executed_mark_shortfall_minor == 28
        assert result.marked_inventory_executable_fraction == pytest.approx(5 / 7)
        assert result.fully_executable is False
        assert result.full_liquidation_equity_minor is None
        assert result.full_liquidation_return is None
        assert result.terminal_marked_return == 0
        assert stream_state_fingerprint(run) == before
    finally:
        use_compact_backends(False)


@pytest.mark.parametrize("compact", [False, True])
def test_full_execution_matches_real_settlement_oracle(compact):
    use_compact_backends(compact)
    try:
        oracle, scored = world(inventory=4), world(inventory=4)
        for run in [oracle, scored]:
            bid(run, "own", "entrant", 99, 1)
            bid(run, "p1", "provider", 98, 1)
            bid(run, "p2", "provider", 97, 8)
            run.submit_order(Order("ask", "entrant", "A", Side.SELL, 110, 2, 0))
        oracle.cancel_order("own", participant_id="entrant")
        oracle.cancel_order("ask", participant_id="entrant")
        oracle.submit_order(Order("aggressive", "entrant", "A", Side.SELL, 1, 4, 0))
        scored.advance(10)
        actual = evaluate_terminal_liquidation(scored, "entrant")
        assert actual.fully_executable
        assert actual.positions[0].residual_quantity == 0
        assert actual.full_liquidation_equity_minor == oracle.account("entrant").cash_minor
        assert actual.full_liquidation_return == pytest.approx(
            (oracle.account("entrant").cash_minor - 500) / 500
        )
        assert actual.marked_inventory_executable_fraction == 1
    finally:
        use_compact_backends(False)


def test_halt_empty_book_missing_mark_and_odd_lot_are_not_zero_value():
    halted = world()
    bid(halted, "p", "provider", 99, 8)
    halted.set_trading_halt("A", True, "synthetic")
    halted.advance(10)
    h = evaluate_terminal_liquidation(halted, "entrant")
    assert h.positions[0].trading_halted
    assert h.positions[0].residual_quantity == 7
    assert h.full_liquidation_equity_minor is None and h.residual_marked_value_minor == 700

    empty = world()
    empty.advance(10)
    e = evaluate_terminal_liquidation(empty, "entrant")
    assert e.positions[0].residual_quantity == 7 and e.marked_inventory_executable_fraction == 0
    assert e.full_liquidation_equity_minor is None

    missing = world(mark=None, sample=None)
    bid(missing, "p", "provider", 90, 4)
    missing.advance(10)
    m = evaluate_terminal_liquidation(missing, "entrant")
    assert m.terminal_marked_equity_minor is None
    assert m.residual_marked_value_minor is None
    assert m.positions[0].residual_quantity == 3
    assert m.gross_proceeds_minor == 360
    assert m.marked_inventory_executable_fraction is None

    odd = world(lot=5, inventory=7)
    bid(odd, "p", "provider", 90, 10)
    odd.advance(10)
    o = evaluate_terminal_liquidation(odd, "entrant")
    assert o.positions[0].executable_quantity == 5 and o.positions[0].residual_quantity == 2


def test_zero_equity_and_no_positions_and_undefined_return():
    for cash in [0, 1]:
        run = world(cash=cash, inventory=0)
        run.advance(10)
        result = evaluate_terminal_liquidation(run, "entrant")
        assert result.fully_executable and result.full_liquidation_equity_minor == cash
        assert result.marked_inventory_executable_fraction is None
        assert result.full_liquidation_return == (None if cash == 0 else 0)
        assert not result.positions
    with pytest.raises(ValueError, match="completed"):
        evaluate_terminal_liquidation(world(), "entrant")


def test_multisymbol_independent_depth_and_canonical_serialization():
    run = ExperimentRun(ExperimentConfig(
        "multi", 100, tuple(
            InstrumentSpec(symbol, symbol, initial_price_ticks=50 * (i + 1))
            for i, symbol in enumerate(["Q", "W", "Z", "A"])
        ), 5, equity_sample_interval_ticks=1,
    ))
    run.register_participant("trader", positions={"Q": 2, "Z": 1, "A": 3}, cash_minor=1)
    run.register_participant("liquidity", cash_minor=10000)
    run.start()
    for i, symbol in enumerate(["A", "Z"]):
        run.submit_order(Order(str(i), "liquidity", symbol, Side.BUY, 49, 2, 0))
    run.advance(5)
    result = evaluate_terminal_liquidation(run, "trader")
    assert [p.instrument_id for p in result.positions] == ["A", "Q", "Z"]
    assert [p.executable_quantity for p in result.positions] == [2, 0, 1]
    assert result.gross_proceeds_minor == 147
    assert result.full_liquidation_equity_minor is None
    assert asdict(result)["terminal_marked_equity_minor"] == 851


@pytest.mark.parametrize("compact", [False, True])
def test_randomized_execution_oracle_varied_fees_lots_depth_and_reserved_inventory(compact):
    """48 independent configurations per backend, actual ledger as oracle."""
    from random import Random

    use_compact_backends(compact)
    try:
        for seed in range(48):
            rng = Random(seed)
            lot = rng.choice([1, 3, 11])
            qty = rng.randint(0, 40) * lot + rng.randrange(lot)
            fee = rng.choice([0, 1, 33, 99, 1000, 10000])
            cash = 200_000
            oracle = world(lot=lot, inventory=qty, cash=cash, fee=fee)
            replayed = world(lot=lot, inventory=qty, cash=cash, fee=fee)
            bids = []
            for i in range(rng.randint(0, 17)):
                owner = rng.choice(["provider", "provider2"])
                bids.append((f"order-{i}", owner, rng.randint(1, 99), rng.randint(1, 14) * lot))
            own = [("own", "entrant", rng.randint(50, 99), lot)]
            for run in (oracle, replayed):
                for item in bids + own:
                    bid(run, *item)
                if qty >= lot:
                    run.submit_order(Order("ask", "entrant", "A", Side.SELL, 101, lot, 0))
            oracle.cancel_order("own", participant_id="entrant")
            if qty >= lot:
                oracle.cancel_order("ask", participant_id="entrant")
                oracle.submit_order(Order(
                    "oracle", "entrant", "A", Side.SELL, 1, qty // lot * lot, 0,
                ))
            replayed.advance(10)
            result = evaluate_terminal_liquidation(replayed, "entrant")
            observed = oracle.account("entrant")
            assert result.partial_liquidation_cash_minor == observed.cash_minor, seed
            assert sum(p.residual_quantity for p in result.positions) == observed.positions.get(
                "A", 0
            ), seed
            assert result.fully_executable == (observed.positions.get("A", 0) == 0), seed
    finally:
        use_compact_backends(False)


def test_one_minor_initial_equity_extreme_valid_return_and_100_percent_fee():
    run = world(mark=1, inventory=1, cash=0, fee=0)
    # Use an affordable yet enormous relative price; demonstrates no clipping.
    bid(run, "p", "provider", 9_999, 1)
    run.advance(10)
    score = evaluate_terminal_liquidation(run, "entrant")
    assert score.initial_marked_equity_minor == 1
    assert score.full_liquidation_equity_minor == 9999
    assert score.full_liquidation_return == 9998
    full_loss = world(inventory=1, fee=10_000, cash=0)
    bid(full_loss, "p", "provider", 99, 1)
    full_loss.advance(10)
    loss = evaluate_terminal_liquidation(full_loss, "entrant")
    assert loss.full_liquidation_equity_minor == 0 and loss.full_liquidation_return == -1
    assert loss.fees_minor == 99 and loss.fully_executable


def test_only_remaining_depth_after_real_fill_and_independent_counterfactuals():
    run = ExperimentRun(ExperimentConfig(
        "partial", 3, (InstrumentSpec("A", "A", initial_price_ticks=100),),
        3, equity_sample_interval_ticks=1,
    ))
    run.register_participant("entrant", positions={"A": 5})
    run.register_participant("rival", positions={"A": 7})
    run.register_participant("provider", cash_minor=10000)
    run.start()
    bid(run, "depth", "provider", 99, 6)
    run.submit_order(Order("partial", "rival", "A", Side.SELL, 99, 4, 0))
    run.advance(3)
    before = stream_state_fingerprint(run)
    a = evaluate_terminal_liquidation(run, "entrant")
    b = evaluate_terminal_liquidation(run, "rival")
    assert a.positions[0].executable_quantity == b.positions[0].executable_quantity == 2
    assert a.positions[0].gross_proceeds_minor == b.positions[0].gross_proceeds_minor == 198
    assert a.positions[0].mark_source == b.positions[0].mark_source == "last_trade"
    # Counterfactuals are separate; no real sharing or mutation of remaining depth.
    assert stream_state_fingerprint(run) == before
