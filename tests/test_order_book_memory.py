"""The order-book memory tool measures something real and can tell cases apart."""

from __future__ import annotations

import pytest

from marketworld.benchmarks.order_book_memory import measure, run_measurements


def test_the_book_cost_is_positive_and_complete() -> None:
    from marketworld.benchmarks.order_book_memory import _build_book

    result = measure(_build_book, orders=1_000, id_length=16)

    assert result["resting_orders"] == 1_000
    assert result["retained_bytes"] > 0
    assert result["bytes_per_order"] > 0
    assert result["peak_bytes"] >= result["retained_bytes"]


def test_longer_identifiers_cost_more_per_order() -> None:
    """This is the control: if the tool could not tell these apart it would be blind."""
    from marketworld.benchmarks.order_book_memory import _build_book

    short = measure(_build_book, orders=1_000, id_length=16)
    long = measure(_build_book, orders=1_000, id_length=128)

    assert long["bytes_per_order"] > short["bytes_per_order"]


def test_the_exchange_costs_more_than_the_book_alone() -> None:
    from marketworld.benchmarks.order_book_memory import _build_book, _build_exchange

    book = measure(_build_book, orders=1_000, id_length=32)
    exchange = measure(_build_exchange, orders=1_000, id_length=32)

    assert exchange["bytes_per_order"] > book["bytes_per_order"]


def test_the_report_has_both_layers() -> None:
    report = run_measurements(orders=200, id_length=16)

    assert report["schema"] == "marketworld-order-book-memory-v1"
    assert set(report) >= {"order_book", "exchange"}
    assert report["order_book"]["orders"] == 200
    assert report["order_book"]["resting_orders"] > 0


def test_invalid_arguments_are_rejected() -> None:
    from marketworld.benchmarks.order_book_memory import _build_book

    with pytest.raises(ValueError):
        measure(_build_book, orders=0, id_length=16)
    with pytest.raises(ValueError):
        measure(_build_book, orders=10, id_length=0)


def test_the_divisor_is_the_resting_count_not_the_requested_count() -> None:
    """Scenarios fill some early orders; dividing by the request would inflate the cost."""
    from marketworld.benchmarks.order_book_memory import _build_run_manager

    result = measure(_build_run_manager, orders=300, id_length=17)

    assert result["resting_orders"] < result["orders"]
    assert result["bytes_per_order"] == pytest.approx(
        result["retained_bytes"] / result["resting_orders"]
    )
