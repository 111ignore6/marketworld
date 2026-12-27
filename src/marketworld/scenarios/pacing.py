"""Explicit economic trial timing policies and absolute monotonic window deadlines."""
from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

TimingMode = Literal[
    "fast-forward", "paced-standard", "paced-accelerated", "paced-intraday", "budgeted",
]
NANOSECONDS = 1_000_000_000
START_TOLERANCE_SECONDS = 0.05


@dataclass(frozen=True, slots=True)
class TrialTiming:
    """Versioned policy: paced and per-decision-budget modes are distinct."""
    mode: TimingMode = "fast-forward"
    decision_budget_seconds: float | None = None

    def __post_init__(self) -> None:
        if self.mode not in (
            "fast-forward", "paced-standard", "paced-accelerated", "paced-intraday", "budgeted",
        ):
            raise ValueError("unknown economic timing mode")
        value = self.decision_budget_seconds
        if value is None:
            if self.mode == "budgeted":
                raise ValueError("budgeted mode requires a 10, 30 or 60 second decision budget")
            if self.mode == "paced-standard":
                value = 10.0
            elif self.mode == "paced-accelerated":
                value = 1.0
            elif self.mode == "paced-intraday":
                value = 2.0
            object.__setattr__(self, "decision_budget_seconds", value)
        if value is not None and (
            type(value) not in (float, int) or not math.isfinite(value) or not 0 < value <= 3600
        ):
            raise ValueError("invalid decision budget")
        if self.mode == "budgeted" and value not in (10, 30, 60):
            raise ValueError("budgeted mode requires a 10, 30 or 60 second decision budget")
        period = self.period_seconds
        if period is not None and (value is None or value >= period):
            raise ValueError("paced decision budget must be shorter than its window")

    @property
    def period_seconds(self) -> float | None:
        if self.mode == "paced-standard":
            return 20.0
        if self.mode == "paced-accelerated":
            return 2.0
        if self.mode == "paced-intraday":
            return 5.0
        return None

    @property
    def decision_stride(self) -> int:
        return 4 if self.mode == "paced-intraday" else 1

    @property
    def market_windows_per_day(self) -> int:
        return 24 if self.mode == "paced-intraday" else 6

    @property
    def externally_budgeted(self) -> bool:
        return self.mode != "fast-forward" or self.decision_budget_seconds is not None

    def nominal_formal_seconds(self, windows: int) -> float | None:
        period = self.period_seconds
        return None if period is None else period * windows


class PacingClockError(RuntimeError):
    """The clock failed to advance monotonically; this trial cannot score."""


class PacingBoundaryMissed(RuntimeError):
    """A fixed scheduled boundary could not be met without altering fairness."""

    def __init__(self, window: int, stage: str, scheduled_ns: int, observed_ns: int,
                 anchor_ns: int) -> None:
        super().__init__("economic paced window missed its scheduled boundary")
        self.window = window
        self.stage = stage
        self.scheduled_seconds = (scheduled_ns - anchor_ns) / NANOSECONDS
        self.observed_seconds = (observed_ns - anchor_ns) / NANOSECONDS
        self.late_seconds = (observed_ns - scheduled_ns) / NANOSECONDS

    def detail(self) -> dict[str, int | float | str]:
        return {
            "window": self.window, "stage": self.stage,
            "scheduled_seconds": self.scheduled_seconds,
            "observed_seconds": self.observed_seconds, "late_seconds": self.late_seconds,
        }


class WindowPacer:
    """Anchor one schedule to a monotonic clock; never shift or skip windows.

    Start/closing OS wake latency has an explicit tolerance, but all actual
    work for each window must complete by its exact scheduled end. A decision
    is admitted only when it can receive its whole configured timeout.
    """
    def __init__(
        self, period_seconds: float, windows: int, *,
        clock_ns: Callable[[], int] = time.monotonic_ns,
        sleeper: Callable[[float], None] = time.sleep,
        wake_tolerance_seconds: float = START_TOLERANCE_SECONDS,
    ) -> None:
        if (
            type(period_seconds) not in (int, float) or not math.isfinite(period_seconds)
            or period_seconds <= 0 or type(windows) is not int or windows < 1
            or not math.isfinite(wake_tolerance_seconds)
            or not 0 <= wake_tolerance_seconds < period_seconds
        ):
            raise ValueError("invalid paced schedule")
        self.period_ns = round(period_seconds * NANOSECONDS)
        self.tolerance_ns = round(wake_tolerance_seconds * NANOSECONDS)
        if self.period_ns < 1 or self.tolerance_ns >= self.period_ns:
            raise ValueError("invalid paced schedule resolution")
        self.windows = windows
        self._clock_ns = clock_ns
        self._sleep = sleeper
        self.anchor_ns = self._clock_ns()
        if type(self.anchor_ns) is not int or self.anchor_ns < 0:
            raise PacingClockError("invalid monotonic clock sample")
        self._last_ns = self.anchor_ns
        self.active: int | None = None
        self._active_start_ns: int | None = None
        self.completed = 0
        self.idle_ns = 0
        self.max_start_lag_ns = 0
        self.closing_lag_ns: int | None = None
        self.finished = False

    def _now(self) -> int:
        value = self._clock_ns()
        if type(value) is not int or value < self._last_ns:
            raise PacingClockError("monotonic clock moved backwards or returned invalid data")
        self._last_ns = value
        return value

    def _wait_until(self, target: int) -> int:
        now = self._now()
        stalled = 0
        while now < target:
            prior = now
            try:
                self._sleep((target - now) / NANOSECONDS)
            except OSError:
                raise PacingClockError("scheduled monotonic wait failed") from None
            now = self._now()
            self.idle_ns += now - prior
            stalled = stalled + 1 if now == prior else 0
            if stalled >= 3:
                raise PacingClockError("clock failed to advance during scheduled wait")
        return now

    def _miss(self, number: int, stage: str, target: int, now: int) -> None:
        raise PacingBoundaryMissed(number, stage, target, now, self.anchor_ns)

    def begin(self, number: int) -> None:
        if self.finished or self.active is not None or number != self.completed + 1 \
                or number > self.windows:
            raise ValueError("nonsequential paced window")
        target = self.anchor_ns + (number - 1) * self.period_ns
        self.active = number
        now = self._wait_until(target)
        self._active_start_ns = now
        lag = now - target
        self.max_start_lag_ns = max(self.max_start_lag_ns, lag)
        if lag > self.tolerance_ns:
            self._miss(number, "window_start", target, now)

    def admit_decision(self, number: int, budget_seconds: float) -> None:
        if self.active != number:
            raise ValueError("decision outside active paced window")
        if not math.isfinite(budget_seconds) or not 0 < budget_seconds < (
            self.period_ns / NANOSECONDS
        ):
            raise ValueError("invalid paced decision budget")
        latest = self.anchor_ns + number * self.period_ns - math.ceil(
            budget_seconds * NANOSECONDS
        )
        now = self._now()
        if now > latest:
            self._miss(number, "decision_admission", latest, now)

    def check_active(self, number: int, stage: str) -> int:
        if self.active != number:
            raise ValueError("operation outside active paced window")
        deadline = self.anchor_ns + number * self.period_ns
        now = self._now()
        if now > deadline:
            self._miss(number, stage, deadline, now)
        return now

    def window_evidence(self, number: int) -> dict[str, float]:
        """Timing of the actual window start and durable action completion."""
        now = self.check_active(number, "window_actions")
        assert self._active_start_ns is not None
        return {
            "scheduled_start_seconds": (number - 1) * self.period_ns / NANOSECONDS,
            "scheduled_end_seconds": number * self.period_ns / NANOSECONDS,
            "observed_start_seconds": (self._active_start_ns - self.anchor_ns) / NANOSECONDS,
            "observed_actions_completed_seconds": (now - self.anchor_ns) / NANOSECONDS,
        }

    def complete(self, number: int) -> None:
        self.check_active(number, "window_commit")
        self.completed += 1
        self.active = None
        self._active_start_ns = None

    def finish(self) -> None:
        if self.finished or self.active is not None or self.completed != self.windows:
            raise ValueError("cannot close incomplete paced schedule")
        target = self.anchor_ns + self.windows * self.period_ns
        now = self._wait_until(target)
        self.closing_lag_ns = now - target
        if self.closing_lag_ns > self.tolerance_ns:
            self._miss(self.windows, "formal_close", target, now)
        self.finished = True

    def snapshot(self) -> dict[str, int | float | bool | None]:
        # Never take a new clock sample here: safe even on clock failure.
        return {
            "scheduled_windows": self.windows, "completed_windows": self.completed,
            "active_window": self.active, "schedule_finished": self.finished,
            "period_seconds": self.period_ns / NANOSECONDS,
            "nominal_formal_seconds": self.period_ns * self.windows / NANOSECONDS,
            "observed_formal_seconds": (
                (self._last_ns - self.anchor_ns) / NANOSECONDS if self.finished else None
            ),
            "last_sampled_elapsed_seconds": (self._last_ns - self.anchor_ns) / NANOSECONDS,
            "scheduled_wait_seconds": self.idle_ns / NANOSECONDS,
            "max_start_lag_seconds": self.max_start_lag_ns / NANOSECONDS,
            "closing_lag_seconds": (
                None if self.closing_lag_ns is None else self.closing_lag_ns / NANOSECONDS
            ),
            "wake_tolerance_seconds": self.tolerance_ns / NANOSECONDS,
        }
