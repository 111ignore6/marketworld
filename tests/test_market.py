import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import Market
from marketworld.market.models import Order, Side


def make_order(
    order_id: str,
    participant: str,
    instrument: str,
    side: Side,
    price: int,
    quantity: int,
    tick: int,
) -> Order:
    return Order(order_id, participant, instrument, side, price, quantity, tick)


def test_market_enforces_lot_size_and_price_band_before_order_entry() -> None:
    market = Market(
        [InstrumentSpec("ACME", "Acme Corp", lot_size=10, min_price_ticks=100, max_price_ticks=500)]
    )
    market.register_participant("buyer", cash_minor=100_000)

    with pytest.raises(ValueError, match="lot size"):
        market.submit_order(make_order("bad-lot", "buyer", "ACME", Side.BUY, 200, 5, 1))
    with pytest.raises(ValueError, match="price band"):
        market.submit_order(make_order("bad-price", "buyer", "ACME", Side.BUY, 99, 10, 1))

    assert market.open_order_count == 0
    assert market.revision == 0
    assert market.account("buyer").reserved_cash_minor == 0


def test_market_snapshot_updates_after_trade_and_preserves_opening_price() -> None:
    market = Market(
        [InstrumentSpec("ACME", "Acme Corp", initial_price_ticks=100)]
    )
    market.register_participant("buyer", cash_minor=10_000)
    market.register_participant("seller", positions={"ACME": 5})

    market.submit_order(make_order("ask", "seller", "ACME", Side.SELL, 105, 2, 1))
    market.submit_order(make_order("bid", "buyer", "ACME", Side.BUY, 110, 1, 2))
    snapshot = market.snapshot("ACME")

    assert snapshot.revision == 2
    assert snapshot.name == "Acme Corp"
    assert snapshot.last_price_ticks == 105
    assert snapshot.open_price_ticks == 100
    assert snapshot.high_price_ticks == 105
    assert snapshot.low_price_ticks == 100
    assert snapshot.cumulative_volume == 1
    assert snapshot.cumulative_turnover_minor == 105
    assert snapshot.last_trade_tick == 2
    assert snapshot.best_ask == (105, 1)


def test_market_snapshots_cover_multiple_instruments() -> None:
    market = Market(
        [
            InstrumentSpec("ACME", "Acme Corp", initial_price_ticks=100),
            InstrumentSpec("BETA", "Beta Inc", initial_price_ticks=250),
        ]
    )

    snapshots = market.snapshots()

    assert [item.instrument_id for item in snapshots] == ["ACME", "BETA"]
    assert [item.last_price_ticks for item in snapshots] == [100, 250]
