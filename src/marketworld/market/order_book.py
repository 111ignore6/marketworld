"""Deterministic price-time-priority continuous limit order book."""

from dataclasses import dataclass
from heapq import heappop, heappush
from itertools import count

from marketworld.market.models import Order, Side, Trade


@dataclass(slots=True)
class _RestingOrder:
    order: Order
    remaining: int
    sequence: int


class OrderBook:
    """Single-instrument order book with lazy heap deletion and price-time priority."""

    def __init__(self, instrument_id: str) -> None:
        if not instrument_id:
            raise ValueError("instrument_id must be non-empty")
        self.instrument_id = instrument_id
        self._bids: list[tuple[int, int, str]] = []
        self._asks: list[tuple[int, int, str]] = []
        self._resting: dict[str, _RestingOrder] = {}
        self._seen_order_ids: set[str] = set()
        self._sequence = count()
        self._trade_sequence = count()

    def submit(self, order: Order) -> list[Trade]:
        if order.instrument_id != self.instrument_id:
            raise ValueError("order instrument does not match book")
        if order.order_id in self._seen_order_ids:
            raise ValueError(f"duplicate order id: {order.order_id}")
        self._reject_self_cross(order)

        self._seen_order_ids.add(order.order_id)
        opposing_side = Side.SELL if order.side is Side.BUY else Side.BUY
        remaining = order.quantity
        trades: list[Trade] = []

        while remaining:
            resting = self._best_resting(opposing_side)
            if resting is None or not self._crosses(order, resting.order):
                break
            self._pop_best(opposing_side)
            quantity = min(remaining, resting.remaining)
            buy = order if order.side is Side.BUY else resting.order
            sell = resting.order if order.side is Side.BUY else order
            trade_number = next(self._trade_sequence)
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
            resting.remaining -= quantity
            if resting.remaining:
                self._push(resting)
            else:
                del self._resting[resting.order.order_id]

        if remaining:
            resting_order = _RestingOrder(order, remaining, next(self._sequence))
            self._resting[order.order_id] = resting_order
            self._push(resting_order)
        return trades

    def cancel(self, order_id: str) -> tuple[Order, int]:
        """Remove a live order and return its original order and remaining quantity."""
        try:
            resting = self._resting.pop(order_id)
        except KeyError as exc:
            raise KeyError(f"no live order with id {order_id}") from exc
        return resting.order, resting.remaining

    def remaining_for(self, order_id: str) -> int | None:
        resting = self._resting.get(order_id)
        return None if resting is None else resting.remaining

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
                continue
            return resting
        return None

    def _pop_best(self, side: Side) -> _RestingOrder | None:
        resting = self._best_resting(side)
        if resting is not None:
            heappop(self._heap(side))
        return resting

    @staticmethod
    def _crosses(incoming: Order, resting: Order) -> bool:
        if incoming.side is Side.BUY:
            return incoming.price_ticks >= resting.price_ticks
        return incoming.price_ticks <= resting.price_ticks

    def _reject_self_cross(self, incoming: Order) -> None:
        for resting in self._resting.values():
            if (
                resting.order.participant_id == incoming.participant_id
                and resting.order.side is not incoming.side
                and self._crosses(incoming, resting.order)
            ):
                raise ValueError("self-trading is not permitted")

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
