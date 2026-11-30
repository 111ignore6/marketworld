"""Integer-tick logical simulation clock."""

from dataclasses import dataclass


@dataclass(slots=True)
class SimulationClock:
    tick: int = 0

    def __post_init__(self) -> None:
        if self.tick < 0:
            raise ValueError("tick must be non-negative")

    def advance_to(self, target: int) -> None:
        if target < self.tick:
            raise ValueError("simulation time cannot move backwards")
        self.tick = target

    def advance(self, delta: int = 1) -> None:
        if delta < 0:
            raise ValueError("delta must be non-negative")
        self.tick += delta
