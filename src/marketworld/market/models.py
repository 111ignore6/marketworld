"""Integer-denominated market primitives."""

from dataclasses import dataclass
from enum import StrEnum


class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"


@dataclass(frozen=True, slots=True)
class TopPriceDepth:
    """Public price-level view; no order/owner identifiers disclosed."""
    price_ticks: int
    first_fifo_quantity: int
    aggregate_quantity: int


@dataclass(frozen=True, slots=True)
class Order:
    order_id: str
    participant_id: str
    instrument_id: str
    side: Side
    price_ticks: int
    quantity: int
    submitted_at: int

    def __post_init__(self) -> None:
        if not all((self.order_id, self.participant_id, self.instrument_id)):
            raise ValueError("identifiers must be non-empty")
        if self.price_ticks <= 0 or self.quantity <= 0:
            raise ValueError("price and quantity must be positive")
        if self.submitted_at < 0:
            raise ValueError("submitted_at must be non-negative")


@dataclass(frozen=True, slots=True)
class Trade:
    trade_id: str
    instrument_id: str
    buyer_id: str
    seller_id: str
    price_ticks: int
    quantity: int
    buy_order_id: str
    sell_order_id: str
    executed_at: int
