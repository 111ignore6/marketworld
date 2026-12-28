from __future__ import annotations

import copy
import platform

import pytest

from marketworld.scenarios.native_paced_research_contract import (
    CLOCK_MODE,
    DECISION_CLOCK_SCHEMA,
    NativePacedResearchPlan,
    native_clock_properties,
    validate_exact_native_plan,
    validate_native_timing,
)
from marketworld.scenarios.run_native_paced_research import run_native_paced_research


def timing_case() -> dict:
    return {
        "real_time_qualified": False,
        "research_clock_provenance": {
            "clock_mode": CLOCK_MODE,
            "decision_clock_schema": DECISION_CLOCK_SCHEMA,
            **native_clock_properties(),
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
                    "process_started_ns": start * 10**9 + 150_000_000,
                    "process_response_ns": start * 10**9 + 650_000_000,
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
        {"process_started_ns": 99_999_999},
        {"process_response_ns": 700_000_001},
        {"process_response_ns": 650_000_001},
        {"process_response_ns": 150_000_000},
        {"round": True},
        {"process_started_ns": None},
        {"logical_tick": 122},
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
                "process_started_ns": start + 510_000_000,
                "process_response_ns": start + 690_000_000,
                "response_ns": start + 700_000_000,
                "budget_ns": 2_000_000_000,
            }
        )
    validate_raw_decision_rows(rows)
    for change in (
        {"process_started_ns": 1},
        {"round": True},
        {"unexpected": 1},
        {"process_response_ns": rows[1]["process_started_ns"]},
    ):
        mutated = copy.deepcopy(rows)
        mutated[1].update(change)
        with pytest.raises(ValueError):
            validate_raw_decision_rows(mutated)
    rows[1]["scheduled_start_ns"] -= 1
    with pytest.raises(ValueError):
        validate_raw_decision_rows(rows)


def test_preflight_continuation_requires_exact_history_and_only_harness(monkeypatch) -> None:
    from tools import native_paced_qualification as qualification

    revisions = {
        "HEAD^1": "d0d4a034805d3f68fce37d189b87f45395107074",
        "HEAD^1^{tree}": "53f0f83270f5ce4b68e78712fb37fcabe6b65f4f",
        "HEAD^1^1": "f7b21b5cd39de4492446547339bccf37c91fdccb",
        "HEAD^1^1^{tree}": "cefecb4eb2af282d7ea7779d0f914924e0197060",
        "HEAD^1^1^1": "e9f87ad8a078895a18d2c668026726a814d2f1e8",
        "HEAD^1^1^1^{tree}": "855c7ca6c5db1f57703dac48af05d993e557b8ed",
        "HEAD^1^1^1^1": "ed9084ab79e826ea57dcc4f2a5405841c9597a7f",
        "HEAD^1^1^1^1^{tree}": "88a9534b5ddcf5c1d9787b07f9cf50bfb81877b0",
        "HEAD^1^1^1^1^1": "b7e78e0528b81b5047c967042e261eb34a14c1d9",
        "HEAD^1^1^1^1^1^{tree}": "77980b7ec21f7aefcb5709019b1798cf9e262c23",
        "HEAD^1^1^1^1^1^1": "b460a541d7ad20e7b02febac245ed5e15abd117a",
    }
    fixture = [
        "tools/native_paced_qualification.py",
        "tests/test_native_paced_research_contract.py",
    ]
    changed = fixture + [
        "src/marketworld/scenarios/economic_trial.py",
        "src/marketworld/scenarios/native_paced_research_contract.py",
        "src/marketworld/evaluation/native_intraday_snapshot.py",
    ]
    repair = changed + [
        ".github/workflows/windows-native-paced-research.yml",
        ".github/workflows/windows-native-paced-clock-diagnostic-v2.yml",
    ]

    def git(*args):
        if args[0] == "rev-parse":
            return revisions[args[1]]
        return "\n".join(
            {
                ("HEAD^1", "HEAD"): changed,
                ("HEAD^1^1", "HEAD^1"): fixture,
                ("HEAD^1^1^1", "HEAD^1^1"): repair,
            }[args[2:4]]
        )

    monkeypatch.setattr(qualification, "git", git)
    proof = qualification.verify_preflight_continuation()
    assert proof["original_native_anchor"] == revisions["HEAD^1^1^1^1"]
    changed.append("src/marketworld/scenarios/pacing.py")
    with pytest.raises(ValueError, match="runtime/probe"):
        qualification.verify_preflight_continuation()
    changed.pop()
    revisions["HEAD^1^1^{tree}"] = "0" * 40
    with pytest.raises(ValueError, match="ancestry"):
        qualification.verify_preflight_continuation()


def test_actual_process_monotonic_nesting_reproduces_old_measurement_bug(tmp_path) -> None:
    """Real subprocess exchange and actual OS clock; no simulated hour or native claim."""
    import json
    import sys
    import time

    from marketworld.scenarios.native_paced_research_contract import measure_monotonic_exchange
    from marketworld.scenarios.process_decider import ProcessDecider

    command = [
        sys.executable,
        "-I",
        "-S",
        "-u",
        "-c",
        "import sys,time\nfor line in sys.stdin: time.sleep(.010); print(line.strip(), flush=True)",
    ]
    with ProcessDecider(command, tmp_path, 2.0) as decider:
        # Original order: perf end may occur after the supposed enclosing monotonic end.
        start = time.monotonic_ns()
        perf_start = time.perf_counter()
        assert json.loads(decider.decide_with_timeout({"probe": 1}, 2.0)) == {"probe": 1}
        end = time.monotonic_ns()
        time.sleep(0.040)  # controlled interruption exceeds prior coarse quantum
        old_elapsed = time.perf_counter() - perf_start
        assert old_elapsed * 1e9 > (end - start) + 1000
        anchor = time.perf_counter_ns()
        admitted = time.perf_counter_ns() - anchor
        reply, inner_start, inner_end, elapsed = measure_monotonic_exchange(
            decider.decide_with_timeout, anchor, {"probe": 2}, 2.0
        )
        time.sleep(0.010)  # same overhead is outside the measured transport interval
        response = time.perf_counter_ns() - anchor
        assert json.loads(reply) == {"probe": 2}
        assert 0 <= admitted <= inner_start < inner_end <= response <= 2_000_000_000
        assert inner_end - inner_start >= 10_000_000
        assert elapsed == (inner_end - inner_start) / 1e9
        assert response - admitted >= inner_end - inner_start
        print(
            "ACTUAL_PROCESS_CLOCK_DIAGNOSTIC "
            + json.dumps(
                {
                    "platform": sys.platform,
                    "actual_subprocess_exchanges": 2,
                    "controlled_post_response_sleep_seconds": 0.010,
                    "controlled_old_boundary_sleep_seconds": 0.040,
                    "controlled_entrant_sleep_seconds": 0.010,
                    **native_clock_properties(),
                    "old_measured_perf_ns": old_elapsed * 1e9,
                    "old_measured_monotonic_ns": end - start,
                    "old_false_gate_excess_ns": old_elapsed * 1e9 - (end - start),
                    "old_gate_pass": False,
                    "new_admitted_ns": admitted,
                    "new_process_started_ns": inner_start,
                    "new_process_response_ns": inner_end,
                    "new_response_ns": response,
                    "new_exact_elapsed_seconds": elapsed,
                    "new_nested": True,
                    "new_exact_transport_conversion": True,
                    "new_old_budget_unmodified": True,
                    "real_time_qualified": False,
                },
                allow_nan=False,
            )
        )


def test_failure_evidence_retention_hashes_private_only(tmp_path) -> None:
    import hashlib
    import json

    from tools.native_paced_qualification import retain_failure_evidence

    world, evidence = tmp_path / "private", tmp_path / "evidence"
    world.mkdir()
    public = b'{"round":1}\n'
    (world / "native-decision-clock.jsonl").write_bytes(public)
    for name in ("market.sqlite3", "private-operator-decision-exchanges.jsonl"):
        (world / name).write_bytes(b"PRIVATE-ACCOUNT-SENTINEL")
    timing = {"schedule": {"completed_windows": 720, "schedule_finished": True}}
    (world / "failure.json").write_text(
        json.dumps(
            {
                "completed_market_windows": 720,
                "completed_decisions": 180,
                "wall_seconds": 3685.0,
                "timing": {**timing, "private_account": "PRIVATE-ACCOUNT-SENTINEL"},
                "private_account": "PRIVATE-ACCOUNT-SENTINEL",
            }
        ),
        encoding="utf-8",
    )
    (world / "private-native-failed-draft-report.json").write_text(
        json.dumps(
            {
                "research_clock_provenance": {
                    "real_time_qualified": False,
                    "private_account": "PRIVATE-ACCOUNT-SENTINEL",
                },
                "private_account": "PRIVATE-ACCOUNT-SENTINEL",
            }
        ),
        encoding="utf-8",
    )
    proof = retain_failure_evidence(world, evidence)
    assert proof["real_time_qualified"] is False and proof["timing"] == timing
    assert proof["completed_market_windows"] == 720
    assert proof["public_files"]["native-decision-clock.jsonl"]["rows"] == 1
    assert (evidence / "native-decision-clock.jsonl").read_bytes() == public
    expected = hashlib.sha256(b"PRIVATE-ACCOUNT-SENTINEL").hexdigest()
    assert proof["private_commitments"]["market.sqlite3"]["sha256"] == expected
    assert not (evidence / "market.sqlite3").exists()
    assert not (evidence / "private-native-failed-draft-report.json").exists()
    assert b"PRIVATE-ACCOUNT-SENTINEL" not in (evidence / "partial-evidence.json").read_bytes()
    assert "public-market-tape.jsonl" in proof["missing_files"]


@pytest.mark.skipif(platform.system() != "Windows", reason="actual native Windows clock only")
def test_native_highres_pacer_builtin_and_partial_real_window() -> None:
    """Observe a real partial window; never pretend it is a full hour."""
    import time

    from marketworld.scenarios.native_paced_research_contract import native_pacer

    pacer = native_pacer(NativePacedResearchPlan(42), 5.0, 720)
    assert pacer._clock_ns is time.perf_counter_ns and pacer._sleep is time.sleep
    pacer.begin(1)
    time.sleep(0.010)
    row = pacer.window_evidence(1)
    pacer.complete(1)
    assert row["scheduled_end_seconds"] == 5.0
    assert row["observed_actions_completed_seconds"] - row["observed_start_seconds"] >= 0.010
    assert pacer.snapshot()["completed_windows"] == 1
    assert pacer.snapshot()["schedule_finished"] is False
