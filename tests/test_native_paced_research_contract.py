from __future__ import annotations

import copy
import platform

import pytest

from marketworld.scenarios.native_paced_research_contract import (
    CLOCK_MODE,
    NativePacedResearchPlan,
    validate_exact_native_plan,
    validate_native_timing,
)
from marketworld.scenarios.run_native_paced_research import run_native_paced_research


def timing_case() -> dict:
    return {
        "real_time_qualified": False,
        "research_clock_provenance": {
            "clock_mode": CLOCK_MODE,
            "monotonic_clock": "time.monotonic_ns",
            "sleeper": "time.sleep",
            "actual_unpatched_clock_verified": True,
            "real_time_qualified": False,
            "ranking_eligible": False,
            "market_windows": 720,
            "decision_windows": 180,
            "nominal_formal_seconds": 3600,
            "external_transport": "operator-recorded-process",
            "actual_wall_elapsed_seconds": 3700,
            "formal_monotonic_elapsed_seconds": 3600.001,
            "formal_perf_counter_elapsed_seconds": 3600.002,
        },
        "timing": {
            "formal_window_seconds": 3600.002,
            "external_decision_enforced": True,
            "transport": "process",
            "mode": "paced-intraday",
            "decision_budget_seconds": 2.0,
            "decision_stride": 4,
            "schedule": {
                "scheduled_windows": 720,
                "completed_windows": 720,
                "active_window": None,
                "schedule_finished": True,
                "period_seconds": 5.0,
                "nominal_formal_seconds": 3600.0,
                "wake_tolerance_seconds": 0.05,
                "observed_formal_seconds": 3600.001,
                "closing_lag_seconds": 0.001,
                "last_sampled_elapsed_seconds": 3600.001,
                "max_start_lag_seconds": 0.02,
                "scheduled_wait_seconds": 3490.0,
            },
        },
    }


def test_native_identity_and_subclass_rejection() -> None:
    plan = NativePacedResearchPlan(42)
    validate_exact_native_plan(plan)
    assert plan.identity()["real_time_qualified"] is False
    assert plan.config()["windows_per_day"] == 24

    class Sub(NativePacedResearchPlan):
        pass

    with pytest.raises(ValueError, match="exact"):
        validate_exact_native_plan(Sub(42))
    with pytest.raises(ValueError):
        NativePacedResearchPlan(True)


@pytest.mark.skipif(platform.system() == "Windows", reason="non-Windows host rejection")
def test_nonwindows_does_not_create_output(tmp_path) -> None:
    target = tmp_path / "world"
    with pytest.raises(ValueError, match="Windows x64"):
        run_native_paced_research(NativePacedResearchPlan(42), target, ["unused"])
    assert not target.exists()


def test_synthetic_timing_contract_no_actual_qualification() -> None:
    report = timing_case()
    validate_native_timing(report, final=False)
    # A plan and synthetic timing are not actual operator proof.
    assert report["real_time_qualified"] is False
    with pytest.raises(ValueError):
        validate_native_timing(report, final=True)
    for path, value in [
        (("research_clock_provenance", "clock_mode"), "injected"),
        (("research_clock_provenance", "actual_unpatched_clock_verified"), False),
        (("research_clock_provenance", "actual_wall_elapsed_seconds"), 4501),
        (("timing", "formal_window_seconds"), 3599.0),
        (("timing", "schedule", "observed_formal_seconds"), 3599.0),
        (("timing", "schedule", "completed_windows"), 719),
        (("timing", "schedule", "max_start_lag_seconds"), 0.051),
        (("timing", "decision_budget_seconds"), 3),
    ]:
        altered = copy.deepcopy(report)
        node = altered
        for part in path[:-1]:
            node = node[part]
        node[path[-1]] = value
        with pytest.raises(ValueError):
            validate_native_timing(altered, final=False)


def test_native_clock_rows_fixture_only() -> None:
    from marketworld.evaluation.native_intraday_snapshot import _audit_native_clock_rows

    windows = []
    decisions = []
    clock_rows = []
    for w in range(1, 721):
        start = (w - 1) * 5
        window = {
            "paced_window": {
                "observed_start_seconds": float(start),
                "observed_actions_completed_seconds": start + 1.0,
            }
        }
        if (w - 1) % 4 == 0:
            window["decision_wall_seconds"] = 0.5
            decisions.append({"transport_elapsed_seconds": 0.5})
            clock_rows.append(
                {
                    "round": len(decisions),
                    "market_window": w,
                    "logical_tick": 120 + w,
                    "scheduled_start_ns": start * 10**9,
                    "deadline_ns": (start + 5) * 10**9,
                    "admitted_ns": start * 10**9 + 100_000_000,
                    "response_ns": start * 10**9 + 700_000_000,
                    "budget_ns": 2 * 10**9,
                }
            )
        windows.append(window)
    schedule = {"max_start_lag_seconds": 0.0}
    result = _audit_native_clock_rows(windows, decisions, clock_rows, schedule)
    assert result["windows"] == 720 and result["decisions"] == 180
    for change in (
        {"round": 2},
        {"budget_ns": 3 * 10**9},
        {"admitted_ns": 4 * 10**9},
        {"response_ns": 5 * 10**9},
        {"response_ns": 200_000_000},
    ):
        mutated = copy.deepcopy(clock_rows)
        mutated[0].update(change)
        with pytest.raises(ValueError):
            _audit_native_clock_rows(windows, decisions, mutated, schedule)
    with pytest.raises(ValueError):
        _audit_native_clock_rows(windows, decisions, clock_rows[:-1], schedule)


def test_native_qualification_summary_negative_evidence() -> None:
    from tools.native_paced_qualification import validate_qualification_summary

    def curve(count, stride):
        return {
            "period_count": count,
            "period_ticks": stride,
            "observation_count": count + 1,
            "start_tick": 120,
            "end_tick": 840,
            "initial_equity_minor": 100_000_000,
            "final_equity_minor": 100_000_000,
            "total_return": 0.0,
            "maximum_drawdown": 0.0,
            "period_volatility": 0.0,
            "downside_deviation": 0.0,
            "positive_period_ratio": 0.0,
        }

    result = {
        "resources": {
            "wall_seconds": 3700.0,
            "window_p95_ms": 5.0,
            "window_p99_ms": 8.0,
            "database_bytes": 100,
            "sampled_peak_rss_bytes": 200,
            "sampled_peak_workspace_bytes": 300,
            "durable_submit_cancel_actions": 100,
        },
        "actual_transport_counts": {
            "actual_hold_decisions": 20,
            "actual_nonhold_decisions": 160,
            "entrant_actions": 160,
            "entrant_accepted": 150,
            "entrant_fills_on_actions": 100,
            "background_fills_on_actions": 1000,
        },
        "valuation": {
            "decision_close_mark_curve": curve(180, 4),
            "market_time_mark_curve": curve(720, 1),
            "terminal_execution": {
                "fully_executable": True,
                "full_liquidation_return": 0.0,
                "marked_inventory_executable_fraction": None,
            },
        },
    }
    validate_qualification_summary(result)
    for path, value in (
        (("valuation", "decision_close_mark_curve"), None),
        (("valuation", "market_time_mark_curve"), None),
        (("valuation", "market_time_mark_curve", "period_ticks"), 4),
        (("valuation", "market_time_mark_curve", "total_return"), float("nan")),
        (("valuation", "market_time_mark_curve", "final_equity_minor"), 99_999_999),
        (("valuation", "terminal_execution", "marked_inventory_executable_fraction"), 1.2),
        (("resources", "database_bytes"), 0),
        (("resources", "window_p95_ms"), float("inf")),
        (("actual_transport_counts", "actual_hold_decisions"), 21),
    ):
        altered = copy.deepcopy(result)
        node = altered
        for part in path[:-1]:
            node = node[part]
        node[path[-1]] = value
        with pytest.raises(ValueError):
            validate_qualification_summary(altered)


def test_native_raw_gate_requires_exact_start() -> None:
    from tools.native_paced_qualification import validate_raw_decision_rows

    rows = []
    for i in range(1, 181):
        w = 1 + (i - 1) * 4
        start = (w - 1) * 5_000_000_000
        rows.append(
            {
                "round": i,
                "market_window": w,
                "logical_tick": w + 120,
                "scheduled_start_ns": start,
                "deadline_ns": start + 5_000_000_000,
                "admitted_ns": start + 500_000_000,
                "response_ns": start + 700_000_000,
                "budget_ns": 2_000_000_000,
            }
        )
    validate_raw_decision_rows(rows)
    rows[1]["scheduled_start_ns"] -= 1
    with pytest.raises(ValueError):
        validate_raw_decision_rows(rows)


def test_preflight_continuation_requires_exact_history_and_only_harness(monkeypatch) -> None:
    from tools import native_paced_qualification as qualification

    revisions = {
        "HEAD^1": "ed9084ab79e826ea57dcc4f2a5405841c9597a7f",
        "HEAD^1^{tree}": "88a9534b5ddcf5c1d9787b07f9cf50bfb81877b0",
        "HEAD^1^1": "b7e78e0528b81b5047c967042e261eb34a14c1d9",
        "HEAD^1^1^{tree}": "77980b7ec21f7aefcb5709019b1798cf9e262c23",
        "HEAD^1^1^1": "b460a541d7ad20e7b02febac245ed5e15abd117a",
    }
    changed = [
        ".github/workflows/windows-native-paced-research.yml",
        "tools/native_paced_qualification.py",
        "tests/test_native_paced_research_contract.py",
    ]

    def git(*args):
        if args[0] == "rev-parse":
            return revisions[args[1]]
        return "\n".join(changed)

    monkeypatch.setattr(qualification, "git", git)
    proof = qualification.verify_preflight_continuation()
    assert proof["original_native_anchor"] == revisions["HEAD^1"]
    changed.append("src/marketworld/scenarios/pacing.py")
    with pytest.raises(ValueError, match="runtime/probe"):
        qualification.verify_preflight_continuation()
    changed.pop()
    revisions["HEAD^1^1^{tree}"] = "0" * 40
    with pytest.raises(ValueError, match="ancestry"):
        qualification.verify_preflight_continuation()
