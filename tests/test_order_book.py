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


def test_sell_order_matches_highest_bid_first() -> None:
    book = OrderBook("ACME")
    book.submit(make_order("b1", "buyer-1", Side.BUY, 101, 2, 1))
    book.submit(make_order("b2", "buyer-2", Side.BUY, 102, 3, 2))
    trades = book.submit(make_order("s1", "seller", Side.SELL, 100, 4, 3))
    assert [(t.buyer_id, t.price_ticks, t.quantity) for t in trades] == [
        ("buyer-2", 102, 3),
        ("buyer-1", 101, 1),
    ]


def test_preview_does_not_mutate_the_book() -> None:
    book = OrderBook("ACME")
    book.submit(make_order("s1", "seller", Side.SELL, 101, 5, 1))
    incoming = make_order("b1", "buyer", Side.BUY, 105, 3, 2)

    preview = book.preview_trades(incoming)

    assert len(preview) == 1
    assert book.best_ask == (101, 5)
    assert book.open_order_count == 1
    assert book.submit(incoming) == list(preview)
    assert book.best_ask == (101, 2)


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


def test_cancelled_orders_do_not_cause_unbounded_heap_growth() -> None:
    book = OrderBook("ACME")
    for index in range(100):
        book.submit(
            make_order(f"bid-{index}", f"buyer-{index}", Side.BUY, 100 + index, 1, index)
        )
    for index in range(100):
        book.cancel(f"bid-{index}")

    assert book.open_order_count == 0
    assert book.heap_entry_count <= 64



def test_order_books_can_share_an_exchange_wide_order_id_registry() -> None:
    seen_order_ids: set[str] = set()
    acme = OrderBook("ACME", seen_order_ids)
    beta = OrderBook("BETA", seen_order_ids)

    acme.submit(Order("shared-id", "seller", "ACME", Side.SELL, 100, 1, 0))

    with pytest.raises(ValueError, match="duplicate order id"):
        beta.submit(Order("shared-id", "buyer", "BETA", Side.BUY, 100, 1, 0))
