"""Versioned actual-settlement economic world feeding existing public windows."""

from __future__ import annotations

import json
from collections import defaultdict, deque
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Final

from marketworld.scenarios.economic_network import MAX_UNITS, InputRequest, NetworkFirm
from marketworld.scenarios.economic_world import (
    BPS,
    INDUSTRIES,
    Disclosure,
    Firm,
    PublicNews,
    PublicWindow,
    Shock,
    WorldConfig,
    _scenario_events,
    build_firms,
)
from marketworld.scenarios.network_accounting import (
    ACCOUNTING_VERSION,
    AccountedDay,
    AccountedFirm,
    AccountedNetwork,
    CompanyAccount,
    Inventory,
    audit_accounted_days,
)
from marketworld.scenarios.physical_shock_contract import PhysicalShock
from marketworld.scenarios.randomness import SeededRandomStreams

WORLD_MODEL: Final = ACCOUNTING_VERSION
MAX_LEDGER_LINE = 2 * 1024 * 1024


def _canonical(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


@dataclass(frozen=True, slots=True)
class NetworkWorld:
    config: WorldConfig
    firms: tuple[Firm, ...]
    private_events: tuple[Shock, ...]
    network_firms: tuple[AccountedFirm, ...]
    opening: tuple[CompanyAccount, ...]
    opening_external_cash_minor: int
    truth: tuple[AccountedDay, ...]
    history: tuple[PublicWindow, ...]
    trading: tuple[PublicWindow, ...]
    summary: dict[str, int]
    schedule_version: str = "fixed-engineering-v1"

    def ledger_chunks(self) -> Iterator[bytes]:
        yield (
            _canonical(
                {
                    "version": WORLD_MODEL,
                    "config": asdict(self.config),
                    **({"schedule_version": self.schedule_version,
                        "schedule_sha256": sha256(
                            _canonical([asdict(e) for e in self.private_events])
                        ).hexdigest()}
                       if self.schedule_version != "fixed-engineering-v1" else {}),
                    "firms": [asdict(f) for f in self.network_firms],
                    "opening": [asdict(a) for a in self.opening],
                    "opening_external_cash_minor": self.opening_external_cash_minor,
                }
            )
            + b"\n"
        )
        for day in self.truth:
            raw = _canonical(asdict(day)) + b"\n"
            if len(raw) > MAX_LEDGER_LINE:
                raise ValueError("accounted daily ledger exceeds evidence line budget")
            yield raw

    @property
    def ledger_sha256(self) -> str:
        digest = sha256()
        for chunk in self.ledger_chunks():
            digest.update(chunk)
        return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class _ResearchServiceProjection(NetworkWorld):
    """Internal service projection, never accepted by ordinary ledger writers/verifiers."""


@dataclass(frozen=True, slots=True)
class _NominalDemandProjection(NetworkWorld):
    competitive_ask_enabled: bool = False


@dataclass(frozen=True, slots=True)
class _NominalPhysicalProjection(NetworkWorld):
    """Explicit composed research profile; no legacy writer accepts this type."""
    physical_shock: PhysicalShock | None = None

    def ledger_chunks(self) -> Iterator[bytes]:
        chunks = NetworkWorld.ledger_chunks(self)
        header = json.loads(next(chunks))
        header["version"] = NOMINAL_PHYSICAL_VERSION
        header["research"] = {
            "start_absolute_day": self.config.history_days,
            "nominal_budget_rule": "existing-current-exogenous-units-times-genesis-goods-ask-v1",
            "competitive_ask_enabled": True,
            "physical_shock": asdict(self.physical_shock) if self.physical_shock else None,
            "eligibility": "research-only-not-a-competitive-trial",
        }
        yield _canonical(header) + b"\n"
        yield from chunks


@dataclass(frozen=True, slots=True)
class _CompetitiveAskProjection(NetworkWorld):
    """Explicit research-only goods repricing; ordinary ledger writer rejects type."""


@dataclass(frozen=True, slots=True)
class _PhysicalDirectorProjection(NetworkWorld):
    """Private physical director projection; ordinary writer rejects this type."""


def _genesis(
    config: WorldConfig,
    firms: tuple[Firm, ...],
) -> tuple[tuple[AccountedFirm, ...], tuple[CompanyAccount, ...], int]:
    # One input source per non-primary firm; no circular production dependency.
    by_sector = {sector: [f for f in firms if f.industry == sector] for sector in INDUSTRIES}
    sources = {
        "industrial": [
            by_sector["materials" if i % 2 == 0 else "energy"][i // 2]
            for i in range(len(by_sector["industrial"]))
        ],
        "technology": by_sector["industrial"],
        "consumer": by_sector["technology"],
    }
    built: dict[str, AccountedFirm] = {}
    accounts: dict[str, CompanyAccount] = {}
    for sector in INDUSTRIES:
        for i, f in enumerate(by_sector[sector]):
            primary = sector in ("materials", "energy")
            supplier = None if primary else sources[sector][i % len(sources[sector])].symbol
            conversion = max(1, f.own_cost_minor // 2)
            input_price = (
                max(1, f.base_price_minor // 6)
                if supplier is None
                else built[supplier].physical.ask_minor_per_unit
            )
            ask = max(
                f.base_price_minor, input_price + conversion + max(1, f.base_price_minor // 5)
            )
            spec = AccountedFirm(
                NetworkFirm(f.symbol, supplier, f.capacity, 1, ask, f.capacity * 2),
                conversion,
                f.fixed_cost_minor,
                f.fixed_assets_minor,
            )
            built[f.symbol] = spec
            # Explicitly seeded inventory capital, not a sale/receipt or ghost
            # production. Raw is finite and may exhaust under a longer horizon.
            raw_units = 2 * f.capacity * (config.history_days + config.trading_days)
            material = Inventory(f.capacity * 2, f.capacity * 2 * input_price)
            accounts[f.symbol] = CompanyAccount(
                f.symbol,
                f.capacity * ask * 30,
                Inventory(raw_units, raw_units * input_price) if primary else Inventory(),
                Inventory() if primary else material,
                Inventory(),
                Inventory(f.capacity, f.capacity * (input_price + conversion)),
                f.fixed_assets_minor,
            )
    # Finite consumer/service wallet, replenished exclusively by actual paid
    # services. No implicit credit, external injections or same-day funding.
    wallet = 25 * sum(
        f.physical.capacity_units * f.physical.ask_minor_per_unit for f in built.values()
    )
    return (
        tuple(built[s] for s in sorted(built)),
        tuple(accounts[s] for s in sorted(accounts)),
        wallet,
    )


def generate_network_world(
    config: WorldConfig, *, schedule_version: str = "fixed-engineering-v1",
) -> NetworkWorld:
    """Full immutable operator ledger; only current PublicWindow crosses boundary."""
    return _generate_network_world(config, schedule_version=schedule_version)


def _independent_nominal_budgets(
    config: WorldConfig, firms: tuple[Firm, ...], specs: tuple[AccountedFirm, ...],
    *, physical_shock: PhysicalShock | None = None,
) -> dict[int, dict[str, int]]:
    """Seed/day exogenous demand reconstruction, independent of market prices/ledger."""
    events = _scenario_events(config.scenario)
    streams = SeededRandomStreams(config.seed)
    genesis = {x.symbol: x.physical.ask_minor_per_unit for x in specs}
    share = dict(zip(INDUSTRIES, (3000, 5000, 2500, 3000, BPS), strict=True))
    macro = BPS
    schedule = {}
    for day in range(-config.history_days, config.trading_days):
        macro = min(11500, max(8500, macro + streams.stream("network-v2-macro").randint(-160, 160)))
        row = {}
        for f in firms:
            rate = BPS
            for event in events:
                if (not event.unverified and event.industry == f.industry
                        and event.effective_day <= day < event.effective_day + event.duration_days):
                    rate = rate * event.demand_bps // BPS
            if physical_shock is not None and (
                physical_shock.effective_day <= day < physical_shock.effective_day + physical_shock.duration_days
                and physical_shock.target == (f.industry if physical_shock.target_kind == "industry" else f.symbol)
            ):
                rate = rate * physical_shock.demand_bps // BPS
            noise = streams.stream(f"network-v2-demand-{f.symbol}").randint(9500, 10500)
            units = f.base_demand * macro * rate * noise * share[f.industry] // (BPS**4)
            row[f.symbol] = units * genesis[f.symbol]
        if day >= 0:
            schedule[config.history_days + day] = row
    return schedule


def _generate_network_world(
    config: WorldConfig, *, schedule_version: str = "fixed-engineering-v1",
    service_schedule: Mapping[int, int] | None = None,
    physical_shock: PhysicalShock | None = None,
    competitive_ask_research: bool = False,
    nominal_final_demand_research: bool = False,
    nominal_physical_profile: str | None = None,
) -> NetworkWorld:
    """Internal distinct research primitives; no unstated mixed event schedule."""
    if nominal_physical_profile is not None and (
        nominal_physical_profile != NOMINAL_PHYSICAL_VERSION
        or competitive_ask_research is not True or nominal_final_demand_research is not True
        or service_schedule is not None or schedule_version != "fixed-engineering-v1"
        or config.scenario != "normal"
    ):
        raise ValueError("invalid explicit nominal physical profile")
    if (type(competitive_ask_research) is not bool or type(nominal_final_demand_research) is not bool) or ((competitive_ask_research or nominal_final_demand_research) and (
        service_schedule is not None or (physical_shock is not None and nominal_physical_profile is None)
        or schedule_version != "fixed-engineering-v1"
        or config.scenario not in ("normal", "transition")
    )):
        raise ValueError("competitive ask requires isolated canonical normal/transition research")
    if service_schedule is not None:
        if schedule_version != "fixed-engineering-v1":
            raise ValueError("stochastic and service schedules cannot be combined")
        if config.scenario != "normal":
            raise ValueError("service research requires canonical normal comparator")
        service_schedule = dict(service_schedule)
    firms = build_firms(config)
    if physical_shock is not None:
        if service_schedule is not None or schedule_version != "fixed-engineering-v1":
            raise ValueError("physical director cannot compose with other research schedules")
        if type(physical_shock) is not PhysicalShock:
            raise ValueError("exact typed physical shock required")
        physical_shock.validate(config, firms)
    firm_service_schedule: dict[int, dict[str, int]] = {}
    specs, opening, wallet = _genesis(config, firms)
    independent_budgets = (_independent_nominal_budgets(config, firms, specs, physical_shock=physical_shock)
                           if nominal_final_demand_research else {})
    opening_accounts = {a.symbol: a for a in opening}
    by_spec = {f.symbol: f for f in specs}
    network = AccountedNetwork(
        specs, opening, wallet,
        competitive_ask_start_day=config.history_days if competitive_ask_research else None,
    )
    if schedule_version == "fixed-engineering-v1":
        events = _scenario_events(config.scenario)
    elif schedule_version == "stochastic-shock-v1-research":
        from marketworld.scenarios.stochastic_schedule import stochastic_events
        events = stochastic_events(config)
    else:
        raise ValueError("unsupported schedule version")
    streams = SeededRandomStreams(config.seed)
    start = -config.history_days
    published = {
        f.symbol: Disclosure(
            f.symbol,
            start - 2,
            start,
            opening_accounts[f.symbol].equity_minor,
            0,
            0,
            max(1, opening_accounts[f.symbol].equity_minor // f.shares),
        )
        for f in firms
    }
    base_marks = {s: d.reference_ticks for s, d in published.items()}
    reports: dict[int, list[Disclosure]] = defaultdict(list)
    trailing: dict[str, deque[int]] = defaultdict(lambda: deque(maxlen=20))
    prior_macro = BPS
    truth = []
    history: list[PublicWindow] = []
    trading: list[PublicWindow] = []
    release_stride = config.windows_per_day // 6
    for day in range(start, config.trading_days):
        releases = tuple(reports.pop(day, []))
        published.update({d.symbol: d for d in releases})
        marks = tuple((f.symbol, published[f.symbol].reference_ticks) for f in firms)
        indices = []
        for sector in ("composite", *INDUSTRIES):
            ratios = [
                published[f.symbol].reference_ticks * BPS // base_marks[f.symbol]
                for f in firms
                if sector == "composite" or f.industry == sector
            ]
            indices.append((sector, sum(ratios) // len(ratios)))
        for window in range(config.windows_per_day if day >= 0 else 1):
            news = tuple(
                PublicNews(
                    e.event_id,
                    e.headline,
                    e.unverified,
                    e.industry,
                    e.signal_bps,
                    e.corrects_event_id,
                )
                for e in events
                if (e.release_day, e.release_window * release_stride) == (day, window)
            )
            if physical_shock is not None and (day, window) == (
                physical_shock.release_day, physical_shock.release_window,
            ):
                # Factual neutral disclosure of operator-applied physical rates, not a signal.
                sectors = sorted({f.industry for f in firms if physical_shock.targets(f)})
                news += tuple(
                    PublicNews(
                        f"physical-director-{sector}",
                        f"Physical change {physical_shock.target}; capacity "
                        f"{physical_shock.capacity_bps} bps, "
                        f"demand {physical_shock.demand_bps} bps, "
                        f"service {physical_shock.service_bps} bps; "
                        f"effective day {physical_shock.effective_day} for "
                        f"{physical_shock.duration_days} days.",
                        False, sector, 0,
                    ) for sector in sectors
                )
            public = PublicWindow(
                day,
                window,
                prior_macro,
                releases if window == 0 else (),
                news,
                marks,
                tuple(indices),
            )
            (history if day < 0 else trading).append(public)
        macro = max(
            8500, min(11500, prior_macro + streams.stream("network-v2-macro").randint(-160, 160))
        )
        capacity_limits = {}
        final_demand = {}
        requests = []
        firm_rates = {}
        for firm in firms:
            spec = by_spec[firm.symbol].physical
            account = network.account(firm.symbol)
            cap = demand_bps = BPS
            for event in events:
                if (
                    not event.unverified
                    and event.industry == firm.industry
                    and event.effective_day <= day < event.effective_day + event.duration_days
                ):
                    cap = cap * event.capacity_bps // BPS
                    demand_bps = demand_bps * event.demand_bps // BPS
            if physical_shock is not None and physical_shock.active(day, firm):
                cap = cap * physical_shock.capacity_bps // BPS
                demand_bps = demand_bps * physical_shock.demand_bps // BPS
                firm_rates[firm.symbol] = physical_shock.service_bps
            # No produce-on-paper: capacity is an upper bound, physical stocks
            # and paid services determine actual output. A finite buffer avoids
            # unbounded production into unsold stock.
            capacity_limits[firm.symbol] = min(
                firm.capacity * cap // BPS,
                max(0, 2 * firm.capacity - account.output.units),
            )
            share = {
                "materials": 3000,
                "energy": 5000,
                "industrial": 2500,
                "technology": 3000,
                "consumer": BPS,
            }[firm.industry]
            noise = streams.stream(f"network-v2-demand-{firm.symbol}").randint(9500, 10500)
            final_demand[firm.symbol] = (
                firm.base_demand * macro * demand_bps * noise * share // BPS**4
            )
            if spec.input_supplier is not None:
                requests.append(
                    InputRequest(
                        firm.symbol,
                        spec.input_supplier,
                        network.next_day - 1,
                        max(0, 2 * firm.capacity - account.input.units - account.in_transit.units),
                    )
                )
        if nominal_final_demand_research and day >= 0:
            # Preserve the original current-day exogenous demand draw; the
            # nominal ceiling is not newly minted cash or a per-firm wallet.
            nominal = {s: units * by_spec[s].physical.ask_minor_per_unit
                       for s, units in final_demand.items()}
            if nominal != independent_budgets[network.next_day]:
                raise ValueError("live nominal budget differs from independent seeded reconstruction")
            current = {o.supplier: o for o in network.offers}
            if set(current) != set(nominal) or any(
                o.published_day != network.next_day - 1 or o.price_minor_per_unit <= 0
                for o in current.values()
            ):
                raise ValueError("stale or missing paid goods opening quote")
            final_demand = {s: min(MAX_UNITS, amount // current[s].price_minor_per_unit)
                            for s, amount in nominal.items()}
        if firm_rates:
            firm_service_schedule[network.next_day] = firm_rates
        record = network.advance(
            network.next_day,
            requests,
            final_demand,
            capacity_limits=capacity_limits,
            service_bps=(service_schedule or {}).get(network.next_day, BPS),
            firm_service_bps=firm_rates,
        )
        truth.append(record)
        rows = {r.symbol: r for r in record.flows}
        for firm in firms:
            row = rows[firm.symbol]
            income = trailing[firm.symbol]
            income.append(row.net_income_minor)
            mark = max(
                1, (row.closing.equity_minor + (sum(income) // len(income)) * 90) // firm.shares
            )
            reports[day + 2].append(
                Disclosure(
                    firm.symbol,
                    day,
                    day + 2,
                    row.closing.equity_minor,
                    row.net_income_minor,
                    row.revenue_minor,
                    mark,
                )
            )
        prior_macro = macro
    if nominal_physical_profile is not None:
        # Independent schedule derives from committed shock, not the recorded cap/rate.
        independent_rates = _audit_nominal_physical_limits(config, firms, opening, tuple(truth), physical_shock)
        if firm_service_schedule != independent_rates:
            raise ValueError("live physical service schedule differs from independent schedule")
        firm_service_schedule = independent_rates
    summary = audit_accounted_days(
        specs, opening, wallet, truth, service_schedule=service_schedule,
        firm_service_schedule=firm_service_schedule,
        competitive_ask_start_day=config.history_days if competitive_ask_research else None,
        nominal_final_budget_schedule=independent_budgets if nominal_final_demand_research else None,
    )
    if nominal_physical_profile is not None:
        world_type: type[NetworkWorld] = _NominalPhysicalProjection
    elif physical_shock is not None:
        world_type = _PhysicalDirectorProjection
    else:
        world_type = (_NominalDemandProjection if nominal_final_demand_research else
                      _CompetitiveAskProjection if competitive_ask_research else
                      _ResearchServiceProjection if service_schedule is not None else NetworkWorld)
    return world_type(
        config,
        firms,
        events,
        specs,
        opening,
        wallet,
        tuple(truth),
        tuple(history),
        tuple(trading),
        summary,
        schedule_version,
        **({"physical_shock": physical_shock} if nominal_physical_profile is not None else
           {"competitive_ask_enabled": competitive_ask_research} if nominal_final_demand_research else {}),
    )


COMPETITIVE_ASK_VERSION: Final = "economic-network-accounting-v2-competitive-ask-v1-research"


def generate_competitive_ask_world(config: WorldConfig) -> NetworkWorld:
    return _generate_network_world(config, competitive_ask_research=True)


def _competitive_chunks(world: NetworkWorld) -> Iterator[bytes]:
    if type(world) is not _CompetitiveAskProjection:
        raise ValueError("competitive ask ledger requires exact research type")
    chunks = world.ledger_chunks()
    header = json.loads(next(chunks))
    header["version"] = COMPETITIVE_ASK_VERSION
    header["research"] = {
        "start_absolute_day": world.config.history_days,
        "offer_basis": "actual opening offer quantity and settled paid sales",
        "rule": "sellthrough-lt50-down99-gt80-up101-floor-clamp50-150-genesis-v1",
        "eligibility": "research-only-not-a-competitive-trial",
    }
    yield _canonical(header) + b"\n"
    yield from chunks


def write_competitive_ask_ledger(world: NetworkWorld, path: Path) -> str:
    digest = sha256()
    with path.open("xb") as stream:
        for chunk in _competitive_chunks(world):
            stream.write(chunk)
            digest.update(chunk)
    return digest.hexdigest()


def verify_competitive_ask_ledger(
    config: WorldConfig, path: Path,
) -> tuple[str, NetworkWorld]:
    regenerated = generate_competitive_ask_world(config)
    digest = sha256()
    with path.open("rb") as stream:
        for expected in _competitive_chunks(regenerated):
            if stream.readline(MAX_LEDGER_LINE + 1) != expected:
                raise ValueError("retained competitive ask ledger differs")
            digest.update(expected)
        if stream.read(1):
            raise ValueError("unexpected trailing competitive ask ledger")
    return digest.hexdigest(), regenerated


NOMINAL_DEMAND_VERSION: Final = "economic-network-accounting-v2-final-demand-nominal-budget-v1-research"


def generate_nominal_final_demand_world(
    config: WorldConfig, *, competitive_ask: bool = True,
) -> NetworkWorld:
    return _generate_network_world(config, competitive_ask_research=competitive_ask,
                                   nominal_final_demand_research=True)


def _nominal_chunks(world: NetworkWorld) -> Iterator[bytes]:
    if type(world) is not _NominalDemandProjection:
        raise ValueError("nominal demand ledger requires exact research type")
    chunks = world.ledger_chunks()
    header = json.loads(next(chunks))
    header["version"] = NOMINAL_DEMAND_VERSION
    header["research"] = {
        "start_absolute_day": world.config.history_days,
        "nominal_budget_rule": "existing-current-exogenous-units-times-genesis-goods-ask-v1",
        "desired_units_rule": "floor-nominal-budget-over-current-opening-goods-ask-capped-max-units-v1",
        "competitive_ask_enabled": world.competitive_ask_enabled,
        "eligibility": "research-only-not-a-competitive-trial",
    }
    yield _canonical(header) + b"\n"
    yield from chunks


def write_nominal_final_demand_ledger(world: NetworkWorld, path: Path) -> str:
    digest = sha256()
    with path.open("xb") as stream:
        for chunk in _nominal_chunks(world):
            stream.write(chunk)
            digest.update(chunk)
    return digest.hexdigest()


def verify_nominal_final_demand_ledger(config: WorldConfig, path: Path) -> tuple[str, NetworkWorld]:
    regenerated = generate_nominal_final_demand_world(config)
    digest = sha256()
    with path.open("rb") as stream:
        for expected in _nominal_chunks(regenerated):
            if stream.readline(MAX_LEDGER_LINE + 1) != expected:
                raise ValueError("retained nominal final demand ledger differs")
            digest.update(expected)
        if stream.read(1):
            raise ValueError("unexpected trailing nominal final demand ledger")
    return digest.hexdigest(), regenerated


def write_network_ledger(world: NetworkWorld, path: Path) -> str:
    if type(world) is not NetworkWorld:
        raise ValueError(
            "ordinary network ledger requires canonical NetworkWorld, not service research",
        )
    digest = sha256()
    with path.open("xb") as stream:
        for chunk in world.ledger_chunks():
            stream.write(chunk)
            digest.update(chunk)
    return digest.hexdigest()


def verify_network_ledger(world: NetworkWorld, path: Path) -> tuple[str, NetworkWorld]:
    """Rebuild independently from committed config and compare exact private bytes."""
    if type(world) is not NetworkWorld:
        raise ValueError(
            "ordinary network ledger requires canonical NetworkWorld, not service research",
        )
    regenerated = (
        generate_network_world(world.config)
        if world.schedule_version == "fixed-engineering-v1"
        else generate_network_world(world.config, schedule_version=world.schedule_version)
    )
    if regenerated != world:
        raise ValueError("regenerated network world differs")
    digest = sha256()
    with path.open("rb") as stream:
        for expected in regenerated.ledger_chunks():
            if stream.readline(MAX_LEDGER_LINE + 1) != expected:
                raise ValueError("retained network ledger differs")
            digest.update(expected)
        if stream.read(1):
            raise ValueError("network ledger contains unexpected trailing evidence")
    return digest.hexdigest(), regenerated


NOMINAL_PHYSICAL_VERSION: Final = "economic-network-accounting-v2-nominal-physical-v1-research"


def _audit_nominal_physical_limits(
    config: WorldConfig, firms: tuple[Firm, ...], opening: tuple[CompanyAccount, ...],
    truth: tuple[AccountedDay, ...], shock: PhysicalShock | None,
) -> dict[int, dict[str, int]]:
    """Independent cap/service schedule from committed shock & reconciled opening stocks."""
    if config.scenario != "normal" or len(truth) != config.history_days + config.trading_days:
        raise ValueError("invalid nominal physical audit horizon")
    stocks = {a.symbol: a.output.units for a in opening}
    schedule = {}
    for index, record in enumerate(truth):
        day = index - config.history_days
        rates = {}
        expected_limits = {}
        for f in firms:
            active = shock is not None and (
                shock.effective_day <= day < shock.effective_day + shock.duration_days
                and shock.target == (f.industry if shock.target_kind == "industry" else f.symbol)
            )
            multiplier = shock.capacity_bps if shock is not None and active else BPS
            if shock is not None and active:
                rates[f.symbol] = shock.service_bps
            expected_limits[f.symbol] = min(f.capacity * multiplier // BPS, max(0, 2*f.capacity - stocks[f.symbol]))
        if record.day != index or dict(record.capacity_limits) != expected_limits:
            raise ValueError("nominal physical capacity schedule differs")
        if rates:
            schedule[index] = rates
        stocks = {r.symbol: r.closing.output.units for r in record.flows}
    return schedule


def generate_nominal_physical_world(
    config: WorldConfig, *, physical_shock: PhysicalShock | None = None,
) -> NetworkWorld:
    return _generate_network_world(
        config, physical_shock=physical_shock, competitive_ask_research=True,
        nominal_final_demand_research=True, nominal_physical_profile=NOMINAL_PHYSICAL_VERSION,
    )


def write_nominal_physical_ledger(world: NetworkWorld, path: Path) -> str:
    if type(world) is not _NominalPhysicalProjection:
        raise ValueError("nominal physical ledger requires exact composed profile")
    digest = sha256()
    with path.open("xb") as stream:
        for chunk in world.ledger_chunks():
            stream.write(chunk)
            digest.update(chunk)
    return digest.hexdigest()


def verify_nominal_physical_ledger(
    config: WorldConfig, path: Path, *, physical_shock: PhysicalShock | None = None,
) -> tuple[str, NetworkWorld]:
    regenerated = generate_nominal_physical_world(config, physical_shock=physical_shock)
    digest = sha256()
    with path.open("rb") as stream:
        for expected in regenerated.ledger_chunks():
            if stream.readline(MAX_LEDGER_LINE + 1) != expected:
                raise ValueError("retained nominal physical ledger differs")
            digest.update(expected)
        if stream.read(1):
            raise ValueError("unexpected trailing nominal physical ledger")
    return digest.hexdigest(), regenerated
