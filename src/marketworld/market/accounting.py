"""Integer accounting, order reservations, and balanced journal entries."""

from __future__ import annotations

from array import array
from collections.abc import Iterator
from dataclasses import dataclass, field

from marketworld.market.fee_policy import (
    ACCOUNT_CARRY_FEE_POLICY,
    LEGACY_FEE_POLICY,
    account_carry_charge,
    unit_lot_buy_reserve,
    validate_fee_policy,
)
from marketworld.market.journal_digest import JournalDigest
from marketworld.market.models import Order, Side, Trade


class LedgerError(ValueError):
    """Base class for rejected ledger operations."""


class InsufficientFundsError(LedgerError):
    """An order requires more available cash than the account owns."""


class InsufficientPositionError(LedgerError):
    """An order requires more available inventory than the account owns."""


class LedgerInvariantError(RuntimeError):
    """An operation would violate a ledger invariant."""


@dataclass(slots=True)
class AccountState:
    account_id: str
    cash_minor: int = 0
    positions: dict[str, int] = field(default_factory=dict)
    reserved_cash_minor: int = 0
    reserved_positions: dict[str, int] = field(default_factory=dict)

    fee_remainder: int = 0

    def detached_copy(self) -> AccountState:
        """Copy mutable balance maps; scalar account fields are immutable."""
        return AccountState(
            self.account_id, self.cash_minor, self.positions.copy(),
            self.reserved_cash_minor, self.reserved_positions.copy(), self.fee_remainder,
        )

    @property
    def available_cash_minor(self) -> int:
        return self.cash_minor - self.reserved_cash_minor

    def available_position(self, instrument_id: str) -> int:
        return self.positions.get(instrument_id, 0) - self.reserved_positions.get(
            instrument_id, 0
        )


@dataclass(frozen=True, slots=True)
class JournalPosting:
    account_id: str
    asset: str
    delta: int


@dataclass(frozen=True, slots=True)
class JournalEntry:
    entry_id: str
    reason: str
    reference_id: str
    postings: tuple[JournalPosting, ...]


@dataclass(slots=True)
class OrderReservation:
    order_id: str
    participant_id: str
    side: Side
    instrument_id: str
    limit_price_ticks: int
    remaining_quantity: int
    cash_reserved_minor: int

    def detached_copy(self) -> OrderReservation:
        """All reservation fields are immutable scalar values."""
        return OrderReservation(
            self.order_id, self.participant_id, self.side, self.instrument_id,
            self.limit_price_ticks, self.remaining_quantity, self.cash_reserved_minor,
        )


class _CompactJournal:
    """Columnar append-only journal storage with lazy public record materialization.

    Account and asset names are dictionary-encoded once. Posting indexes and
    signed deltas live in compact numeric arrays instead of one Python object
    per posting. Iteration preserves the existing JournalEntry interface.
    """

    __slots__ = (
        "_reasons",
        "_reference_ids",
        "_account_ids",
        "_account_indexes",
        "_asset_ids",
        "_asset_indexes",
        "_posting_offsets",
        "_posting_accounts",
        "_posting_assets",
        "_posting_deltas",
        "_overflow_deltas",
        "_digest",
    )

    def __init__(self) -> None:
        self._reasons: list[str] = []
        self._reference_ids: list[str] = []
        self._account_ids: list[str] = []
        self._account_indexes: dict[str, int] = {}
        self._asset_ids: list[str] = []
        self._asset_indexes: dict[str, int] = {}
        self._posting_offsets = array("Q", [0])
        self._posting_accounts = array("I")
        self._posting_assets = array("I")
        self._posting_deltas = array("q")
        self._overflow_deltas: dict[int, int] = {}
        self._digest: JournalDigest | None = None

    @staticmethod
    def _intern(value: str, values: list[str], indexes: dict[str, int]) -> int:
        index = indexes.get(value)
        if index is None:
            index = len(values)
            indexes[value] = index
            values.append(value)
        return index

    def append(self, entry: JournalEntry) -> None:
        expected_id = f"J{len(self) + 1:012d}"
        if entry.entry_id != expected_id:
            raise LedgerInvariantError("journal entry sequence is not contiguous")
        self._reasons.append(entry.reason)
        self._reference_ids.append(entry.reference_id)
        for posting in entry.postings:
            self._posting_accounts.append(
                self._intern(
                    posting.account_id, self._account_ids, self._account_indexes
                )
            )
            self._posting_assets.append(
                self._intern(posting.asset, self._asset_ids, self._asset_indexes)
            )
            if -(1 << 63) <= posting.delta <= (1 << 63) - 1:
                self._posting_deltas.append(posting.delta)
            else:
                position = len(self._posting_deltas)
                self._posting_deltas.append(0)
                self._overflow_deltas[position] = posting.delta
        self._posting_offsets.append(len(self._posting_deltas))

    def __len__(self) -> int:
        return len(self._reasons)

    def __iter__(self) -> Iterator[JournalEntry]:
        yield from self._iter_from(0)

    def _iter_from(self, first: int) -> Iterator[JournalEntry]:
        for index in range(first, len(self)):
            reason = self._reasons[index]
            start = self._posting_offsets[index]
            end = self._posting_offsets[index + 1]
            postings = tuple(
                JournalPosting(
                    self._account_ids[self._posting_accounts[position]],
                    self._asset_ids[self._posting_assets[position]],
                    self._overflow_deltas.get(
                        position, self._posting_deltas[position]
                    ),
                )
                for position in range(start, end)
            )
            yield JournalEntry(
                f"J{index + 1:012d}", reason, self._reference_ids[index], postings
            )


    def fingerprint(self) -> str:
        """Extend a private hash prefix over newly appended immutable entries only.

        The owning ledger serializes append/export. Failed digest computation
        leaves the previous prefix intact. Closing the canonical JSON array
        for a checkpoint never finalizes the cached appendable hash state.
        """
        if self._digest is None or self._digest.count != len(self):
            candidate = self._digest.copy() if self._digest is not None else JournalDigest()
            for entry in self._iter_from(candidate.count):
                candidate.append(entry)
            self._digest = candidate
        return self._digest.hexdigest()

    def _adopt_verified_digest(self, digest: JournalDigest) -> None:
        """Internal restore path only, after reconstructing and verifying every entry."""
        if digest.count != len(self):
            raise LedgerInvariantError("verified journal digest count differs")
        self._digest = digest.copy()


@dataclass(slots=True)
class _PreparedOrder:
    """Private, single-use plan tied to one ledger mutation epoch."""

    owner: PortfolioLedger
    epoch: int
    accounts: dict[str, AccountState]
    reservation_ids: set[str]
    reservations: dict[str, OrderReservation]
    entries: list[JournalEntry]


class PortfolioLedger:
    """In-memory authoritative ledger; persistence is added in a later milestone.

    Settled cash and inventory movements are represented by balanced journal
    postings. Reservations are memorandum balances and do not change settled
    cash or inventory.
    """

    def __init__(self, fee_bps: int = 0, *, fee_policy: str = LEGACY_FEE_POLICY) -> None:
        validate_fee_policy(fee_policy)
        if fee_policy == ACCOUNT_CARRY_FEE_POLICY and type(fee_bps) is not int:
            raise ValueError("research fee rate must be an integer")
        if not 0 <= fee_bps <= 10_000:
            raise ValueError("fee_bps must be between 0 and 10000")
        self.fee_bps = fee_bps
        self.fee_policy = fee_policy
        self._accounts: dict[str, AccountState] = {
            "SYSTEM:ISSUANCE": AccountState("SYSTEM:ISSUANCE"),
            "SYSTEM:FEES": AccountState("SYSTEM:FEES"),
        }
        self._reservations: dict[str, OrderReservation] = {}
        self._journal = _CompactJournal()
        self._entry_sequence = 0
        self._mutation_epoch = 0
        self._staged_entries: list[JournalEntry] | None = None

    def register_account(
        self,
        account_id: str,
        cash_minor: int = 0,
        positions: dict[str, int] | None = None,
    ) -> None:
        if not account_id or account_id.startswith("SYSTEM:"):
            raise ValueError("participant account id is invalid")
        if account_id in self._accounts:
            raise ValueError(f"account already exists: {account_id}")
        if cash_minor < 0:
            raise ValueError("initial cash must be non-negative")
        initial_positions = dict(positions or {})
        if any(not key or value < 0 for key, value in initial_positions.items()):
            raise ValueError(
                "initial positions must have non-empty ids and non-negative quantities"
            )

        account = AccountState(account_id, cash_minor, initial_positions)
        issuance = self._accounts["SYSTEM:ISSUANCE"]
        postings: list[JournalPosting] = []
        if cash_minor:
            postings.extend(
                [
                    JournalPosting(account_id, "CASH", cash_minor),
                    JournalPosting("SYSTEM:ISSUANCE", "CASH", -cash_minor),
                ]
            )
        for instrument_id, quantity in sorted(initial_positions.items()):
            if quantity:
                asset = f"POSITION:{instrument_id}"
                postings.extend(
                    [
                        JournalPosting(account_id, asset, quantity),
                        JournalPosting("SYSTEM:ISSUANCE", asset, -quantity),
                    ]
                )
        self._validate_balanced(postings)
        self._accounts[account_id] = account
        issuance.cash_minor -= cash_minor
        for instrument_id, quantity in initial_positions.items():
            issuance.positions[instrument_id] = (
                issuance.positions.get(instrument_id, 0) - quantity
            )
        if postings:
            self._append_entry("account_opening", account_id, postings)
        self._mutation_epoch += 1

    def account(self, account_id: str) -> AccountState:
        try:
            return self._accounts[account_id].detached_copy()
        except KeyError as exc:
            raise LedgerError(f"unknown account: {account_id}") from exc

    def reserve_order(self, order: Order) -> None:
        if order.order_id in self._reservations:
            raise LedgerError(f"order already has a reservation: {order.order_id}")
        account = self._participant_account(order.participant_id)
        if order.side is Side.BUY:
            notional = order.price_ticks * order.quantity
            reserve_amount = (
                unit_lot_buy_reserve(order.price_ticks, order.quantity, self.fee_bps)
                if self.fee_policy == ACCOUNT_CARRY_FEE_POLICY else notional + self.fee_for(notional)
            )
            if account.available_cash_minor < reserve_amount:
                raise InsufficientFundsError(
                    f"order requires {reserve_amount} minor units; "
                    f"available {account.available_cash_minor}"
                )
            account.reserved_cash_minor += reserve_amount
        else:
            available = account.available_position(order.instrument_id)
            if available < order.quantity:
                raise InsufficientPositionError(
                    f"order requires {order.quantity} units; available {available}"
                )
            account.reserved_positions[order.instrument_id] = (
                account.reserved_positions.get(order.instrument_id, 0) + order.quantity
            )
            reserve_amount = 0
        self._reservations[order.order_id] = OrderReservation(
            order_id=order.order_id,
            participant_id=order.participant_id,
            side=order.side,
            instrument_id=order.instrument_id,
            limit_price_ticks=order.price_ticks,
            remaining_quantity=order.quantity,
            cash_reserved_minor=reserve_amount,
        )
        self._mutation_epoch += 1

    def validate_order_and_trades(self, order: Order, trades: tuple[Trade, ...]) -> None:
        """Preflight one order and all resulting fills using only touched state.

        The candidate ledger contains only accounts and reservations involved in
        this action, not the full journal or every participant in the experiment.
        """
        self._prepare_order(order, trades)

    def _prepare_order(self, order: Order, trades: tuple[Trade, ...]) -> _PreparedOrder:
        """Calculate a detached post-state and validated journal entries once."""
        account_ids = {order.participant_id}
        reservation_ids = {order.order_id}
        for trade in trades:
            account_ids.update((trade.buyer_id, trade.seller_id))
            reservation_ids.update((trade.buy_order_id, trade.sell_order_id))
        try:
            candidate_accounts = {
                account_id: self._accounts[account_id].detached_copy()
                for account_id in account_ids
            }
            candidate_reservations = {
                order_id: self._reservations[order_id].detached_copy()
                for order_id in reservation_ids
                if order_id in self._reservations
            }
        except KeyError as exc:
            raise LedgerInvariantError(f"preflight found missing state: {exc}") from exc
        candidate = PortfolioLedger(self.fee_bps, fee_policy=self.fee_policy)
        candidate._accounts = candidate_accounts
        candidate._accounts["SYSTEM:FEES"] = self._accounts["SYSTEM:FEES"].detached_copy()
        candidate._reservations = candidate_reservations
        candidate._entry_sequence = self._entry_sequence
        entries: list[JournalEntry] = []
        candidate._staged_entries = entries
        candidate.reserve_order(order)
        for trade in trades:
            candidate.settle_trade(trade)
        return _PreparedOrder(
            self, self._mutation_epoch, candidate_accounts, reservation_ids,
            candidate_reservations, entries,
        )

    def _check_prepared(self, plan: _PreparedOrder) -> None:
        if plan.owner is not self or plan.epoch != self._mutation_epoch:
            raise LedgerInvariantError("stale or foreign prepared order")

    def _commit_prepared(self, plan: _PreparedOrder) -> None:
        """Apply a private plan under the owning exchange lock, without recalculation.

        The book validates its preview before calling this method. Unexpected
        internal failures are not ordinary rejections; the run must fail closed.
        """
        self._check_prepared(plan)
        for entry in plan.entries:
            self._journal.append(entry)
            self._entry_sequence += 1
        self._accounts.update(plan.accounts)
        for order_id in plan.reservation_ids:
            if order_id in plan.reservations:
                self._reservations[order_id] = plan.reservations[order_id]
            else:
                self._reservations.pop(order_id, None)
        self._mutation_epoch += 1

    def validate_release_order(self, order_id: str) -> None:
        reservation = self._reservations.get(order_id)
        if reservation is None:
            raise LedgerError(f"no reservation for order {order_id}")
        account = self._participant_account(reservation.participant_id)
        if reservation.side is Side.BUY:
            if account.reserved_cash_minor < reservation.cash_reserved_minor:
                raise LedgerInvariantError("account cash reservation underflow")
        elif (
            account.reserved_positions.get(reservation.instrument_id, 0)
            < reservation.remaining_quantity
        ):
            raise LedgerInvariantError("reserved inventory underflow")

    def release_order(self, order_id: str) -> int:
        """Release an unfilled order's remaining reservation; return released cash."""
        self.validate_release_order(order_id)
        reservation = self._reservations.pop(order_id)
        account = self._participant_account(reservation.participant_id)
        released_cash = reservation.cash_reserved_minor
        if reservation.side is Side.BUY:
            account.reserved_cash_minor -= released_cash
        else:
            current = account.reserved_positions[reservation.instrument_id]
            new_value = current - reservation.remaining_quantity
            if new_value:
                account.reserved_positions[reservation.instrument_id] = new_value
            else:
                account.reserved_positions.pop(reservation.instrument_id, None)
        self._mutation_epoch += 1
        return released_cash

    def settle_trade(self, trade: Trade) -> None:
        """Settle both legs, fees, reservations, and balanced journal postings."""
        if trade.quantity <= 0 or trade.price_ticks <= 0:
            raise LedgerInvariantError("trade price and quantity must be positive")
        if trade.buyer_id == trade.seller_id:
            raise LedgerInvariantError("self-trading is not permitted")

        buyer_reservation = self._reservation_for(
            trade.buy_order_id, trade.buyer_id, Side.BUY, trade.instrument_id
        )
        seller_reservation = self._reservation_for(
            trade.sell_order_id, trade.seller_id, Side.SELL, trade.instrument_id
        )
        if (
            buyer_reservation.remaining_quantity < trade.quantity
            or seller_reservation.remaining_quantity < trade.quantity
        ):
            raise LedgerInvariantError("trade exceeds an order's remaining reservation")

        buyer = self._participant_account(trade.buyer_id)
        seller = self._participant_account(trade.seller_id)
        fee_account = self._accounts["SYSTEM:FEES"]
        notional = trade.price_ticks * trade.quantity
        buyer_rem = buyer.fee_remainder
        seller_rem = seller.fee_remainder
        if self.fee_policy == ACCOUNT_CARRY_FEE_POLICY:
            buyer_fee, buyer_rem = account_carry_charge(notional, self.fee_bps, buyer_rem)
            seller_fee, seller_rem = account_carry_charge(notional, self.fee_bps, seller_rem)
        else:
            buyer_fee = self.fee_for(notional)
            seller_fee = self.fee_for(notional)
        buyer_debit = notional + buyer_fee
        seller_credit = notional - seller_fee
        if self.fee_policy == ACCOUNT_CARRY_FEE_POLICY:
            buyer_reserve_release = unit_lot_buy_reserve(
                buyer_reservation.limit_price_ticks, trade.quantity, self.fee_bps
            )
            if buyer_debit > buyer_reserve_release:
                raise LedgerInvariantError("carry fee exceeds unit-lot reservation")
        else:
            buyer_reserve_release = (
                buyer_reservation.limit_price_ticks * trade.quantity
                + self.fee_for(buyer_reservation.limit_price_ticks * trade.quantity)
            )
        if buyer_reservation.cash_reserved_minor < buyer_reserve_release:
            raise LedgerInvariantError("buyer cash reservation underflow")
        if buyer.reserved_cash_minor < buyer_reserve_release:
            raise LedgerInvariantError("account cash reservation underflow")
        if buyer.cash_minor < buyer_debit:
            raise LedgerInvariantError("buyer settled cash would become negative")
        if seller.positions.get(trade.instrument_id, 0) < trade.quantity:
            raise LedgerInvariantError("seller inventory would become negative")
        seller_reserved = seller.reserved_positions.get(trade.instrument_id, 0)
        if seller_reserved < trade.quantity:
            raise LedgerInvariantError("seller inventory reservation underflow")

        postings = [
            JournalPosting(buyer.account_id, "CASH", -buyer_debit),
            JournalPosting(seller.account_id, "CASH", seller_credit),
            JournalPosting("SYSTEM:FEES", "CASH", buyer_fee + seller_fee),
            JournalPosting(
                buyer.account_id, f"POSITION:{trade.instrument_id}", trade.quantity
            ),
            JournalPosting(
                seller.account_id, f"POSITION:{trade.instrument_id}", -trade.quantity
            ),
        ]
        self._validate_balanced(postings)

        buyer.fee_remainder = buyer_rem
        seller.fee_remainder = seller_rem
        buyer.cash_minor -= buyer_debit
        seller.cash_minor += seller_credit
        fee_account.cash_minor += buyer_fee + seller_fee
        buyer.positions[trade.instrument_id] = (
            buyer.positions.get(trade.instrument_id, 0) + trade.quantity
        )
        seller.positions[trade.instrument_id] -= trade.quantity

        buyer.reserved_cash_minor -= buyer_reserve_release
        buyer_reservation.cash_reserved_minor -= buyer_reserve_release
        buyer_reservation.remaining_quantity -= trade.quantity
        seller.reserved_positions[trade.instrument_id] -= trade.quantity
        seller_reservation.remaining_quantity -= trade.quantity

        if buyer_reservation.remaining_quantity == 0:
            surplus = buyer_reservation.cash_reserved_minor
            buyer.reserved_cash_minor -= surplus
            buyer_reservation.cash_reserved_minor = 0
            del self._reservations[buyer_reservation.order_id]
        if seller_reservation.remaining_quantity == 0:
            if seller.reserved_positions[trade.instrument_id] == 0:
                seller.reserved_positions.pop(trade.instrument_id, None)
            del self._reservations[seller_reservation.order_id]

        self._append_entry("trade_settlement", trade.trade_id, postings)
        self._mutation_epoch += 1

    def fee_for(self, notional_minor: int) -> int:
        if self.fee_policy == ACCOUNT_CARRY_FEE_POLICY:
            raise ValueError("account-carry fee requires an explicit account remainder")
        if notional_minor < 0:
            raise ValueError("notional must be non-negative")
        return (notional_minor * self.fee_bps) // 10_000

    @property
    def journal(self) -> tuple[JournalEntry, ...]:
        return tuple(self._journal)

    @property
    def fee_revenue_minor(self) -> int:
        return self._accounts["SYSTEM:FEES"].cash_minor

    def iter_reservations(self) -> Iterator[OrderReservation]:
        return iter(self.reservations_view())

    def reservations_view(self) -> list[OrderReservation]:
        """Reservations in order-id order, for the checkpoint serializer."""
        return sorted(self._reservations.values(), key=lambda item: item.order_id)

    def reservation(self, order_id: str) -> OrderReservation | None:
        reservation = self._reservations.get(order_id)
        return None if reservation is None else reservation.detached_copy()

    def _participant_account(self, account_id: str) -> AccountState:
        if account_id.startswith("SYSTEM:"):
            raise LedgerError("system accounts cannot submit participant orders")
        try:
            return self._accounts[account_id]
        except KeyError as exc:
            raise LedgerError(f"unknown account: {account_id}") from exc

    def _reservation_for(
        self, order_id: str, participant_id: str, side: Side, instrument_id: str
    ) -> OrderReservation:
        try:
            reservation = self._reservations[order_id]
        except KeyError as exc:
            raise LedgerInvariantError(f"missing reservation for order {order_id}") from exc
        if (
            reservation.participant_id != participant_id
            or reservation.side is not side
            or reservation.instrument_id != instrument_id
        ):
            raise LedgerInvariantError("trade does not match its order reservation")
        return reservation

    @staticmethod
    def _validate_balanced(postings: list[JournalPosting]) -> None:
        totals: dict[str, int] = {}
        for posting in postings:
            totals[posting.asset] = totals.get(posting.asset, 0) + posting.delta
        if any(total != 0 for total in totals.values()):
            raise LedgerInvariantError(f"unbalanced journal postings: {totals}")

    def _append_entry(
        self, reason: str, reference_id: str, postings: list[JournalPosting]
    ) -> None:
        self._validate_balanced(postings)
        self._entry_sequence += 1
        entry = JournalEntry(
            entry_id=f"J{self._entry_sequence:012d}",
            reason=reason,
            reference_id=reference_id,
            postings=tuple(postings),
        )
        if self._staged_entries is not None:
            self._staged_entries.append(entry)
        else:
            self._journal.append(entry)
