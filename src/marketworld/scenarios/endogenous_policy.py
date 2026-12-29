"""Opt-in public-as-of valuation and observed-order-book actor research.

No world, branch, unpublished report, normative reference tick, or shadow
reference is accepted by the actor policy. Public reports retain the original
publication chronology; the reference field is deliberately ignored.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from marketworld.market.accounting import AccountState
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import MarketSnapshot
from marketworld.market.models import Side
from marketworld.scenarios.economic_world import Disclosure, PublicWindow
from marketworld.scenarios.randomness import SeededRandomStreams

if TYPE_CHECKING:
    from marketworld.scenarios.background_market_carry_actor_research import (
        BackgroundTrader, Intent, PriorTradedClose,
    )

PROFILE = "endogenous-public-value-v1"
ALLOCATION = "seeded-value-coverage-v1"
MAX_REPORTS = 20
HORIZONS = (5, 10, 20)
EARNINGS_MULTIPLIERS = (60, 90, 120)
MIN_MARGIN_BPS = 10
MAX_MARGIN_BPS = 30
STALE_TICKS = 4
OLD_TICKS = 24
MIN_SPREAD_BPS = 10
MAX_SPREAD_BPS = 100
MIN_TARGET_BPS = 7500
MAX_TARGET_BPS = 12500


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _extend(previous: str, value: object) -> str:
    return hashlib.sha256(bytes.fromhex(previous) + _canonical(value)).hexdigest()


@dataclass(frozen=True, slots=True)
class VisibleReport:
    effective_day: int
    published_day: int
    equity: int
    income: int
    revenue: int


@dataclass(frozen=True, slots=True)
class ActorPreference:
    horizon: int
    earnings_multiplier: int
    margin_bps: int
    desired_inventory_bps: int


@dataclass(frozen=True, slots=True)
class ObservedMarket:
    center: int
    half_spread: int
    actual_last: int | None
    last_trade_tick: int | None
    book_mid: int | None
    center_source: str


def _price(spec: InstrumentSpec, value: int) -> int:
    return min(spec.max_price_ticks, max(spec.min_price_ticks, value))


def actor_preference(seed: int, participant_id: str) -> ActorPreference:
    rng = SeededRandomStreams(seed).stream(f"endogenous-value-v1:{participant_id}")
    return ActorPreference(
        rng.choice(HORIZONS), rng.choice(EARNINGS_MULTIPLIERS),
        rng.randint(MIN_MARGIN_BPS, MAX_MARGIN_BPS),
        rng.randint(MIN_TARGET_BPS, MAX_TARGET_BPS),
    )


def _genuine_last(snapshot: MarketSnapshot, window: int) -> tuple[int | None, int | None]:
    if snapshot.last_trade_tick is None:
        return None, None
    if (type(snapshot.last_trade_tick) is not int or not 0 <= snapshot.last_trade_tick <= window
            or type(snapshot.last_price_ticks) is not int or snapshot.last_price_ticks <= 0):
        raise ValueError("invalid actual trade observation")
    return snapshot.last_price_ticks, snapshot.last_trade_tick


def _book(snapshot: MarketSnapshot) -> tuple[int | None, int | None]:
    if snapshot.best_bid is None or snapshot.best_ask is None:
        return None, None
    bid, ask = snapshot.best_bid[0], snapshot.best_ask[0]
    if not 0 < bid < ask or snapshot.best_bid[1] <= 0 or snapshot.best_ask[1] <= 0:
        raise ValueError("invalid two-sided observed book")
    return (bid + ask) // 2, max(1, (ask - bid + 1) // 2)


def observed_anchor(spec: InstrumentSpec, snapshot: MarketSnapshot, window: int) -> tuple[int, str]:
    """Observed tape/book only; synthetic genesis is not a real print."""
    last, tick = _genuine_last(snapshot, window)
    mid, _ = _book(snapshot)
    if last is not None and tick is not None and window - tick <= STALE_TICKS:
        if mid is not None:
            return _price(spec, (last + mid) // 2), "recent-print-and-book"
        return _price(spec, last), "recent-print"
    if mid is not None:
        return _price(spec, mid), "observed-book"
    if last is not None:
        return _price(spec, last), "stale-print"
    genesis = spec.initial_price_ticks
    if type(genesis) is not int or genesis <= 0:
        raise ValueError("explicit public genesis required without observable prices")
    return _price(spec, genesis), "public-genesis"


class EndogenousPolicy:
    """Bounded operator-private working state, reconstructible from public and actual tape.

    Consume historical negative days and formal 24-grid rows exactly once.
    The report cache cannot see future disclosures. Rolling digests and
    aggregate counters are bounded; no extra order-book scan or stored actor
    transcript. A subsequent independent reducer must reconstruct full inputs.
    """

    def __init__(self, listed_shares: Mapping[str, int], *, reports_only: bool = False) -> None:
        if type(reports_only) is not bool or not listed_shares or any(
            type(symbol) is not str or not symbol or type(shares) is not int or shares <= 0
            for symbol, shares in listed_shares.items()
        ):
            raise ValueError("invalid public issuer shares")
        self._reports_only = reports_only
        self._shares = dict(sorted(listed_shares.items()))
        self._reports: dict[str, tuple[VisibleReport, ...]] = {s: () for s in self._shares}
        self._tick = 0
        self._market_tick = 0
        self._issuer_sha256 = hashlib.sha256(_canonical(self._shares)).hexdigest()
        self._report_digest = self._issuer_sha256
        self._market_digest = "0" * 64
        self._intent_digest = "0" * 64
        self._submission_digest = "0" * 64
        self._spread: dict[str, int] = {}
        self._market: dict[str, ObservedMarket] = {}
        self._counts: dict[str, Counter[str]] = {}

    @property
    def report_digest(self) -> str:
        return self._report_digest

    def advance_public(self, public: PublicWindow) -> None:
        if type(public) is not PublicWindow:
            raise ValueError("requires one current public row")
        if not self._reports_only and self._market_tick != self._tick:
            raise ValueError("previous public row not consumed by observed market cut")
        logical_tick = self._tick + 1
        expect = (logical_tick - 121, 0) if logical_tick <= 120 else (
            (logical_tick - 121) // 24, (logical_tick - 121) % 24,
        )
        if (type(public.day) is not int or type(public.window) is not int
                or (public.day, public.window) != expect or logical_tick > 840):
            raise ValueError("nonsequential public observation")
        if public.disclosures and public.window != 0:
            raise ValueError("reports released outside daily publication boundary")
        staged = dict(self._reports)
        seen: set[str] = set()
        records: list[tuple[str, VisibleReport]] = []
        for row in public.disclosures:
            if type(row) is not Disclosure or row.symbol not in staged or row.symbol in seen:
                raise ValueError("unknown/duplicate report symbol")
            if (type(row.effective_day) is not int or type(row.published_day) is not int
                    or row.published_day != public.day or row.effective_day != public.day - 2
                    or any(type(v) is not int for v in (
                        row.book_equity_minor, row.income_minor, row.revenue_minor,
                    )) or row.revenue_minor < 0):
                raise ValueError("future, revised, or malformed as-of accounting report")
            old = staged[row.symbol]
            if old and row.effective_day <= old[-1].effective_day:
                raise ValueError("repeated or revised report")
            entry = VisibleReport(row.effective_day, row.published_day, row.book_equity_minor,
                                  row.income_minor, row.revenue_minor)
            staged[row.symbol] = (*old, entry)[-MAX_REPORTS:]
            seen.add(row.symbol)
            records.append((row.symbol, entry))
        digest = _extend(self._report_digest, {
            "tick": logical_tick, "day": public.day, "window": public.window,
            "reports": [asdict(entry) | {"symbol": symbol} for symbol, entry in sorted(records)],
        })
        self._reports, self._tick, self._report_digest = staged, logical_tick, digest

    def valuation(self, spec: InstrumentSpec, prefs: ActorPreference) -> int:
        reports = self._reports[spec.instrument_id]
        if not reports:
            genesis = spec.initial_price_ticks
            if type(genesis) is not int or genesis <= 0:
                raise ValueError("missing public report and public genesis")
            return _price(spec, genesis)
        trailing = reports[-prefs.horizon:]
        total = trailing[-1].equity + prefs.earnings_multiplier * (
            sum(r.income for r in trailing) // len(trailing)
        )
        value = total // self._shares[spec.instrument_id]
        return _price(spec, value)

    def start_market_window(self, specs: Mapping[str, InstrumentSpec],
                            snapshots: Mapping[str, MarketSnapshot], window: int) -> None:
        if (self._reports_only or window != self._tick or window != self._market_tick + 1
                or set(specs) != set(self._shares) or set(snapshots) != set(self._shares)):
            raise ValueError("observed book cut differs from current public window")
        market: dict[str, ObservedMarket] = {}
        spread: dict[str, int] = {}
        for symbol in sorted(specs):
            spec, snap = specs[symbol], snapshots[symbol]
            if spec.instrument_id != symbol or snap.instrument_id != symbol:
                raise ValueError("inconsistent market symbol")
            center, source = observed_anchor(spec, snap, window)
            last, tick = _genuine_last(snap, window)
            mid, observed = _book(snap)
            floor = max(1, center * MIN_SPREAD_BPS // 10_000)
            ceiling = max(floor, center * MAX_SPREAD_BPS // 10_000)
            old = self._spread.get(symbol, floor)
            observed_base = (3 * old + observed) // 4 if observed is not None else old
            base = min(ceiling, max(floor, observed_base))
            # Widen for a stale/no-print market but never force a quote or trade.
            age = window - tick if tick is not None else OLD_TICKS + 1
            widened = (
                base * 2 if age > OLD_TICKS else (base * 3 + 1) // 2 if age > STALE_TICKS
                else base
            )
            spread[symbol] = base
            market[symbol] = ObservedMarket(center, min(ceiling, widened), last, tick, mid, source)
        self._market, self._spread, self._market_tick = market, spread, window
        self._market_digest = _extend(self._market_digest, {
            "tick": window, "observations": {s: asdict(m) for s, m in market.items()},
            "pre_cancel_snapshots": {s: asdict(snapshots[s]) for s in sorted(snapshots)},
        })

    def passive_quantity_cap(self, trader: BackgroundTrader, snapshot: MarketSnapshot,
                             account: AccountState, intent: Intent, seed: int) -> int | None:
        # Formal risk sizing may enlarge a fixed-lot candidate. A passive value
        # quote should not overshoot the individual inventory target solely
        # because the budget is large. A profitable executable trade is bounded
        # by the normal capital/position constraints instead.
        if trader.role != "value":
            return None
        best = snapshot.best_ask if intent.side is Side.BUY else snapshot.best_bid
        executable = best is not None and (
            intent.price_ticks >= best[0] if intent.side is Side.BUY else intent.price_ticks <= best[0]
        )
        if executable:
            return None
        prefs = actor_preference(seed, trader.participant_id)
        target = trader.initial_quantity * prefs.desired_inventory_bps // 10_000
        position = account.positions.get(trader.symbol, 0)
        return max(0, target - position if intent.side is Side.BUY else position - target)

    def reserve_scale(self, trader: BackgroundTrader, spec: InstrumentSpec,
                      snapshot: MarketSnapshot, seed: int, window: int) -> int:
        if trader.role == "value":
            return self.valuation(spec, actor_preference(seed, trader.participant_id))
        return observed_anchor(spec, snapshot, window)[0]

    def intentions(
        self, trader: BackgroundTrader, spec: InstrumentSpec, snapshot: MarketSnapshot,
        seed: int, window: int, account: AccountState, fee_bps: int, sentiment_bps: int,
        momentum_anchor: PriorTradedClose | None,
    ) -> tuple[Intent, ...]:
        # Runtime-local import avoids a circular dependency; unchanged helpers
        # retain actual fee reservation, inventory, and passivity constraints.
        from marketworld.scenarios.background_market_carry_actor_research import (
            Intent, _bounded_price_taker, _carry_affordable_units, _inventory_maker_intents,
        )
        if (window != self._market_tick or window != self._tick
                or trader.symbol != snapshot.instrument_id or trader.symbol != spec.instrument_id
                or account.account_id != trader.participant_id or spec.lot_size != 1
                or not 0 <= fee_bps <= 10_000 or not -10_000 <= sentiment_bps <= 10_000):
            raise ValueError("endogenous policy actor cut differs")
        prefs = actor_preference(seed, trader.participant_id)
        market = self._market[trader.symbol]
        scale = self.reserve_scale(trader, spec, snapshot, seed, window)
        valuation = scale if trader.role == "value" else None
        quantity = trader.lots
        bid = snapshot.best_bid[0] if snapshot.best_bid else None
        ask = snapshot.best_ask[0] if snapshot.best_ask else None
        intents: tuple[Intent, ...] = ()
        if not snapshot.trading_halted:
            if trader.role == "maker":
                intents = _inventory_maker_intents(trader, spec, snapshot, market.center,
                                                   market.half_spread, account, fee_bps)
            elif trader.role == "value":
                margin = fee_bps + prefs.margin_bps
                buy = min(spec.max_price_ticks, scale * (10_000 - margin) // 10_000)
                sell = max(spec.min_price_ticks, (scale * (10_000 + margin) + 9999) // 10_000)
                target = trader.initial_quantity * prefs.desired_inventory_bps // 10_000
                position = account.positions.get(trader.symbol, 0)
                action: tuple[Side, int] | None = None
                if ask is not None and spec.min_price_ticks <= ask <= buy:
                    action = Side.BUY, ask
                elif bid is not None and sell <= bid <= spec.max_price_ticks:
                    action = Side.SELL, bid
                elif position < target and buy >= spec.min_price_ticks:
                    action = Side.BUY, min(buy, ask - 1) if ask is not None else buy
                elif position > target and sell <= spec.max_price_ticks:
                    action = Side.SELL, max(sell, bid + 1) if bid is not None else sell
                if action is not None:
                    side, price = action
                    if spec.min_price_ticks <= price <= spec.max_price_ticks:
                        available = (
                            _carry_affordable_units(spec, price, account.available_cash_minor, fee_bps)
                            if side is Side.BUY else account.available_position(trader.symbol)
                        )
                        cap = self.passive_quantity_cap(
                            trader, snapshot, account, Intent("act", side, price, quantity), seed,
                        )
                        amount = (
                            min(quantity, available, cap) if cap is not None
                            else min(quantity, available)
                        )
                        if amount > 0:
                            intents = (Intent("act", side, price, amount),)
            else:
                # Same actor-window stream, independent of branch and economic truth.
                rng = SeededRandomStreams(seed).stream(
                    f"background-intent:{trader.participant_id}:{window}"
                )
                side: Side | None
                shade = scale * sentiment_bps // 80_000
                if trader.role == "momentum":
                    actual, last_tick = _genuine_last(snapshot, window)
                    if momentum_anchor is not None:
                        if momentum_anchor.completed_through_tick >= window:
                            raise ValueError("momentum reference is not a completed prior boundary")
                        prior = momentum_anchor.price_ticks
                        if prior is None or actual is None:
                            move = 0
                        else:
                            if (
                                momentum_anchor.last_trade_tick is None or last_tick is None
                                or not momentum_anchor.last_trade_tick <= last_tick <= window
                            ):
                                raise ValueError("invalid prior actual traded close")
                            if (momentum_anchor.last_trade_tick == last_tick and actual != prior):
                                raise ValueError("same actual trade has inconsistent price")
                            move = actual - prior + shade
                    else:
                        # Historical opening valuation is explicitly genesis, not a future mark.
                        move = (
                            actual - (spec.initial_price_ticks or actual) + shade
                            if actual is not None else 0
                        )
                    side = Side.BUY if move > 0 else Side.SELL if move < 0 else None
                elif trader.role == "noise":
                    probability = max(1000, min(9000, 5000 + 2 * sentiment_bps))
                    side = Side.BUY if rng.randrange(10_000) < probability else Side.SELL
                elif trader.role == "liquidity":
                    side = Side.BUY if rng.randrange(2) == 0 else Side.SELL
                else:
                    raise ValueError("unsupported endogenous actor role")
                if side is not None:
                    if trader.role == "noise":
                        offset = rng.randint(-2 * market.half_spread, 2 * market.half_spread)
                        price = _price(spec, scale + offset + shade)
                    else:
                        executable = ask if side is Side.BUY else bid
                        price = _price(spec, scale if executable is None else executable)
                    intents = _bounded_price_taker(
                        trader, spec, Intent("act", side, price, quantity), scale, seed, window,
                        account, fee_bps,
                    )
        counts = self._counts.setdefault(trader.role, Counter())
        counts["generations"] += 1
        counts["no_intent"] += int(not intents)
        counts["intents"] += len(intents)
        counts["actual_last_unavailable"] += int(market.actual_last is None)
        counts["genesis_anchor"] += int(market.center_source == "public-genesis")
        counts["missing_reports"] += int(not self._reports[trader.symbol])
        self._intent_digest = _extend(self._intent_digest, {
            "tick": window, "actor": trader.participant_id, "symbol": trader.symbol,
            "role": trader.role,
            "prefs": asdict(prefs), "report_digest": self._report_digest, "valuation": valuation,
            "scale": scale, "market": asdict(market), "snapshot": asdict(snapshot),
            "cash": account.available_cash_minor, "position": account.positions.get(trader.symbol, 0),
            "available": account.available_position(trader.symbol), "fee_bps": fee_bps,
            "sentiment_bps": sentiment_bps,
            "intents": [asdict(i) for i in intents],
        })
        return intents

    def record_submission(self, trader: BackgroundTrader, window: int, intent: Intent,
                          accepted: bool, fills: int) -> None:
        if (window != self._market_tick or type(accepted) is not bool
                or type(fills) is not int or fills < 0 or (not accepted and fills)):
            raise ValueError("submission outside observed cut or invalid receipt")
        counts = self._counts[trader.role]
        counts["submitted"] += 1
        counts["accepted"] += int(accepted)
        counts[f"{intent.side.value}_submitted"] += 1
        counts["submitted_quantity"] += intent.quantity
        counts["submitted_notional"] += intent.quantity * intent.price_ticks
        counts["fills_on_actions"] += fills
        self._submission_digest = _extend(self._submission_digest, {
            "tick": window, "actor": trader.participant_id, "intent": asdict(intent),
            "accepted": accepted, "fills": fills,
        })

    def audit_record(self) -> dict[str, Any]:
        return {
            "profile": PROFILE, "issuer_sha256": self._issuer_sha256,
            "logical_tick": self._tick, "market_tick": self._market_tick,
            "report_digest": self._report_digest, "market_digest": self._market_digest,
            "intent_digest": self._intent_digest, "submission_digest": self._submission_digest,
            "report_counts": {symbol: len(rows) for symbol, rows in self._reports.items()},
            "roles": {role: dict(counts) for role, counts in sorted(self._counts.items())},
        }
