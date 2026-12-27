import pytest

from marketworld.market.accounting import InsufficientFundsError, PortfolioLedger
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


def test_exchange_settles_each_fill_only_once(monkeypatch) -> None:
    exchange = make_exchange()
    exchange.submit_order(order("ask-1", "seller", Side.SELL, 1000, 2, 1))
    exchange.submit_order(order("ask-2", "seller", Side.SELL, 1010, 3, 1))
    original = PortfolioLedger.settle_trade
    calls = []

    def counted(ledger, trade):
        calls.append(trade.trade_id)
        return original(ledger, trade)

    monkeypatch.setattr(PortfolioLedger, "settle_trade", counted)
    trades = exchange.submit_order(order("bid", "buyer", Side.BUY, 1100, 4, 2))
    assert len(trades) == 2
    assert calls == [trade.trade_id for trade in trades]
    assert len(exchange.journal) == 4
    assert exchange.best_ask == (1010, 1)
    assert exchange.account("buyer").positions["ACME"] == 4


def test_book_rejection_does_not_commit_prepared_ledger(monkeypatch) -> None:
    exchange = make_exchange()
    before = exchange.account("buyer"), exchange.journal

    def reject(*args):
        raise ValueError("injected book validation failure")

    monkeypatch.setattr(exchange._books["ACME"], "_commit_preview", reject)
    with pytest.raises(ValueError, match="injected"):
        exchange.submit_order(order("bid", "buyer", Side.BUY, 1000, 2, 1))
    assert (exchange.account("buyer"), exchange.journal) == before
    assert exchange._ledger.reservation("bid") is None
    assert exchange.open_order_count == 0


def test_shared_reference_history_needs_no_per_book_probe(monkeypatch):
    from marketworld.market.order_book import OrderBook

    exchange = Exchange(("ACME", "BETA", "GAMMA"), book_factory=OrderBook)
    exchange.register_participant("buyer", cash_minor=10000)

    def unexpected(*_):
        raise AssertionError("redundant per-book seen lookup")

    # Reference books still validate submissions with their actual shared set;
    # only duplicate existence probes through the exchange are eliminated.
    for book in exchange._books.values():
        assert book.seen_ids() is exchange._seen_order_ids
        monkeypatch.setattr(book, "has_seen", unexpected)
    first = Order("shared", "buyer", "ACME", Side.BUY, 100, 1, 0)
    exchange.submit_order(first)
    exchange.cancel_order("shared")
    with pytest.raises(ValueError, match="duplicate order id"):
        exchange.submit_order(Order("shared", "buyer", "BETA", Side.BUY, 100, 1, 0))
    assert exchange._sorted_seen_ids() == ["shared"]
    assert exchange._restore_id_history({"shared", "old-closed"})
    with pytest.raises(ValueError, match="duplicate order id"):
        exchange.submit_order(Order("old-closed", "buyer", "GAMMA", Side.BUY, 100, 1, 0))
    exchange.submit_order(Order("new", "buyer", "GAMMA", Side.BUY, 100, 1, 0))


def test_independent_compact_books_keep_cross_instrument_duplicate_detection():
    from marketworld.market.compact_book import CompactOrderBook

    exchange = Exchange(("ACME", "BETA"), book_factory=CompactOrderBook)
    exchange.register_participant("buyer", cash_minor=10000)
    exchange.submit_order(Order("dup", "buyer", "ACME", Side.BUY, 100, 1, 0))
    exchange.cancel_order("dup")
    assert not exchange._shared_order_history
    with pytest.raises(ValueError, match="duplicate order id"):
        exchange.submit_order(Order("dup", "buyer", "BETA", Side.BUY, 100, 1, 0))
    assert exchange._sorted_seen_ids() == ["dup"]
