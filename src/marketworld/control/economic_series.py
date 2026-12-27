"""Bounded operator-only reads of existing public series, never the live ledger."""
from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from marketworld.control.economics import (
    MAX_MARKET_TAPE_BYTES,
    MIB,
    LiveMarketWindow,
    LiveQuote,
    settings_for,
)
from marketworld.control.registry import InvalidRequest, RunRecord, RunRegistry, RunState
from marketworld.scenarios.intraday_audit import MAX_TAPE_ROW

SeriesBasis = Literal["prehistory-traded", "intraday-quotes"]
MAX_PAGE = 128
HISTORY_DAYS = 120
MAX_HISTORY_BYTES = 8 * MIB
Price = Annotated[int, Field(gt=0, lt=2**63)]
Counter = Annotated[int, Field(ge=0, lt=2**63)]


class TradedHistoryBar(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    day: Annotated[int, Field(ge=-HISTORY_DAYS, le=-1)]
    symbol: str
    open_ticks: Price | None
    high_ticks: Price | None
    low_ticks: Price | None
    close_ticks: Price | None
    volume: Counter
    trade_count: Counter

    @model_validator(mode="after")
    def valid_bar(self) -> TradedHistoryBar:
        prices = (self.open_ticks, self.high_ticks, self.low_ticks, self.close_ticks)
        if self.trade_count == 0:
            if self.volume != 0 or any(p is not None for p in prices):
                raise ValueError("empty bar must preserve null prices")
        elif (
            self.open_ticks is None or self.high_ticks is None
            or self.low_ticks is None or self.close_ticks is None
            or not self.low_ticks <= self.open_ticks <= self.high_ticks
            or not self.low_ticks <= self.close_ticks <= self.high_ticks
            or self.volume < self.trade_count
        ):
            raise ValueError("invalid matched OHLCV")
        return self


class QuoteSeriesPoint(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    market_window: Annotated[int, Field(ge=1, le=720)]
    logical_tick: Annotated[int, Field(ge=1, le=840)]
    quote: LiveQuote


class EconomicSeriesView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str
    run_state: RunState
    symbol: str
    basis: SeriesBasis
    status: Literal["not-ready", "unsupported", "available"]
    history_mode: Literal["reference", "traded-v1", "continuous-v1"]
    planned_points: int
    available_points: int
    next_cursor: int
    has_more: bool
    # Report-commitment matching is not independent semantic replay.
    verification: Literal["unverified", "report-digest-matched"]
    bars: Annotated[list[TradedHistoryBar], Field(max_length=MAX_PAGE)]
    quotes: Annotated[list[QuoteSeriesPoint], Field(max_length=MAX_PAGE)]


def _public_path(registry: RunRegistry, record: RunRecord, name: str) -> Path:
    root = registry.runs_dir.resolve() / record.run_id
    parent = root / "world"
    path = parent / name
    if (
        Path(record.workspace).resolve() != root
        or any(p.is_symlink() or p.is_junction() for p in (root, parent, path))
        or path.resolve() != path
        or (path.exists() and not path.is_file())
    ):
        raise ValueError("invalid public artifact location")
    return path


def _read_bounded(path: Path, maximum: int) -> bytes:
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError("public series exceeds byte budget")
    return raw


def _check_report(
    registry: RunRegistry, record: RunRecord, basis: SeriesBasis, digest: str,
    history_mode: str, count: int, empty_bars: int = 0, trade_count: int = 0,
) -> None:
    report = json.loads(_read_bounded(
        _public_path(registry, record, "report.json"), 8 * MIB,
    ))
    if (
        not isinstance(report, dict) or report.get("status") != "completed"
        or report.get("recovery_verified") is not True
        or report.get("history_mode") != history_mode
    ):
        raise ValueError("completed report differs")
    if basis == "intraday-quotes":
        if (
            count != 720 or report.get("market_windows") != 720
            or report.get("decision_windows") != 180
            or report.get("market_quote_tape_sha256") != digest
        ):
            raise ValueError("market tape commitment differs")
    else:
        history = report.get("traded_prehistory")
        if (
            not isinstance(history, dict) or history.get("mode") != history_mode
            or history.get("history_days") != HISTORY_DAYS
            or history.get("recovery_verified") is not True
            or history.get("missing_bars_are_null") is not True
            or history.get("sessions_per_day") != 1 or history.get("volume_unit") != "shares"
            or history.get("public_bars_sha256") != digest
            or history.get("bars_without_trades") != empty_bars
            or history.get("trade_count") != trade_count
            or history.get("continuous_with_formal_exchange") is not
            (history_mode == "continuous-v1")
        ):
            raise ValueError("prehistory commitment differs")


def economic_series(
    registry: RunRegistry, run_id: str, symbol: str, basis: SeriesBasis,
    after: int = 0, limit: int = MAX_PAGE,
) -> EconomicSeriesView:
    """Ordinal cursor (0 starts): prehistory day = ordinal-121; quotes window = ordinal.

    Status and verification describe the bytes returned, not an independently scored
    run. A consumer must not interpret cumulative quote counters as period OHLCV.
    """
    record = registry.get(run_id)
    settings = settings_for(record)
    symbols = [f"F{i+1:02}" for i in range(settings.world_config().firms)]
    if basis not in ("prehistory-traded", "intraday-quotes") or symbol not in symbols:
        raise InvalidRequest("unknown public series basis or instrument")
    planned = HISTORY_DAYS if basis == "prehistory-traded" else 720
    if type(after) is not int or not 0 <= after <= planned or (
        type(limit) is not int or not 1 <= limit <= MAX_PAGE
    ):
        raise InvalidRequest("public series cursor or limit outside bounds")
    view = EconomicSeriesView(
        run_id=run_id, run_state=record.state, symbol=symbol, basis=basis,
        status="not-ready", history_mode=settings.history_mode, planned_points=planned,
        available_points=0, next_cursor=after, has_more=False,
        verification="unverified", bars=[], quotes=[],
    )
    if (basis == "prehistory-traded" and settings.history_mode == "reference") or (
        basis == "intraday-quotes" and settings.timing_mode != "paced-intraday"
    ):
        view.status = "unsupported"
        view.planned_points = 0
        return view
    if record.state is RunState.QUEUED:
        return view
    completed = record.state is RunState.COMPLETED
    try:
        if basis == "prehistory-traded":
            path = _public_path(registry, record, "public-traded-history.json")
            if not path.exists() and not completed:
                return view
            raw = _read_bounded(path, MAX_HISTORY_BYTES)
            # Existing writer publishes once, without rename. Only a complete JSON
            # array may be read, never an inferred partial historical prefix.
            if not raw.rstrip().endswith(b"]") and not completed:
                return view
            rows = json.loads(raw)
            if not isinstance(rows, list) or len(rows) != HISTORY_DAYS * len(symbols):
                raise ValueError("prehistory roster or day count differs")
            empty_bars = trade_count = 0
            for index, obj in enumerate(rows):
                bar = TradedHistoryBar.model_validate(obj)
                ordinal = index // len(symbols) + 1
                if bar.symbol != symbols[index % len(symbols)] or bar.day != ordinal - 121:
                    raise ValueError("prehistory roster or day sequence differs")
                empty_bars += int(bar.trade_count == 0)
                trade_count += bar.trade_count
                if bar.symbol == symbol and after < ordinal <= after + limit:
                    view.bars.append(bar)
            if completed:
                digest = sha256(json.dumps(
                    rows, sort_keys=True, separators=(",", ":"), allow_nan=False,
                ).encode()).hexdigest()
                _check_report(registry, record, basis, digest, settings.history_mode,
                              HISTORY_DAYS, empty_bars, trade_count)
            view.available_points = HISTORY_DAYS
        else:
            path = _public_path(registry, record, "public-market-tape.jsonl")
            if not path.exists() and not completed:
                return view
            digest_hasher = sha256()
            expected_symbols = set(symbols)
            offset = HISTORY_DAYS if settings.history_mode == "continuous-v1" else 0
            with path.open("rb") as stream:
                # Pin the visible prefix at open so a concurrently growing tape is
                # bounded and a partial final row cannot cross its original boundary.
                stream.seek(0, 2)
                remaining = stream.tell()
                stream.seek(0)
                if remaining > MAX_MARKET_TAPE_BYTES:
                    raise ValueError("market tape exceeds byte budget")
                while remaining:
                    line = stream.readline(min(remaining, MAX_TAPE_ROW + 1))
                    if not line or len(line) > MAX_TAPE_ROW + 1:
                        raise ValueError("invalid market row bytes")
                    remaining -= len(line)
                    if not line.endswith(b"\n"):
                        if completed or remaining or len(line) > MAX_TAPE_ROW:
                            raise ValueError("invalid market tape tail")
                        break
                    digest_hasher.update(line)
                    cohort = LiveMarketWindow.model_validate_json(line)
                    ordinal = view.available_points + 1
                    if (
                        cohort.market_window != ordinal
                        or cohort.logical_tick != ordinal + offset
                        or len(cohort.quotes) != len(symbols)
                        or {q.instrument_id for q in cohort.quotes} != expected_symbols
                        or any(q.revision != cohort.market_revision or (
                            q.last_trade_tick is not None
                            and q.last_trade_tick > cohort.logical_tick
                        ) for q in cohort.quotes)
                    ):
                        raise ValueError("market tape cohort sequence differs")
                    view.available_points = ordinal
                    if after < ordinal <= after + limit:
                        quote = next(q for q in cohort.quotes if q.instrument_id == symbol)
                        view.quotes.append(QuoteSeriesPoint(
                            market_window=ordinal, logical_tick=cohort.logical_tick, quote=quote,
                        ))
            if completed:
                _check_report(registry, record, basis, digest_hasher.hexdigest(),
                              settings.history_mode, view.available_points)
        if completed:
            view.verification = "report-digest-matched"
        if view.available_points:
            view.status = "available"
        view.next_cursor = max(after, min(view.available_points, after + limit))
        view.has_more = view.next_cursor < view.available_points
        return view
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        # Never return parser errors containing arbitrary bytes from a damaged file.
        raise InvalidRequest("public economic series unavailable or invalid") from exc
