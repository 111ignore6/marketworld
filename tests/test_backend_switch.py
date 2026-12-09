"""The compact backends must be a drop-in replacement for a whole run."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from marketworld.benchmarks.profile import _config, _instrument_ids
from marketworld.market.exchange import use_compact_backends
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.storage.sqlite import SQLiteStore


@pytest.fixture(autouse=True)
def _restore_backends():
    yield
    use_compact_backends(False)


def _run(directory: Path, *, compact: bool) -> tuple[dict[str, object], list[object]]:
    use_compact_backends(compact)
    ids = _instrument_ids("resting")
    store = SQLiteStore(directory / "market.sqlite3")
    manager = RunManager(store)
    manager.create_run(_config("switch-probe", ids))
    seller_token = manager.register_participant(
        "switch-probe", "seller", positions={item: 10**6 for item in ids},
    )
    buyer_token = manager.register_participant(
        "switch-probe", "buyer", cash_minor=10**12,
    )
    seller = manager.authenticate("switch-probe", seller_token)
    buyer = manager.authenticate("switch-probe", buyer_token)
    manager.start_run("switch-probe")
    trades: list[object] = []
    for index in range(120):
        receipt = manager.submit_order(
            seller, f"ask-{index}", f"a-{index}", ids[0], Side.SELL, 100 + index % 5, 1,
        )
        trades.extend(receipt.trades)
        if index % 3 == 0:
            receipt = manager.submit_order(
                buyer, f"bid-{index}", f"b-{index}", ids[0], Side.BUY, 100 + index % 5, 1,
            )
            trades.extend(receipt.trades)
    state = manager.get_run("switch-probe").export_state(include_journal=False)
    store.close()
    return state, trades


def test_the_switch_changes_the_classes_but_not_the_run() -> None:
    plain_dir = Path(tempfile.mkdtemp(prefix="switch-plain-"))
    compact_dir = Path(tempfile.mkdtemp(prefix="switch-compact-"))

    plain_state, plain_trades = _run(plain_dir, compact=False)
    compact_state, compact_trades = _run(compact_dir, compact=True)

    assert plain_trades == compact_trades
    assert plain_state == compact_state


def test_a_compact_run_recovers_to_the_same_state() -> None:
    directory = Path(tempfile.mkdtemp(prefix="switch-recover-"))
    state, _ = _run(directory, compact=True)

    use_compact_backends(True)
    store = SQLiteStore(directory / "market.sqlite3")
    manager = RunManager(store)
    recovered = manager.get_run("switch-probe").export_state(include_journal=False)
    store.close()

    assert recovered == state


def test_the_switch_is_visible_on_the_built_exchange() -> None:
    from marketworld.market.compact_book import CompactOrderBook
    from marketworld.market.compact_ledger import CompactLedger
    from marketworld.market.exchange import Exchange

    use_compact_backends(True)
    exchange = Exchange("ACME")
    assert isinstance(next(iter(exchange._books.values())), CompactOrderBook)
    assert isinstance(exchange._ledger, CompactLedger)

    use_compact_backends(False)
    exchange = Exchange("ACME")
    assert not isinstance(next(iter(exchange._books.values())), CompactOrderBook)


def test_duplicate_ids_are_rejected_across_instruments_without_the_shared_set() -> None:
    """The compact book keeps no exchange-wide set, so the check must ask the books."""
    from marketworld.market.compact_book import CompactOrderBook
    from marketworld.market.exchange import Exchange
    from marketworld.market.models import Order, Side

    exchange = Exchange(
        ["ACME", "BETA"], book_factory=lambda iid, seen: CompactOrderBook(iid, seen)
    )
    exchange.register_participant("seller", positions={"ACME": 10**6, "BETA": 10**6})
    first = Order("dup", "seller", "ACME", Side.SELL, 100, 1, 0)
    second = Order("dup", "seller", "BETA", Side.SELL, 100, 1, 0)
    exchange.submit_order(first)

    with pytest.raises(ValueError, match="duplicate order id"):
        exchange.submit_order(second)
