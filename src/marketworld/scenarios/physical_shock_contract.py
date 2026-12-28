"""Typed offline forward physical shock, independent of public-message director."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from marketworld.scenarios.economic_world import INDUSTRIES, Firm, WorldConfig

PHYSICAL_DIRECTOR_VERSION = "physical-director-forward-research-v1"


@dataclass(frozen=True, slots=True)
class PhysicalShock:
    accepted_after_day: int
    effective_day: int
    release_day: int
    release_window: int
    target_kind: Literal["industry", "firm"]
    target: str
    duration_days: int
    capacity_bps: int = 10000
    demand_bps: int = 10000
    service_bps: int = 10000

    def validate(self, config: WorldConfig, firms: tuple[Firm, ...]) -> None:
        if config.scenario != "normal":
            raise ValueError("physical director requires isolated canonical normal V2")
        ints = (self.accepted_after_day, self.effective_day, self.release_day,
                self.release_window, self.duration_days, self.capacity_bps,
                self.demand_bps, self.service_bps)
        if any(type(v) is not int for v in ints):
            raise ValueError("physical director requires strict integer fields")
        if (
            not -1 <= self.accepted_after_day < self.effective_day <= self.release_day
            < config.trading_days
            or not 0 <= self.release_window < config.windows_per_day
            or not 1 <= self.duration_days <= 20
            or self.effective_day + self.duration_days > config.trading_days
            or not 0 <= self.capacity_bps <= 10000
            or not 0 <= self.demand_bps <= 20000
            or not 5000 <= self.service_bps <= 20000
            or (self.capacity_bps, self.demand_bps, self.service_bps) == (10000, 10000, 10000)
        ):
            raise ValueError("physical director timing, duration or multiplier outside bounds")
        if type(self.target) is not str or (
            self.target_kind == "industry" and self.target not in INDUSTRIES
        ) or (
            self.target_kind == "firm" and self.target not in {f.symbol for f in firms}
        ) or self.target_kind not in ("industry", "firm"):
            raise ValueError("physical director target not in world")

    def targets(self, firm: Firm) -> bool:
        return self.target == (firm.industry if self.target_kind == "industry" else firm.symbol)

    def active(self, day: int, firm: Firm) -> bool:
        return (
            self.effective_day <= day < self.effective_day + self.duration_days
            and self.targets(firm)
        )
