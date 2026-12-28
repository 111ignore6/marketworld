import json
import subprocess
import sys

import pytest

from marketworld.scenarios.economic_trial import cash_baseline, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.paced_research_contract import (
    CLOCK_MODE,
    PROFILE,
    REPORT_SCHEMA,
    VERSION,
    PacedResearchPlan,
    injected_pacer,
    validate_paced_entry,
    validate_paced_report,
)
from marketworld.scenarios.pacing import TrialTiming
from marketworld.scenarios.research_edition_contract import BASE_POLICIES, resolve_profile


def test_paced_plan_is_explicit_distinct_and_frozen(tmp_path):
    plan = PacedResearchPlan(42)
    cfg = WorldConfig(**plan.config())
    timing = TrialTiming("paced-intraday", 2.0)
    assert cfg.windows_per_day == 24 and cfg.history_days == 120
    assert timing.period_seconds == 5 and timing.decision_stride == 4
    assert plan.identity()["market_windows"] == 720 and plan.identity()["decision_windows"] == 180
    assert (
        plan.identity()["clock_mode"] == CLOCK_MODE
        and plan.identity()["real_time_qualified"] is False
    )
    assert plan.commitment != resolve_profile("canonical-normal-v1", seed=42).commitment
    r = subprocess.run(
        [
            sys.executable,
            "-m",
            "marketworld.scenarios.run_paced_research",
            "--seed",
            "42",
            "--plan-only",
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(r.stdout) == {**plan.identity(), "plan_sha256": plan.commitment}
    assert not list(tmp_path.iterdir())


def test_injected_pacer_exact_schedule_never_claims_real_hour():
    p = injected_pacer(PacedResearchPlan(42), 5.0, 720)
    decisions = 0
    for i in range(1, 721):
        p.begin(i)
        if (i - 1) % 4 == 0:
            p.admit_decision(i, 2.0)
            decisions += 1
        p.complete(i)
    p.finish()
    assert p.completed == 720 and decisions == 180
    assert p.finished
    with pytest.raises(ValueError):
        injected_pacer(PacedResearchPlan(42), 5.0, 180)


def test_direct_rejects_transport_overlap_and_scope(tmp_path):
    plan = PacedResearchPlan(42)
    out = tmp_path / "no-world"
    with pytest.raises(ValueError, match="independent process"):
        run_economic_trial(
            WorldConfig(**plan.config()),
            out,
            cash_baseline,
            paced_research_plan=plan,
            timing=TrialTiming("paced-intraday", 2),
            **plan.options(),
        )
    assert not out.exists()
    options = plan.options()
    options["research_schedule_version"] = "stochastic-shock-v1-research"
    with pytest.raises(ValueError, match="alternate regimes"):
        validate_paced_entry(
            plan,
            config=plan.config(),
            runtime=options,
            process_decider=True,
            decision_timeout=2.0,
            timing=TrialTiming("paced-intraday", 2),
        )
    with pytest.raises(ValueError, match="scope differs"):
        validate_paced_entry(
            plan,
            config={**plan.config(), "windows_per_day": 6},
            runtime=options,
            process_decider=True,
            decision_timeout=2.0,
            timing=TrialTiming("paced-intraday", 2),
        )


def payload(plan):
    return {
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
        "research_clock_provenance": {
            "clock_mode": CLOCK_MODE,
            "real_time_qualified": False,
            "market_windows": 720,
            "decision_windows": 180,
        },
        "research_market_time_metrics": {
            "period_count": 720,
            "period_ticks": 1,
            "total_return": 0.1,
            "maximum_drawdown": 0.2,
        },
        "research_decision_close_metrics": {
            "period_count": 180,
            "period_ticks": 4,
            "total_return": 0.1,
            "maximum_drawdown": 0.1,
        },
        "research_terminal_liquidation": {},
    }


def test_quarantine_dual_risk_grids_and_no_realtime_claim():
    plan = PacedResearchPlan(42)
    good = payload(plan)
    validate_paced_report(plan, good)
    for k, v in (
        ("real_time_qualified", True),
        ("status", "completed"),
        ("research_metrics", None),
        ("independent_metrics", None),
        ("market_windows", 180),
        ("decision_windows", 720),
    ):
        with pytest.raises(ValueError):
            validate_paced_report(plan, {**good, k: v})
    for k, v in (("period_count", 721), ("period_ticks", 4), ("maximum_drawdown", 0.05)):
        altered = {**good["research_market_time_metrics"], k: v}
        with pytest.raises(ValueError):
            validate_paced_report(plan, {**good, "research_market_time_metrics": altered})
