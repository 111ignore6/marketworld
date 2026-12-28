from pathlib import Path
p=Path(__file__).parent/'marketworld/scenarios/network_world.py'
s=p.read_text()
s=s.replace('class _CompetitiveAskProjection(NetworkWorld):','class _NominalPhysicalProjection(NetworkWorld):\n    """Explicit composed research profile; no legacy writer accepts this type."""\n    physical_shock: PhysicalShock | None = None\n\n    def ledger_chunks(self) -> Iterator[bytes]:\n        chunks = NetworkWorld.ledger_chunks(self)\n        header = json.loads(next(chunks))\n        header["version"] = NOMINAL_PHYSICAL_VERSION\n        header["research"] = {\n            "start_absolute_day": self.config.history_days,\n            "nominal_budget_rule": "existing-current-exogenous-units-times-genesis-goods-ask-v1",\n            "competitive_ask_enabled": True,\n            "physical_shock": asdict(self.physical_shock) if self.physical_shock else None,\n            "eligibility": "research-only-not-a-competitive-trial",\n        }\n        yield _canonical(header) + b"\\n"\n        yield from chunks\n\n\n@dataclass(frozen=True, slots=True)\nclass _CompetitiveAskProjection(NetworkWorld):')
s=s.replace('config: WorldConfig, firms: tuple[Firm, ...], specs: tuple[AccountedFirm, ...],\n) -> dict[int, dict[str, int]]:', 'config: WorldConfig, firms: tuple[Firm, ...], specs: tuple[AccountedFirm, ...],\n    *, physical_shock: PhysicalShock | None = None,\n) -> dict[int, dict[str, int]]:')
s=s.replace('            noise = streams.stream(f"network-v2-demand-{f.symbol}")', '''            if physical_shock is not None and (
                physical_shock.effective_day <= day < physical_shock.effective_day + physical_shock.duration_days
                and physical_shock.target == (f.industry if physical_shock.target_kind == "industry" else f.symbol)
            ):
                rate = rate * physical_shock.demand_bps // BPS
            noise = streams.stream(f"network-v2-demand-{f.symbol}")''',1)
s=s.replace('    nominal_final_demand_research: bool = False,\n','    nominal_final_demand_research: bool = False,\n    nominal_physical_profile: str | None = None,\n')
s=s.replace('    if (type(competitive_ask_research)', '''    if nominal_physical_profile is not None and (
        nominal_physical_profile != NOMINAL_PHYSICAL_VERSION
        or competitive_ask_research is not True or nominal_final_demand_research is not True
        or service_schedule is not None or schedule_version != "fixed-engineering-v1"
        or config.scenario != "normal"
    ):
        raise ValueError("invalid explicit nominal physical profile")
    if (type(competitive_ask_research)''',1)
s=s.replace('service_schedule is not None or physical_shock is not None\n        or schedule_version', 'service_schedule is not None or (physical_shock is not None and nominal_physical_profile is None)\n        or schedule_version',1)
s=s.replace('_independent_nominal_budgets(config, firms, specs)','_independent_nominal_budgets(config, firms, specs, physical_shock=physical_shock)')
s=s.replace('    summary = audit_accounted_days(', '''    if nominal_physical_profile is not None:
        # Independent schedule derives from committed shock, not the recorded cap/rate.
        independent_rates = _audit_nominal_physical_limits(config, firms, opening, tuple(truth), physical_shock)
        if firm_service_schedule != independent_rates:
            raise ValueError("live physical service schedule differs from independent schedule")
        firm_service_schedule = independent_rates
    summary = audit_accounted_days(''',1)
s=s.replace('    if physical_shock is not None:\n        world_type:', '    if nominal_physical_profile is not None:\n        world_type: type[NetworkWorld] = _NominalPhysicalProjection\n    elif physical_shock is not None:\n        world_type:',1)
s=s.replace('world_type: type[NetworkWorld] = _PhysicalDirectorProjection','world_type = _PhysicalDirectorProjection')
s=s.replace('**({"competitive_ask_enabled": competitive_ask_research}\n           if nominal_final_demand_research else {}),','**({"physical_shock": physical_shock} if nominal_physical_profile is not None else\n           {"competitive_ask_enabled": competitive_ask_research} if nominal_final_demand_research else {}),')
s += '''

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
'''
p.write_text(s)
