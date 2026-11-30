"""Deterministic price-time-priority continuous limit order book."""
from dataclasses import dataclass
from itertools import count
from marketworld.market.models import Order, Side, Trade

@dataclass(slots=True)
class _RestingOrder:
    order: Order
    remaining: int
    sequence: int

class OrderBook:
    """Single-instrument order book; resting order sets execution price."""
    def __init__(self, instrument_id: str) -> None:
        if not instrument_id:
            raise ValueError("instrument_id must be non-empty")
        self.instrument_id = instrument_id
        self._bids: list[_RestingOrder] = []
        self._asks: list[_RestingOrder] = []
        self._sequence = count()
        self._trade_sequence = count()

    def submit(self, order: Order) -> list[Trade]:
        if order.instrument_id != self.instrument_id:
            raise ValueError("instrument does not match book")
        opposing = self._asks if order.side is Side.BUY else self._bids
        own = self._bids if order.side is Side.BUY else self._asks
        remaining = order.quantity
        trades: list[Trade] = []
        while remaining and opposing:
            resting = self._best(opposing)
            crosses = (order.price_ticks >= resting.order.price_ticks if order.side is Side.BUY
                       else order.price_ticks <= resting.order.price_ticks)
            if not crosses:
                break
            qty = min(remaining, resting.remaining)
            buy = order if order.side is Side.BUY else resting.order
            sell = resting.order if order.side is Side.BUY else order
            n = next(self._trade_sequence)
            trades.append(Trade(
                f"{self.instrument_id}-{n}", self.instrument_id, buy.participant_id,
                sell.participant_id, resting.order.price_ticks, qty, buy.order_id,
                sell.order_id, max(order.submitted_at, resting.order.submitted_at)
            ))
            remaining -= qty
            resting.remaining -= qty
            if resting.remaining == 0:
                opposing.remove(resting)
        if remaining:
            own.append(_RestingOrder(order, remaining, next(self._sequence)))
        return trades

    @staticmethod
    def _best(orders: list[_RestingOrder]) -> _RestingOrder:
        return min(orders, key=lambda x: (
            -x.order.price_ticks if x.order.side is Side.BUY else x.order.price_ticks,
            x.sequence
        ))

    @property
    def best_bid(self) -> tuple[int, int] | None:
        if not self._bids:
            return None
        x = self._best(self._bids)
        return x.order.price_ticks, x.remaining

    @property
    def best_ask(self) -> tuple[int, int] | None:
        if not self._asks:
            return None
        x = self._best(self._asks)
        return x.order.price_ticks, x.remaining

    @property
    def open_order_count(self) -> int:
        return len(self._bids) + len(self._asks)
