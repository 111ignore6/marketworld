import pytest

from marketworld.market.accounting import (
    InsufficientFundsError,
    InsufficientPositionError,
    LedgerInvariantError,
    PortfolioLedger,
)
from marketworld.market.models import Order, Side, Trade


def make_order(order_id: str, participant: str, side: Side, price: int, qty: int) -> Order:
    return Order(order_id, participant, "ACME", side, price, qty, 1)


def make_trade() -> Trade:
    return Trade("trade-1", "ACME", "buyer", "seller", 1000, 2, "buy-1", "sell-1", 2)


def test_reservations_restrict_available_cash_and_inventory() -> None:
    ledger = PortfolioLedger(fee_bps=100)
    ledger.register_account("buyer", cash_minor=10_000)
    ledger.register_account("seller", positions={"ACME": 5})
    ledger.reserve_order(make_order("buy-1", "buyer", Side.BUY, 1100, 2))
    ledger.reserve_order(make_order("sell-1", "seller", Side.SELL, 1000, 3))
    assert ledger.account("buyer").available_cash_minor == 7778
    assert ledger.account("seller").available_position("ACME") == 2


def test_insufficient_resources_are_rejected() -> None:
    ledger = PortfolioLedger()
    ledger.register_account("buyer", cash_minor=1000)
    ledger.register_account("seller", positions={"ACME": 1})
    with pytest.raises(InsufficientFundsError):
        ledger.reserve_order(make_order("buy-1", "buyer", Side.BUY, 1000, 2))
    with pytest.raises(InsufficientPositionError):
        ledger.reserve_order(make_order("sell-1", "seller", Side.SELL, 1000, 2))


def test_settlement_balances_cash_and_inventory_journals() -> None:
    ledger = PortfolioLedger(fee_bps=100)
    ledger.register_account("buyer", cash_minor=10_000)
    ledger.register_account("seller", positions={"ACME": 5})
    ledger.reserve_order(make_order("buy-1", "buyer", Side.BUY, 1100, 2))
    ledger.reserve_order(make_order("sell-1", "seller", Side.SELL, 1000, 2))
    ledger.settle_trade(make_trade())

    buyer = ledger.account("buyer")
    seller = ledger.account("seller")
    assert buyer.cash_minor == 7980
    assert buyer.reserved_cash_minor == 0
    assert buyer.positions["ACME"] == 2
    assert seller.cash_minor == 1980
    assert seller.positions["ACME"] == 3
    assert ledger.fee_revenue_minor == 40

    for entry in ledger.journal:
        totals: dict[str, int] = {}
        for posting in entry.postings:
            totals[posting.asset] = totals.get(posting.asset, 0) + posting.delta
        assert all(total == 0 for total in totals.values())


def test_compact_journal_preserves_arbitrary_precision_postings() -> None:
    amount = 1 << 80
    ledger = PortfolioLedger()
    ledger.register_account("large-account", cash_minor=amount)

    entry = ledger.journal[0]
    participant_posting = next(
        posting
        for posting in entry.postings
        if posting.account_id == "large-account"
    )
    issuance_posting = next(
        posting
        for posting in entry.postings
        if posting.account_id == "SYSTEM:ISSUANCE"
    )
    assert participant_posting.delta == amount
    assert issuance_posting.delta == -amount


def test_detached_account_and_reservation_snapshots_do_not_alias() -> None:
    ledger = PortfolioLedger(fee_bps=100)
    ledger.register_account("buyer", cash_minor=10000, positions={"ACME": 5})
    ledger.reserve_order(make_order("buy-1", "buyer", Side.BUY, 1000, 2))
    ledger.reserve_order(make_order("sell-1", "buyer", Side.SELL, 1000, 2))
    account = ledger.account("buyer")
    account.cash_minor = 0
    account.positions["ACME"] = 0
    account.reserved_positions["ACME"] = 0
    reservation = ledger.reservation("buy-1")
    assert reservation is not None
    reservation.cash_reserved_minor = 0
    reservation.remaining_quantity = 0
    original = ledger.account("buyer")
    assert original.cash_minor == 10000
    assert original.positions["ACME"] == 5
    assert original.reserved_positions["ACME"] == 2
    assert original.reserved_cash_minor == 2020
    live_reservation = ledger.reservation("buy-1")
    assert live_reservation is not None
    assert live_reservation.cash_reserved_minor == 2020
    assert live_reservation.remaining_quantity == 2


def test_preflight_multi_fill_failure_leaves_all_authoritative_state_unchanged() -> None:
    ledger = PortfolioLedger(fee_bps=100)
    ledger.register_account("buyer", cash_minor=10000)
    ledger.register_account("seller", positions={"ACME": 4})
    ledger.reserve_order(make_order("sell-1", "seller", Side.SELL, 1000, 2))
    ledger.reserve_order(make_order("sell-2", "seller", Side.SELL, 1000, 2))
    incoming = make_order("buy-1", "buyer", Side.BUY, 1100, 4)
    first = make_trade()
    second = Trade("trade-2", "ACME", "buyer", "seller", 1000, 2, "buy-1", "sell-2", 2)
    invalid = Trade("bad", "ACME", "buyer", "seller", 1000, 3, "buy-1", "sell-2", 2)
    before = (
        ledger.account("buyer"), ledger.account("seller"),
        ledger.reservation("sell-1"), ledger.reservation("sell-2"),
        tuple(ledger.journal), ledger.fee_revenue_minor,
    )
    ledger.validate_order_and_trades(incoming, (first, second))
    with pytest.raises(LedgerInvariantError):
        ledger.validate_order_and_trades(incoming, (first, invalid))
    after = (
        ledger.account("buyer"), ledger.account("seller"),
        ledger.reservation("sell-1"), ledger.reservation("sell-2"),
        tuple(ledger.journal), ledger.fee_revenue_minor,
    )
    assert before == after
    assert ledger.reservation("buy-1") is None
