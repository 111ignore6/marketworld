"""Trusted local-only bounded operator diagnostics; never market evidence."""
from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from marketworld.scenarios.economic_trial import TrialBudget, TrialBudgetExceeded

VERSION = "marketworld-local-operator-progress-v2"
FORMAL_STEPS = (
    "background_market", "public_feed_observation", "fee_cuts",
    "participant_wait", "action_application", "budget_resource_sample", "audit_trace_io",
)
PHASES = (
    "verified-operator-input", "bound-genesis", "actual-bound-history",
    "actual-authenticated-readiness", "actual-formal-windows", "actual-terminal-cut",
    "seal-actual-bound-database", "independent-engine-public-projection-replay",
    "independent-live-paid-and-quote-risk-replay", "terminal-receipt",
    "complete-unranked-evidence",
)


class LocalOperatorProgress:
    """Counts only completed operations and reports bounded claims, not proofs."""

    def __init__(
        self, *, started: float, admission: str, budget: TrialBudget,
        notify: Callable[[dict[str, Any]], None],
    ) -> None:
        self.started = started
        self.phase_started = started
        self.admission = admission
        self.budget = budget
        self.notify = notify
        self.phase = PHASES[0]
        self.elapsed_by_phase: dict[str, float] = {}
        self.windows = 0
        self.decisions = 0
        self.recovered = False
        self.ack = False
        self._formal_ns = dict.fromkeys(FORMAL_STEPS, 0)
        self._formal_calls = dict.fromkeys(FORMAL_STEPS, 0)
        self._formal_stack: list[tuple[str, int]] = []
        self.report()

    def enter(self, phase: str) -> None:
        if phase not in PHASES or phase in self.elapsed_by_phase or phase == self.phase:
            raise RuntimeError("invalid trusted local operator phase transition")
        now = time.perf_counter()
        self.elapsed_by_phase[self.phase] = max(0.0, now - self.phase_started)
        self.phase = phase
        self.phase_started = now
        self.report()

    @contextmanager
    def measure_formal_step(self, category: str) -> Iterator[None]:
        """Exclusive aggregate time; nested budget checks never double count."""
        if self.phase != "actual-formal-windows":
            yield
            return
        if category not in FORMAL_STEPS:
            raise RuntimeError("unknown trusted local formal step")
        now = time.perf_counter_ns()
        if self._formal_stack:
            previous, began = self._formal_stack[-1]
            self._formal_ns[previous] += max(0, now - began)
        self._formal_stack.append((category, now))
        self._formal_calls[category] += 1
        try:
            yield
        finally:
            now = time.perf_counter_ns()
            current, began = self._formal_stack.pop()
            self._formal_ns[current] += max(0, now - began)
            if self._formal_stack:
                parent, _ = self._formal_stack[-1]
                self._formal_stack[-1] = (parent, now)

    def _formal_snapshot(self) -> dict[str, dict[str, int]]:
        ns = self._formal_ns.copy()
        if self._formal_stack:
            active, began = self._formal_stack[-1]
            ns[active] += max(0, time.perf_counter_ns() - began)
        return {k: {"calls": self._formal_calls[k], "exclusive_ms": ns[k] // 1_000_000}
                for k in FORMAL_STEPS}

    def completed_window(self, *, decision: bool) -> None:
        if self.phase != "actual-formal-windows" or self.windows >= 720:
            raise RuntimeError("invalid trusted local completed window")
        self.windows += 1
        self.decisions += int(decision)
        if self.decisions > 180:
            raise RuntimeError("invalid trusted local completed decision count")
        # Bounded checkpoints, not an expensive per-action disk/ACL scan.
        if self.windows % 24 == 0:
            self.report()

    def report(
        self, *, exc: BaseException | None = None, complete: bool = False,
        recovered: bool | None = None, ack: bool | None = None,
    ) -> None:
        if recovered is not None:
            self.recovered = recovered
        if ack is not None:
            self.ack = ack
        now = time.perf_counter()
        def ms(n: float) -> int:
            return int(max(0.0, n) * 1000)
        phase_ms = {key: ms(n) for key, n in self.elapsed_by_phase.items()}
        phase_ms[self.phase] = ms(now - self.phase_started)
        budget_limits = {
            "wall_ms": ms(self.budget.wall_seconds), "rss_bytes": self.budget.rss_bytes,
            "workspace_bytes": self.budget.workspace_bytes,
        }
        failure: dict[str, int | str] | None = None
        if isinstance(exc, TrialBudgetExceeded):
            resource = exc.resource
            if resource in ("wall_seconds", "rss_bytes", "workspace_bytes"):
                scale = 1000 if resource == "wall_seconds" else 1
                if (math.isfinite(exc.observed) and math.isfinite(exc.limit)
                        and 0 <= exc.limit < exc.observed):
                    # Ceiling preserves a strict observed > limit distinction.
                    failure = {
                        "resource": "wall_ms" if resource == "wall_seconds" else resource,
                        "observed": math.ceil(exc.observed * scale),
                        "limit": int(exc.limit * scale),
                    }
        record = {
            "version": VERSION, "status": "failed" if exc is not None else ("complete" if complete else "progress"),
            "phase": self.phase, "exception_type": type(exc).__name__ if exc is not None else None,
            "admission_commitment": self.admission, "completed_windows": self.windows,
            "completed_decisions": self.decisions, "elapsed_ms": ms(now - self.started),
            "phase_elapsed_ms": phase_ms, "formal_step_timings": self._formal_snapshot(),
            "budget_limits": budget_limits, "budget_exceeded": failure,
            "recovery_verified": self.recovered, "terminal_ack": self.ack,
            "ranking_eligible": False, "score_eligible": False,
        }
        # Diagnostic sink failure cannot change financial semantics, mask the
        # original error, or make a partial result successful.
        try:
            self.notify(record)
        except Exception:
            pass
