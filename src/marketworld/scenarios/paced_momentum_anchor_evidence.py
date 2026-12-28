"""Independent completed-boundary anchor reconstruction from authoritative durable trades."""

from __future__ import annotations

from typing import Any

from marketworld.scenarios.product_research import digest


def verify_anchor_rows(
    store: Any,
    run_id: str,
    symbols: set[str],
    anchors: list[dict[str, Any]],
    *,
    offset: int = 120,
    windows_per_day: int = 24,
) -> list[int]:
    """Check exact day coordinates, immutable mapping commitments and actual latest prints.

    This consumes the existing ordered durable trade records, never generator reference marks
    or market snapshot fields. A prior-day no-trade market carries the last actual print.
    """
    expected = {}
    for i, row in enumerate(anchors):
        boundary = offset + i * windows_per_day
        if (
            set(row) != {"market_window", "boundary", "mapping", "sha256"}
            or row["market_window"] != 1 + i * windows_per_day
            or row["boundary"] != boundary
            or set(row["mapping"]) != symbols
            or digest(row["mapping"]) != row["sha256"]
        ):
            raise ValueError("momentum anchor provenance coordinate/scope mismatch")
        expected[boundary] = row["mapping"]
    actual: dict[str, tuple[int, int] | None] = {symbol: None for symbol in symbols}
    checked: list[int] = []

    def boundary_check(boundary: int) -> None:
        for symbol, value in actual.items():
            price, trade_tick = value if value is not None else (None, None)
            if expected[boundary][symbol] != {
                "price_ticks": price,
                "last_trade_tick": trade_tick,
                "completed_through_tick": boundary,
            }:
                raise ValueError("frozen prior close differs from durable trade history")
        checked.append(boundary)

    for row in store.iter_timeline(run_id, include_trades=True):
        tick = row["tick"]
        for boundary in expected:
            if boundary < tick and boundary not in checked:
                boundary_check(boundary)
        for trade in row["trades"]:
            if trade["executed_at"] != tick or trade["instrument_id"] not in symbols:
                raise ValueError("durable momentum trade coordinate mismatch")
            actual[trade["instrument_id"]] = (trade["price_ticks"], trade["executed_at"])
    if checked != list(expected):
        raise ValueError("incomplete durable momentum anchor verification")
    return checked
