"""Differential and semantic tests for :mod:`marketworld.market.compact_ledger`.

Every comparison drives the reference :class:`PortfolioLedger` and the columnar
:class:`CompactLedger` with the same random order stream through an
``Exchange.submit_order`` / ``Exchange.cancel_order`` equivalent, and compares
the observable state after each action: account cash, positions and
reservations, ``own_order`` fields (including the privacy rule), every journal
record, the journal digest, the mutation sequence, and the exact exception type
and message of a rejection.  The stream is forced to contain partial fills,
full fills, resting-order fills, cancels and both ledger-level and book-level
rejections.

The negative-control test mutates one field on both sides and then on one side
only, proving the comparisons read live state instead of restating constants.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import astuple
from typing import Any

import pytest

from marketworld.benchmarks.order_book_memory import _build_compact_ledger, measure
from marketworld.market.accounting import OrderReservation, PortfolioLedger
from marketworld.market.compact_ledger import CompactLedger
from marketworld.market.models import Order, Side, Trade
from marketworld.market.order_book import OrderBook

INSTRUMENTS = ("ACME", "BETA")
PARTICIPANTS = ("p0", "p1", "p2")
POOR = "poor"
GHOST = "ghost"
FEE_BPS = 37


def _order(
    order_id: str,
    participant: str,
    instrument: str,
    side: Side,
    price: int,
    quantity: int,
    tick: int,
) -> Order:
    return Order(order_id, participant, instrument, side, price, quantity, tick)


def _trade(
    trade_id: str,
    buyer: str,
    seller: str,
    price: int,
    quantity: int,
    buy_order_id: str,
    sell_order_id: str,
) -> Trade:
    return Trade(
        trade_id, "ACME", buyer, seller, price, quantity, buy_order_id, sell_order_id, 2
    )


class _Venue:
    """The ``Exchange.submit_order`` / ``cancel_order`` body over one ledger."""

    def __init__(self, ledger: Any) -> None:
        self.ledger = ledger
        self.books = {instrument: OrderBook(instrument) for instrument in INSTRUMENTS}

    def submit(self, order: Order) -> tuple[Trade, ...]:
        book = self.books[order.instrument_id]
        planned = book.preview_trades(order)
        plan = self.ledger._prepare_order(order, planned)
        self.ledger._check_prepared(plan)
        book._commit_preview(order, planned)
        self.ledger._commit_prepared(plan)
        return planned

    def cancel(self, order_id: str, instrument_id: str) -> tuple[Order, int, int]:
        book = self.books[instrument_id]
        self.ledger.validate_release_order(order_id)
        order, remaining = book.cancel(order_id)
        released = self.ledger.release_order(order_id)
        return order, remaining, released


def _attempt(action: Callable[..., Any], *arguments: Any) -> tuple[Any, ...]:
    """Return ``("ok", result)`` or ``("error", exception type, message)``."""
    try:
        return ("ok", action(*arguments))
    except Exception as exc:
        return ("error", type(exc), str(exc))


def _assert_same_accounts_and_journal(
    reference: PortfolioLedger, candidate: CompactLedger
) -> None:
    assert set(candidate._accounts) == set(reference._accounts), "account registry"
    for account_id in reference._accounts:
        assert candidate.account(account_id) == reference.account(
            account_id
        ), f"account {account_id}"
    assert candidate.fee_revenue_minor == reference.fee_revenue_minor, "fee revenue"
    assert candidate.journal == reference.journal, "journal entries"
    assert (
        candidate._journal.fingerprint() == reference._journal.fingerprint()
    ), "journal digest"
    assert candidate._entry_sequence == reference._entry_sequence, "entry sequence"


def _reference_own_order(
    reference: PortfolioLedger, participant: str, order_id: str
) -> OrderReservation | None:
    """``Exchange.own_order`` semantics over the reference ledger."""
    reservation = reference.reservation(order_id)
    if reservation is None or reservation.participant_id != participant:
        return None
    return reservation


def _assert_same_order(
    reference: PortfolioLedger,
    candidate: CompactLedger,
    order_id: str,
    participant: str,
) -> None:
    assert candidate.reservation(order_id) == reference.reservation(
        order_id
    ), f"reservation {order_id}"
    assert candidate.own_order(
        participant, order_id
    ) == _reference_own_order(reference, participant, order_id), f"own order {order_id}"
    other = PARTICIPANTS[0] if participant != PARTICIPANTS[0] else PARTICIPANTS[1]
    assert candidate.own_order(other, order_id) is None, f"privacy {order_id}"
    assert _reference_own_order(reference, other, order_id) is None, (
        f"reference privacy {order_id}"
    )


def _assert_same_state(
    reference: PortfolioLedger,
    candidate: CompactLedger,
    participants: dict[str, str],
) -> None:
    _assert_same_accounts_and_journal(reference, candidate)
    for order_id, participant in participants.items():
        _assert_same_order(reference, candidate, order_id, participant)


def _new_pair() -> tuple[PortfolioLedger, CompactLedger]:
    reference = PortfolioLedger(FEE_BPS)
    candidate = CompactLedger(FEE_BPS)
    for ledger in (reference, candidate):
        for participant in PARTICIPANTS:
            ledger.register_account(
                participant,
                cash_minor=10_000_000,
                positions={instrument: 100_000 for instrument in INSTRUMENTS},
            )
        ledger.register_account(POOR, cash_minor=1_000)
    return reference, candidate


def _submit_pair(
    reference_venue: _Venue, candidate_venue: _Venue, order: Order
) -> tuple[tuple[Any, ...], tuple[Any, ...]]:
    expected = _attempt(reference_venue.submit, order)
    actual = _attempt(candidate_venue.submit, order)
    assert actual[0] == expected[0], f"outcome differs for {order.order_id}"
    if expected[0] == "ok":
        assert [astuple(trade) for trade in actual[1]] == [
            astuple(trade) for trade in expected[1]
        ], f"trades differ for {order.order_id}"
    else:
        assert actual[1:] == expected[1:], f"rejection differs for {order.order_id}"
    return expected, actual


def _drive_stream(seed: int, steps: int) -> dict[str, int]:
    rng = random.Random(seed)
    reference, candidate = _new_pair()
    reference_venue = _Venue(reference)
    candidate_venue = _Venue(candidate)
    participants: dict[str, str] = {}
    live: dict[str, str] = {}
    stats = {
        "submits": 0,
        "trades": 0,
        "partial": 0,
        "full_incoming": 0,
        "full_resting": 0,
        "cancels": 0,
        "rejected": 0,
    }
    _assert_same_state(reference, candidate, participants)

    for tick in range(steps):
        touched: set[str] = set()

        if tick and tick % 9 == 0 and live:
            order_id = rng.choice(list(live))
            instrument_id = live[order_id]
            expected = _attempt(reference_venue.cancel, order_id, instrument_id)
            actual = _attempt(candidate_venue.cancel, order_id, instrument_id)
            assert actual == expected, f"cancel differs for {order_id}"
            assert expected[0] == "ok", f"cancel unexpectedly rejected: {order_id}"
            live.pop(order_id, None)
            touched.add(order_id)
            stats["cancels"] += 1
            _assert_same_accounts_and_journal(reference, candidate)
            _assert_same_order(reference, candidate, order_id, participants[order_id])
            continue

        if tick % 13 == 5:
            instrument_id = rng.choice(INSTRUMENTS)
            rejection = rng.randrange(3)
            if rejection == 0:
                order = _order(
                    f"reject-{tick:06d}", POOR, instrument_id, Side.BUY,
                    1_000_000, 1_000_000, tick,
                )
            elif rejection == 1:
                order = _order(
                    f"reject-{tick:06d}", POOR, instrument_id, Side.SELL,
                    1, 1_000_000, tick,
                )
            else:
                order = _order(
                    f"reject-{tick:06d}", GHOST, instrument_id,
                    rng.choice([Side.BUY, Side.SELL]),
                    rng.randint(995, 1005), rng.randint(1, 4), tick,
                )
            participants[order.order_id] = order.participant_id
            expected, actual = _submit_pair(reference_venue, candidate_venue, order)
            assert expected[0] == "error", f"expected a rejection for {order.order_id}"
            stats["rejected"] += 1
            _assert_same_accounts_and_journal(reference, candidate)
            _assert_same_order(
                reference, candidate, order.order_id, order.participant_id
            )
            continue

        order = _order(
            f"ord-{tick:06d}",
            rng.choice(PARTICIPANTS),
            rng.choice(INSTRUMENTS),
            rng.choice([Side.BUY, Side.SELL]),
            rng.randint(995, 1005),
            rng.randint(1, 6),
            tick,
        )
        participants[order.order_id] = order.participant_id
        book = reference_venue.books[order.instrument_id]
        expected, _actual = _submit_pair(reference_venue, candidate_venue, order)
        touched.add(order.order_id)
        if expected[0] == "error":
            stats["rejected"] += 1
            _assert_same_accounts_and_journal(reference, candidate)
            _assert_same_order(reference, candidate, order.order_id, order.participant_id)
            continue

        trades: tuple[Trade, ...] = expected[1]
        stats["submits"] += 1
        stats["trades"] += len(trades)
        traded = sum(trade.quantity for trade in trades)
        if traded:
            if traded < order.quantity:
                stats["partial"] += 1
            else:
                stats["full_incoming"] += 1
        if book.remaining_for(order.order_id) is not None:
            live[order.order_id] = order.instrument_id
        for trade in trades:
            resting_id = (
                trade.sell_order_id if order.side is Side.BUY else trade.buy_order_id
            )
            touched.update((trade.buy_order_id, trade.sell_order_id))
            if book.remaining_for(resting_id) is None:
                live.pop(resting_id, None)
                stats["full_resting"] += 1
        _assert_same_accounts_and_journal(reference, candidate)
        for order_id in touched:
            _assert_same_order(
                reference, candidate, order_id, participants[order_id]
            )
        if tick % 20 == 0:
            _assert_same_state(reference, candidate, participants)

    _assert_same_state(reference, candidate, participants)
    for count in ("partial", "full_incoming", "full_resting", "cancels", "rejected"):
        assert stats[count] > 0, f"stream never exercised {count}: {stats}"
    return stats


@pytest.mark.parametrize("seed", [0, 1])
def test_random_stream_matches_reference(seed: int) -> None:
    stats = _drive_stream(seed=seed, steps=900)
    assert stats["partial"] >= 10, stats
    assert stats["full_incoming"] >= 5, stats
    assert stats["full_resting"] >= 10, stats
    assert stats["cancels"] >= 20, stats
    assert stats["rejected"] >= 20, stats


# ----------------------------------------------------------------------
# Deterministic rejection parity
# ----------------------------------------------------------------------


def _reserve(ledger: Any, order: Order) -> None:
    plan = ledger._prepare_order(order, ())
    ledger._check_prepared(plan)
    ledger._commit_prepared(plan)


def _setup_empty(ledger: Any) -> None:
    return None


def _setup_buyer(ledger: Any) -> None:
    ledger.register_account("buyer", cash_minor=10_000)


def _setup_seller(ledger: Any) -> None:
    ledger.register_account("seller", positions={"ACME": 5})


def _setup_empty_seller(ledger: Any) -> None:
    ledger.register_account("seller")


def _setup_both(ledger: Any) -> None:
    ledger.register_account("buyer", cash_minor=10_000)
    ledger.register_account("seller", positions={"ACME": 5})
    _reserve(ledger, _order("sell-1", "seller", "ACME", Side.SELL, 1000, 2, 1))


def _reserve_twice(ledger: Any) -> None:
    order = _order("buy-1", "buyer", "ACME", Side.BUY, 100, 1, 1)
    _reserve(ledger, order)
    _reserve(ledger, order)


def _prepare_only(ledger: Any, order: Order) -> None:
    ledger._prepare_order(order, ())


def _stale_plan(ledger: Any) -> None:
    plan = ledger._prepare_order(
        _order("buy-1", "buyer", "ACME", Side.BUY, 100, 1, 1), ()
    )
    ledger.register_account("late", cash_minor=1)
    ledger._commit_prepared(plan)


_SCENARIOS: list[tuple[str, Callable[[Any], None], Callable[[Any], None]]] = [
    ("duplicate reservation", _setup_buyer, _reserve_twice),
    (
        "insufficient funds",
        _setup_buyer,
        lambda ledger: _reserve(
            ledger, _order("buy-1", "buyer", "ACME", Side.BUY, 100, 1000, 1)
        ),
    ),
    (
        "insufficient position",
        _setup_empty_seller,
        lambda ledger: _reserve(
            ledger, _order("sell-1", "seller", "ACME", Side.SELL, 1000, 1, 1)
        ),
    ),
    (
        "unknown account on the order",
        _setup_empty,
        lambda ledger: ledger._prepare_order(
            _order("buy-1", "nobody", "ACME", Side.BUY, 100, 1, 1), ()
        ),
    ),
    (
        "system account on the order",
        _setup_empty,
        lambda ledger: ledger._prepare_order(
            _order("buy-1", "SYSTEM:FEES", "ACME", Side.BUY, 100, 1, 1), ()
        ),
    ),
    (
        "release of an unknown order",
        _setup_buyer,
        lambda ledger: ledger.release_order("missing-order"),
    ),
    (
        "duplicate account",
        _setup_buyer,
        lambda ledger: ledger.register_account("buyer", cash_minor=1),
    ),
    (
        "negative opening cash",
        _setup_empty,
        lambda ledger: ledger.register_account("negative", cash_minor=-1),
    ),
    (
        "system account registration",
        _setup_empty,
        lambda ledger: ledger.register_account("SYSTEM:X", cash_minor=1),
    ),
    (
        "unknown account read",
        _setup_buyer,
        lambda ledger: ledger.account("missing"),
    ),
    ("stale prepared plan", _setup_buyer, _stale_plan),
    (
        "trade exceeds remaining reservation",
        _setup_both,
        lambda ledger: ledger._prepare_order(
            _order("buy-1", "buyer", "ACME", Side.BUY, 1100, 3, 2),
            (_trade("t1", "buyer", "seller", 1000, 3, "buy-1", "sell-1"),),
        ),
    ),
    (
        "trade references a missing reservation",
        _setup_both,
        lambda ledger: ledger._prepare_order(
            _order("buy-1", "buyer", "ACME", Side.BUY, 1100, 1, 2),
            (_trade("t1", "buyer", "seller", 1000, 1, "missing", "sell-1"),),
        ),
    ),
    (
        "trade reservation does not match its order",
        _setup_both,
        lambda ledger: ledger._prepare_order(
            _order("buy-1", "buyer", "ACME", Side.BUY, 1100, 1, 2),
            (_trade("t1", "buyer", "seller", 1000, 1, "sell-1", "sell-1"),),
        ),
    ),
    (
        "self trading in a prepared trade",
        _setup_buyer,
        lambda ledger: ledger._prepare_order(
            _order("buy-1", "buyer", "ACME", Side.BUY, 1100, 1, 2),
            (_trade("t1", "buyer", "buyer", 1000, 1, "buy-1", "other"),),
        ),
    ),
    (
        "non-positive trade quantity",
        _setup_buyer,
        lambda ledger: ledger._prepare_order(
            _order("buy-1", "buyer", "ACME", Side.BUY, 1100, 1, 2),
            (_trade("t1", "buyer", "seller", 1000, 0, "buy-1", "sell-1"),),
        ),
    ),
    (
        "unknown trade account",
        _setup_both,
        lambda ledger: ledger._prepare_order(
            _order("buy-1", "buyer", "ACME", Side.BUY, 1100, 1, 2),
            (_trade("t1", GHOST, "seller", 1000, 1, "buy-1", "sell-1"),),
        ),
    ),
]


@pytest.mark.parametrize(
    "name, setup, action", _SCENARIOS, ids=[scenario[0] for scenario in _SCENARIOS]
)
def test_rejection_matches_reference(
    name: str, setup: Callable[[Any], None], action: Callable[[Any], None]
) -> None:
    reference = PortfolioLedger(FEE_BPS)
    candidate = CompactLedger(FEE_BPS)
    for ledger in (reference, candidate):
        setup(ledger)
    expected = _attempt(action, reference)
    actual = _attempt(action, candidate)
    assert expected[0] == "error", f"{name}: reference did not reject"
    assert actual == expected, name
    _assert_same_accounts_and_journal(reference, candidate)


def test_foreign_and_stale_plans_are_fenced_like_the_reference() -> None:
    other = PortfolioLedger(FEE_BPS)
    other.register_account("buyer", cash_minor=10_000)
    foreign_plan = other._prepare_order(
        _order("buy-1", "buyer", "ACME", Side.BUY, 100, 1, 1), ()
    )
    reference = PortfolioLedger(FEE_BPS)
    candidate = CompactLedger(FEE_BPS)
    for ledger in (reference, candidate):
        ledger.register_account("buyer", cash_minor=10_000)
    assert _attempt(reference._commit_prepared, foreign_plan) == _attempt(
        candidate._commit_prepared, foreign_plan
    )
    stale_reference = reference._prepare_order(
        _order("buy-2", "buyer", "ACME", Side.BUY, 100, 1, 1), ()
    )
    stale_candidate = candidate._prepare_order(
        _order("buy-2", "buyer", "ACME", Side.BUY, 100, 1, 1), ()
    )
    for ledger in (reference, candidate):
        ledger.register_account("late", cash_minor=1)
    assert _attempt(reference._commit_prepared, stale_reference) == _attempt(
        candidate._commit_prepared, stale_candidate
    )
    _assert_same_accounts_and_journal(reference, candidate)


def test_release_and_exchange_accounting_match_reference() -> None:
    reference = PortfolioLedger(FEE_BPS)
    candidate = CompactLedger(FEE_BPS)
    for ledger in (reference, candidate):
        ledger.register_account("buyer", cash_minor=10_000)
        ledger.register_account("seller", positions={"ACME": 5})
        _reserve(ledger, _order("ask-1", "seller", "ACME", Side.SELL, 1000, 3, 1))
    assert candidate.validate_release_order("ask-1") == reference.validate_release_order(
        "ask-1"
    )
    assert candidate.release_order("ask-1") == reference.release_order("ask-1")
    _assert_same_state(reference, candidate, {"ask-1": "seller"})
    assert candidate.account("seller") == reference.account("seller")
    assert candidate.account("seller").reserved_positions == {}


def test_partial_fill_then_cancel_matches_reference() -> None:
    reference, candidate = _new_pair()
    reference_venue = _Venue(reference)
    candidate_venue = _Venue(candidate)
    ask = _order("ask-1", "p0", "ACME", Side.SELL, 1000, 5, 1)
    bid = _order("bid-1", "p1", "ACME", Side.BUY, 1100, 2, 2)
    assert _submit_pair(reference_venue, candidate_venue, ask)[0][0] == "ok"
    assert _submit_pair(reference_venue, candidate_venue, bid)[0][0] == "ok"
    participants = {"ask-1": "p0", "bid-1": "p1"}
    _assert_same_state(reference, candidate, participants)

    expected = _attempt(reference_venue.cancel, "ask-1", "ACME")
    actual = _attempt(candidate_venue.cancel, "ask-1", "ACME")
    assert actual == expected
    assert expected[0] == "ok"
    cancelled_order, remaining, released_cash = expected[1]
    assert (cancelled_order.order_id, cancelled_order.quantity) == ("ask-1", 5)
    assert remaining == 3
    assert released_cash == 0  # a sell order reserves inventory, not cash
    assert candidate.account("p0").reserved_positions == {}
    _assert_same_state(reference, candidate, participants)


def test_returned_reservations_are_detached_copies() -> None:
    ledger = CompactLedger(FEE_BPS)
    ledger.register_account("buyer", cash_minor=10_000)
    _reserve(ledger, _order("buy-1", "buyer", "ACME", Side.BUY, 1000, 1, 1))

    reservation = ledger.reservation("buy-1")
    assert reservation is not None
    reservation.remaining_quantity = 0
    reservation.cash_reserved_minor = 0
    again = ledger.reservation("buy-1")
    assert again is not None
    assert (again.remaining_quantity, again.cash_reserved_minor) == (1, 1003)

    owned = ledger.own_order("buyer", "buy-1")
    assert owned is not None
    owned.remaining_quantity = 0
    owned_again = ledger.own_order("buyer", "buy-1")
    assert owned_again is not None
    assert owned_again.remaining_quantity == 1

    account = ledger.account("buyer")
    account.cash_minor = 0
    account.reserved_cash_minor = 0
    assert ledger.account("buyer").cash_minor == 10_000
    assert ledger.account("buyer").reserved_cash_minor == 1003



# ----------------------------------------------------------------------
# Columnar storage properties
# ----------------------------------------------------------------------


def test_columnar_slots_are_reused_and_lookups_stay_exact() -> None:
    ledger = CompactLedger(FEE_BPS)
    ledger.register_account("buyer", cash_minor=10_000_000)
    first_ids = [f"order-{index:05d}" for index in range(400)]
    for index, order_id in enumerate(first_ids):
        _reserve(ledger, _order(order_id, "buyer", "ACME", Side.BUY, 1000, 1, index))
    high_water = len(ledger._prices)
    assert high_water == 400
    assert ledger.open_reservation_count == 400

    for order_id in first_ids[::2]:
        assert ledger.release_order(order_id) == 1000 + (1000 * FEE_BPS) // 10_000
        assert ledger.reservation(order_id) is None
    assert ledger.open_reservation_count == 200

    second_ids = [f"new-{index:05d}" for index in range(200)]
    for index, order_id in enumerate(second_ids):
        _reserve(ledger, _order(order_id, "buyer", "BETA", Side.BUY, 1000, 1, index))
    assert len(ledger._prices) == high_water, "freed slots must be reused"
    assert ledger.open_reservation_count == 400

    for order_id in first_ids[1::2]:
        reservation = ledger.reservation(order_id)
        assert reservation is not None
        assert (reservation.instrument_id, reservation.remaining_quantity) == ("ACME", 1)
    for order_id in first_ids[::2]:
        assert ledger.reservation(order_id) is None
    for order_id in second_ids:
        reservation = ledger.reservation(order_id)
        assert reservation is not None
        assert (reservation.instrument_id, reservation.remaining_quantity) == ("BETA", 1)
    unit_reservation = 1000 + (1000 * FEE_BPS) // 10_000
    assert ledger.account("buyer").reserved_cash_minor == 400 * unit_reservation


def test_out_of_int64_reservation_values_are_preserved() -> None:
    huge = 1 << 80
    reference = PortfolioLedger(FEE_BPS)
    candidate = CompactLedger(FEE_BPS)
    for ledger in (reference, candidate):
        ledger.register_account("buyer", cash_minor=huge)
        ledger.register_account("seller", positions={"ACME": huge})
        _reserve(ledger, _order("buy-1", "buyer", "ACME", Side.BUY, 1 << 70, 3, 1))
        _reserve(
            ledger, _order("sell-1", "seller", "ACME", Side.SELL, 1000, huge, 2)
        )
    reference_reservation = reference.reservation("buy-1")
    candidate_reservation = candidate.reservation("buy-1")
    assert reference_reservation is not None
    assert candidate_reservation == reference_reservation
    assert candidate_reservation.limit_price_ticks == 1 << 70
    expected_cash = 3 * (1 << 70) + (3 * (1 << 70) * FEE_BPS) // 10_000
    assert candidate_reservation.cash_reserved_minor == expected_cash
    seller_reservation = candidate.reservation("sell-1")
    assert seller_reservation is not None
    assert seller_reservation.remaining_quantity == huge
    participants = {"buy-1": "buyer", "sell-1": "seller"}
    _assert_same_state(reference, candidate, participants)

    # Recycle the overflow slot: the next normal order must not inherit it.
    for ledger in (reference, candidate):
        ledger.release_order("sell-1")
        _reserve(ledger, _order("sell-2", "seller", "ACME", Side.SELL, 1000, 2, 3))
    recycled = candidate.reservation("sell-2")
    assert recycled is not None
    assert recycled.remaining_quantity == 2
    assert recycled.cash_reserved_minor == 0
    _assert_same_state(
        reference, candidate, {"buy-1": "buyer", "sell-2": "seller"}
    )


def test_memory_builder_contract() -> None:
    report = measure(_build_compact_ledger, orders=50, id_length=9)
    assert report["resting_orders"] == 50
    assert report["bytes_per_order"] > 0


# ----------------------------------------------------------------------
# Negative control: the comparison must fail when one side diverges
# ----------------------------------------------------------------------


def test_negative_control_comparison_is_not_vacuous() -> None:
    reference = PortfolioLedger(FEE_BPS)
    candidate = CompactLedger(FEE_BPS)
    for ledger in (reference, candidate):
        ledger.register_account("buyer", cash_minor=1_000_000)
    reference_venue = _Venue(reference)
    candidate_venue = _Venue(candidate)
    order = _order("bid-1", "buyer", "ACME", Side.BUY, 1000, 5, 1)
    expected, _actual = _submit_pair(reference_venue, candidate_venue, order)
    assert expected[0] == "ok"
    participants = {"bid-1": "buyer"}
    _assert_same_state(reference, candidate, participants)
    resting = reference.reservation("bid-1")
    assert resting is not None and resting.remaining_quantity == 5

    # Change the same field on both sides: both observations must move.
    reference._reservations["bid-1"].remaining_quantity = 99
    slot = candidate._slot_of("bid-1")
    assert slot is not None
    candidate._remaining[slot] = 99
    assert reference.reservation("bid-1").remaining_quantity == 99
    assert candidate.reservation("bid-1").remaining_quantity == 99
    _assert_same_state(reference, candidate, participants)

    # One-sided change in the reference ledger must be detected.
    reference._reservations["bid-1"].remaining_quantity = 100
    with pytest.raises(AssertionError, match="reservation bid-1"):
        _assert_same_state(reference, candidate, participants)
    reference._reservations["bid-1"].remaining_quantity = 99
    _assert_same_state(reference, candidate, participants)

    # One-sided change in the columnar ledger must be detected.
    candidate._remaining[slot] = 100
    with pytest.raises(AssertionError, match="reservation bid-1"):
        _assert_same_state(reference, candidate, participants)
    candidate._remaining[slot] = 99
    _assert_same_state(reference, candidate, participants)


def test_stream_fails_when_columnar_writeback_is_corrupted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The differential stream itself must fail, not just the negative-control helper."""
    original = CompactLedger._write_slot

    def corrupted(
        self: CompactLedger, slot: int, reservation: OrderReservation
    ) -> None:
        original(self, slot, reservation)
        self._remaining[slot] += 1

    monkeypatch.setattr(CompactLedger, "_write_slot", corrupted)
    with pytest.raises(AssertionError):
        _drive_stream(seed=0, steps=60)


def test_both_ledgers_serialise_the_same_reservations() -> None:
    """The checkpoint serializer must see one reservation list, whichever ledger wrote it."""
    import random as _random

    from marketworld.market.accounting import PortfolioLedger
    from marketworld.market.compact_ledger import CompactLedger
    from marketworld.market.models import Order, Side

    reference = PortfolioLedger(0)
    compact = CompactLedger(0)
    for ledger in (reference, compact):
        ledger.register_account("buyer", 10**15, {})
        ledger.register_account("seller", 0, {"ACME": 10**6})

    rng = _random.Random(31)
    for tick in range(60):
        side = Side.BUY if tick % 2 else Side.SELL
        owner = "buyer" if side is Side.BUY else "seller"
        order = Order(
            f"r{tick:05d}", owner, "ACME", side, 100 + tick % 3, rng.randint(1, 4), tick,
        )
        for ledger in (reference, compact):
            plan = ledger._prepare_order(order, ())
            ledger._check_prepared(plan)
            ledger._commit_prepared(plan)

    assert compact.reservations_view() == reference.reservations_view()


def test_checkpoint_reservations_preserve_overflow_and_reject_duplicates() -> None:
    ledger = CompactLedger()
    ledger._reserve_capacity(130)
    for index in range(130):
        key = f"row-{index}"
        price = 2**80 if index == 0 else 10
        quantity = 2**70 if index == 1 else 1
        cash = price * quantity
        args = (key, "owner", "ACME", Side.BUY, price, quantity)
        assert ledger._restore_reservation(*args, cash)
        assert not ledger._restore_reservation(*args, cash)
        assert ledger._matches_order(*args)
        assert not ledger._matches_order(key, "other", "ACME", Side.BUY, price, quantity)
        row = ledger.reservation(key)
        assert row is not None and row.cash_reserved_minor == cash
    assert ledger.open_reservation_count == 130
    with pytest.raises(ValueError, match="populated"):
        ledger._reserve_capacity(200)
