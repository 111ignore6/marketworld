"""Measure optional best-price level read, never used by scoring or snapshots."""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import time
from pathlib import Path

from marketworld.market.compact_book import CompactOrderBook
from marketworld.market.models import Order, Side
from marketworld.market.order_book import OrderBook


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = []
    for cls in (OrderBook, CompactOrderBook):
        for same in (False, True):
            book = cls("X")
            for i in range(10_000):
                price = 2_000 if same else 2_000 + i
                book.submit(Order(str(i), str(i), "X", Side.SELL, price, 1, i))
            depth = book.top_price_depth(Side.SELL)
            assert depth is not None
            assert depth.aggregate_quantity == (10_000 if same else 1)
            repeats = 100 if same else 10_000
            sample_usec = []
            for _ in range(5):
                start = time.perf_counter_ns()
                for _ in range(repeats):
                    book.top_price_depth(Side.SELL)
                sample_usec.append((time.perf_counter_ns() - start) / repeats / 1_000)
            rows.append({
                "book": cls.__name__,
                "same_price": same,
                "live_orders": 10_000,
                "repeats_per_batch": repeats,
                "batch_average_us": sample_usec,
                "median_us": statistics.median(sample_usec),
            })
    report = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "measurement": "local aggregate read (no writer/network), not a latency SLA",
        "rows": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
