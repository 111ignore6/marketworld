"""Transactional in-memory exchange coordinating matching and settlement."""

from dataclasses import dataclass
from threading import RLock

from marketworld.market.accounting import AccountState, JournalEntry, PortfolioLedger
from marketworld.market.models import Order, Trade
from marketworld.market.order_book import OrderBook


@dataclass(frozen=True, slots=True)
class Cancellation:
    order: Order
    remaining_quantity: int
    released_cash_minor: int


class Exchange:
    """Single-instrument exchange with preflighted, lock-protected state changes.

    Matching is previewed without mutation. The ledger simulates the action using
    copies of only touched accounts and reservations; after successful preflight,
    the real book and ledger are committed under one exchange lock. The journal
    is append-only and is never copied for each participant action.
    """

    def __init__(self, instrument_id: str, fee_bps: int = 0) -> None:
        self.instrument_id = instrument_id
        self._book = OrderBook(instrument_id)
        self._ledger = PortfolioLedger(fee_bps)
        self._lock = RLock()

    def register_participant(
        self,
        participant_id: str,
        cash_minor: int = 0,
        positions: dict[str, int] | None = None,
    ) -> None:
        with self._lock:
            self._ledger.register_account(participant_id, cash_minor, positions)

    def submit_order(self, order: Order) -> list[Trade]:
        with self._lock:
            if order.instrument_id != self.instrument_id:
                raise ValueError("order instrument does not match exchange")
            planned_trades = self._book.preview_trades(order)
            self._ledger.validate_order_and_trades(order, planned_trades)

            # Both operations are now prevalidated against the same locked state.
            self._ledger.reserve_order(order)
            actual_trades = self._book.submit(order)
            if tuple(actual_trades) != planned_trades:
                raise RuntimeError("order-book preview diverged from committed matching")
            for trade in actual_trades:
                self._ledger.settle_trade(trade)
            return actual_trades

    def cancel_order(self, order_id: str) -> Cancellation:
        with self._lock:
            self._ledger.validate_release_order(order_id)
            order, remaining = self._book.cancel(order_id)
            released_cash = self._ledger.release_order(order_id)
            return Cancellation(order, remaining, released_cash)

    def account(self, participant_id: str) -> AccountState:
        with self._lock:
            return self._ledger.account(participant_id)

    @property
    def best_bid(self) -> tuple[int, int] | None:
        with self._lock:
            return self._book.best_bid

    @property
    def best_ask(self) -> tuple[int, int] | None:
        with self._lock:
            return self._book.best_ask

    @property
    def open_order_count(self) -> int:
        with self._lock:
            return self._book.open_order_count

    @property
    def journal(self) -> tuple[JournalEntry, ...]:
        with self._lock:
            return self._ledger.journal

    @property
    def fee_revenue_minor(self) -> int:
        with self._lock:
            return self._ledger.fee_revenue_minor
