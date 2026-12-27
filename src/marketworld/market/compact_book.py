"""Compact columnar order book prototype.

The reference :class:`marketworld.market.order_book.OrderBook` stores one
``Order`` object, one ``_RestingOrder`` object, and one heap tuple per resting
order, plus one ``dict`` entry and one ``set`` entry keyed by the order id.
This module keeps the same price-time-priority, partial-fill, lazy-deletion
semantics but stores the order state in parallel ``array`` columns indexed by
a permanent integer slot.  A resting order therefore costs no per-order Python
object and no per-order dictionary key.

Design notes
------------

* Every submitted order receives a permanent slot.  Slots are allocated in
  submission order and never reused, so the slot number doubles as the
  time-priority sequence.
* Prices, quantities and timestamps live in ``array("q")`` columns; owner and
  side live in ``array("i")`` / ``bytearray`` columns.  Fills and cancels set
  ``remaining`` to zero, which doubles as the liveness marker.
* Each side keeps a binary heap of slot numbers, ordered by ``(price, slot)``.
  A heap entry is one 32-bit integer and comparisons read the price column,
  so the heap costs far less than one tuple of Python integers per order.
  There is deliberately no ``dict[price, deque]`` price level: on the
  streaming workload used by the memory tool every order sits at a distinct
  price, and a per-level container costs hundreds of bytes per order there.
  The heap still visits resting orders strictly in price-time order, so the
  matching sequence is identical.
* ``order_id -> slot`` is an open-addressing table over ``array`` columns.
  The order-id string itself is retained, because a trade must expose the
  exact resting order id; the table avoids the per-order ``dict`` entry.
* Deletion is lazy, matching the reference book: dead heap roots are dropped
  when they surface, and a heap is rebuilt once dead entries outnumber live
  ones (the same amortisation rule as the reference book).
* Prices, quantities and timestamps are stored as signed 64-bit integers and
  an out-of-range order is rejected before any mutation; the reference book
  accepts arbitrary Python integers.

The public surface mirrors the methods that the exchange and the reference
book expose: ``submit``, ``preview_trades``, ``_commit_preview``, ``cancel``,
``best_bid``, ``best_ask``, ``open_order_count``, ``remaining_for`` and
``owner_for``.
"""

from __future__ import annotations

from array import array
from collections.abc import Iterator
from heapq import heappop, heappush

from marketworld.market.models import Order, Side, TopPriceDepth, Trade

_INITIAL_TABLE_CAPACITY = 64
_TABLE_LOAD_NUMERATOR = 2
_TABLE_LOAD_DENOMINATOR = 3
_EMPTY_SLOT = -1
_MIN_HEAP_RETAINED = 64
_INT64_MAX = (1 << 63) - 1


def _side_code(side: Side) -> int:
    """Map a side to the integer code stored in the compact columns."""
    return 0 if side is Side.BUY else 1


class CompactOrderBook:
    """Single-instrument book with reference-equivalent matching semantics."""

    def __init__(
        self, instrument_id: str, seen_order_ids: set[str] | None = None
    ) -> None:
        if not instrument_id:
            raise ValueError("instrument_id must be non-empty")
        self.instrument_id = instrument_id
        # An exchange-wide registry can be shared between books.  The compact
        # book always keeps its own id table as well; this set exists only for
        # drop-in parity with ``OrderBook``'s cross-book duplicate registry.
        self._seen_order_ids = seen_order_ids

        # Immutable-ish per-order columns, indexed by permanent slot.
        self._price = array("q")
        self._quantity = array("q")
        self._submitted_at = array("q")
        self._owner = array("i")
        self._side = bytearray()
        # Mutable liveness column: zero means filled or cancelled.
        self._remaining = array("q")
        # Time-priority number, assigned only when an order actually rests, so the
        # exported state matches the reference book's numbering. Slots are handed
        # out per submission and are not the same thing.
        self._sequences = array("q")
        self._next_sequence = 0

        # Slot order ids (slot -> exact string) and the id -> slot hash table.
        self._ids: list[str] = []
        self._table_slots = array("i", [_EMPTY_SLOT]) * _INITIAL_TABLE_CAPACITY

        # Participant strings are dictionary-encoded once per participant.
        self._participants: list[str] = []
        self._participant_index: dict[str, int] = {}

        # Per-side heaps of live or lazily-dead slots.
        self._bid_heap = array("i")
        self._ask_heap = array("i")
        self._live = [0, 0]
        self._open_orders = 0
        self._next_trade_number = 0

    def _prepare_restore(self, count: int) -> None:
        """Reserve the same capacity as incremental growth, without rehashes."""
        capacity = _INITIAL_TABLE_CAPACITY
        while count * _TABLE_LOAD_DENOMINATOR > capacity * _TABLE_LOAD_NUMERATOR:
            capacity *= 2
        if capacity > len(self._table_slots):
            self._table_slots = array("i", [_EMPTY_SLOT]) * capacity

    def _restore_resting(
        self, order_id: str, owner: str, side: Side, price: int, quantity: int,
        submitted: int, remaining: int, sequence: int,
    ) -> None:
        """The checkpoint reader consumes each unique ID from the seen set."""
        if max(price, quantity, submitted, sequence) > _INT64_MAX:
            raise ValueError("resting order exceeds compact storage")
        slot = self._reserve_slot(order_id)
        code = _side_code(side)
        self._price.append(price)
        self._quantity.append(quantity)
        self._submitted_at.append(submitted)
        self._owner.append(self._intern_participant(owner))
        self._side.append(code)
        self._remaining.append(remaining)
        self._sequences.append(sequence)
        self._heap_for(code).append(slot)

    def _finish_restore(self) -> None:
        self._open_orders = len(self._ids)
        self._live = [len(self._bid_heap), len(self._ask_heap)]
        # Rows arrive in increasing sequence order. A single price level
        # already satisfies the slot tie-break on every parent-child edge.
        prices = self._price
        for code, heap in enumerate((self._bid_heap, self._ask_heap)):
            if len(heap) > 1:
                first = prices[heap[0]]
                if any(prices[slot] != first for slot in heap):
                    self._heapify(code)

    def _reservation_fields(self) -> Iterator[tuple[str, str, Side, int, int]]:
        """Reconcile freshly restored columns without rebuilding Order objects."""
        for slot, order_id in enumerate(self._ids):
            yield (
                order_id, self._participants[self._owner[slot]],
                Side.BUY if self._side[slot] == 0 else Side.SELL,
                self._price[slot], self._remaining[slot],
            )

    def seen_ids(self) -> list[str]:
        """Every order id this book has accepted, for duplicate detection.

        The id table already holds them, so a compact book needs no second
        registry; the reference book keeps a set because that is its only one.
        """
        return self._ids

    def has_seen(self, order_id: str) -> bool:
        return self._lookup(order_id) >= 0

    def state_view(self) -> _CompactBookStateView:
        """Return the durable-state view the checkpoint serializer consumes."""
        return _CompactBookStateView(self)

    # ------------------------------------------------------------------
    # Public reference-compatible surface
    # ------------------------------------------------------------------

    def preview_trades(self, order: Order) -> tuple[Trade, ...]:
        """Return the fills for ``order`` without mutating the book."""
        fills, _ = self._plan(order)
        return self._trades_for(order, fills)

    def submit(self, order: Order) -> list[Trade]:
        """Match ``order``, commit the result, and return the trades."""
        trades = self.preview_trades(order)
        self._commit_preview(order, trades)
        return list(trades)

    def _commit_preview(self, order: Order, trades: tuple[Trade, ...]) -> None:
        """Validate and apply a trade list produced by :meth:`preview_trades`."""
        self._validate_order(order)
        incoming_buy = order.side is Side.BUY
        remaining = order.quantity
        matched: set[int] = set()
        resolved: list[int] = []
        for index, trade in enumerate(trades):
            resting_id = trade.sell_order_id if incoming_buy else trade.buy_order_id
            resting = self._lookup(resting_id)
            if resting < 0 or self._remaining[resting] == 0 or resting in matched:
                raise ValueError("preview references a missing or repeated resting order")
            resting_owner = self._participants[self._owner[resting]]
            expected_buy_id = order.order_id if incoming_buy else resting_id
            expected_sell_id = resting_id if incoming_buy else order.order_id
            if (
                trade.trade_id != f"{self.instrument_id}-{self._next_trade_number + index}"
                or trade.instrument_id != self.instrument_id
                or trade.buy_order_id != expected_buy_id
                or trade.sell_order_id != expected_sell_id
                or trade.buyer_id != (
                    order.participant_id if incoming_buy else resting_owner
                )
                or trade.seller_id != (
                    resting_owner if incoming_buy else order.participant_id
                )
                or trade.price_ticks != self._price[resting]
                or trade.quantity <= 0
                or trade.quantity > self._remaining[resting]
                or not self._crosses(order, self._price[resting])
                or trade.executed_at
                != max(order.submitted_at, self._submitted_at[resting])
            ):
                raise ValueError("preview no longer matches the current order book")
            if trade.buyer_id == trade.seller_id:
                raise ValueError("self-trading is not permitted")
            matched.add(resting)
            resolved.append(resting)
            remaining -= trade.quantity
            if remaining < 0:
                raise ValueError("preview exceeds incoming order quantity")

        for resting, trade in zip(resolved, trades, strict=True):
            left = self._remaining[resting] - trade.quantity
            self._remaining[resting] = left
            if left == 0:
                self._open_orders -= 1
                self._live[self._side[resting]] -= 1

        slot = self._append_order(order, remaining)
        self._next_trade_number += len(trades)
        if remaining:
            self._open_orders += 1
            self._live[self._side[slot]] += 1
            self._push(self._side[slot], slot)

        # Both sides can carry lazily-dead entries after this mutation.
        self._compact_if_needed(_side_code(Side.BUY))
        self._compact_if_needed(_side_code(Side.SELL))

    def cancel(self, order_id: str) -> tuple[Order, int]:
        """Remove a live order and return its original order and remaining quantity."""
        slot = self._lookup(order_id)
        if slot < 0 or self._remaining[slot] == 0:
            raise KeyError(f"no live order with id {order_id}")
        remaining = self._remaining[slot]
        side = self._side[slot]
        order = Order(
            order_id,
            self._participants[self._owner[slot]],
            self.instrument_id,
            Side.BUY if side == 0 else Side.SELL,
            self._price[slot],
            self._quantity[slot],
            self._submitted_at[slot],
        )
        self._remaining[slot] = 0
        self._open_orders -= 1
        self._live[side] -= 1
        self._compact_if_needed(side)
        return order, remaining

    def owner_for(self, order_id: str) -> str | None:
        slot = self._lookup(order_id)
        if slot < 0 or self._remaining[slot] == 0:
            return None
        return self._participants[self._owner[slot]]

    def remaining_for(self, order_id: str) -> int | None:
        slot = self._lookup(order_id)
        if slot < 0 or self._remaining[slot] == 0:
            return None
        return self._remaining[slot]

    def top_price_depth(self, side: Side) -> TopPriceDepth | None:
        """Opt-in aggregate over same-price heap branches, not history slots."""
        code = _side_code(side)
        best = self._best_slot(code)
        if best is None:
            return None
        heap = self._heap_for(code)
        price = self._price[best]
        total = 0
        pending = [0]
        while pending:
            index = pending.pop()
            if index >= len(heap):
                continue
            slot = heap[index]
            if self._price[slot] != price:
                continue
            total += self._remaining[slot]  # dead slot has remaining zero
            pending.extend((2 * index + 1, 2 * index + 2))
        return TopPriceDepth(price, self._remaining[best], total)

    @property
    def best_bid(self) -> tuple[int, int] | None:
        slot = self._best_slot(_side_code(Side.BUY))
        if slot is None:
            return None
        return self._price[slot], self._remaining[slot]

    @property
    def best_ask(self) -> tuple[int, int] | None:
        slot = self._best_slot(_side_code(Side.SELL))
        if slot is None:
            return None
        return self._price[slot], self._remaining[slot]

    @property
    def open_order_count(self) -> int:
        return self._open_orders

    @property
    def heap_entry_count(self) -> int:
        """Compatibility shim: dead heap entries are dropped lazily."""
        return len(self._bid_heap) + len(self._ask_heap)

    # ------------------------------------------------------------------
    # Matching
    # ------------------------------------------------------------------

    def _plan(self, order: Order) -> tuple[list[tuple[int, int]], int]:
        """Walk the opposing heap in priority order without mutating it.

        A frontier heap visits only the candidates needed to fill the incoming
        order, exactly like the reference implementation's preview.  Every
        child of a heap node has a key at least as large as its parent, so
        subtrees that cannot cross the limit are never expanded.
        """
        self._validate_order(order)
        incoming_buy = order.side is Side.BUY
        heap = self._ask_heap if incoming_buy else self._bid_heap
        if not heap:
            return [], order.quantity

        price = self._price
        remaining_column = self._remaining
        owner = self._owner
        participants = self._participants
        limit_key = order.price_ticks if incoming_buy else -order.price_ticks

        position = 0
        slot = heap[0]
        left_qty = order.quantity
        fills: list[tuple[int, int]] = []
        frontier: list[tuple[int, int, int]] = []
        while True:
            resting_price = price[slot]
            key = resting_price if incoming_buy else -resting_price
            if key > limit_key:
                break
            if remaining_column[slot]:
                if participants[owner[slot]] == order.participant_id:
                    raise ValueError("self-trading is not permitted")
                quantity = min(left_qty, remaining_column[slot])
                fills.append((slot, quantity))
                left_qty -= quantity
                if not left_qty:
                    break
            child = position * 2 + 1
            sibling = child + 1
            if child < len(heap):
                child_price = price[heap[child]]
                child_key = child_price if incoming_buy else -child_price
                if child_key <= limit_key:
                    heappush(frontier, (child_key, heap[child], child))
            if sibling < len(heap):
                sibling_price = price[heap[sibling]]
                sibling_key = sibling_price if incoming_buy else -sibling_price
                if sibling_key <= limit_key:
                    heappush(frontier, (sibling_key, heap[sibling], sibling))
            if not frontier:
                break
            _, slot, position = heappop(frontier)
        return fills, left_qty

    def _trades_for(
        self, order: Order, fills: list[tuple[int, int]]
    ) -> tuple[Trade, ...]:
        incoming_buy = order.side is Side.BUY
        trades: list[Trade] = []
        for index, (slot, quantity) in enumerate(fills):
            resting_owner = self._participants[self._owner[slot]]
            resting_id = self._ids[slot]
            trades.append(
                Trade(
                    trade_id=f"{self.instrument_id}-{self._next_trade_number + index}",
                    instrument_id=self.instrument_id,
                    buyer_id=(
                        order.participant_id if incoming_buy else resting_owner
                    ),
                    seller_id=(
                        resting_owner if incoming_buy else order.participant_id
                    ),
                    price_ticks=self._price[slot],
                    quantity=quantity,
                    buy_order_id=order.order_id if incoming_buy else resting_id,
                    sell_order_id=resting_id if incoming_buy else order.order_id,
                    executed_at=max(
                        order.submitted_at, self._submitted_at[slot]
                    ),
                )
            )
        return tuple(trades)

    def _validate_order(self, order: Order) -> None:
        if order.instrument_id != self.instrument_id:
            raise ValueError("order instrument does not match book")
        if (
            order.price_ticks > _INT64_MAX
            or order.quantity > _INT64_MAX
            or order.submitted_at > _INT64_MAX
        ):
            raise ValueError("order fields must fit signed 64-bit compact storage")
        if self._lookup(order.order_id) >= 0:
            raise ValueError(f"duplicate order id: {order.order_id}")
        if (
            self._seen_order_ids is not None
            and order.order_id in self._seen_order_ids
        ):
            raise ValueError(f"duplicate order id: {order.order_id}")

    @staticmethod
    def _crosses(order: Order, resting_price: int) -> bool:
        if order.side is Side.BUY:
            return order.price_ticks >= resting_price
        return order.price_ticks <= resting_price

    # ------------------------------------------------------------------
    # Slot storage
    # ------------------------------------------------------------------

    def _append_order(self, order: Order, remaining: int) -> int:
        slot = self._reserve_slot(order.order_id)
        self._price.append(order.price_ticks)
        self._quantity.append(order.quantity)
        self._submitted_at.append(order.submitted_at)
        self._owner.append(self._intern_participant(order.participant_id))
        self._side.append(_side_code(order.side))
        self._remaining.append(remaining)
        if self._seen_order_ids is not None:
            self._seen_order_ids.add(order.order_id)
        if remaining:
            self._sequences.append(self._next_sequence)
            self._next_sequence += 1
        else:
            self._sequences.append(0)
        return slot

    def _intern_participant(self, participant_id: str) -> int:
        index = self._participant_index.get(participant_id)
        if index is None:
            index = len(self._participants)
            self._participant_index[participant_id] = index
            self._participants.append(participant_id)
        return index

    # ------------------------------------------------------------------
    # Id -> slot open-addressing table
    # ------------------------------------------------------------------

    def _lookup(self, order_id: str) -> int:
        slots = self._table_slots
        ids = self._ids
        mask = len(slots) - 1
        position = hash(order_id) & mask
        while True:
            slot = slots[position]
            if slot == _EMPTY_SLOT:
                return _EMPTY_SLOT
            if ids[slot] == order_id:
                return slot
            position = (position + 1) & mask

    def _reserve_slot(self, order_id: str) -> int:
        if (
            len(self._ids) + 1
        ) * _TABLE_LOAD_DENOMINATOR > len(self._table_slots) * _TABLE_LOAD_NUMERATOR:
            self._grow_table()
        slot = len(self._ids)
        self._ids.append(order_id)
        slots = self._table_slots
        mask = len(slots) - 1
        position = hash(order_id) & mask
        while slots[position] != _EMPTY_SLOT:
            position = (position + 1) & mask
        slots[position] = slot
        return slot

    def _grow_table(self) -> None:
        capacity = len(self._table_slots) * 2
        slots = array("i", [_EMPTY_SLOT]) * capacity
        mask = capacity - 1
        for slot, order_id in enumerate(self._ids):
            position = hash(order_id) & mask
            while slots[position] != _EMPTY_SLOT:
                position = (position + 1) & mask
            slots[position] = slot
        self._table_slots = slots

    # ------------------------------------------------------------------
    # Per-side heap of slots
    # ------------------------------------------------------------------

    def _heap_for(self, side_code: int) -> array[int]:
        return self._bid_heap if side_code == 0 else self._ask_heap

    def _before(self, side_code: int, left: int, right: int) -> bool:
        left_price = self._price[left]
        right_price = self._price[right]
        if side_code == 0:
            return left_price > right_price or (
                left_price == right_price and left < right
            )
        return left_price < right_price or (
            left_price == right_price and left < right
        )

    def _push(self, side_code: int, slot: int) -> None:
        heap = self._heap_for(side_code)
        heap.append(slot)
        position = len(heap) - 1
        while position:
            parent = (position - 1) >> 1
            current = heap[position]
            if not self._before(side_code, current, heap[parent]):
                break
            heap[position] = heap[parent]
            heap[parent] = current
            position = parent

    def _sift_down(self, side_code: int, position: int) -> None:
        heap = self._heap_for(side_code)
        length = len(heap)
        slot = heap[position]
        while True:
            child = position * 2 + 1
            if child >= length:
                break
            sibling = child + 1
            if sibling < length and self._before(
                side_code, heap[sibling], heap[child]
            ):
                child = sibling
            if not self._before(side_code, heap[child], slot):
                break
            heap[position] = heap[child]
            position = child
        heap[position] = slot

    def _pop_root(self, side_code: int) -> None:
        heap = self._heap_for(side_code)
        last = heap.pop()
        if heap:
            heap[0] = last
            self._sift_down(side_code, 0)

    def _best_slot(self, side_code: int) -> int | None:
        heap = self._heap_for(side_code)
        while heap:
            slot = heap[0]
            if self._remaining[slot] > 0:
                return slot
            self._pop_root(side_code)
        return None

    def _heapify(self, side_code: int) -> None:
        heap = self._heap_for(side_code)
        for position in range(len(heap) // 2 - 1, -1, -1):
            self._sift_down(side_code, position)

    def _compact_if_needed(self, side_code: int) -> None:
        """Rebuild one side when lazily-dead entries dominate it."""
        heap = self._heap_for(side_code)
        live = self._live[side_code]
        if len(heap) - live <= max(_MIN_HEAP_RETAINED, live):
            return
        rebuilt = array("i")
        for slot in range(len(self._remaining)):
            if self._remaining[slot] > 0 and self._side[slot] == side_code:
                rebuilt.append(slot)
        if side_code == 0:
            self._bid_heap = rebuilt
        else:
            self._ask_heap = rebuilt
        self._heapify(side_code)


class _CompactBookStateView:
    """Reads the columns instead of building one object per resting order."""

    __slots__ = ("next_sequence", "next_trade_number", "_book")

    def __init__(self, book: CompactOrderBook) -> None:
        # The resting-order counter, not the slot count: slots are handed out per
        # submission, and the checkpoint format numbers resting orders.
        self.next_sequence = book._next_sequence
        self.next_trade_number = book._next_trade_number
        self._book = book

    def iter_resting(self) -> Iterator[tuple[Order, int, int]]:
        book = self._book
        for slot in range(len(book._ids)):
            remaining = book._remaining[slot]
            if remaining <= 0:
                continue
            yield (
                Order(
                    order_id=book._ids[slot],
                    participant_id=book._participants[book._owner[slot]],
                    instrument_id=book.instrument_id,
                    side=Side.BUY if book._side[slot] == 0 else Side.SELL,
                    price_ticks=book._price[slot],
                    quantity=book._quantity[slot],
                    submitted_at=book._submitted_at[slot],
                ),
                remaining,
                book._sequences[slot],
            )
