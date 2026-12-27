"""Deterministic price-time-priority continuous limit order book."""

from collections.abc import Iterator
from dataclasses import dataclass
from heapq import heapify, heappop, heappush

from marketworld.market.models import Order, Side, TopPriceDepth, Trade


@dataclass(slots=True)
class _RestingOrder:
    order: Order
    remaining: int
    sequence: int


class _DefaultBookStateView:
    """Read-only view of a book's durable state, without copying it.

    The checkpoint serializer needs the resting orders in sequence order; asking the
    book for a view lets each implementation answer in its own layout instead of the
    serializer reaching into private attributes.
    """

    __slots__ = ("next_sequence", "next_trade_number", "_book")

    def __init__(self, book: "OrderBook") -> None:
        self.next_sequence = book._next_sequence
        self.next_trade_number = book._next_trade_number
        self._book = book

    def iter_resting(self) -> "Iterator[tuple[Order, int, int]]":
        for item in sorted(
            self._book._resting.values(), key=lambda entry: entry.sequence
        ):
            yield item.order, item.remaining, item.sequence


class OrderBook:
    """Single-instrument order book with price-time priority and bounded lazy deletion."""

    def __init__(
        self, instrument_id: str, seen_order_ids: set[str] | None = None
    ) -> None:
        if not instrument_id:
            raise ValueError("instrument_id must be non-empty")
        self.instrument_id = instrument_id
        self._bids: list[tuple[int, int, str]] = []
        self._asks: list[tuple[int, int, str]] = []
        self._resting: dict[str, _RestingOrder] = {}
        self._seen_order_ids = set() if seen_order_ids is None else seen_order_ids
        self._next_sequence = 0
        self._next_trade_number = 0
        self._active_count = {Side.BUY: 0, Side.SELL: 0}
        self._stale_count = {Side.BUY: 0, Side.SELL: 0}

    def preview_trades(self, order: Order) -> tuple[Trade, ...]:
        """Calculate fills without mutating the book.

        A frontier heap walks the existing binary heap in priority order. It
        visits only the best candidates needed to fill the incoming order.
        """
        self._validate_order(order)
        opposing_side = Side.SELL if order.side is Side.BUY else Side.BUY
        heap = self._heap(opposing_side)
        if not heap:
            return ()

        # The root is already the best candidate; avoid a redundant
        # push/pop for the common zero-fill or single-fill preview.
        limit_key = order.price_ticks if order.side is Side.BUY else -order.price_ticks
        node, index = heap[0], 0
        frontier: list[tuple[tuple[int, int, str], int]] = []
        remaining = order.quantity
        trades: list[Trade] = []
        while True:
            price_key, sequence, resting_id = node
            # Every descendant has a key >= its parent, even if the
            # parent was cancelled. Non-crossing subtrees can be skipped.
            if price_key > limit_key:
                break
            resting = self._resting.get(resting_id)
            if resting is not None and resting.sequence == sequence:
                if resting.order.participant_id == order.participant_id:
                    raise ValueError("self-trading is not permitted")

                quantity = min(remaining, resting.remaining)
                buy = order if order.side is Side.BUY else resting.order
                sell = resting.order if order.side is Side.BUY else order
                trade_number = self._next_trade_number + len(trades)
                trades.append(
                    Trade(
                        trade_id=f"{self.instrument_id}-{trade_number}",
                        instrument_id=self.instrument_id,
                        buyer_id=buy.participant_id,
                        seller_id=sell.participant_id,
                        price_ticks=resting.order.price_ticks,
                        quantity=quantity,
                        buy_order_id=buy.order_id,
                        sell_order_id=sell.order_id,
                        executed_at=max(order.submitted_at, resting.order.submitted_at),
                    )
                )
                remaining -= quantity
                if not remaining:
                    break

            # Defer expanding children until another candidate is needed.
            left = index * 2 + 1
            right = left + 1
            if left < len(heap) and heap[left][0] <= limit_key:
                heappush(frontier, (heap[left], left))
            if right < len(heap) and heap[right][0] <= limit_key:
                heappush(frontier, (heap[right], right))
            if not frontier:
                break
            node, index = heappop(frontier)
        return tuple(trades)

    def submit(self, order: Order) -> list[Trade]:
        trades = self.preview_trades(order)
        self._commit_preview(order, trades)
        return list(trades)

    def _commit_preview(self, order: Order, trades: tuple[Trade, ...]) -> None:
        """Apply a previously generated preview after validating its references."""
        self._validate_order(order)
        remaining = order.quantity
        matched_ids: set[str] = set()
        for index, trade in enumerate(trades):
            resting_id = trade.sell_order_id if order.side is Side.BUY else trade.buy_order_id
            resting = self._resting.get(resting_id)
            if resting is None or resting_id in matched_ids:
                raise ValueError("preview references a missing or repeated resting order")
            expected_buy_id = order.order_id if order.side is Side.BUY else resting_id
            expected_sell_id = resting_id if order.side is Side.BUY else order.order_id
            if (
                trade.trade_id != f"{self.instrument_id}-{self._next_trade_number + index}"
                or trade.instrument_id != self.instrument_id
                or trade.buy_order_id != expected_buy_id
                or trade.sell_order_id != expected_sell_id
                or trade.buyer_id != (
                    order.participant_id if order.side is Side.BUY else resting.order.participant_id
                )
                or trade.seller_id != (
                    resting.order.participant_id if order.side is Side.BUY else order.participant_id
                )
                or trade.price_ticks != resting.order.price_ticks
                or trade.quantity <= 0
                or trade.quantity > resting.remaining
                or not self._crosses(order, resting.order)
                or trade.executed_at != max(order.submitted_at, resting.order.submitted_at)
            ):
                raise ValueError("preview no longer matches the current order book")
            if trade.buyer_id == trade.seller_id:
                raise ValueError("self-trading is not permitted")
            matched_ids.add(resting_id)
            remaining -= trade.quantity
            if remaining < 0:
                raise ValueError("preview exceeds incoming order quantity")

        for trade in trades:
            resting_id = trade.sell_order_id if order.side is Side.BUY else trade.buy_order_id
            resting = self._resting[resting_id]
            resting.remaining -= trade.quantity
            if resting.remaining == 0:
                del self._resting[resting_id]
                self._active_count[resting.order.side] -= 1
                self._stale_count[resting.order.side] += 1

        self._seen_order_ids.add(order.order_id)
        self._next_trade_number += len(trades)
        if remaining:
            resting_order = _RestingOrder(order, remaining, self._next_sequence)
            self._next_sequence += 1
            self._resting[order.order_id] = resting_order
            self._active_count[order.side] += 1
            self._push(resting_order)

        self._compact_if_needed(Side.BUY)
        self._compact_if_needed(Side.SELL)
        # Reclaim stale roots only on committed mutations. Repeated read-only
        # previews must not pay for the same invalid best orders.
        opposing_side = Side.SELL if order.side is Side.BUY else Side.BUY
        if trades and self._stale_count[opposing_side]:
            self._best_resting(opposing_side)

    def cancel(self, order_id: str) -> tuple[Order, int]:
        """Remove a live order and return its original order and remaining quantity."""
        try:
            resting = self._resting.pop(order_id)
        except KeyError as exc:
            raise KeyError(f"no live order with id {order_id}") from exc
        self._active_count[resting.order.side] -= 1
        self._stale_count[resting.order.side] += 1
        self._compact_if_needed(resting.order.side)
        if self._stale_count[resting.order.side]:
            self._best_resting(resting.order.side)
        return resting.order, resting.remaining

    def seen_ids(self) -> "set[str]":
        """Every order id this book has accepted, for duplicate detection."""
        return self._seen_order_ids

    def has_seen(self, order_id: str) -> bool:
        return order_id in self._seen_order_ids

    def state_view(self) -> _DefaultBookStateView:
        """Return the durable-state view the checkpoint serializer consumes."""
        return _DefaultBookStateView(self)

    def owner_for(self, order_id: str) -> str | None:
        resting = self._resting.get(order_id)
        return None if resting is None else resting.order.participant_id

    def remaining_for(self, order_id: str) -> int | None:
        resting = self._resting.get(order_id)
        return None if resting is None else resting.remaining

    def _validate_order(self, order: Order) -> None:
        if order.instrument_id != self.instrument_id:
            raise ValueError("order instrument does not match book")
        if order.order_id in self._seen_order_ids:
            raise ValueError(f"duplicate order id: {order.order_id}")

    def _heap(self, side: Side) -> list[tuple[int, int, str]]:
        return self._bids if side is Side.BUY else self._asks

    def _push(self, resting: _RestingOrder) -> None:
        order = resting.order
        price_key = -order.price_ticks if order.side is Side.BUY else order.price_ticks
        heappush(self._heap(order.side), (price_key, resting.sequence, order.order_id))

    def _best_resting(self, side: Side) -> _RestingOrder | None:
        heap = self._heap(side)
        while heap:
            _, sequence, order_id = heap[0]
            resting = self._resting.get(order_id)
            if resting is None or resting.sequence != sequence:
                heappop(heap)
                self._stale_count[side] = max(0, self._stale_count[side] - 1)
                continue
            return resting
        return None

    def _compact_if_needed(self, side: Side) -> None:
        if self._stale_count[side] <= max(64, self._active_count[side]):
            return
        heap = self._heap(side)
        heap[:] = [
            (
                -resting.order.price_ticks
                if side is Side.BUY
                else resting.order.price_ticks,
                resting.sequence,
                resting.order.order_id,
            )
            for resting in self._resting.values()
            if resting.order.side is side
        ]
        heapify(heap)
        self._stale_count[side] = 0

    @staticmethod
    def _crosses(incoming: Order, resting: Order) -> bool:
        if incoming.side is Side.BUY:
            return incoming.price_ticks >= resting.price_ticks
        return incoming.price_ticks <= resting.price_ticks

    def top_price_depth(self, side: Side) -> TopPriceDepth | None:
        """Opt-in aggregate at best live price, retaining the FIFO amount.

        Traverse only best-price heap branches: descendants of a worse
        price cannot have the best price. Skip lazy-cancelled entries.
        """
        best = self._best_resting(side)
        if best is None:
            return None
        heap = self._heap(side)
        key = -best.order.price_ticks if side is Side.BUY else best.order.price_ticks
        total = 0
        pending = [0]
        while pending:
            index = pending.pop()
            if index >= len(heap):
                continue
            price_key, sequence, order_id = heap[index]
            if price_key != key:
                continue
            entry = self._resting.get(order_id)
            if entry is not None and entry.sequence == sequence:
                total += entry.remaining
            pending.extend((2 * index + 1, 2 * index + 2))
        return TopPriceDepth(best.order.price_ticks, best.remaining, total)

    @property
    def best_bid(self) -> tuple[int, int] | None:
        resting = self._best_resting(Side.BUY)
        if resting is None:
            return None
        return resting.order.price_ticks, resting.remaining

    @property
    def best_ask(self) -> tuple[int, int] | None:
        resting = self._best_resting(Side.SELL)
        if resting is None:
            return None
        return resting.order.price_ticks, resting.remaining

    @property
    def open_order_count(self) -> int:
        return len(self._resting)

    @property
    def heap_entry_count(self) -> int:
        return len(self._bids) + len(self._asks)
