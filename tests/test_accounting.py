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


@pytest.mark.parametrize("fee_bps", [0, 1, 100, 9999, 10000])
def test_prepared_commit_matches_reference_settlement(fee_bps: int) -> None:
    reference = PortfolioLedger(fee_bps)
    candidate = PortfolioLedger(fee_bps)
    for ledger in (reference, candidate):
        ledger.register_account("buyer", cash_minor=100_000)
        ledger.register_account("seller", positions={"ACME": 9, "OTHER": 3})
        ledger.register_account("untouched", cash_minor=123)
        ledger.reserve_order(make_order("sell-1", "seller", Side.SELL, 999, 2))
        ledger.reserve_order(make_order("sell-2", "seller", Side.SELL, 1001, 4))
    incoming = make_order("buy-1", "buyer", Side.BUY, 1100, 7)
    trades = (
        Trade("t1", "ACME", "buyer", "seller", 999, 2, "buy-1", "sell-1", 2),
        Trade("t2", "ACME", "buyer", "seller", 1001, 3, "buy-1", "sell-2", 2),
    )
    untouched = candidate._accounts["untouched"]
    plan = candidate._prepare_order(incoming, trades)
    assert candidate.account("buyer") == reference.account("buyer")
    assert candidate.journal == reference.journal
    reference.reserve_order(incoming)
    for trade in trades:
        reference.settle_trade(trade)
    candidate._commit_prepared(plan)
    assert candidate._accounts == reference._accounts
    assert candidate._accounts["untouched"] is untouched
    assert candidate._reservations == reference._reservations
    assert candidate.journal == reference.journal
    assert candidate._entry_sequence == reference._entry_sequence
    assert candidate.release_order("buy-1") == reference.release_order("buy-1")
    assert candidate._accounts == reference._accounts
    with pytest.raises(LedgerInvariantError, match="stale"):
        candidate._commit_prepared(plan)


def test_prepared_order_is_fenced_by_owner_and_mutation() -> None:
    ledger = PortfolioLedger()
    ledger.register_account("buyer", cash_minor=10000)
    order = make_order("bid", "buyer", Side.BUY, 1000, 1)
    plan = ledger._prepare_order(order, ())
    other = PortfolioLedger()
    with pytest.raises(LedgerInvariantError, match="foreign"):
        other._commit_prepared(plan)
    ledger.register_account("other", cash_minor=1)
    with pytest.raises(LedgerInvariantError, match="stale"):
        ledger._commit_prepared(plan)
    assert ledger.reservation("bid") is None
    assert ledger.account("buyer").reserved_cash_minor == 0
