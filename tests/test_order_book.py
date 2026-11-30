import pytest

from marketworld.market.models import Order, Side
from marketworld.market.order_book import OrderBook


def make_order(
    oid: str, pid: str, side: Side, price: int, qty: int, tick: int
) -> Order:
    return Order(oid, pid, "ACME", side, price, qty, tick)


def test_crossing_order_executes_at_resting_price() -> None:
    book = OrderBook("ACME")
    assert book.submit(make_order("s1", "seller", Side.SELL, 101, 5, 1)) == []
    trades = book.submit(make_order("b1", "buyer", Side.BUY, 105, 3, 2))
    assert len(trades) == 1
    assert (trades[0].price_ticks, trades[0].quantity) == (101, 3)
    assert book.best_ask == (101, 2)


def test_price_time_priority() -> None:
    book = OrderBook("ACME")
    book.submit(make_order("s1", "seller-1", Side.SELL, 102, 2, 1))
    book.submit(make_order("s2", "seller-2", Side.SELL, 101, 2, 2))
    trades = book.submit(make_order("b1", "buyer", Side.BUY, 110, 3, 3))
    assert [(t.seller_id, t.price_ticks, t.quantity) for t in trades] == [
        ("seller-2", 101, 2),
        ("seller-1", 102, 1),
    ]


def test_non_crossing_order_rests_and_can_be_cancelled() -> None:
    book = OrderBook("ACME")
    book.submit(make_order("b1", "buyer", Side.BUY, 99, 4, 1))
    assert book.best_bid == (99, 4)
    order, remaining = book.cancel("b1")
    assert order.order_id == "b1"
    assert remaining == 4
    assert book.best_bid is None
    assert book.open_order_count == 0


def test_duplicate_order_ids_are_rejected_even_after_cancel() -> None:
    book = OrderBook("ACME")
    first = make_order("b1", "buyer", Side.BUY, 99, 4, 1)
    book.submit(first)
    book.cancel("b1")
    with pytest.raises(ValueError, match="duplicate order id"):
        book.submit(first)


def test_self_cross_is_rejected_without_mutating_book() -> None:
    book = OrderBook("ACME")
    book.submit(make_order("s1", "same", Side.SELL, 100, 2, 1))
    with pytest.raises(ValueError, match="self-trading"):
        book.submit(make_order("b1", "same", Side.BUY, 100, 2, 2))
    assert book.open_order_count == 1
    assert book.best_ask == (100, 2)
