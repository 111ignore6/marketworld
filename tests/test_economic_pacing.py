"""Absolute schedule, external deadlines, and honest timing failure evidence."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from marketworld.scenarios.economic_trial import (
    TrialBudget,
    cash_baseline,
    run_economic_trial,
)
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.pacing import (
    NANOSECONDS,
    PacingBoundaryMissed,
    PacingClockError,
    TrialTiming,
    WindowPacer,
)
from marketworld.scenarios.process_decider import (
    DecisionProcessError,
    DecisionTimeout,
    ProcessDecider,
)

CASH_COMMAND = [
    sys.executable, "-I", "-S", "-c",
    "import json,sys\nfor line in sys.stdin:\n r=json.loads(line)\n"
    " print(json.dumps({'protocol':r['protocol'],'round':r['round'],"
    "'observed_revision':r['observation']['market_revision'],'actions':[]}),flush=True)",
]
SLOW_COMMAND = [
    sys.executable, "-I", "-S", "-c",
    "import sys,time\nfor line in sys.stdin:\n time.sleep(30)\n print('{}',flush=True)",
]


class FakeClock:
    def __init__(self):
        self.now = 100 * NANOSECONDS
        self.sleeps = []

    def clock(self):
        return self.now

    def advance(self, seconds):
        self.now += round(seconds * NANOSECONDS)

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.advance(seconds)


def test_timing_policies_are_distinct_and_reject_incompatible_budgets():
    assert TrialTiming().mode == "fast-forward"
    assert not TrialTiming().externally_budgeted
    standard = TrialTiming("paced-standard")
    accelerated = TrialTiming("paced-accelerated")
    assert standard.nominal_formal_seconds(180) == 3600
    assert standard.decision_budget_seconds == 10
    assert accelerated.nominal_formal_seconds(180) == 360
    assert accelerated.decision_budget_seconds == 1
    for seconds in (10, 30, 60):
        budgeted = TrialTiming("budgeted", seconds)
        assert budgeted.externally_budgeted and budgeted.nominal_formal_seconds(180) is None
    with pytest.raises(ValueError, match="shorter"):
        TrialTiming("paced-standard", 30)
    with pytest.raises(ValueError):
        TrialTiming("paced-accelerated", 2)
    with pytest.raises(ValueError):
        TrialTiming("budgeted", 11)
    with pytest.raises(ValueError):
        TrialTiming("budgeted")


def test_fake_clock_no_drift_and_final_close():
    clock = FakeClock()
    pacer = WindowPacer(2, 3, clock_ns=clock.clock, sleeper=clock.sleep)
    for number in range(1, 4):
        pacer.begin(number)
        clock.advance(0.2)
        pacer.admit_decision(number, 1)
        clock.advance(0.3)
        evidence = pacer.window_evidence(number)
        assert evidence["observed_start_seconds"] == (number - 1) * 2
        assert evidence["observed_actions_completed_seconds"] == (number - 1) * 2 + 0.5
        pacer.complete(number)
    pacer.finish()
    result = pacer.snapshot()
    assert result["completed_windows"] == 3 and result["schedule_finished"]
    assert result["observed_formal_seconds"] == 6
    assert result["scheduled_wait_seconds"] == 4.5
    assert clock.sleeps == [1.5, 1.5, 1.5]


@pytest.mark.parametrize("stage", ["window_start", "decision_admission", "window_commit"])
def test_fixed_boundary_miss_never_moves_or_drops_window(stage):
    clock = FakeClock()
    def lagged_sleep(seconds):
        clock.advance(seconds + 0.06)
    pacer = WindowPacer(2, 3, clock_ns=clock.clock, sleeper=lagged_sleep)
    pacer.begin(1)
    if stage == "window_start":
        pacer.complete(1)
        operation = lambda: pacer.begin(2)  # noqa: E731
    elif stage == "decision_admission":
        clock.advance(1.1)
        operation = lambda: pacer.admit_decision(1, 1)  # noqa: E731
    else:
        pacer.admit_decision(1, 1)
        clock.advance(2.01)
        operation = lambda: pacer.complete(1)  # noqa: E731
    with pytest.raises(PacingBoundaryMissed) as failure:
        operation()
    assert failure.value.detail()["stage"] == stage
    assert not pacer.snapshot()["schedule_finished"]
    assert pacer.snapshot()["completed_windows"] == (1 if stage == "window_start" else 0)


def test_invalid_clock_fails_without_infinite_wait():
    clock = FakeClock()
    stalled = WindowPacer(2, 2, clock_ns=clock.clock, sleeper=lambda _: None)
    stalled.begin(1)
    stalled.complete(1)
    with pytest.raises(PacingClockError, match="failed to advance"):
        stalled.begin(2)
    backwards = WindowPacer(2, 2, clock_ns=clock.clock, sleeper=clock.sleep)
    clock.advance(-1)
    with pytest.raises(PacingClockError, match="backwards"):
        backwards.begin(1)


def test_real_short_paced_schedule_uses_external_decision_exchange(tmp_path: Path):
    """Three real accelerated windows (six seconds), not a full six-minute trial."""
    with ProcessDecider(CASH_COMMAND, tmp_path, 30) as agent:
        pacer = WindowPacer(2, 3)
        evidence = []
        for number in range(1, 4):
            pacer.begin(number)
            pacer.admit_decision(number, 1)
            request = {"protocol": "marketworld-economic-window-v1", "round": number,
                       "observation": {"market_revision": number}}
            result = json.loads(agent.decide_with_timeout(request, 1))
            assert result["round"] == number
            evidence.append(pacer.window_evidence(number))
            pacer.complete(number)
        pacer.finish()
        summary = pacer.snapshot()
    assert summary["schedule_finished"]
    assert 6 <= summary["observed_formal_seconds"] <= 6.05
    assert 0 < summary["scheduled_wait_seconds"] < 6.05
    assert [row["scheduled_start_seconds"] for row in evidence] == [0, 2, 4]
    assert all(row["observed_actions_completed_seconds"] <= row["scheduled_end_seconds"]
               for row in evidence)
    print(json.dumps({"summary": summary, "windows": evidence}, sort_keys=True))


def test_external_override_enforces_deadline_and_closes_process(tmp_path: Path):
    with ProcessDecider(SLOW_COMMAND, tmp_path, 30) as agent:
        start = time.monotonic()
        with pytest.raises(DecisionTimeout):
            agent.decide_with_timeout({"round": 1}, 0.1)
        assert time.monotonic() - start < 3
        with pytest.raises(DecisionProcessError, match="closed"):
            agent({"round": 2})


def test_paced_trial_failure_retains_evidence_without_score(tmp_path: Path):
    root = tmp_path / "late-world"
    with ProcessDecider(SLOW_COMMAND, tmp_path, 30) as agent:
        with pytest.raises(DecisionTimeout):
            run_economic_trial(
                WorldConfig(7, firms=5, background_traders=5), root, agent,
                timing=TrialTiming("paced-accelerated", 0.1),
                budget=TrialBudget(wall_seconds=400),
            )
    failure = json.loads((root / "failure.json").read_text())
    assert failure["completed_windows"] == 0
    assert failure["timing_failure"]["stage"] == "external_decision_timeout"
    assert failure["timing_failure"]["decision_budget_seconds"] == 0.1
    assert failure["timing"]["schedule"]["active_window"] == 1
    assert not failure["timing"]["schedule"]["schedule_finished"]
    assert not (root / "report.json").exists()


def test_timed_mode_requires_external_and_enough_total_budget(tmp_path: Path):
    config = WorldConfig(1, firms=5, background_traders=0)
    root = tmp_path / "not-created"
    with pytest.raises(ValueError, match="externally timed"):
        run_economic_trial(config, root, cash_baseline, timing=TrialTiming("paced-accelerated"))
    assert not root.exists()
    with ProcessDecider(CASH_COMMAND, tmp_path, 30) as agent:
        with pytest.raises(ValueError, match="paced duration"):
            run_economic_trial(
                config, root, agent, timing=TrialTiming("paced-accelerated"),
                budget=TrialBudget(wall_seconds=360),
            )
    assert not root.exists()


def test_budgeted_trial_is_not_paced_and_replays(tmp_path: Path):
    root = tmp_path / "budgeted"
    budgeted_command = CASH_COMMAND[:-1] + [CASH_COMMAND[-1].replace(
        " r=json.loads(line)\n",
        " r=json.loads(line)\n assert r['timing']=={'mode':'budgeted',"
        "'decision_budget_seconds':10,'window_period_seconds':None}\n",
    )]
    with ProcessDecider(budgeted_command, tmp_path, 30) as agent:
        result = run_economic_trial(
            WorldConfig(2, firms=5, background_traders=5), root, agent,
            timing=TrialTiming("budgeted", 10),
        )
    assert result["recovery_verified"] and result["decision_windows"] == 180
    assert result["independent_metrics"]["total_return"] == 0
    assert not result["paced"]
    timing = result["timing"]
    assert timing["mode"] == "budgeted"
    assert timing["external_decision_enforced"] and timing["decision_budget_seconds"] == 10
    assert timing["schedule"] is None
    assert timing["formal_window_seconds"] > 0 and timing["preformal_setup_seconds"] > 0
    assert timing["seal_and_independent_replay_seconds"] > 0
    assert timing["completed_decision_wall_seconds"] > 0
