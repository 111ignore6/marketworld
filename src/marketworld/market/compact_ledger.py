"""Columnar ledger candidate with reference-equivalent reservation semantics.

The reference :class:`marketworld.market.accounting.PortfolioLedger` stores one
:class:`OrderReservation` per live order in a ``dict`` keyed by order id: one
Python object, one string key, one dict entry, and one Python integer per
monetary field.  At 20,000 resting orders with 17-character ids that structure
alone retains about 231 B per order, more than the compact order book costs.

This module keeps the same reservation state in parallel ``array`` columns
indexed by a permanent integer slot:

``_prices``                signed 64-bit limit price
``_remaining``             signed 64-bit unfilled quantity
``_cash``                  signed 64-bit reserved cash
``_sides``                 one byte side code
``_participant_indexes``   32-bit index into the participant dictionary
``_instrument_indexes``    32-bit index into the instrument dictionary
``_alive``                 one byte liveness flag

An order id maps to its slot through an open-addressing table over one
``array("q")`` column; the slot-to-id strings live in one list, so a probe costs
no per-order dictionary entry.  Columns are never compacted, so a slot index is
stable for the whole life of its order; cancelled or filled slots go on a free
list and are reused, which keeps the columns at peak live occupancy instead of
cumulative submissions.  Values that do not fit signed 64 bits are diverted to
per-slot overflow dictionaries, so arbitrary-precision reservation amounts keep
their exact value (the reference ledger accepts any Python integer).

Semantic parity is enforced by construction rather than by a second copy of the
validation rules: :meth:`_prepare_order` copies only the touched accounts and
reservations into a temporary :class:`PortfolioLedger`, exactly as the
reference's own preflight does, and lets it run ``reserve_order`` and
``settle_trade``.  Only the storage that survives a commit is columnar.  The
append-only journal is already columnar in the reference implementation and is
reused unchanged.

The public surface mirrors what ``Exchange`` uses (plus ``reservation`` for
``Exchange.own_order``): ``register_account``, ``_prepare_order``,
``_check_prepared``, ``_commit_prepared``, ``validate_release_order``,
``release_order``, ``reservation``, ``own_order``, ``account``, ``journal`` and
``fee_revenue_minor``.
"""

from __future__ import annotations

from array import array
from collections.abc import Iterator
from dataclasses import dataclass

from marketworld.market.accounting import (
    AccountState,
    JournalEntry,
    JournalPosting,
    LedgerError,
    LedgerInvariantError,
    OrderReservation,
    PortfolioLedger,
    _CompactJournal,
)
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY, LEGACY_FEE_POLICY, validate_fee_policy
from marketworld.market.models import Order, Side, Trade

_EMPTY_SLOT = -1
_INITIAL_TABLE_CAPACITY = 64
_TABLE_LOAD_NUMERATOR = 2
_TABLE_LOAD_DENOMINATOR = 3
_INT64_MIN = -(1 << 63)
_INT64_MAX = (1 << 63) - 1
_BUY = 0
_SELL = 1


@dataclass(slots=True)
class _PreparedOrder:
    """Private, single-use plan tied to one ledger mutation epoch."""

    owner: CompactLedger
    epoch: int
    accounts: dict[str, AccountState]
    reservation_ids: set[str]
    reservations: dict[str, OrderReservation]
    entries: list[JournalEntry]


class CompactLedger:
    """In-memory ledger with columnar reservation storage.

    Reservation semantics are the reference ledger's: settled cash and inventory
    move only through balanced journal postings, reservations are memorandum
    balances, and preflight copies only the accounts and reservations an action
    touches.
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
        self._journal = _CompactJournal()
        self._entry_sequence = 0
        self._mutation_epoch = 0

        # Reservation columns, indexed by a stable slot number.
        self._prices = array("q")
        self._remaining = array("q")
        self._cash = array("q")
        self._sides = bytearray()
        self._participant_indexes = array("I")
        self._instrument_indexes = array("I")
        self._alive = bytearray()
        # Out-of-int64 values, keyed by slot.  Empty in ordinary workloads.
        self._price_overflow: dict[int, int] = {}
        self._remaining_overflow: dict[int, int] = {}
        self._cash_overflow: dict[int, int] = {}

        # slot -> exact order id (needed to compare probe keys), freed slots.
        self._order_ids: list[str | None] = []
        self._free_slots = array("q")
        self._live = 0

        # id -> slot open-addressing table; -1 marks an empty position.
        self._table = array("q", [_EMPTY_SLOT]) * _INITIAL_TABLE_CAPACITY

        # String interning for the two foreign-key columns.
        self._participant_ids: list[str] = []
        self._participant_lookup: dict[str, int] = {}
        self._instrument_ids: list[str] = []
        self._instrument_lookup: dict[str, int] = {}

    # ------------------------------------------------------------------
    # Public reference-compatible surface
    # ------------------------------------------------------------------

    def register_account(
        self,
        account_id: str,
        cash_minor: int = 0,
        positions: dict[str, int] | None = None,
    ) -> None:
        """Create a participant account and post its opening balances."""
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
        PortfolioLedger._validate_balanced(postings)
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

    def iter_reservations(self) -> Iterator[OrderReservation]:
        """Sort references only, then materialize one reservation at a time."""
        for order_id in sorted(key for key in self._order_ids if key is not None):
            slot = self._slot_of(order_id)
            if slot is None:
                raise RuntimeError("reservation index does not cover a live slot")
            yield self._materialize(slot)

    def reservations_view(self) -> list[OrderReservation]:
        return list(self.iter_reservations())

    def reservation(self, order_id: str) -> OrderReservation | None:
        slot = self._slot_of(order_id)
        return None if slot is None else self._materialize(slot)

    def own_order(
        self, participant_id: str, order_id: str
    ) -> OrderReservation | None:
        """Read one live reservation without disclosing another participant's order."""
        slot = self._slot_of(order_id)
        if slot is None:
            return None
        if self._participant_ids[self._participant_indexes[slot]] != participant_id:
            return None
        return self._materialize(slot)

    def _prepare_order(
        self, order: Order, trades: tuple[Trade, ...]
    ) -> _PreparedOrder:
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
        except KeyError as exc:
            raise LedgerInvariantError(f"preflight found missing state: {exc}") from exc
        candidate_reservations: dict[str, OrderReservation] = {}
        for order_id in reservation_ids:
            slot = self._slot_of(order_id)
            if slot is not None:
                candidate_reservations[order_id] = self._materialize(slot)
        # Delegate the touched-account simulation to the reference implementation
        # so validation order, exception types, messages and journal postings
        # cannot drift from PortfolioLedger.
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
            self,
            self._mutation_epoch,
            candidate_accounts,
            reservation_ids,
            candidate_reservations,
            entries,
        )

    def _check_prepared(self, plan: _PreparedOrder) -> None:
        if plan.owner is not self or plan.epoch != self._mutation_epoch:
            raise LedgerInvariantError("stale or foreign prepared order")

    def _commit_prepared(self, plan: _PreparedOrder) -> None:
        """Apply a private plan under the owning exchange lock, without recalculation."""
        self._check_prepared(plan)
        for entry in plan.entries:
            self._journal.append(entry)
            self._entry_sequence += 1
        self._accounts.update(plan.accounts)
        for order_id in plan.reservation_ids:
            reservation = plan.reservations.get(order_id)
            slot = self._slot_of(order_id)
            if reservation is None:
                if slot is not None:
                    self._remove_slot(slot)
            elif slot is None:
                self._append_reservation(reservation)
            else:
                self._write_slot(slot, reservation)
        self._mutation_epoch += 1

    def validate_release_order(self, order_id: str) -> None:
        slot = self._slot_of(order_id)
        if slot is None:
            raise LedgerError(f"no reservation for order {order_id}")
        account = self._participant_account(
            self._participant_ids[self._participant_indexes[slot]]
        )
        if self._sides[slot] == _BUY:
            if account.reserved_cash_minor < self._int64(
                self._cash, self._cash_overflow, slot
            ):
                raise LedgerInvariantError("account cash reservation underflow")
        elif account.reserved_positions.get(
            self._instrument_ids[self._instrument_indexes[slot]], 0
        ) < self._int64(self._remaining, self._remaining_overflow, slot):
            raise LedgerInvariantError("reserved inventory underflow")

    def release_order(self, order_id: str) -> int:
        """Release an unfilled order's remaining reservation; return released cash."""
        self.validate_release_order(order_id)
        slot = self._slot_of(order_id)
        if slot is None:  # pragma: no cover - validate_release_order just found it
            raise LedgerError(f"no reservation for order {order_id}")
        participant_id = self._participant_ids[self._participant_indexes[slot]]
        instrument_id = self._instrument_ids[self._instrument_indexes[slot]]
        side_code = self._sides[slot]
        released_cash = self._int64(self._cash, self._cash_overflow, slot)
        remaining = self._int64(self._remaining, self._remaining_overflow, slot)
        account = self._participant_account(participant_id)
        self._remove_slot(slot)
        if side_code == _BUY:
            account.reserved_cash_minor -= released_cash
        else:
            current = account.reserved_positions[instrument_id]
            new_value = current - remaining
            if new_value:
                account.reserved_positions[instrument_id] = new_value
            else:
                account.reserved_positions.pop(instrument_id, None)
        self._mutation_epoch += 1
        return released_cash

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

    @property
    def open_reservation_count(self) -> int:
        """Number of live reservations (the columnar analogue of ``len(_reservations)``)."""
        return self._live

    # ------------------------------------------------------------------
    # Columnar slot storage
    # ------------------------------------------------------------------

    def _reserve_capacity(self, count: int) -> None:
        """Size an empty checkpoint index once before inserting any reservations."""
        if self._live:
            raise ValueError("cannot replace a populated reservation index")
        capacity = len(self._table)
        while count * _TABLE_LOAD_DENOMINATOR > capacity * _TABLE_LOAD_NUMERATOR:
            capacity *= 2
        if capacity > len(self._table):
            self._table = array("q", [_EMPTY_SLOT]) * capacity

    def _restore_reservation(
        self, order_id: str, participant: str, instrument: str, side: Side,
        price: int, remaining: int, cash: int,
    ) -> bool:
        """Append a validated checkpoint row, detecting duplicates in one probe."""
        slots = self._table
        mask = len(slots) - 1
        position = hash(order_id) & mask
        while slots[position] != _EMPTY_SLOT:
            if self._order_ids[slots[position]] == order_id:
                return False
            position = (position + 1) & mask
        if price > _INT64_MAX or remaining > _INT64_MAX or cash > _INT64_MAX:
            self._append_reservation(OrderReservation(
                order_id=order_id, participant_id=participant, instrument_id=instrument,
                side=side, limit_price_ticks=price, remaining_quantity=remaining,
                cash_reserved_minor=cash,
            ))
            return True
        slots[position] = len(self._order_ids)
        self._order_ids.append(order_id)
        self._prices.append(price)
        self._remaining.append(remaining)
        self._cash.append(cash)
        self._sides.append(_BUY if side is Side.BUY else _SELL)
        self._participant_indexes.append(self._intern(
            participant, self._participant_ids, self._participant_lookup,
        ))
        self._instrument_indexes.append(self._intern(
            instrument, self._instrument_ids, self._instrument_lookup,
        ))
        self._alive.append(1)
        self._live += 1
        return True

    def _matches_order(
        self, order_id: str, participant: str, instrument: str, side: Side,
        price: int, remaining: int,
    ) -> bool:
        slot = self._slot_of(order_id)
        return (
            slot is not None
            and self._participant_ids[self._participant_indexes[slot]] == participant
            and self._instrument_ids[self._instrument_indexes[slot]] == instrument
            and self._sides[slot] == (_BUY if side is Side.BUY else _SELL)
            and self._int64(self._prices, self._price_overflow, slot) == price
            and self._int64(self._remaining, self._remaining_overflow, slot) == remaining
        )

    def _append_reservation(self, reservation: OrderReservation) -> None:
        if (
            self._live + 1
        ) * _TABLE_LOAD_DENOMINATOR > len(self._table) * _TABLE_LOAD_NUMERATOR:
            self._grow_table()
        slot = self._allocate_slot()
        self._order_ids[slot] = reservation.order_id
        self._write_slot(slot, reservation)
        self._alive[slot] = 1
        self._live += 1
        mask = len(self._table) - 1
        position = hash(reservation.order_id) & mask
        while self._table[position] != _EMPTY_SLOT:
            position = (position + 1) & mask
        self._table[position] = slot

    def _allocate_slot(self) -> int:
        if self._free_slots:
            slot = self._free_slots.pop()
            # A recycled slot may still carry overflow values from its last use.
            self._price_overflow.pop(slot, None)
            self._remaining_overflow.pop(slot, None)
            self._cash_overflow.pop(slot, None)
            return slot
        slot = len(self._prices)
        self._prices.append(0)
        self._remaining.append(0)
        self._cash.append(0)
        self._sides.append(_BUY)
        self._participant_indexes.append(0)
        self._instrument_indexes.append(0)
        self._alive.append(0)
        self._order_ids.append(None)
        return slot

    def _write_slot(self, slot: int, reservation: OrderReservation) -> None:
        self._set_int64(
            self._prices, self._price_overflow, slot, reservation.limit_price_ticks
        )
        self._set_int64(
            self._remaining, self._remaining_overflow, slot,
            reservation.remaining_quantity,
        )
        self._set_int64(
            self._cash, self._cash_overflow, slot, reservation.cash_reserved_minor
        )
        self._sides[slot] = _BUY if reservation.side is Side.BUY else _SELL
        self._participant_indexes[slot] = self._intern(
            reservation.participant_id, self._participant_ids, self._participant_lookup
        )
        self._instrument_indexes[slot] = self._intern(
            reservation.instrument_id, self._instrument_ids, self._instrument_lookup
        )

    def _materialize(self, slot: int) -> OrderReservation:
        order_id = self._order_ids[slot]
        if order_id is None:
            raise LedgerInvariantError("columnar slot has no order id")
        return OrderReservation(
            order_id=order_id,
            participant_id=self._participant_ids[self._participant_indexes[slot]],
            side=Side.BUY if self._sides[slot] == _BUY else Side.SELL,
            instrument_id=self._instrument_ids[self._instrument_indexes[slot]],
            limit_price_ticks=self._int64(
                self._prices, self._price_overflow, slot
            ),
            remaining_quantity=self._int64(
                self._remaining, self._remaining_overflow, slot
            ),
            cash_reserved_minor=self._int64(
                self._cash, self._cash_overflow, slot
            ),
        )

    @staticmethod
    def _intern(value: str, values: list[str], indexes: dict[str, int]) -> int:
        index = indexes.get(value)
        if index is None:
            index = len(values)
            indexes[value] = index
            values.append(value)
        return index

    @staticmethod
    def _set_int64(
        values: array[int], overflow: dict[int, int], slot: int, value: int
    ) -> None:
        if _INT64_MIN <= value <= _INT64_MAX:
            values[slot] = value
            overflow.pop(slot, None)
        else:
            values[slot] = 0
            overflow[slot] = value

    @staticmethod
    def _int64(values: array[int], overflow: dict[int, int], slot: int) -> int:
        value = overflow.get(slot)
        return values[slot] if value is None else value

    # ------------------------------------------------------------------
    # Order id -> slot open-addressing table
    # ------------------------------------------------------------------

    def _slot_of(self, order_id: str) -> int | None:
        slots = self._table
        mask = len(slots) - 1
        position = hash(order_id) & mask
        while True:
            slot = slots[position]
            if slot == _EMPTY_SLOT:
                return None
            if self._order_ids[slot] == order_id:
                return slot
            position = (position + 1) & mask

    def _remove_slot(self, slot: int) -> None:
        order_id = self._order_ids[slot]
        if order_id is None:
            raise LedgerInvariantError("columnar slot has no order id")
        mask = len(self._table) - 1
        position = hash(order_id) & mask
        while self._table[position] != slot:
            position = (position + 1) & mask
        # Backward-shift deletion keeps every probe path intact and leaves no
        # tombstones, so the table never fills with dead markers.
        hole = position
        scan = (hole + 1) & mask
        while self._table[scan] != _EMPTY_SLOT:
            moved_slot = self._table[scan]
            moved_id = self._order_ids[moved_slot]
            if moved_id is None:
                raise LedgerInvariantError("live columnar slot has no order id")
            home = hash(moved_id) & mask
            if (scan > hole and (home <= hole or home > scan)) or (
                scan < hole and home <= hole and home > scan
            ):
                self._table[hole] = moved_slot
                hole = scan
            scan = (scan + 1) & mask
        self._table[hole] = _EMPTY_SLOT
        self._order_ids[slot] = None
        self._alive[slot] = 0
        self._live -= 1
        self._free_slots.append(slot)
        self._price_overflow.pop(slot, None)
        self._remaining_overflow.pop(slot, None)
        self._cash_overflow.pop(slot, None)

    def _grow_table(self) -> None:
        capacity = len(self._table) * 2
        slots = array("q", [_EMPTY_SLOT]) * capacity
        mask = capacity - 1
        for slot in range(len(self._alive)):
            if not self._alive[slot]:
                continue
            order_id = self._order_ids[slot]
            if order_id is None:
                raise LedgerInvariantError("live columnar slot has no order id")
            position = hash(order_id) & mask
            while slots[position] != _EMPTY_SLOT:
                position = (position + 1) & mask
            slots[position] = slot
        self._table = slots

    # ------------------------------------------------------------------
    # Accounts and journal
    # ------------------------------------------------------------------

    def _participant_account(self, account_id: str) -> AccountState:
        if account_id.startswith("SYSTEM:"):
            raise LedgerError("system accounts cannot submit participant orders")
        try:
            return self._accounts[account_id]
        except KeyError as exc:
            raise LedgerError(f"unknown account: {account_id}") from exc

    def _append_entry(
        self, reason: str, reference_id: str, postings: list[JournalPosting]
    ) -> None:
        PortfolioLedger._validate_balanced(postings)
        self._entry_sequence += 1
        self._journal.append(
            JournalEntry(
                entry_id=f"J{self._entry_sequence:012d}",
                reason=reason,
                reference_id=reference_id,
                postings=tuple(postings),
            )
        )
