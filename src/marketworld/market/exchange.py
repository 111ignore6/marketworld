"""Multi-instrument market engine with shared participant portfolios."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from threading import RLock
from typing import Any, cast

from marketworld.market.accounting import (
    AccountState,
    JournalEntry,
    OrderReservation,
    PortfolioLedger,
)
from marketworld.market.fee_policy import LEGACY_FEE_POLICY, validate_fee_policy
from marketworld.market.models import Order, Side, TopPriceDepth, Trade
from marketworld.market.order_book import OrderBook


@dataclass(frozen=True, slots=True)
class Cancellation:
    order: Order
    remaining_quantity: int
    released_cash_minor: int


_default_book_factory: Callable[[str, set[str] | None], Any] = OrderBook
_default_ledger_factory: Callable[[int], Any] = PortfolioLedger


def use_compact_backends(enabled: bool) -> None:
    """Select the columnar order book for every Exchange built afterwards.

    A process-wide switch rather than a config field: a recovered run has to be
    rebuilt with the same classes, and adding a field to the config would change
    the config fingerprint and every checkpoint stored with it.

    Both the book and the ledger switch: the checkpoint serializer now asks each of
    them for a view instead of reading private attributes.
    """
    global _default_book_factory, _default_ledger_factory
    if enabled:
        from marketworld.market.compact_book import CompactOrderBook
        from marketworld.market.compact_ledger import CompactLedger

        _default_book_factory = CompactOrderBook
        _default_ledger_factory = CompactLedger
    else:
        _default_book_factory = OrderBook
        _default_ledger_factory = PortfolioLedger


class Exchange:
    """Multi-instrument exchange with shared cash, inventory, and fee ledger.

    Each instrument has its own order book, but all books share one participant
    ledger. Matching is previewed without mutation. The ledger simulates the
    action using copies of only touched accounts and reservations; after
    successful preflight, book and prepared ledger changes commit under one lock.
    The validated settlement is not calculated again.
    The append-only journal is never copied for each participant action.
    """

    def __init__(
        self,
        instrument_ids: str | Iterable[str],
        fee_bps: int = 0,
        *,
        book_factory: Callable[[str, set[str] | None], Any] | None = None,
        ledger_factory: Callable[..., Any] | None = None,
        fee_policy: str = LEGACY_FEE_POLICY,
    ) -> None:
        validate_fee_policy(fee_policy)
        identifiers = (
            (instrument_ids,)
            if isinstance(instrument_ids, str)
            else tuple(instrument_ids)
        )
        if not identifiers or any(not item for item in identifiers):
            raise ValueError("at least one non-empty instrument id is required")
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("instrument ids must be unique")
        self.instrument_ids = identifiers
        # Share one registry across instrument books to avoid duplicate set entries.
        self._seen_order_ids: set[str] = set()
        # The factory exists so a candidate book implementation can be measured
        # through the whole exchange rather than in isolation. It must accept
        # ``(instrument_id, shared_seen_ids)`` and expose the OrderBook surface.
        book_factory = _default_book_factory if book_factory is None else book_factory
        ledger_factory = (
            _default_ledger_factory if ledger_factory is None else ledger_factory
        )
        # The default book uses the shared registry as its only id store. A book
        # that keeps its own (the compact one keeps an id table) is given None so
        # it does not mirror every id into a second structure; cross-book duplicate
        # detection goes through _order_id_seen instead.
        self._shared_order_history = book_factory is OrderBook
        shared_seen = self._seen_order_ids if self._shared_order_history else None
        self._books = {
            instrument_id: book_factory(instrument_id, shared_seen)
            for instrument_id in identifiers
        }
        # Same idea as book_factory: the ledger is swappable so a candidate can
        # be measured through the whole exchange rather than in isolation.
        self._ledger = (
            ledger_factory(fee_bps) if fee_policy == LEGACY_FEE_POLICY
            else ledger_factory(fee_bps, fee_policy=fee_policy)
        )
        self._live_order_instrument: dict[str, str] = {}
        self._lock = RLock()

    @property
    def instrument_id(self) -> str:
        """Compatibility convenience for a single-instrument exchange."""
        if len(self.instrument_ids) != 1:
            raise ValueError("exchange has multiple instruments; use instrument_ids")
        return self.instrument_ids[0]

    def register_participant(
        self,
        participant_id: str,
        cash_minor: int = 0,
        positions: dict[str, int] | None = None,
    ) -> None:
        with self._lock:
            initial_positions = positions or {}
            unknown = set(initial_positions).difference(self._books)
            if unknown:
                raise ValueError(f"positions reference unknown instruments: {sorted(unknown)}")
            self._ledger.register_account(participant_id, cash_minor, initial_positions)

    def submit_order(self, order: Order) -> list[Trade]:
        with self._lock:
            if self._order_id_seen(order.order_id):
                raise ValueError(f"duplicate order id: {order.order_id}")
            book = self._book_for(order.instrument_id)
            planned_trades = book.preview_trades(order)
            plan = self._ledger._prepare_order(order, planned_trades)
            self._ledger._check_prepared(plan)
            book._commit_preview(order, planned_trades)
            self._ledger._commit_prepared(plan)
            for trade in planned_trades:
                for matched_id in (trade.buy_order_id, trade.sell_order_id):
                    if book.remaining_for(matched_id) is None:
                        self._live_order_instrument.pop(matched_id, None)

            if book.remaining_for(order.order_id) is not None:
                self._live_order_instrument[order.order_id] = order.instrument_id
            return list(planned_trades)

    def cancel_order(
        self, order_id: str, *, participant_id: str | None = None
    ) -> Cancellation:
        with self._lock:
            instrument_id = self._live_order_instrument.get(order_id)
            if instrument_id is None:
                raise KeyError(f"no live order with id {order_id}")
            book = self._books[instrument_id]
            if participant_id is not None and book.owner_for(order_id) != participant_id:
                # Use the same error as a missing order; do not disclose another seat's order.
                raise KeyError(f"no live order with id {order_id}")
            self._ledger.validate_release_order(order_id)
            order, remaining = book.cancel(order_id)
            released_cash = self._ledger.release_order(order_id)
            del self._live_order_instrument[order_id]
            return Cancellation(order, remaining, released_cash)

    def account(self, participant_id: str) -> AccountState:
        with self._lock:
            return cast(AccountState, self._ledger.account(participant_id))

    def own_order(self, participant_id: str, order_id: str) -> OrderReservation | None:
        """Read one live reservation, without disclosing another participant's order."""
        with self._lock:
            reservation = self._ledger.reservation(order_id)
            if reservation is None or reservation.participant_id != participant_id:
                return None
            return cast(OrderReservation, reservation)

    def top_price_depth_for(self, instrument_id: str, side: Side) -> TopPriceDepth | None:
        with self._lock:
            return self._book_for(instrument_id).top_price_depth(side)

    def best_bid_for(self, instrument_id: str) -> tuple[int, int] | None:
        with self._lock:
            return self._book_for(instrument_id).best_bid

    def best_ask_for(self, instrument_id: str) -> tuple[int, int] | None:
        with self._lock:
            return self._book_for(instrument_id).best_ask

    def open_order_count_for(self, instrument_id: str) -> int:
        with self._lock:
            return self._book_for(instrument_id).open_order_count

    @property
    def best_bid(self) -> tuple[int, int] | None:
        return self.best_bid_for(self.instrument_id)

    @property
    def best_ask(self) -> tuple[int, int] | None:
        return self.best_ask_for(self.instrument_id)

    @property
    def open_order_count(self) -> int:
        with self._lock:
            return sum(book.open_order_count for book in self._books.values())

    @property
    def journal(self) -> tuple[JournalEntry, ...]:
        with self._lock:
            return cast(tuple[JournalEntry, ...], self._ledger.journal)

    @property
    def fee_revenue_minor(self) -> int:
        with self._lock:
            return cast(int, self._ledger.fee_revenue_minor)

    def _order_id_seen(self, order_id: str) -> bool:
        """Whether any book already accepted this id.

        A book that keeps its own registry (the compact one keeps its id table)
        does not have to mirror every id into a second exchange-wide set; asking
        the books costs one lookup per instrument.
        """
        # Closed pre-checkpoint IDs have no instrument in the durable format.
        if self._shared_order_history:
            # Every reference OrderBook uses exactly this set (also after
            # restore). An absent lookup needs no per-instrument recheck.
            return order_id in self._seen_order_ids
        return order_id in self._seen_order_ids or any(
            book.has_seen(order_id) for book in self._books.values()
        )

    def _restore_id_history(self, accepted: set[str]) -> bool:
        """Consume the audited prefix only if it covers every checkpoint ID."""
        if not self._seen_order_ids.issubset(accepted):
            return False
        for book in self._books.values():
            ids = book.seen_ids()
            if ids is self._seen_order_ids:
                continue
            for order_id in ids:
                if order_id not in accepted:
                    return False
                accepted.remove(order_id)
        # Reference books share this set. Compact books already own live IDs.
        self._seen_order_ids.clear()
        self._seen_order_ids.update(accepted)
        return True

    def _sorted_seen_ids(self) -> list[str]:
        """Read the shared registry once or merge disjoint per-book histories."""
        if self._shared_order_history:
            return sorted(self._seen_order_ids)
        books = tuple(self._books.values())
        if all(book.seen_ids() is self._seen_order_ids for book in books):
            return sorted(self._seen_order_ids)
        # submit_order rejects duplicate IDs across instruments before insertion.
        histories = [self._seen_order_ids, *(book.seen_ids() for book in books)]
        return sorted(order_id for history in histories for order_id in history)

    def _book_for(self, instrument_id: str) -> OrderBook:
        try:
            return cast(OrderBook, self._books[instrument_id])
        except KeyError as exc:
            raise ValueError(f"unknown instrument: {instrument_id}") from exc
