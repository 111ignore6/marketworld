"""Run-local append-only catalog of released economic information.

Only public projections enter this module. It never receives an EconomicWorld,
seed, private event schedule or unreleased trading windows.
"""
from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
from threading import RLock
from typing import Any, Literal

from marketworld.market.market import MarketSnapshot
from marketworld.scenarios.economic_world import INDUSTRIES, PublicWindow
from marketworld.scenarios.financial_statements import (
    STATEMENT_VERSION,
    PublicFinancialStatement,
    ReleasedStatement,
)
from marketworld.scenarios.network_statements import (
    NETWORK_STATEMENT_VERSION,
    PublicNetworkStatement,
)

RecordKind = Literal[
    "company", "disclosure", "news", "reference", "index", "macro",
    "traded-bar", "statement", "market-quote",
]
KINDS = (
    "company", "disclosure", "news", "reference", "index", "macro",
    "traded-bar", "statement", "market-quote",
)
MAX_PAGE = 128
MAX_RECORDS = 100_000


@dataclass(frozen=True, slots=True)
class PublicCompany:
    symbol: str
    industry: str
    shares: int


@dataclass(frozen=True, slots=True)
class TradedBar:
    day: int
    symbol: str
    open_ticks: int | None
    high_ticks: int | None
    low_ticks: int | None
    close_ticks: int | None
    volume: int
    trade_count: int


class PublicInformationCatalog:
    """One operator-owned catalog per exchange; participant access is read-only."""

    def __init__(
        self, companies: Sequence[PublicCompany], *, continuous_history: bool = False,
        statement_version: str = STATEMENT_VERSION,
        windows_per_day: int = 6,
    ) -> None:
        if (
            not 5 <= len(companies) <= 100
            or len({p.symbol for p in companies}) != len(companies)
            or any(not p.symbol or len(p.symbol) > 128 or p.industry not in INDUSTRIES
                   or type(p.shares) is not int or not 0 < p.shares < 2**63 for p in companies)
        ):
            raise ValueError("invalid public company universe")
        if statement_version not in (STATEMENT_VERSION, NETWORK_STATEMENT_VERSION):
            raise ValueError("unsupported public financial statement version")
        self._statement_type = (
            PublicFinancialStatement if statement_version == STATEMENT_VERSION
            else PublicNetworkStatement
        )
        self._statement_version = statement_version
        self._companies = {p.symbol: p for p in companies}
        self._continuous_history = continuous_history
        if windows_per_day not in (6, 24):
            raise ValueError("invalid public cadence")
        self._windows_per_day = windows_per_day
        self._last_market_revision: int | None = None
        self._last: tuple[int, int] | None = None
        self._news: dict[str, tuple[str, int]] = {}
        self._corrected: set[str] = set()
        self._records: list[dict[str, Any]] = []
        self._release_heads = {0}
        self._index: dict[tuple[str, str], list[int]] = {}
        self._lock = RLock()

    @property
    def released_through(self) -> tuple[int, int] | None:
        with self._lock:
            return self._last

    def release(
        self, public: PublicWindow, *, traded_bars: Sequence[TradedBar] = (),
        statements: Sequence[ReleasedStatement] = (),
        market_quotes: Sequence[MarketSnapshot] = (), market_tick: int | None = None,
    ) -> int:
        """Publish only a single next released window, atomically.

        Negative days are one daily session, then six or 24 formal windows/day.
        Optional bars must have been independently audited against a separate
        predecessor exchange; this catalog does not manufacture or certify them.
        """
        with self._lock:
            last = self._last
            if last is None:
                expected = (-120, 0)
            elif last[0] < 0 or last[1] == self._windows_per_day - 1:
                expected = (last[0] + 1, 0)
            else:
                expected = (last[0], last[1] + 1)
            if (
                type(public.day) is not int or type(public.window) is not int
                or (public.day, public.window) != expected or public.day >= 60
            ):
                raise ValueError("release must be next consecutive public window")
            staged: list[dict[str, Any]] = []
            symbols = self._companies

            def add(
                kind: RecordKind, data: dict[str, Any], *,
                symbol: str | None = None, industry: str | None = None,
            ) -> None:
                staged.append({
                    "ordinal": len(self._records) + len(staged) + 1,
                    "kind": kind, "release_day": public.day, "release_window": public.window,
                    "symbol": symbol,
                    "industry": symbols[symbol].industry if symbol is not None else industry,
                    "data": data,
                })

            if last is None:
                for symbol, p in sorted(symbols.items()):
                    add("company", {"shares": p.shares}, symbol=symbol)
            if (
                len(public.reference_ticks) != len(symbols)
                or {s for s, _ in public.reference_ticks} != set(symbols)
                or any(type(v) is not int or not 0 < v < 2**63 for _, v in public.reference_ticks)
            ):
                raise ValueError("invalid public reference marks")
            if (
                len(public.index_levels) != len(INDUSTRIES) + 1
                or {s for s, _ in public.index_levels} != {"composite", *INDUSTRIES}
                or any(type(v) is not int or not 0 <= v < 2**63 for _, v in public.index_levels)
            ):
                raise ValueError("invalid public reference indices")
            if (type(public.macro_demand_bps) is not int
                or not 0 <= public.macro_demand_bps <= 100000):
                raise ValueError("invalid public macro proxy")
            add("macro", {"macro_demand_bps": public.macro_demand_bps})
            for symbol, ticks in sorted(public.reference_ticks):
                add("reference", {"reference_ticks": ticks, "basis": "public valuation"},
                    symbol=symbol)
            for name, level in sorted(public.index_levels):
                add("index", {"name": name, "level_bps": level, "basis": "reference valuation"},
                    industry=None if name == "composite" else name)
            if (len(public.disclosures) > len(symbols)
                or (public.disclosures and public.window != 0)):
                raise ValueError("disclosures outside first release window or company budget")
            disclosure_ids = set()
            for d in sorted(public.disclosures, key=lambda item: (item.symbol, item.effective_day)):
                if (
                    d.symbol not in symbols or type(d.effective_day) is not int
                    or type(d.published_day) is not int or d.published_day != public.day
                    or d.effective_day + 2 != d.published_day or d.effective_day < -122
                    or (d.symbol, d.effective_day) in disclosure_ids
                    or any(type(v) is not int or not -2**63 <= v < 2**63 for v in (
                        d.book_equity_minor, d.income_minor, d.revenue_minor, d.reference_ticks,
                    )) or d.reference_ticks <= 0 or d.revenue_minor < 0
                ):
                    raise ValueError("invalid or unreleased disclosure")
                disclosure_ids.add((d.symbol, d.effective_day))
                add("disclosure", {
                    "effective_day": d.effective_day, "published_day": d.published_day,
                    "book_equity_minor": d.book_equity_minor, "income_minor": d.income_minor,
                    "revenue_minor": d.revenue_minor, "reference_ticks": d.reference_ticks,
                }, symbol=d.symbol)
            if statements:
                by_disclosure = {(d.symbol, d.effective_day): d for d in public.disclosures}
                if (
                    len(statements) != len(by_disclosure)
                    or any(
                        type(s) is not self._statement_type or s.version != self._statement_version
                        for s in statements
                    )
                    or {(s.symbol, s.effective_day) for s in statements} != set(by_disclosure)
                ):
                    raise ValueError("statements must match current disclosure cohort")
                for statement in sorted(statements, key=lambda s: (s.symbol, s.effective_day)):
                    disclosure = by_disclosure[(statement.symbol, statement.effective_day)]
                    statement.validate_for(disclosure)
                    if isinstance(statement, PublicNetworkStatement) and (
                        statement.production.primary_raw_reserve
                        != (symbols[statement.symbol].industry in ("materials", "energy"))
                    ):
                        raise ValueError("network statement raw reserve class differs")
                    add("statement", statement.public_data(), symbol=statement.symbol)
            news = self._news.copy()
            corrected = self._corrected.copy()
            if len(public.news) > 16:
                raise ValueError("too many public headlines")
            for n in sorted(public.news, key=lambda item: item.event_id):
                if (
                    not n.event_id or len(n.event_id) > 128 or n.event_id in news
                    or not n.headline or len(n.headline) > 1024 or n.industry not in INDUSTRIES
                    or type(n.unverified) is not bool or type(n.signal_bps) is not int
                    or not -10000 <= n.signal_bps <= 10000
                ):
                    raise ValueError("invalid or duplicate public headline")
                target = n.corrects_event_id
                if target is not None:
                    # Earlier window only, no private fact or revised history.
                    if (
                        target not in self._news or self._news[target] != (n.industry, 1)
                        or target in corrected or n.signal_bps != 0
                    ):
                        raise ValueError("invalid public correction target")
                    corrected.add(target)
                news[n.event_id] = (n.industry, int(n.signal_bps != 0))
                add("news", {
                    "event_id": n.event_id, "headline": n.headline,
                    "unverified": n.unverified, "public_signal_bps": n.signal_bps,
                    "corrects_event_id": target,
                }, industry=n.industry)
            if traded_bars and (
                public.day >= 0 or len(traded_bars) != len(symbols)
                or {b.symbol for b in traded_bars} != set(symbols)
            ):
                raise ValueError("traded bars must cover a released predecessor day")
            for bar in sorted(traded_bars, key=lambda item: item.symbol):
                prices = (bar.open_ticks, bar.high_ticks, bar.low_ticks, bar.close_ticks)
                if (
                    bar.day != public.day or type(bar.volume) is not int or bar.volume < 0
                    or type(bar.trade_count) is not int or not 0 <= bar.trade_count <= bar.volume
                    or bar.volume >= 2**63
                ):
                    raise ValueError("invalid predecessor bar")
                if bar.trade_count == 0:
                    if bar.volume != 0 or any(p is not None for p in prices):
                        raise ValueError("no-trade bar must have null prices and zero volume")
                else:
                    opened, high, low, close = prices
                    if (
                        type(opened) is not int or type(high) is not int or type(low) is not int
                        or type(close) is not int
                        or min(opened, high, low, close) <= 0
                        or max(opened, high, low, close) >= 2**63
                        or not (low <= opened <= high and low <= close <= high)
                    ):
                        raise ValueError("invalid OHLC range")
                add("traded-bar", {
                    "open_ticks": bar.open_ticks, "high_ticks": bar.high_ticks,
                    "low_ticks": bar.low_ticks, "close_ticks": bar.close_ticks,
                    "volume": bar.volume, "trade_count": bar.trade_count,
                    "basis": (
                        "same continuous exchange; historical session"
                        if self._continuous_history else
                        "separate predecessor exchange; not continuous with formal exchange"
                    ),
                }, symbol=bar.symbol)
            # An actual exchange snapshot is required at every intraday formal
            # market tick, after background matching and before entrant actions.
            # Never accept an operator's account or private order identifiers.
            revision = self._last_market_revision
            if self._windows_per_day == 24 and public.day >= 0:
                expected_tick = (120 if self._continuous_history else 0) + (
                    public.day * 24 + public.window + 1
                )
                if (
                    type(market_tick) is not int or market_tick != expected_tick
                    or len(market_quotes) != len(symbols)
                    or {q.instrument_id for q in market_quotes} != set(symbols)
                    or len({q.revision for q in market_quotes}) != 1
                ):
                    raise ValueError("missing or invalid actual market quote cohort")
                revision = market_quotes[0].revision
                if type(revision) is not int or revision < 0 or (
                    self._last_market_revision is not None
                    and revision < self._last_market_revision
                ):
                    raise ValueError("market quote revision moved backwards")
                for quote in sorted(market_quotes, key=lambda q: q.instrument_id):
                    for top in (quote.best_bid, quote.best_ask):
                        if top is not None and (
                            len(top) != 2 or any(type(v) is not int or not 0 < v < 2**63
                                                for v in top)
                        ):
                            raise ValueError("invalid market quote")
                    if (
                        type(quote.cumulative_volume) is not int or quote.cumulative_volume < 0
                        or type(quote.cumulative_turnover_minor) is not int
                        or quote.cumulative_turnover_minor < 0
                        or quote.last_trade_tick is not None and not (
                            type(quote.last_trade_tick) is int
                            and 0 <= quote.last_trade_tick <= market_tick
                        )
                        or quote.last_price_ticks is not None and not (
                            type(quote.last_price_ticks) is int and quote.last_price_ticks > 0
                        )
                    ):
                        raise ValueError("invalid market quote counters")
                    add("market-quote", {
                        "logical_tick": market_tick, "market_revision": revision,
                        "best_bid": None if quote.best_bid is None else list(quote.best_bid),
                        "best_ask": None if quote.best_ask is None else list(quote.best_ask),
                        "last_price_ticks": quote.last_price_ticks,
                        "last_trade_tick": quote.last_trade_tick,
                        "cumulative_volume": quote.cumulative_volume,
                        "cumulative_turnover_minor": quote.cumulative_turnover_minor,
                        "trading_halted": quote.trading_halted,
                        "basis": "actual exchange, post-background and pre-decision",
                    }, symbol=quote.instrument_id)
            elif market_quotes or market_tick is not None:
                raise ValueError("market quote cohort outside intraday formal cadence")
            if len(self._records) + len(staged) > MAX_RECORDS:
                raise ValueError("public catalog exceeds record budget")
            self._records.extend(staged)
            for row in staged:
                for field in ("kind", "symbol", "industry"):
                    value = row[field]
                    if value is not None:
                        self._index.setdefault((field, value), []).append(row["ordinal"])
            self._news = news
            self._corrected = corrected
            self._last = expected
            self._last_market_revision = revision
            self._release_heads.add(len(self._records))
            return len(self._records)

    def query(
        self, *, after: int = 0, through: int | None = None, limit: int = 64,
        kind: RecordKind | None = None, symbol: str | None = None,
        industry: str | None = None, from_day: int | None = None,
        to_day: int | None = None,
    ) -> dict[str, Any]:
        """Page immutable records. Pin returned through on subsequent pages."""
        with self._lock:
            head = len(self._records)
            snapshot = head if through is None else through
            if (
                type(after) is not int or type(snapshot) is not int
                or not 0 <= after <= snapshot <= head or snapshot not in self._release_heads
                or type(limit) is not int
                or not 1 <= limit <= MAX_PAGE
                or (kind is not None and kind not in KINDS)
                or (symbol is not None and symbol not in self._companies)
                or (industry is not None and industry not in INDUSTRIES)
                or (symbol is not None and industry is not None
                    and self._companies[symbol].industry != industry)
            ):
                raise ValueError("invalid catalog cursor or filter")
            # The pinned snapshot cannot be queried as if later releases existed.
            max_day = self._records[snapshot - 1]["release_day"] if snapshot else -121
            for day in (from_day, to_day):
                if day is not None and (type(day) is not int or not -120 <= day <= max_day):
                    raise ValueError("release day outside visible snapshot")
            if from_day is not None and to_day is not None and from_day > to_day:
                raise ValueError("invalid day range")
            page = []
            choices = [
                self._index.get((field, value), [])
                for field, value in (("kind", kind), ("symbol", symbol), ("industry", industry))
                if value is not None
            ]
            if choices:
                # Each posting list is strictly increasing. Search the smallest
                # candidate set and never inspect records beyond pinned head.
                candidates = min(choices, key=len)
                lower = bisect_right(candidates, after)
                upper = bisect_right(candidates, snapshot)
                ordinals = (candidates[i] for i in range(lower, upper))
            else:
                ordinals = (i for i in range(after + 1, snapshot + 1))
            for ordinal in ordinals:
                row = self._records[ordinal - 1]
                if (
                    (kind is not None and row["kind"] != kind)
                    or (symbol is not None and row["symbol"] != symbol)
                    or (industry is not None and row["industry"] != industry)
                    or (from_day is not None and row["release_day"] < from_day)
                    or (to_day is not None and row["release_day"] > to_day)
                ):
                    continue
                page.append(row)
                if len(page) > limit:
                    break
            more = len(page) > limit
            result = page[:limit]
            snapshot_release = None if not snapshot else {
                "day": max_day, "window": self._records[snapshot - 1]["release_window"],
            }
            return {
                "through": snapshot, "snapshot_release": snapshot_release,
                "next_after": result[-1]["ordinal"] if more else snapshot,
                "has_more": more, "records": deepcopy(result),
            }
