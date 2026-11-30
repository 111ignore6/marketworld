import pytest

from marketworld.market.accounting import InsufficientFundsError
from marketworld.market.exchange import Exchange
from marketworld.market.models import Order, Side


def order(
    order_id: str, participant: str, instrument: str, side: Side, price: int, quantity: int
) -> Order:
    return Order(order_id, participant, instrument, side, price, quantity, 1)


def test_cash_reservations_are_shared_across_instrument_books() -> None:
    market = Exchange(("ACME", "BETA"))
    market.register_participant("buyer", cash_minor=1_000)

    market.submit_order(order("acme-bid", "buyer", "ACME", Side.BUY, 100, 6))
    with pytest.raises(InsufficientFundsError):
        market.submit_order(order("beta-bid", "buyer", "BETA", Side.BUY, 100, 5))

    assert market.account("buyer").reserved_cash_minor == 600
    assert market.best_bid_for("ACME") == (100, 6)
    assert market.best_bid_for("BETA") is None
    assert market.open_order_count == 1


def test_cash_and_inventory_are_shared_across_instruments() -> None:
    market = Exchange(("ACME", "BETA"))
    market.register_participant("buyer", cash_minor=1_000)
    market.register_participant("seller", positions={"ACME": 5, "BETA": 5})

    market.submit_order(order("acme-ask", "seller", "ACME", Side.SELL, 100, 2))
    trades = market.submit_order(order("acme-bid", "buyer", "ACME", Side.BUY, 100, 2))
    market.submit_order(order("beta-ask", "seller", "BETA", Side.SELL, 120, 1))

    assert len(trades) == 1
    buyer = market.account("buyer")
    seller = market.account("seller")
    assert buyer.cash_minor == 800
    assert buyer.positions["ACME"] == 2
    assert seller.cash_minor == 200
    assert seller.positions == {"ACME": 3, "BETA": 5}
    assert market.best_ask_for("BETA") == (120, 1)


def test_order_ids_are_unique_across_all_instrument_books() -> None:
    market = Exchange(("ACME", "BETA"))
    market.register_participant("buyer", cash_minor=1_000)
    market.submit_order(order("shared-id", "buyer", "ACME", Side.BUY, 100, 1))

    with pytest.raises(ValueError, match="duplicate order id"):
        market.submit_order(order("shared-id", "buyer", "BETA", Side.BUY, 100, 1))

    assert market.open_order_count_for("BETA") == 0


def test_cancel_finds_the_order_in_its_instrument_book() -> None:
    market = Exchange(("ACME", "BETA"))
    market.register_participant("buyer", cash_minor=1_000)
    market.submit_order(order("beta-bid", "buyer", "BETA", Side.BUY, 100, 2))

    cancelled = market.cancel_order("beta-bid")

    assert cancelled.order.instrument_id == "BETA"
    assert cancelled.remaining_quantity == 2
    assert cancelled.released_cash_minor == 200
    assert market.account("buyer").reserved_cash_minor == 0
