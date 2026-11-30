"""Instrument metadata and executable order constraints."""

from dataclasses import dataclass

from marketworld.market.models import Order


@dataclass(frozen=True, slots=True)
class InstrumentSpec:
    instrument_id: str
    name: str
    lot_size: int = 1
    min_price_ticks: int = 1
    max_price_ticks: int = 2_147_483_647
    initial_price_ticks: int | None = None

    def __post_init__(self) -> None:
        if not self.instrument_id or not self.name:
            raise ValueError("instrument id and name must be non-empty")
        if self.lot_size <= 0:
            raise ValueError("lot_size must be positive")
        if self.min_price_ticks <= 0 or self.max_price_ticks < self.min_price_ticks:
            raise ValueError("invalid instrument price band")
        if self.initial_price_ticks is not None and not (
            self.min_price_ticks <= self.initial_price_ticks <= self.max_price_ticks
        ):
            raise ValueError("initial price must be inside the instrument price band")

    def validate_order(self, order: Order) -> None:
        if order.instrument_id != self.instrument_id:
            raise ValueError("order instrument does not match instrument specification")
        if not self.min_price_ticks <= order.price_ticks <= self.max_price_ticks:
            raise ValueError("order price is outside the instrument price band")
        if order.quantity % self.lot_size != 0:
            raise ValueError(f"order quantity must be a multiple of lot size {self.lot_size}")
