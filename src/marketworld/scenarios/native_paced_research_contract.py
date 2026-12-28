"""Native one-hour qualification plan, separate from injected-clock evidence."""

from __future__ import annotations

import inspect
import math
import platform
import struct
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any, Final

from marketworld.scenarios.paced_research_contract import (
    PacedResearchPlan,
    digest,
    paced_manifest,
    validate_paced_entry,
)
from marketworld.scenarios.pacing import TrialTiming, WindowPacer

VERSION: Final = "marketworld-unified-paced-native-v3"
PROFILE: Final = "canonical-normal-v1-paced-native"
REPORT_SCHEMA: Final = "marketworld-unified-paced-native-report-v3"
CLOCK_MODE: Final = "native-perf-counter-ns-wall-clock-v3"
DECISION_CLOCK_SCHEMA: Final = "native-perf-counter-nested-v3"
PARENT_HEAD: Final = "214a006d60b2870972e2b49e1fc035f5660be1bd"


@dataclass(frozen=True, slots=True)
class NativePacedResearchPlan:
    seed: int

    def __post_init__(self) -> None:
        PacedResearchPlan(self.seed)

    def config(self) -> dict[str, Any]:
        return PacedResearchPlan(self.seed).config()

    def options(self) -> dict[str, Any]:
        return PacedResearchPlan(self.seed).options()

    def identity(self) -> dict[str, Any]:
        return {
            **PacedResearchPlan(self.seed).identity(),
            "version": VERSION,
            "profile": PROFILE,
            "schema": REPORT_SCHEMA,
            "clock_mode": CLOCK_MODE,
            "decision_clock_schema": DECISION_CLOCK_SCHEMA,
            "parent_source_head": PARENT_HEAD,
            "platform": "Windows-x64",
        }

    @property
    def commitment(self) -> str:
        return digest(self.identity())


def validate_exact_native_plan(plan: NativePacedResearchPlan) -> None:
    if type(plan) is not NativePacedResearchPlan:
        raise ValueError("exact NativePacedResearchPlan required")
    canonical = NativePacedResearchPlan(plan.seed)
    if plan.identity() != canonical.identity() or plan.commitment != canonical.commitment:
        raise ValueError("native plan differs from canonical resolution")


def require_native_host() -> None:
    if (
        platform.system() != "Windows"
        or platform.machine().lower() not in {"amd64", "x86_64"}
        or struct.calcsize("P") != 8
    ):
        raise ValueError("native paced qualification requires Windows x64")
    for name in ("perf_counter_ns", "monotonic", "sleep", "perf_counter", "get_clock_info"):
        clock = getattr(time, name)
        if not inspect.isbuiltin(clock) or clock.__module__ != "time" or clock.__name__ != name:
            raise ValueError("native clock must be the actual builtin time function")
    native_clock_properties()


def native_clock_properties() -> dict[str, Any]:
    """Actual high-resolution monotonic performance-counter properties, no caller clock."""
    selected = time.get_clock_info("perf_counter")
    if (
        selected.monotonic is not True
        or selected.adjustable is not False
        or not math.isfinite(selected.resolution)
        or not 0 < selected.resolution <= 0.000001
    ):
        raise ValueError("native performance counter is not a high-resolution monotonic clock")
    return {
        "monotonic_clock": "time.perf_counter_ns",
        "clock_monotonic": selected.monotonic,
        "clock_adjustable": selected.adjustable,
        "clock_resolution_seconds": selected.resolution,
        "clock_implementation": selected.implementation,
    }


def validate_native_entry(
    plan: NativePacedResearchPlan,
    *,
    config: Mapping[str, Any],
    runtime: Mapping[str, Any],
    process_decider: bool,
    decision_timeout: float | None,
    timing: TrialTiming,
) -> None:
    validate_exact_native_plan(plan)
    require_native_host()
    if runtime.get("paced_research_plan") is not None:
        raise ValueError("native and injected pacing cannot compose")
    validate_paced_entry(
        PacedResearchPlan(plan.seed),
        config=config,
        runtime=runtime,
        process_decider=process_decider,
        decision_timeout=decision_timeout,
        timing=timing,
    )
    from marketworld.evaluation.native_intraday_snapshot import audit_native_paced_market_snapshot

    if not callable(audit_native_paced_market_snapshot):
        raise ValueError("native independent valuation adapter missing")


def native_pacer(plan: NativePacedResearchPlan, timespan: float, count: int) -> WindowPacer:
    validate_exact_native_plan(plan)
    require_native_host()
    if timespan != 5.0 or count != 720:
        raise ValueError("native qualification requires 720 five-second windows")
    pacer = WindowPacer(timespan, count, clock_ns=time.perf_counter_ns, sleeper=time.sleep)
    if (
        type(pacer) is not WindowPacer
        or pacer._clock_ns is not time.perf_counter_ns
        or pacer._sleep is not time.sleep
    ):
        raise ValueError("native pacer uses substituted clock")
    return pacer


def measure_monotonic_exchange(
    exchange: Callable[[dict[str, Any], float], str],
    anchor_ns: int,
    request: dict[str, Any],
    timeout_seconds: float,
) -> tuple[str, int, int, float]:
    """Actual same-clock transport interval, nested by the caller's admission/reply bracket."""
    process_started_ns = time.perf_counter_ns() - anchor_ns
    reply = exchange(request, timeout_seconds)
    process_response_ns = time.perf_counter_ns() - anchor_ns
    if not 0 <= process_started_ns < process_response_ns:
        raise ValueError("native transport monotonic clock reversed")
    return (
        reply,
        process_started_ns,
        process_response_ns,
        ((process_response_ns - process_started_ns) / 1_000_000_000),
    )


def native_paced_manifest(
    plan: NativePacedResearchPlan, market_manifest: Mapping[str, Any], public_digest: str
) -> dict[str, Any]:
    validate_exact_native_plan(plan)
    result = paced_manifest(PacedResearchPlan(plan.seed), market_manifest, public_digest)
    package = Path(__file__).resolve().parent.parent
    for name in (
        "scenarios/native_paced_research_contract.py",
        "scenarios/run_native_paced_research.py",
        "evaluation/native_intraday_snapshot.py",
    ):
        result["source_file_sha256"][name] = sha256((package / name).read_bytes()).hexdigest()
    result.update(
        paced_plan=plan.identity(),
        paced_plan_sha256=plan.commitment,
        source_parent_head=PARENT_HEAD,
    )
    return result


def validate_native_timing(report: Mapping[str, Any], *, final: bool) -> None:
    """Validate recorded schedule, but only independent replay qualifies a final report."""
    if report.get("real_time_qualified") is not final:
        raise ValueError("native report qualification phase differs")
    clock = report.get("research_clock_provenance")
    timing = report.get("timing")
    if not isinstance(clock, Mapping) or not isinstance(timing, Mapping):
        raise ValueError("native timing evidence missing")
    expected = {
        "clock_mode": CLOCK_MODE,
        "decision_clock_schema": DECISION_CLOCK_SCHEMA,
        **native_clock_properties(),
        "sleeper": "time.sleep",
        "actual_unpatched_clock_verified": True,
        "real_time_qualified": final,
        "ranking_eligible": False,
        "market_windows": 720,
        "decision_windows": 180,
        "nominal_formal_seconds": 3600,
        "external_transport": "operator-recorded-process",
    }
    if any(type(clock.get(k)) is not type(v) or clock.get(k) != v for k, v in expected.items()):
        raise ValueError("native clock provenance differs")
    schedule = timing.get("schedule")
    if not isinstance(schedule, Mapping):
        raise ValueError("native schedule missing")
    required = {
        "scheduled_windows": 720,
        "completed_windows": 720,
        "active_window": None,
        "schedule_finished": True,
        "period_seconds": 5.0,
        "nominal_formal_seconds": 3600.0,
        "wake_tolerance_seconds": 0.05,
    }
    if any(
        type(schedule.get(k)) is not type(v) or schedule.get(k) != v for k, v in required.items()
    ):
        raise ValueError("native schedule incomplete or tolerance differs")

    def number(value: Any) -> float:
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError("native timing invalid number")
        return float(value)

    observed = number(schedule.get("observed_formal_seconds"))
    closing = number(schedule.get("closing_lag_seconds"))
    formal = number(timing.get("formal_window_seconds"))
    wall = number(clock.get("actual_wall_elapsed_seconds"))
    if not (
        3600 <= observed <= 3600.05
        and 0 <= closing <= 0.05
        and abs(observed - 3600 - closing) <= 1e-7
        and number(schedule.get("last_sampled_elapsed_seconds")) == observed
        and 0 <= number(schedule.get("max_start_lag_seconds")) <= 0.05
        and 0 <= number(schedule.get("scheduled_wait_seconds")) <= observed
        and observed - 0.001 <= formal <= wall <= 4500
        and formal >= 3600
        and number(clock.get("formal_monotonic_elapsed_seconds")) == observed
        and number(clock.get("formal_perf_counter_elapsed_seconds")) == formal
        and timing.get("external_decision_enforced") is True
        and timing.get("transport") == "process"
        and timing.get("mode") == "paced-intraday"
        and timing.get("decision_budget_seconds") == 2.0
        and timing.get("decision_stride") == 4
    ):
        raise ValueError("native actual formal hour, deadline or wall budget invalid")
