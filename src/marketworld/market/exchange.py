"""Transactional in-memory exchange coordinating matching and settlement."""

from copy import deepcopy
from dataclasses import dataclass

from marketworld.market.accounting import AccountState, JournalEntry, PortfolioLedger
from marketworld.market.models import Order, Trade
from marketworld.market.order_book import OrderBook


@dataclass(frozen=True, slots=True)
class Cancellation:
    order: Order
    remaining_quantity: int
    released_cash_minor: int


class Exchange:
    """Single-instrument exchange with staged, all-or-nothing state transitions.

    Each submission operates on candidate copies of the order book and ledger.
    State is published only after matching and every trade settlement succeeds.
    This provides in-process atomicity; durable database transactions arrive later.
    """

    def __init__(self, instrument_id: str, fee_bps: int = 0) -> None:
        self.instrument_id = instrument_id
        self._book = OrderBook(instrument_id)
        self._ledger = PortfolioLedger(fee_bps)

    def register_participant(
        self,
        participant_id: str,
        cash_minor: int = 0,
        positions: dict[str, int] | None = None,
    ) -> None:
        self._ledger.register_account(participant_id, cash_minor, positions)

    def submit_order(self, order: Order) -> list[Trade]:
        if order.instrument_id != self.instrument_id:
            raise ValueError("order instrument does not match exchange")
        candidate_book = deepcopy(self._book)
        candidate_ledger = deepcopy(self._ledger)
        candidate_ledger.reserve_order(order)
        trades = candidate_book.submit(order)
        for trade in trades:
            candidate_ledger.settle_trade(trade)
        self._book = candidate_book
        self._ledger = candidate_ledger
        return trades

    def cancel_order(self, order_id: str) -> Cancellation:
        candidate_book = deepcopy(self._book)
        candidate_ledger = deepcopy(self._ledger)
        order, remaining = candidate_book.cancel(order_id)
        released_cash = candidate_ledger.release_order(order_id)
        self._book = candidate_book
        self._ledger = candidate_ledger
        return Cancellation(order, remaining, released_cash)

    def account(self, participant_id: str) -> AccountState:
        return self._ledger.account(participant_id)

    @property
    def best_bid(self) -> tuple[int, int] | None:
        return self._book.best_bid

    @property
    def best_ask(self) -> tuple[int, int] | None:
        return self._book.best_ask

    @property
    def open_order_count(self) -> int:
        return self._book.open_order_count

    @property
    def journal(self) -> tuple[JournalEntry, ...]:
        return self._ledger.journal

    @property
    def fee_revenue_minor(self) -> int:
        return self._ledger.fee_revenue_minor
