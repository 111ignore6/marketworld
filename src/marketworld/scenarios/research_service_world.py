"""Private, noncompetitive service-cost research ledgers; not an official world model."""
from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import Final, Literal

from marketworld.scenarios.economic_world import INDUSTRIES, PublicNews, PublicWindow, WorldConfig
from marketworld.scenarios.network_accounting import AccountedDay
from marketworld.scenarios.network_world import (
    MAX_LEDGER_LINE,
    NetworkWorld,
    _canonical,
    _generate_network_world,
)
from marketworld.scenarios.randomness import SeededRandomStreams

RNG_NAMESPACE: Final = "economic-network-accounting-v2-service-cost-research-v1"
RESEARCH_VERSION: Final = "economic-network-accounting-v2-service-cost-research-v2"
SCHEDULE_RULE: Final = "daily-uniform-integer-bps-v1"
Severity = Literal["elevated", "severe"]
# Exploratory sensitivity ranges, NOT calibrated probabilities or an official scenario.
START_DAY: Final = 3
END_DAY_EXCLUSIVE: Final = 23


def service_schedule(config: WorldConfig, severity: Severity) -> tuple[tuple[int, int], ...]:
    if severity == "elevated":
        low, high = 12500, 15000
    elif severity == "severe":
        low, high = 17500, 20000
    else:
        raise ValueError("unknown service research severity")
    if config.scenario != "normal":
        raise ValueError("service research requires canonical normal comparator")
    rng = SeededRandomStreams(config.seed)
    return tuple(
        (config.history_days + day, rng.stream(f"{RNG_NAMESPACE}:cost:{day}").randint(low, high))
        for day in range(START_DAY, END_DAY_EXCLUSIVE)
    )


@dataclass(frozen=True, slots=True)
class ResearchServiceWorld:
    """Separate type prevents silent admission into canonical scoring."""

    severity: Severity
    schedule: tuple[tuple[int, int], ...]
    _projection: NetworkWorld

    @property
    def truth(self) -> tuple[AccountedDay, ...]:
        return self._projection.truth

    @property
    def trading(self) -> tuple[PublicWindow, ...]:
        return self._projection.trading

    @property
    def summary(self) -> dict[str, int]:
        return dict(self._projection.summary)

    def ledger_chunks(self) -> Iterator[bytes]:
        chunks = self._projection.ledger_chunks()
        header = json.loads(next(chunks))
        header["version"] = RESEARCH_VERSION
        header["research"] = {
            "severity": self.severity,
            "schedule_rule": SCHEDULE_RULE,
            "rng_namespace": RNG_NAMESPACE,
            "public_notice_rule": "realized-daily-rate-T+2-no-sentiment-v1",
            "service_cost_schedule": self.schedule,
            "schedule_clock": "absolute-accounting-day",
            "eligibility": "research-only-not-a-competitive-trial",
        }
        yield _canonical(header) + b"\n"
        yield from chunks

    @property
    def ledger_sha256(self) -> str:
        digest = sha256()
        for chunk in self.ledger_chunks():
            digest.update(chunk)
        return digest.hexdigest()


def generate_research_service_world(
    config: WorldConfig, severity: Severity
) -> ResearchServiceWorld:
    schedule = service_schedule(config, severity)
    projection = _generate_network_world(config, service_schedule=dict(schedule))
    rates = dict(schedule)
    public = []
    for window in projection.trading:
        effective_day = window.day - 2
        rate = rates.get(config.history_days + effective_day)
        news: tuple[PublicNews, ...] = ()
        if rate is not None and window.window == 0:
            news = tuple(
                PublicNews(
                    f"service-cost-day-{effective_day}-{industry}",
                    f"{industry}: observed day {effective_day} service tariff {rate} "
                    "basis points of initial operating and conversion tariff.",
                    False, industry, 0,
                )
                for industry in INDUSTRIES
            )
        public.append(replace(window, news=window.news + news) if news else window)
    projection = replace(projection, trading=tuple(public))
    return ResearchServiceWorld(severity, schedule, projection)


def write_research_service_ledger(world: ResearchServiceWorld, path: Path) -> str:
    if not isinstance(world, ResearchServiceWorld):
        raise ValueError("research service ledger requires ResearchServiceWorld")
    digest = sha256()
    with path.open("xb") as stream:
        for chunk in world.ledger_chunks():
            stream.write(chunk)
            digest.update(chunk)
    return digest.hexdigest()


def verify_research_service_ledger(
    config: WorldConfig, severity: Severity, path: Path
) -> tuple[str, ResearchServiceWorld]:
    """Trusted preregistered config independently reconstructs schedule and audited ledger.

    No schedule, output, or research label supplied by a retained ledger is trusted.
    """
    regenerated = generate_research_service_world(config, severity)
    digest = sha256()
    with path.open("rb") as stream:
        for expected in regenerated.ledger_chunks():
            if stream.readline(MAX_LEDGER_LINE + 1) != expected:
                raise ValueError("retained research service ledger differs")
            digest.update(expected)
        if stream.read(1):
            raise ValueError("unexpected trailing research service evidence")
    return digest.hexdigest(), regenerated
