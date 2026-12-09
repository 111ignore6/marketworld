"""Measure the per-order memory cost of the live order book and the exchange.

This is a measurement tool, not a benchmark verdict: it builds resting orders in
process, holds the structure alive, and reads `tracemalloc` so the number is the
retained Python heap for that structure alone. It says nothing about recovery or
about the journal that a full run also carries.

Usage:
    python -m marketworld.benchmarks.order_book_memory --orders 200000
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import tracemalloc
from collections.abc import Callable, Sequence
from typing import Any

from marketworld.market.exchange import Exchange
from marketworld.market.models import Order, Side


def _order(index: int, id_length: int) -> Order:
    digest = hashlib.sha512(f"{index}".encode()).hexdigest()
    order_id = digest[:id_length].ljust(id_length, "0")
    return Order(
        order_id=order_id,
        participant_id="measure-buyer",
        instrument_id="ACME",
        side=Side.BUY,
        price_ticks=1_000_000 - index,
        quantity=1,
        submitted_at=index,
    )


def _build_book(orders: int, id_length: int) -> tuple[Any, int]:
    from marketworld.market.order_book import OrderBook

    book = OrderBook("ACME")
    for index in range(orders):
        book.submit(_order(index, id_length))
    return book, book.open_order_count


def _build_compact_book(orders: int, id_length: int) -> tuple[Any, int]:
    """Candidate replacement measured with the same builder contract."""
    from marketworld.market.compact_book import CompactOrderBook

    book = CompactOrderBook("ACME")
    for index in range(orders):
        book.submit(_order(index, id_length))
    return book, book.open_order_count


def _build_exchange(orders: int, id_length: int) -> tuple[Any, int]:
    exchange = Exchange("ACME")
    exchange.register_participant("measure-buyer", cash_minor=10 ** 18)
    for index in range(orders):
        exchange.submit_order(_order(index, id_length))
    return exchange, exchange.open_order_count


def _build_ledger(orders: int, id_length: int) -> tuple[Any, int]:
    """The accounting side alone: reservations, accounts and the journal."""
    from marketworld.market.accounting import PortfolioLedger

    ledger = PortfolioLedger(0)
    ledger.register_account("measure-buyer", 10 ** 18, {})
    for index in range(orders):
        order = _order(index, id_length)
        plan = ledger._prepare_order(order, ())
        ledger._commit_prepared(plan)
    return ledger, len(ledger._reservations)


def _build_compact_ledger(orders: int, id_length: int) -> tuple[Any, int]:
    """The same accounting workload with columnar reservation storage."""
    from marketworld.market.compact_ledger import CompactLedger

    ledger = CompactLedger(0)
    ledger.register_account("measure-buyer", 10 ** 18, {})
    for index in range(orders):
        order = _order(index, id_length)
        plan = ledger._prepare_order(order, ())
        ledger._commit_prepared(plan)
    return ledger, ledger.open_reservation_count


def _build_compact_exchange(orders: int, id_length: int) -> tuple[Any, int]:
    from marketworld.market.compact_book import CompactOrderBook

    exchange = Exchange(
        "ACME", book_factory=lambda iid, seen: CompactOrderBook(iid, seen)
    )
    exchange.register_participant("measure-buyer", cash_minor=10 ** 18)
    for index in range(orders):
        exchange.submit_order(_order(index, id_length))
    return exchange, exchange.open_order_count


def _build_compact_exchange_full(orders: int, id_length: int) -> tuple[Any, int]:
    """Both candidates together: columnar book and columnar ledger."""
    from marketworld.market.compact_book import CompactOrderBook
    from marketworld.market.compact_ledger import CompactLedger

    exchange = Exchange(
        "ACME",
        book_factory=lambda iid, seen: CompactOrderBook(iid, seen),
        ledger_factory=CompactLedger,
    )
    exchange.register_participant("measure-buyer", cash_minor=10 ** 18)
    for index in range(orders):
        exchange.submit_order(_order(index, id_length))
    return exchange, exchange.open_order_count


def _build_run_manager(orders: int, id_length: int) -> tuple[Any, int]:
    """The whole run: book, ledger, journal, participant state and the store."""
    import tempfile
    from pathlib import Path

    from marketworld.benchmarks.profile import _config, _instrument_ids
    from marketworld.market.models import Side
    from marketworld.participants.service import RunManager
    from marketworld.storage.sqlite import SQLiteStore

    instrument_ids = _instrument_ids("resting")
    workdir = Path(tempfile.mkdtemp(prefix="mw-run-memory-"))
    store = SQLiteStore(workdir / "market.sqlite3")
    manager = RunManager(store)
    manager.create_run(_config("memory-probe", instrument_ids))
    seller_token = manager.register_participant(
        "memory-probe", "seller", positions={ids: 10 ** 9 for ids in instrument_ids},
    )
    seller = manager.authenticate("memory-probe", seller_token)
    manager.start_run("memory-probe")
    for index in range(orders):
        manager.submit_order(
            seller,
            f"rest-action-{index}",
            f"rest-order-{index}".ljust(id_length, "0"),
            instrument_ids[index % len(instrument_ids)],
            Side.SELL,
            10_000,
            1,
        )
    run = next(iter(manager._runs.values()))
    return manager, run._market.open_order_count


def measure(
    builder: Callable[[int, int], Any], *, orders: int, id_length: int,
) -> dict[str, Any]:
    """Return retained bytes for ``orders`` resting orders built by ``builder``."""
    if orders <= 0:
        raise ValueError("orders must be positive")
    if not 1 <= id_length <= 128:
        raise ValueError("id_length must be between 1 and 128")
    gc.collect()
    tracemalloc.start()
    try:
        holder, resting = builder(orders, id_length)
        retained, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    if resting <= 0:
        raise RuntimeError("measurement produced no resting orders")
    del holder
    gc.collect()
    return {
        "orders": orders,
        "resting_orders": resting,
        "id_length": id_length,
        "retained_bytes": retained,
        "peak_bytes": peak,
        # Divided by what actually rested, not by what was requested: some
        # scenarios fill the first orders before the book starts accumulating.
        "bytes_per_order": retained / resting,
    }


def run_measurements(*, orders: int, id_length: int) -> dict[str, Any]:
    return {
        "schema": "marketworld-order-book-memory-v1",
        "order_book": measure(_build_book, orders=orders, id_length=id_length),
        "exchange": measure(_build_exchange, orders=orders, id_length=id_length),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marketworld-order-book-memory",
        description="Retained memory per resting order for the book and exchange.",
    )
    parser.add_argument("--orders", type=int, default=200_000)
    parser.add_argument("--id-length", type=int, default=128)
    parser.add_argument("--output", default=None, help="write the JSON report here")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    report = run_measurements(orders=arguments.orders, id_length=arguments.id_length)
    text = json.dumps(report, indent=2, sort_keys=True)
    if arguments.output:
        from pathlib import Path

        Path(arguments.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
