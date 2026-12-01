"""Differential tests for read-only price-time frontier matching."""

from random import Random

import pytest

from marketworld.market.models import Order, Side, Trade
from marketworld.market.order_book import OrderBook


def reference_preview(
    incoming: Order,
    active: dict[str, tuple[Order, int, int]],
    next_trade: int,
) -> tuple[Trade, ...]:
    """Independent sorted-list oracle; does not use heap or book helpers."""
    candidates = sorted(
        (
            (order, qty, sequence)
            for order, qty, sequence in active.values()
            if order.side != incoming.side
        ),
        key=lambda entry: (
            entry[0].price_ticks if incoming.side == Side.BUY else -entry[0].price_ticks,
            entry[2],
        ),
    )
    remaining = incoming.quantity
    trades: list[Trade] = []
    for maker, qty, _ in candidates:
        if incoming.side == Side.BUY and incoming.price_ticks < maker.price_ticks:
            break
        if incoming.side == Side.SELL and incoming.price_ticks > maker.price_ticks:
            break
        if maker.participant_id == incoming.participant_id:
            raise ValueError("self-trading is not permitted")
        buyer, seller = (incoming, maker) if incoming.side == Side.BUY else (maker, incoming)
        fill = min(remaining, qty)
        trades.append(
            Trade(
                f"ACME-{next_trade + len(trades)}",
                "ACME",
                buyer.participant_id,
                seller.participant_id,
                maker.price_ticks,
                fill,
                buyer.order_id,
                seller.order_id,
                max(incoming.submitted_at, maker.submitted_at),
            )
        )
        remaining -= fill
        if not remaining:
            break
    return tuple(trades)


@pytest.mark.parametrize("seed", range(8))
def test_frontier_matches_independent_sorted_oracle(seed: int) -> None:
    rng = Random(seed)
    book = OrderBook("ACME")
    active: dict[str, tuple[Order, int, int]] = {}
    sequence = 0
    next_trade = 0
    # Mixed crossing, resting, cancellation, multi-fill and self-trade
    # rejection with dense price ties and equal submission ticks.
    for step in range(600):
        if active and rng.randrange(5) == 0:
            cancelled_id = rng.choice(tuple(active))
            order, qty, _ = active.pop(cancelled_id)
            assert book.cancel(cancelled_id) == (order, qty)
        else:
            incoming = Order(
                f"order-{step}",
                f"participant-{rng.randrange(8)}",
                "ACME",
                rng.choice((Side.BUY, Side.SELL)),
                rng.randrange(90, 111),
                rng.randrange(1, 20),
                step // 3,
            )
            # Capture the physical heaps too: a preview must not even
            # perform lazy deletion or advance internal counters.
            before = (
                book._bids.copy(),
                book._asks.copy(),
                book._stale_count.copy(),
                book._active_count.copy(),
                book._next_sequence,
                book._next_trade_number,
                book._seen_order_ids.copy(),
                {oid: item.remaining for oid, item in book._resting.items()},
            )
            try:
                expected = reference_preview(incoming, active, next_trade)
            except ValueError:
                with pytest.raises(ValueError, match="self-trading"):
                    book.preview_trades(incoming)
                with pytest.raises(ValueError, match="self-trading"):
                    book.submit(incoming)
            else:
                assert book.preview_trades(incoming) == expected
                assert book.preview_trades(incoming) == expected
            assert before == (
                book._bids,
                book._asks,
                book._stale_count,
                book._active_count,
                book._next_sequence,
                book._next_trade_number,
                book._seen_order_ids,
                {oid: item.remaining for oid, item in book._resting.items()},
            )
            try:
                expected = reference_preview(incoming, active, next_trade)
            except ValueError:
                continue
            assert book.submit(incoming) == list(expected)
            remainder = incoming.quantity
            for trade in expected:
                maker_id = (
                    trade.sell_order_id if incoming.side == Side.BUY else trade.buy_order_id
                )
                maker, qty, seq = active[maker_id]
                if qty == trade.quantity:
                    del active[maker_id]
                else:
                    active[maker_id] = (maker, qty - trade.quantity, seq)
                remainder -= trade.quantity
            next_trade += len(expected)
            if remainder:
                active[incoming.order_id] = (incoming, remainder, sequence)
                sequence += 1
        assert book.open_order_count == len(active)
        assert {oid: item.remaining for oid, item in book._resting.items()} == {
            oid: qty for oid, (_, qty, _) in active.items()
        }
        for side in (Side.BUY, Side.SELL):
            heap = book._heap(side)
            assert len(heap) == book._active_count[side] + book._stale_count[side]
            assert book._stale_count[side] <= max(64, book._active_count[side])


def test_stale_internal_node_does_not_hide_crossing_descendants() -> None:
    book = OrderBook("ACME")
    for index in range(15):
        book.submit(Order(f"s{index}", f"seller{index}", "ACME", Side.SELL, 100, 1, 0))
    # Cancel an internal heap node while retaining the live root.
    stale = book._asks[1][2]
    book.cancel(stale)
    incoming = Order("b", "buyer", "ACME", Side.BUY, 100, 14, 1)
    before = book._asks.copy()
    assert [trade.sell_order_id for trade in book.preview_trades(incoming)] == [
        f"s{index}" for index in range(15) if f"s{index}" != stale
    ]
    assert book._asks == before
    assert len(book.submit(incoming)) == 14
    assert book.open_order_count == 0


def test_rejection_after_earlier_potential_fill_is_atomic() -> None:
    book = OrderBook("ACME")
    book.submit(Order("first", "other", "ACME", Side.SELL, 100, 1, 0))
    book.submit(Order("second", "buyer", "ACME", Side.SELL, 101, 1, 0))
    with pytest.raises(ValueError, match="self-trading"):
        book.submit(Order("incoming", "buyer", "ACME", Side.BUY, 101, 2, 1))
    assert book.remaining_for("first") == 1
    assert book.remaining_for("second") == 1
    trade = book.submit(Order("ok", "third", "ACME", Side.BUY, 101, 1, 1))[0]
    assert trade.trade_id == "ACME-0"
    assert trade.sell_order_id == "first"
