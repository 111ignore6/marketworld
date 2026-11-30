import pytest

from marketworld.market.accounting import (
    InsufficientFundsError,
    InsufficientPositionError,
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
