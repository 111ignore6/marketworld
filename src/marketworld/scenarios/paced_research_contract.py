"""Separate source-only 720/180 research cadence; never qualifies a real hour."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any, Final

from marketworld.scenarios.pacing import NANOSECONDS, TrialTiming, WindowPacer
from marketworld.scenarios.research_edition_contract import BASE_POLICIES, SOURCE_FILES

VERSION: Final = "marketworld-unified-paced-source-v1"
PROFILE: Final = "canonical-normal-v1-paced"
REPORT_SCHEMA: Final = "marketworld-unified-paced-source-report-v1"
CLOCK_MODE: Final = "injected-logical-clock-not-realtime"
PARENT_HEAD: Final = "b460a541d7ad20e7b02febac245ed5e15abd117a"
TRANSCRIPT_FILE: Final = "private-operator-decision-exchanges.jsonl"
MANIFEST_FILE: Final = "private-paced-edition.json"


def digest(value: object) -> str:
    return sha256(
        json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class PacedResearchPlan:
    seed: int

    def __post_init__(self) -> None:
        if type(self.seed) is not int or not 0 <= self.seed < 2**256:
            raise ValueError("invalid paced research seed")

    def config(self) -> dict[str, Any]:
        return dict(
            seed=self.seed,
            scenario="normal",
            firms=20,
            background_traders=100,
            history_days=120,
            trading_days=30,
            windows_per_day=24,
            initial_participant_cash_minor=100_000_000,
            fee_bps=5,
            real_seconds=3600,
            settlement="T+0",
        )

    def options(self) -> dict[str, Any]:
        return {
            **dict(BASE_POLICIES),
            "world_model": "economic-world-v1",
            "maker_depth_multiplier": 1,
            "background_group_traders": 16,
            "range_codec": "zstd-19",
            "enable_public_sentiment": True,
            "compact_terminal_storage": True,
            "public_information_http": True,
            "public_statements_http": False,
            "experimental_large_background_groups": False,
            "experimental_verified_count_fusion": False,
            "experimental_phase_progress": False,
            "experimental_terminal_copy_seal": False,
        }

    def identity(self) -> dict[str, Any]:
        return dict(
            version=VERSION,
            profile=PROFILE,
            schema=REPORT_SCHEMA,
            parent_source_head=PARENT_HEAD,
            world_config=self.config(),
            options=self.options(),
            clock_mode=CLOCK_MODE,
            real_time_qualified=False,
            market_windows=720,
            decision_windows=180,
            market_period_seconds=5,
            decision_period_seconds=20,
            decision_budget_seconds=2,
            nominal_formal_seconds=3600,
            execution_wall_limit_seconds=4500,
            score_eligible=False,
            ranking_eligible=False,
        )

    @property
    def commitment(self) -> str:
        return digest(self.identity())


def validate_exact_plan(plan: PacedResearchPlan) -> None:
    if type(plan) is not PacedResearchPlan:
        raise ValueError("exact PacedResearchPlan required")
    canonical = PacedResearchPlan(plan.seed)
    if (
        plan != canonical
        or plan.identity() != canonical.identity()
        or plan.commitment != canonical.commitment
    ):
        raise ValueError("paced plan differs from canonical source-only resolution")


def validate_paced_entry(
    plan: PacedResearchPlan,
    *,
    config: Mapping[str, Any],
    runtime: Mapping[str, Any],
    process_decider: bool,
    decision_timeout: float | None,
    timing: TrialTiming,
) -> None:
    validate_exact_plan(plan)
    if dict(config) != plan.config():
        raise ValueError("paced research world scope differs")
    if (
        not process_decider
        or decision_timeout != 2.0
        or timing != TrialTiming("paced-intraday", 2.0)
    ):
        raise ValueError("paced source-only requires independent process and 5s/2s timing")
    for k, v in plan.options().items():
        a = runtime.get(k)
        if type(a) is not type(v) or a != v:
            raise ValueError(f"paced market policy differs: {k}")
    for k in (
        "research_edition_plan",
        "research_schedule_version",
        "research_joint_version",
        "service_cost_research",
        "service_market_composition",
        "service_market_factorial",
    ):
        if runtime.get(k) is not None:
            raise ValueError("paced source candidate excludes six-window and alternate regimes")
    if (
        runtime.get("checkpoint_layout") != "lab-reservation-history-v1"
        or runtime.get("operator_progress") is not False
    ):
        raise ValueError("paced source candidate requires ordinary durable layout")
    if getattr(runtime.get("budget"), "wall_seconds", None) != 4500:
        raise ValueError("paced execution budget must retain nominal duration plus setup/replay")
    # Fail before creating an output/world if valuation adapter isn't available.
    try:
        from marketworld.evaluation.unified_intraday_snapshot import audit_paced_market_snapshot
    except ImportError as exc:
        raise ValueError("paced independent valuation adapter missing") from exc
    if not callable(audit_paced_market_snapshot):
        raise ValueError("paced independent valuation adapter missing")


def injected_pacer(plan: PacedResearchPlan, timespan: float, count: int) -> WindowPacer:
    validate_exact_plan(plan)
    if timespan != 5.0 or count != 720:
        raise ValueError("paced source candidate requires 720 five-second logical windows")
    tick = [100 * NANOSECONDS]

    def sleeper(seconds: float) -> None:
        tick[0] += round(seconds * NANOSECONDS)

    return WindowPacer(timespan, count, clock_ns=lambda: tick[0], sleeper=sleeper)


def paced_manifest(
    plan: PacedResearchPlan, market_manifest: Mapping[str, Any], public_digest: str
) -> dict[str, Any]:
    validate_exact_plan(plan)
    package = Path(__file__).resolve().parent.parent
    files = SOURCE_FILES + (
        "scenarios/paced_research_contract.py",
        "scenarios/run_paced_research.py",
        "scenarios/pacing.py",
        "scenarios/intraday_audit.py",
        "evaluation/intraday_research_scoring.py",
        "evaluation/unified_intraday_snapshot.py",
    )
    return dict(
        paced_plan=plan.identity(),
        paced_plan_sha256=plan.commitment,
        source_parent_head=PARENT_HEAD,
        source_file_sha256={
            name: sha256((package / name).read_bytes()).hexdigest() for name in files
        },
        market_genesis_manifest_sha256=digest(dict(market_manifest)),
        public_projection_sha256=public_digest,
    )


def validate_paced_report(plan: PacedResearchPlan, report: Mapping[str, Any]) -> None:
    validate_exact_plan(plan)
    expected = {
        "status": "research-completed",
        "research_only": True,
        "score_eligible": False,
        "ranking_eligible": False,
        "paced_research_version": VERSION,
        "paced_research_profile": PROFILE,
        "paced_research_report_schema": REPORT_SCHEMA,
        "paced_edition_plan": plan.identity(),
        "paced_edition_plan_sha256": plan.commitment,
        "world_model": "economic-world-v1",
        "scenario": "normal",
        "companies": 20,
        "background_traders": 100,
        "market_windows": 720,
        "decision_windows": 180,
        "formal_tick_offset": 120,
        "trade_days": 30,
        "paced": True,
        "recovery_verified": True,
        "real_time_qualified": False,
        **dict(BASE_POLICIES),
    }
    for k, v in expected.items():
        actual = report.get(k)
        if type(actual) is not type(v) or actual != v:
            raise ValueError(f"paced research report identity differs: {k}")
    if {
        "independent_metrics",
        "terminal_liquidation",
        "official_score",
        "research_metrics",
    } & report.keys():
        raise ValueError("official or ambiguous six-window score fields forbidden")
    clock = report.get("research_clock_provenance")
    if (
        not isinstance(clock, Mapping)
        or clock.get("clock_mode") != CLOCK_MODE
        or clock.get("real_time_qualified") is not False
    ):
        raise ValueError("injected clock cannot establish real-hour timing")
    if clock.get("market_windows") != 720 or clock.get("decision_windows") != 180:
        raise ValueError("clock provenance cadence differs")
    for name, count, stride in (
        ("research_market_time_metrics", 720, 1),
        ("research_decision_close_metrics", 180, 4),
    ):
        if name not in report:
            raise ValueError("separate market and decision metrics required")
        value = report[name]
        if value is not None and (
            not isinstance(value, Mapping)
            or value.get("period_count") != count
            or value.get("period_ticks") != stride
        ):
            raise ValueError("research metric cadence differs")
    if "research_terminal_liquidation" not in report:
        raise ValueError("single terminal settlement diagnostic required")
    market = report["research_market_time_metrics"]
    decision = report["research_decision_close_metrics"]
    if (
        market is not None
        and decision is not None
        and (
            market["total_return"] != decision["total_return"]
            or market["maximum_drawdown"] < decision["maximum_drawdown"]
        )
    ):
        raise ValueError("sampled risk grid invariant differs")
