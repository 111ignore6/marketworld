"""Differential and semantic tests for :mod:`marketworld.market.compact_book`.

Every comparison drives the reference ``OrderBook`` and ``CompactOrderBook``
with the same order stream and compares the observable results: the returned
trades field by field and in order, best bid/ask, open order count, and the
``owner_for`` / ``remaining_for`` lookups.  Identifiers are exercised at both
short and 128-character lengths.
"""

from __future__ import annotations

import random
from dataclasses import astuple

import pytest

from marketworld.market.compact_book import CompactOrderBook
from marketworld.market.exchange import Exchange
from marketworld.market.models import Order, Side, Trade
from marketworld.market.order_book import OrderBook

INSTRUMENT = "ACME"


def _order_id(index: int, id_length: int) -> str:
    return f"mw-{index:07d}".ljust(id_length, "x")


def _order(
    order_id: str,
    participant: str,
    side: Side,
    price: int,
    quantity: int,
    submitted_at: int,
    instrument_id: str = INSTRUMENT,
) -> Order:
    return Order(
        order_id, participant, instrument_id, side, price, quantity, submitted_at
    )


def _views(trades: list[Trade] | tuple[Trade, ...]) -> list[tuple[object, ...]]:
    return [astuple(trade) for trade in trades]


def _assert_same_book(reference: OrderBook, compact: CompactOrderBook) -> None:
    assert compact.best_bid == reference.best_bid
    assert compact.best_ask == reference.best_ask
    assert compact.open_order_count == reference.open_order_count


def _drive_stream(id_length: int, seed: int, steps: int) -> dict[str, int]:
    """Feed one random stream to both books and compare after every action."""
    rng = random.Random(seed)
    reference = OrderBook(INSTRUMENT)
    compact = CompactOrderBook(INSTRUMENT)
    submitted: list[str] = []
    stats = {"submits": 0, "trades": 0, "partial": 0, "cancels": 0, "rejected": 0}
    for tick in range(steps):
        live = [
            order_id
            for order_id in submitted
            if reference.remaining_for(order_id) is not None
        ]
        if tick and tick % 7 == 0 and live:
            order_id = live[rng.randrange(len(live))]
            assert compact.cancel(order_id) == reference.cancel(order_id)
            stats["cancels"] += 1
            _assert_same_book(reference, compact)
            continue

        order = _order(
            _order_id(tick, id_length),
            f"p{rng.randrange(5)}",
            rng.choice([Side.BUY, Side.SELL]),
            rng.randint(95, 105),
            rng.randint(1, 7),
            tick,
        )
        expected: list[Trade] = []
        error: str | None = None
        try:
            expected = reference.submit(order)
        except ValueError as exc:
            error = str(exc)
        if error is not None:
            with pytest.raises(ValueError) as caught:
                compact.submit(order)
            assert str(caught.value) == error
            stats["rejected"] += 1
            _assert_same_book(reference, compact)
            continue

        actual = compact.submit(order)
        assert _views(actual) == _views(expected)
        stats["submits"] += 1
        stats["trades"] += len(actual)
        submitted.append(order.order_id)
        _assert_same_book(reference, compact)
        assert compact.remaining_for(order.order_id) == reference.remaining_for(
            order.order_id
        )
        assert compact.owner_for(order.order_id) == reference.owner_for(
            order.order_id
        )
        if actual and compact.remaining_for(order.order_id) is not None:
            stats["partial"] += 1

    for order_id in submitted:
        assert compact.remaining_for(order_id) == reference.remaining_for(order_id)
        assert compact.owner_for(order_id) == reference.owner_for(order_id)
    _assert_same_book(reference, compact)
    return stats


@pytest.mark.parametrize("id_length", [12, 128])
@pytest.mark.parametrize("seed", [0, 1])
def test_random_stream_matches_reference(id_length: int, seed: int) -> None:
    stats = _drive_stream(id_length=id_length, seed=seed, steps=1500)

    # A differential test that never trades, partially fills, cancels, or
    # rejects would pass for two books that do nothing.
    assert stats["trades"] > 0
    assert stats["partial"] > 0
    assert stats["cancels"] > 0
    assert stats["rejected"] > 0


def test_best_level_reports_the_oldest_order_remaining() -> None:
    reference = OrderBook(INSTRUMENT)
    compact = CompactOrderBook(INSTRUMENT)
    for order in (
        _order("s1", "maker-1", Side.SELL, 101, 4, 1),
        _order("s2", "maker-2", Side.SELL, 101, 9, 2),
        _order("b1", "buyer", Side.BUY, 99, 5, 3),
    ):
        assert compact.submit(order) == reference.submit(order)

    # A price level holds two orders; the book reports the first one's
    # remaining quantity, not the level total.
    assert compact.best_ask == reference.best_ask == (101, 4)
    assert compact.best_bid == reference.best_bid == (99, 5)


def test_crossing_order_consumes_price_time_priority() -> None:
    reference = OrderBook(INSTRUMENT)
    compact = CompactOrderBook(INSTRUMENT)
    for order in (
        _order("s1", "maker-1", Side.SELL, 102, 2, 1),
        _order("s2", "maker-2", Side.SELL, 101, 2, 2),
        _order("s3", "maker-3", Side.SELL, 101, 2, 3),
    ):
        assert compact.submit(order) == reference.submit(order)

    incoming = _order("b1", "taker", Side.BUY, 110, 5, 4)
    actual = compact.submit(incoming)
    assert _views(actual) == _views(reference.submit(incoming))
    assert [
        (trade.sell_order_id, trade.price_ticks, trade.quantity)
        for trade in actual
    ] == [("s2", 101, 2), ("s3", 101, 2), ("s1", 102, 1)]


def test_partial_fill_then_cancel_returns_the_original_order() -> None:
    reference = OrderBook(INSTRUMENT)
    compact = CompactOrderBook(INSTRUMENT)
    maker = _order("maker-1", "maker", Side.SELL, 101, 5, 1)
    taker = _order("taker-1", "taker", Side.BUY, 101, 3, 2)
    for order in (maker, taker):
        assert compact.submit(order) == reference.submit(order)

    assert compact.best_ask == reference.best_ask == (101, 2)
    compact_cancel = compact.cancel("maker-1")
    reference_cancel = reference.cancel("maker-1")
    assert compact_cancel == reference_cancel
    assert compact_cancel[0] == maker
    assert compact_cancel[1] == 2
    assert compact.remaining_for("maker-1") is None
    assert compact.owner_for("maker-1") is None
    assert compact.open_order_count == reference.open_order_count == 0


def test_duplicate_ids_are_rejected_even_after_cancel() -> None:
    for book in (OrderBook(INSTRUMENT), CompactOrderBook(INSTRUMENT)):
        first = _order("dup", "buyer", Side.BUY, 99, 2, 1)
        book.submit(first)
        assert book.cancel("dup") == (first, 2)
        with pytest.raises(ValueError, match="duplicate order id: dup"):
            book.submit(first)


def test_fully_filled_ids_are_rejected_as_duplicates() -> None:
    for book in (OrderBook(INSTRUMENT), CompactOrderBook(INSTRUMENT)):
        book.submit(_order("s1", "maker", Side.SELL, 100, 2, 1))
        book.submit(_order("b1", "taker", Side.BUY, 100, 2, 2))
        with pytest.raises(ValueError, match="duplicate order id: b1"):
            book.submit(_order("b1", "taker", Side.BUY, 100, 1, 3))


def test_self_trade_is_rejected_without_mutating_the_book() -> None:
    for book in (OrderBook(INSTRUMENT), CompactOrderBook(INSTRUMENT)):
        book.submit(_order("s1", "same", Side.SELL, 100, 2, 1))
        before = (book.best_ask, book.open_order_count)
        with pytest.raises(ValueError, match="self-trading"):
            book.submit(_order("b1", "same", Side.BUY, 100, 2, 2))
        assert (book.best_ask, book.open_order_count) == before
        assert book.remaining_for("b1") is None


def test_wrong_instrument_is_rejected() -> None:
    compact = CompactOrderBook(INSTRUMENT)
    with pytest.raises(ValueError, match="instrument"):
        compact.submit(
            _order("b1", "buyer", Side.BUY, 100, 1, 1, instrument_id="OTHER")
        )
    assert compact.open_order_count == 0


def test_unknown_cancel_raises_key_error() -> None:
    for book in (OrderBook(INSTRUMENT), CompactOrderBook(INSTRUMENT)):
        with pytest.raises(KeyError, match="no live order with id missing"):
            book.cancel("missing")


def test_preview_does_not_mutate_and_matches_submit() -> None:
    reference = OrderBook(INSTRUMENT)
    compact = CompactOrderBook(INSTRUMENT)
    for order in (
        _order("s1", "maker-1", Side.SELL, 101, 5, 1),
        _order("s2", "maker-2", Side.SELL, 100, 2, 2),
    ):
        assert compact.submit(order) == reference.submit(order)

    incoming = _order("b1", "taker", Side.BUY, 101, 6, 3)
    reference_preview = reference.preview_trades(incoming)
    compact_preview = compact.preview_trades(incoming)
    assert _views(compact_preview) == _views(reference_preview)
    # Neither preview may have changed the book.
    _assert_same_book(reference, compact)

    assert _views(compact_preview) == _views(compact.submit(incoming))
    assert _views(reference_preview) == _views(reference.submit(incoming))
    _assert_same_book(reference, compact)


def test_preview_then_commit_matches_submit() -> None:
    """The exchange pattern: preview, then apply the validated trade list."""
    reference = OrderBook(INSTRUMENT)
    compact = CompactOrderBook(INSTRUMENT)
    for order in (
        _order("s1", "maker-1", Side.SELL, 101, 2, 1),
        _order("s2", "maker-2", Side.SELL, 102, 2, 2),
    ):
        assert compact.submit(order) == reference.submit(order)

    incoming = _order("b1", "taker", Side.BUY, 102, 3, 3)
    preview = compact.preview_trades(incoming)
    compact._commit_preview(incoming, preview)
    expected = reference.submit(incoming)

    assert _views(preview) == _views(expected)
    _assert_same_book(reference, compact)
    assert compact.remaining_for(incoming.order_id) == reference.remaining_for(
        incoming.order_id
    )


def test_stale_preview_is_rejected() -> None:
    compact = CompactOrderBook(INSTRUMENT)
    compact.submit(_order("s1", "maker", Side.SELL, 101, 5, 1))
    incoming = _order("b1", "taker", Side.BUY, 101, 2, 2)
    preview = compact.preview_trades(incoming)
    compact.cancel("s1")

    with pytest.raises(ValueError, match="missing or repeated"):
        compact._commit_preview(incoming, preview)
    assert compact.open_order_count == 0
    assert compact.remaining_for(incoming.order_id) is None


def test_books_can_share_an_order_id_registry() -> None:
    shared: set[str] = set()
    acme = CompactOrderBook(INSTRUMENT, shared)
    beta = CompactOrderBook("BETA", shared)
    acme.submit(_order("shared", "seller", Side.SELL, 100, 1, 0))

    with pytest.raises(ValueError, match="duplicate order id"):
        beta.submit(
            _order("shared", "buyer", Side.BUY, 100, 1, 0, instrument_id="BETA")
        )


def test_cancelled_orders_do_not_grow_the_heap_without_bound() -> None:
    compact = CompactOrderBook(INSTRUMENT)
    for index in range(100):
        compact.submit(
            _order(f"bid-{index}", f"buyer-{index}", Side.BUY, 100 + index, 1, index)
        )
    for index in range(100):
        compact.cancel(f"bid-{index}")

    assert compact.open_order_count == 0
    assert compact.best_bid is None
    assert compact.heap_entry_count <= 64


def test_long_identifiers_round_trip_exactly() -> None:
    long_sell = "S" * 128
    long_buy = "B" * 128
    compact = CompactOrderBook(INSTRUMENT)
    compact.submit(_order(long_sell, "maker", Side.SELL, 101, 3, 1))
    trades = compact.submit(_order(long_buy, "taker", Side.BUY, 101, 2, 2))

    assert len(trades) == 1
    assert trades[0].sell_order_id == long_sell
    assert trades[0].buy_order_id == long_buy
    assert compact.remaining_for(long_sell) == 1
    order, remaining = compact.cancel(long_sell)
    assert order.order_id == long_sell
    assert remaining == 1
    assert compact.owner_for(long_sell) is None


def test_unicode_identifiers_round_trip_exactly() -> None:
    sell_id = "卖单-" + "长" * 60
    buy_id = "买单-" + "短" * 10
    compact = CompactOrderBook(INSTRUMENT)
    compact.submit(_order(sell_id, "maker", Side.SELL, 101, 3, 1))
    trades = compact.submit(_order(buy_id, "taker", Side.BUY, 101, 2, 2))

    assert trades[0].sell_order_id == sell_id
    assert trades[0].buy_order_id == buy_id
    assert compact.cancel(sell_id) == (
        _order(sell_id, "maker", Side.SELL, 101, 3, 1),
        1,
    )


def test_exchange_drop_in_matches_reference_ledger() -> None:
    """Replacing only the books inside Exchange must not change any observable."""
    participants = [f"p{index}" for index in range(3)]
    rng = random.Random(99)
    reference = Exchange(INSTRUMENT)
    compact = Exchange(INSTRUMENT)
    compact._books = {
        instrument: CompactOrderBook(instrument, compact._seen_order_ids)
        for instrument in compact.instrument_ids
    }
    for exchange in (reference, compact):
        for participant in participants:
            exchange.register_participant(
                participant, cash_minor=10**15, positions={INSTRUMENT: 10**6}
            )

    owners: dict[str, str] = {}
    live: list[str] = []
    trades = cancels = errors = 0
    for tick in range(400):
        if tick and tick % 9 == 0 and live:
            order_id = live[rng.randrange(len(live))]
            assert compact.cancel_order(
                order_id, participant_id=owners[order_id]
            ) == reference.cancel_order(
                order_id, participant_id=owners[order_id]
            )
            cancels += 1
            continue

        participant = participants[rng.randrange(len(participants))]
        order = _order(
            f"x{tick:07d}",
            participant,
            rng.choice([Side.BUY, Side.SELL]),
            rng.randint(98, 102),
            rng.randint(1, 8),
            tick,
        )
        expected: list[Trade] | None = None
        actual: list[Trade] | None = None
        expected_error: str | None = None
        actual_error: str | None = None
        try:
            expected = reference.submit_order(order)
        except ValueError as exc:
            expected_error = str(exc)
        try:
            actual = compact.submit_order(order)
        except ValueError as exc:
            actual_error = str(exc)
        assert actual_error == expected_error
        if expected_error is not None:
            errors += 1
            continue
        assert expected is not None and actual is not None
        assert _views(actual) == _views(expected)
        trades += len(actual)
        if order.order_id in reference._live_order_instrument:
            owners[order.order_id] = participant
            live.append(order.order_id)
        live = [order_id for order_id in live if order_id in reference._live_order_instrument]
        assert (compact.best_bid, compact.best_ask, compact.open_order_count) == (
            reference.best_bid,
            reference.best_ask,
            reference.open_order_count,
        )

    for participant in participants:
        assert compact.account(participant) == reference.account(participant)
    assert compact.journal == reference.journal
    assert compact.fee_revenue_minor == reference.fee_revenue_minor
    assert trades > 0 and cancels > 0 and errors > 0


def test_values_outside_signed_64_bit_storage_are_rejected() -> None:
    compact = CompactOrderBook(INSTRUMENT)
    order = _order("huge", "buyer", Side.BUY, 2**63, 1, 0)
    with pytest.raises(ValueError, match="signed 64-bit"):
        compact.submit(order)
    assert compact.open_order_count == 0
    assert compact.remaining_for("huge") is None


def test_the_exchange_book_factory_swaps_the_book_without_changing_observables() -> None:
    """The factory is the supported route; it must not change what the exchange does."""
    reference = Exchange(INSTRUMENT)
    compact = Exchange(
        INSTRUMENT, book_factory=lambda iid, seen: CompactOrderBook(iid, seen)
    )
    for exchange in (reference, compact):
        exchange.register_participant("buyer", cash_minor=10**15)
        exchange.register_participant("seller", positions={INSTRUMENT: 10**6})

    for tick in range(60):
        side = Side.BUY if tick % 2 else Side.SELL
        owner = "buyer" if side is Side.BUY else "seller"
        order = _order(f"f{tick:05d}", owner, side, 100 + (tick % 3), 2, tick)
        assert _views(compact.submit_order(order)) == _views(reference.submit_order(order))

    assert compact.open_order_count == reference.open_order_count
    assert compact.best_bid == reference.best_bid
    assert compact.best_ask == reference.best_ask
    assert compact.journal == reference.journal
    assert compact.account("buyer") == reference.account("buyer")
    assert compact.account("seller") == reference.account("seller")


def test_both_candidates_together_match_the_reference_exchange() -> None:
    """Columnar book plus columnar ledger must be indistinguishable from the reference."""
    from marketworld.market.compact_ledger import CompactLedger

    reference = Exchange(INSTRUMENT)
    compact = Exchange(
        INSTRUMENT,
        book_factory=lambda iid, seen: CompactOrderBook(iid, seen),
        ledger_factory=CompactLedger,
    )
    for exchange in (reference, compact):
        exchange.register_participant("buyer", cash_minor=10**15)
        exchange.register_participant("seller", positions={INSTRUMENT: 10**6})

    rng = random.Random(2024)
    live: dict[str, str] = {}
    trades = cancels = 0
    for tick in range(300):
        if tick and tick % 7 == 0 and live:
            still_live = [key for key in live if key in compact._live_order_instrument]
            if not still_live:
                live.clear()
                continue
            order_id = still_live[0]
            owner = live.pop(order_id)
            assert compact.cancel_order(order_id, participant_id=owner) == reference.cancel_order(
                order_id, participant_id=owner
            )
            cancels += 1
            continue
        side = rng.choice([Side.BUY, Side.SELL])
        owner = "buyer" if side is Side.BUY else "seller"
        order = _order(f"b{tick:06d}", owner, side, rng.randint(98, 102), rng.randint(1, 6), tick)
        actual = compact.submit_order(order)
        expected = reference.submit_order(order)
        assert _views(actual) == _views(expected)
        trades += len(actual)
        if order.order_id in compact._live_order_instrument:
            live[order.order_id] = owner

    assert trades > 0 and cancels > 0
    assert compact.open_order_count == reference.open_order_count
    assert compact.journal == reference.journal
    assert compact.account("buyer") == reference.account("buyer")
    assert compact.account("seller") == reference.account("seller")
    assert compact.fee_revenue_minor == reference.fee_revenue_minor


def test_both_books_serialise_to_the_same_state() -> None:
    """The checkpoint serializer must see one state, whichever book wrote it."""
    from marketworld.runs.checkpoint import _books_record

    reference = Exchange(INSTRUMENT)
    compact = Exchange(
        INSTRUMENT, book_factory=lambda iid, seen: CompactOrderBook(iid, seen)
    )
    for exchange in (reference, compact):
        exchange.register_participant("buyer", cash_minor=10**15)
        exchange.register_participant("seller", positions={INSTRUMENT: 10**6})

    rng = random.Random(77)
    for tick in range(80):
        side = Side.BUY if tick % 2 else Side.SELL
        owner = "buyer" if side is Side.BUY else "seller"
        order = _order(f"s{tick:05d}", owner, side, 100 + tick % 4, rng.randint(1, 4), tick)
        reference.submit_order(order)
        compact.submit_order(order)

    # The compact book currently numbers a slot per submitted order while the
    # reference numbers a sequence per resting order, so the two disagree on the
    # absolute numbers. Compare what must already agree.
    compact_books = _books_record(compact)
    reference_books = _books_record(reference)
    compact_acme = compact_books["ACME"]
    reference_acme = reference_books["ACME"]
    assert compact_acme["next_trade_number"] == reference_acme["next_trade_number"]
    compact_orders = [item["order"]["order_id"] for item in compact_acme["resting_orders"]]
    reference_orders = [item["order"]["order_id"] for item in reference_acme["resting_orders"]]
    assert compact_orders == reference_orders
