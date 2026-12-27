"""Deterministic synthetic economic fundamentals, distinct from traded prices.

All quantities and monetary flows are integers. This layer is operator-side:
only PublicWindow may be exposed to entrants; future truth is never an input
to published valuation marks. Background traders and matching are not here.
"""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Literal

from marketworld.scenarios.randomness import SeededRandomStreams

BPS = 10_000
INDUSTRIES = ("materials", "energy", "industrial", "technology", "consumer")
# A one-day lag avoids circular simultaneous inputs and models delivery delays.
SUPPLIER = {"materials": "energy", "energy": "industrial", "industrial": "materials",
            "technology": "industrial", "consumer": "technology"}
Scenario = Literal["normal", "speculation", "supply_crisis", "information_noise", "transition"]


@dataclass(frozen=True)
class WorldConfig:
    seed: int
    scenario: Scenario = "normal"
    firms: int = 20
    background_traders: int = 100  # manifest intent only; no traders instantiated
    history_days: int = 120
    trading_days: int = 30
    windows_per_day: int = 6
    initial_participant_cash_minor: int = 100_000_000
    fee_bps: int = 5
    real_seconds: int = 3600
    settlement: Literal["T+0"] = "T+0"

    def __post_init__(self) -> None:
        if type(self.seed) is not int or not 0 <= self.seed < 2**256:
            raise ValueError("invalid seed")
        if type(self.firms) is not int or not 5 <= self.firms <= 100:
            raise ValueError("firm count must be 5..100 and cover all five industries")
        if self.scenario not in ("normal", "speculation", "supply_crisis",
                                 "information_noise", "transition"):
            raise ValueError("unknown scenario")
        if (
            self.history_days != 120 or self.trading_days not in (30, 60)
            or self.windows_per_day not in (6, 24)
        ):
            raise ValueError(
                "economic-world requires 120 history days, 30 or 60 trading days, "
                "and 6 or 24 windows"
            )
        if type(self.background_traders) is not int or not 0 <= self.background_traders <= 1000:
            raise ValueError("background trader count must be 0..1000")
        if (
            self.initial_participant_cash_minor, self.fee_bps, self.real_seconds, self.settlement
        ) != (100_000_000, 5, self.trading_days * 120, "T+0"):
            raise ValueError("unsupported economic-world-v1 product parameters")


@dataclass(frozen=True)
class Firm:
    symbol: str
    industry: str
    capacity: int            # physical units per day
    base_demand: int
    base_price_minor: int    # money per physical unit
    own_cost_minor: int
    fixed_cost_minor: int
    fixed_assets_minor: int
    shares: int


@dataclass(frozen=True)
class Balance:
    cash_minor: int
    debt_minor: int
    inventory_units: int
    inventory_cost_minor: int


@dataclass(frozen=True)
class FirmDay:
    symbol: str
    industry: str
    demand: int
    production: int
    sold: int
    selling_price_minor: int
    input_fill_bps: int
    production_cost_minor: int
    revenue_minor: int
    cogs_minor: int
    operating_expense_minor: int
    interest_minor: int
    net_income_minor: int
    debt_draw_minor: int
    debt_repayment_minor: int
    start: Balance
    end: Balance
    book_equity_minor: int


@dataclass(frozen=True)
class Shock:
    event_id: str
    effective_day: int
    release_day: int
    release_window: int
    industry: str
    capacity_bps: int = BPS
    demand_bps: int = BPS
    duration_days: int = 1
    headline: str = ""
    # News noise is explicitly not a physical shock.
    unverified: bool = False
    # Authored public interpretation, not the private effect magnitude.
    signal_bps: int = 0
    corrects_event_id: str | None = None


@dataclass(frozen=True)
class Disclosure:
    symbol: str
    effective_day: int
    published_day: int
    book_equity_minor: int
    income_minor: int
    revenue_minor: int
    reference_ticks: int


@dataclass(frozen=True)
class PublicNews:
    event_id: str
    headline: str
    unverified: bool
    industry: str
    signal_bps: int
    corrects_event_id: str | None = None


@dataclass(frozen=True)
class PublicWindow:
    day: int
    window: int
    macro_demand_bps: int  # prior day's published macro proxy
    disclosures: tuple[Disclosure, ...]  # newly available only
    news: tuple[PublicNews, ...]
    reference_ticks: tuple[tuple[str, int], ...]  # last-published marks, NOT prices
    index_levels: tuple[tuple[str, int], ...]  # equal-weight reference indices


class PublicSentiment:
    """A deterministic rolling signal using only released public headlines.

    Contributions decay toward zero every elapsed decision window. A public
    correction removes only the indicated *previously published* contribution;
    it does not infer, reveal or reverse an economic truth. Aggregate output is
    clamped to +/-BPS. Signal is belief pressure, not a target stock price.
    """

    def __init__(self, windows_per_day: int = 6) -> None:
        if type(windows_per_day) is not int or windows_per_day < 1:
            raise ValueError("invalid windows per day")
        self.windows_per_day = windows_per_day
        self._position: int | None = None
        self._signals: dict[str, tuple[str, int]] = {}
        self._seen: dict[str, tuple[str, bool]] = {}
        self._corrected: set[str] = set()

    @staticmethod
    def _decay(value: int, elapsed: int) -> int:
        # Truncate toward zero symmetrically, independent of sign. Maximum
        # magnitude is 10,000; stop once zero, even across very long gaps.
        sign = -1 if value < 0 else 1
        magnitude = abs(value)
        for _ in range(elapsed):
            if magnitude == 0:
                break
            magnitude = magnitude * 31 // 32
        return sign * magnitude

    def update(self, window: PublicWindow) -> tuple[tuple[str, int], ...]:
        """Consume each public window once, in increasing time order."""
        if (type(window.day) is not int or type(window.window) is not int
                or not 0 <= window.window < self.windows_per_day):
            raise ValueError("invalid public window")
        position = window.day * self.windows_per_day + window.window
        if self._position is not None and position <= self._position:
            raise ValueError("public windows must increase")
        # Preserve six-session sentiment decay in the finer intraday projection.
        # Three intervening quotes do not accelerate the economic-news clock.
        stride = 4 if self.windows_per_day == 24 else 1
        elapsed = (position // stride - self._position // stride
                   if self._position is not None else 0)
        signals = {
            key: (industry, self._decay(value, elapsed))
            for key, (industry, value) in self._signals.items()
        }
        signals = {key: pair for key, pair in signals.items() if pair[1] != 0}
        # Stage the entire window before committing (malformed corrections
        # cannot consume a position or partially update the visible state).
        seen = self._seen.copy()
        corrected = self._corrected.copy()
        for news in window.news:
            if (not news.event_id or news.event_id in seen
                    or news.industry not in INDUSTRIES or type(news.signal_bps) is not int
                    or not -BPS <= news.signal_bps <= BPS):
                raise ValueError("invalid or duplicate public signal")
            target = news.corrects_event_id
            if target is not None:
                if (news.signal_bps != 0 or target in corrected
                        or self._seen.get(target) != (news.industry, True)):
                    raise ValueError("correction must target an earlier signal in its industry")
                corrected.add(target)
                signals.pop(target, None)
            elif news.signal_bps != 0:
                signals[news.event_id] = (news.industry, news.signal_bps)
            seen[news.event_id] = (news.industry, news.signal_bps != 0)
        self._position = position
        self._signals = signals
        self._seen = seen
        self._corrected = corrected
        sums = dict.fromkeys(INDUSTRIES, 0)
        for industry, value in signals.values():
            sums[industry] += value
        return tuple((industry, max(-BPS, min(BPS, sums[industry]))) for industry in INDUSTRIES)


@dataclass(frozen=True)
class TruthDay:
    day: int
    macro_demand_bps: int
    firms: tuple[FirmDay, ...]


@dataclass(frozen=True)
class EconomicWorld:
    config: WorldConfig
    firms: tuple[Firm, ...]
    private_events: tuple[Shock, ...]
    truth: tuple[TruthDay, ...]
    history: tuple[PublicWindow, ...]
    trading: tuple[PublicWindow, ...]
    schedule_version: str = "fixed-engineering-v1"


def _scenario_events(scenario: Scenario) -> tuple[Shock, ...]:
    if scenario == "normal":
        return ()
    if scenario == "supply_crisis":
        return (Shock("material-disruption", 5, 7, 1, "materials", capacity_bps=3500,
                      duration_days=8, headline="Material producers disclose production outage",
                      signal_bps=-1800),)
    if scenario == "speculation":
        # Intentional information-only signal; actual speculative trading requires
        # a background trading policy and is not modeled by changing fundamentals.
        return (Shock("speculative-rumor", 4, 4, 2, "technology",
                      headline="Unverified rumor of technology demand surge", unverified=True,
                      signal_bps=2200),)
    if scenario == "information_noise":
        return (Shock("unverified-supply-claim", 2, 2, 4, "energy",
                      headline="Unverified report of energy disruption", unverified=True,
                      signal_bps=-1600),
                Shock("supply-correction", 5, 5, 2, "energy",
                      headline="Energy disruption report not substantiated",
                      corrects_event_id="unverified-supply-claim"))
    return (Shock("transition-demand", 4, 6, 0, "consumer", demand_bps=7000,
                  duration_days=20, headline="Consumer sector reports structural demand decline",
                  signal_bps=-1200),
            Shock("transition-investment", 4, 6, 0, "technology", demand_bps=14000,
                  duration_days=20, headline="Technology sector reports stronger demand",
                  signal_bps=1500))


def build_firms(config: WorldConfig) -> tuple[Firm, ...]:
    streams = SeededRandomStreams(config.seed)
    firms = []
    for i in range(config.firms):
        rng = streams.stream(f"economic-v1-firm-spec-{i+1:02}")
        capacity = rng.randint(800, 1400)
        price = rng.randint(900, 1800)
        firms.append(Firm(f"F{i+1:02}", INDUSTRIES[i % len(INDUSTRIES)],
                          capacity, capacity * rng.randint(78, 98) // 100,
                          price, price * 52 // 100, capacity * price // 20,
                          capacity * price * 130, 100_000))
    return tuple(firms)


def _reference(firm: Firm, balance: Balance, income: int, day: int) -> Disclosure:
    equity = firm.fixed_assets_minor + balance.cash_minor + balance.inventory_cost_minor
    equity -= balance.debt_minor
    # Conservative transparent reference mark: reported book + 90 days trailing
    # normalized margin, clipped to positive integer ticks. No trade execution.
    ticks = max(1, (equity + income * 90) // firm.shares)
    return Disclosure(firm.symbol, day, day + 2, equity, income, 0, ticks)


def _step(firm: Firm, old: Balance, macro: int, industry_demand: int, capacity_bps: int,
          input_fill: int, input_price: int, noise: int) -> FirmDay:
    demand = firm.base_demand * macro * industry_demand * noise // (BPS**3)
    production = min(firm.capacity * capacity_bps // BPS,
                     firm.capacity * input_fill // BPS,
                     max(0, demand + firm.capacity // 5 - old.inventory_units))
    price = firm.base_price_minor * max(7500, min(14500, BPS
        + (demand - production - old.inventory_units) * 2000 // firm.capacity)) // BPS
    cost_per_unit = firm.own_cost_minor + input_price // 5
    spend = production * cost_per_unit
    stock = old.inventory_units + production
    stock_cost = old.inventory_cost_minor + spend
    sales = min(stock, demand)
    cogs = stock_cost * sales // stock if stock else 0
    revenue = sales * price
    interest = old.debt_minor * 5 // BPS
    profit = revenue - cogs - firm.fixed_cost_minor - interest
    cash = old.cash_minor + revenue - spend - firm.fixed_cost_minor - interest
    draw = max(0, -cash)
    cash += draw
    debt = old.debt_minor + draw
    reserve = firm.fixed_cost_minor * 20
    repay = min(debt, max(0, cash - reserve))
    debt -= repay
    cash -= repay
    end = Balance(cash, debt, stock - sales, stock_cost - cogs)
    return FirmDay(firm.symbol, firm.industry, demand, production, sales, price, input_fill,
                   spend, revenue, cogs, firm.fixed_cost_minor, interest, profit, draw, repay,
                   old, end,
                   firm.fixed_assets_minor + cash + end.inventory_cost_minor - debt)


def generate_world(
    config: WorldConfig, *, schedule_version: str = "fixed-engineering-v1",
) -> EconomicWorld:
    """Generate immutable private truth + public history/180 window projections.

    One step per day; disclosure is two days after accounting close. Each
    trading-day window carries last-published marks and only newly released
    disclosure/news. Operator must release windows sequentially, never this object.
    """
    firms = build_firms(config)
    if schedule_version == "fixed-engineering-v1":
        events = _scenario_events(config.scenario)
    elif schedule_version == "stochastic-shock-v1-research":
        from marketworld.scenarios.stochastic_schedule import stochastic_events
        events = stochastic_events(config)
    else:
        raise ValueError("unsupported schedule version")
    streams = SeededRandomStreams(config.seed)
    balances = {f.symbol: Balance(f.fixed_cost_minor * 25, f.fixed_cost_minor * 5, 0, 0)
                for f in firms}
    start = -config.history_days
    published = {f.symbol: _reference(f, balances[f.symbol], 0, start - 2) for f in firms}
    base_marks = {key: value.reference_ticks for key, value in published.items()}
    reports: dict[int, list[Disclosure]] = defaultdict(list)
    trailing_income: dict[str, deque[int]] = defaultdict(lambda: deque(maxlen=20))
    previous_fill = dict.fromkeys(INDUSTRIES, BPS)
    previous_prices = {
        sector: sum(f.base_price_minor for f in firms if f.industry == sector)
        // sum(f.industry == sector for f in firms) for sector in INDUSTRIES
    }
    prior_macro = BPS
    truth: list[TruthDay] = []
    history: list[PublicWindow] = []
    trading: list[PublicWindow] = []
    release_stride = config.windows_per_day // 6
    for day in range(start, config.trading_days):
        arrivals = tuple(reports.pop(day, []))
        published.update({r.symbol: r for r in arrivals})
        marks = tuple((f.symbol, published[f.symbol].reference_ticks) for f in firms)
        # Ratios weighted equally against the fixed starting marks, indices in basis points.
        indices = []
        for sector in ("composite", *INDUSTRIES):
            ratios = [published[f.symbol].reference_ticks * BPS // base_marks[f.symbol]
                      for f in firms if sector == "composite" or f.industry == sector]
            indices.append((sector, sum(ratios) // len(ratios)))
        for w in range(config.windows_per_day if day >= 0 else 1):
            news = tuple(PublicNews(e.event_id, e.headline, e.unverified, e.industry,
                                    e.signal_bps, e.corrects_event_id)
                         for e in events if (
                             e.release_day, e.release_window * release_stride
                         ) == (day, w))
            view = PublicWindow(day, w, prior_macro, arrivals if w == 0 else (),
                                news, marks, tuple(indices))
            (trading if day >= 0 else history).append(view)
        macro_rng = streams.stream("economic-v1-macro-demand")
        macro = max(8500, min(11500, prior_macro + macro_rng.randint(-160, 160)))
        rows = []
        for firm in firms:
            capacity_bps = industry_demand = BPS
            for e in events:
                if (e.industry == firm.industry and not e.unverified
                        and e.effective_day <= day < e.effective_day + e.duration_days):
                    capacity_bps = capacity_bps * e.capacity_bps // BPS
                    industry_demand = industry_demand * e.demand_bps // BPS
            rng = streams.stream(f"economic-v1-demand-{firm.symbol}")
            supplier = SUPPLIER[firm.industry]
            item = _step(firm, balances[firm.symbol], macro, industry_demand, capacity_bps,
                         previous_fill[supplier], previous_prices[supplier],
                         rng.randint(9500, 10500))
            rows.append(item)
            balances[firm.symbol] = item.end
            income = trailing_income[firm.symbol]
            income.append(item.net_income_minor)
            report = _reference(firm, item.end, sum(income) // len(income), day)
            reports[report.published_day].append(
                Disclosure(report.symbol, day, report.published_day, report.book_equity_minor,
                           item.net_income_minor, item.revenue_minor, report.reference_ticks))
        for sector in INDUSTRIES:
            cohort = [r for r in rows if r.industry == sector]
            previous_fill[sector] = min(BPS, BPS * sum(r.sold for r in cohort)
                                        // max(1, sum(r.demand for r in cohort)))
            previous_prices[sector] = sum(r.selling_price_minor for r in cohort) // len(cohort)
        truth.append(TruthDay(day, macro, tuple(rows)))
        prior_macro = macro
    return EconomicWorld(config, firms, events, tuple(truth), tuple(history), tuple(trading),
                         schedule_version)
