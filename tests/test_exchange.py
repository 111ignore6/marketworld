import pytest

from marketworld.market.accounting import InsufficientFundsError
from marketworld.market.exchange import Exchange
from marketworld.market.models import Order, Side


def order(
    order_id: str, participant: str, side: Side, price: int, quantity: int, tick: int
) -> Order:
    return Order(order_id, participant, "ACME", side, price, quantity, tick)


def make_exchange() -> Exchange:
    exchange = Exchange("ACME", fee_bps=100)
    exchange.register_participant("buyer", cash_minor=10_000)
    exchange.register_participant("seller", positions={"ACME": 10})
    return exchange


def test_trade_settlement_is_atomic_and_accounts_for_both_fees() -> None:
    exchange = make_exchange()
    exchange.submit_order(order("ask-1", "seller", Side.SELL, 1000, 5, 1))
    trades = exchange.submit_order(order("bid-1", "buyer", Side.BUY, 1100, 3, 2))

    assert len(trades) == 1
    assert (trades[0].price_ticks, trades[0].quantity) == (1000, 3)
    buyer = exchange.account("buyer")
    seller = exchange.account("seller")
    assert (buyer.cash_minor, buyer.positions["ACME"]) == (6970, 3)
    assert (seller.cash_minor, seller.positions["ACME"]) == (2970, 7)
    assert exchange.fee_revenue_minor == 60
    assert exchange.best_ask == (1000, 2)


def test_partial_fill_keeps_only_the_remaining_reservation() -> None:
    exchange = make_exchange()
    exchange.submit_order(order("ask-1", "seller", Side.SELL, 1000, 2, 1))
    exchange.submit_order(order("bid-1", "buyer", Side.BUY, 1100, 5, 2))

    buyer = exchange.account("buyer")
    seller = exchange.account("seller")
    assert buyer.positions["ACME"] == 2
    assert buyer.reserved_cash_minor == 3333
    assert buyer.available_cash_minor == 4647
    assert seller.reserved_positions.get("ACME", 0) == 0
    assert exchange.best_bid == (1100, 3)


def test_cancel_releases_remaining_cash_reservation() -> None:
    exchange = make_exchange()
    exchange.submit_order(order("bid-1", "buyer", Side.BUY, 1000, 2, 1))
    result = exchange.cancel_order("bid-1")
    assert result.remaining_quantity == 2
    assert result.released_cash_minor == 2020
    assert exchange.account("buyer").reserved_cash_minor == 0
    assert exchange.open_order_count == 0


def test_insufficient_cash_does_not_mutate_exchange() -> None:
    exchange = Exchange("ACME")
    exchange.register_participant("buyer", cash_minor=1000)
    with pytest.raises(InsufficientFundsError):
        exchange.submit_order(order("bid-1", "buyer", Side.BUY, 1000, 2, 1))
    assert exchange.open_order_count == 0
    assert exchange.account("buyer").reserved_cash_minor == 0


def test_cancel_releases_reserved_inventory() -> None:
    exchange = make_exchange()
    exchange.submit_order(order("ask-1", "seller", Side.SELL, 1000, 4, 1))
    result = exchange.cancel_order("ask-1")
    assert result.remaining_quantity == 4
    assert exchange.account("seller").available_position("ACME") == 10
