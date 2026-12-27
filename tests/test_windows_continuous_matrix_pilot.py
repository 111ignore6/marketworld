"""Bounded orchestration only: no full 35-arm matrix is run in ordinary CI."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from marketworld.scenarios.baseline_matrix import plan_baseline_matrix
from marketworld.scenarios.economic_matrix_dispatch import (
    _commitment,
    aggregate_matrix,
    load_matrix_plan,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples/entrants/economic_baseline.py"
spec = importlib.util.spec_from_file_location(
    "windows_continuous_matrix_pilot", ROOT / "tools/windows_continuous_matrix_pilot.py",
)
assert spec is not None and spec.loader is not None
pilot = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pilot
spec.loader.exec_module(pilot)


def _plan(entrant):
    return plan_baseline_matrix(
        [pilot.ENGINEERING_SEED], policy_seed_root=pilot.POLICY_ROOT,
        entrant_script=entrant, firms=5, background_traders=10,
        maker_policy="inventory-v1", liquidity_profile="notional-v1",
        history_mode="continuous-v1",
    )


def test_dry_run_committed_v3_plan_and_14_14_7_commands(tmp_path, monkeypatch):
    private, public = tmp_path / "private", tmp_path / "public"
    private.mkdir()
    public.mkdir()
    def forbidden(*args, **kwargs):
        pytest.fail("dry run launched a process")
    monkeypatch.setattr(pilot, "_launch", forbidden)
    pilot._dry_run(SCRIPT, private, public)
    plan_path = private / "private-plan.json"
    raw = pilot._read(plan_path)
    plan = load_matrix_plan(plan_path, raw["plan_sha256"])
    assert raw["plan_version"] == 3 and len(plan.trials) == 35
    assert plan.settings == pilot.PLAN_SETTINGS
    all_selected = []
    for index, (group, size) in enumerate(zip(pilot.GROUPS, (14, 14, 7), strict=True)):
        command = pilot._dispatch_command(
            ["python", "-m"], plan_path, plan, private / str(index), group,
        )
        assert command[-2:] == ["--max-trials", str(size)]
        assert command.count("--pair-id") == len(group)
        assert command.count("--strategy") == 7
        assert plan.digest in command
        assert "--world-seeds" not in command and "--policy-seed-root" not in command
        all_selected.extend(pilot._selected(plan, group))
    assert len(all_selected) == len(set(all_selected)) == 35
    aggregate = pilot._read(public / "aggregate.json")
    assert aggregate["counts"] == {
        "scored": 0, "unscored": 0, "failed": 0, "missing": 35, "invalid_evidence": 0,
    }
    summary = pilot._read(public / "summary.json")
    assert summary["status"] == "planned-only" and not summary["formal_benchmark_certified"]


def _fake_app(tmp_path):
    app = tmp_path / "A portable app"
    (app / "entrants").mkdir(parents=True)
    entrant = app / "entrants/economic_baseline.py"
    entrant.write_bytes(SCRIPT.read_bytes())
    output = tmp_path / "Pilot output"
    output.mkdir()
    return app, entrant, output


def _mock_group(root, plan, selected, *, failure=True, public_report=True):
    root.mkdir()
    (root / "entrant.py").write_bytes(plan.artifact.read_bytes())
    pilot._write(root / "dispatch-commitment.json", _commitment(plan, selected))
    if failure:
        trial = root / selected[0]
        trial.mkdir()
        pilot._write(trial / "receipt.json", {"trial_id": selected[0], "status": "failed"})
    if public_report:
        pilot._write(root / "public-aggregate.json", aggregate_matrix(plan, [root]))


def test_failed_arm_and_bounded_timeout_do_not_stop_other_groups(tmp_path, monkeypatch):
    app, entrant, output = _fake_app(tmp_path)
    monkeypatch.setattr(pilot, "_system_environment", lambda _: {})
    calls = []
    group = 0

    def launch(command, env, timeout):
        nonlocal group
        calls.append((command, timeout))
        if "marketworld.scenarios.baseline_matrix" in command:
            pilot._write(Path(command[command.index("--output") + 1]), _plan(entrant))
            return pilot.Launch(0, False, True, True, 0.1)
        plan_path = Path(command[command.index("--plan") + 1])
        plan = load_matrix_plan(plan_path, pilot._read(plan_path)["plan_sha256"])
        if "dispatch" in command:
            group += 1
            root = Path(command[command.index("--root") + 1])
            scenarios = pilot.GROUPS[group - 1]
            _mock_group(root, plan, pilot._selected(plan, scenarios),
                        failure=group != 3, public_report=group != 2)
            return (
                pilot.Launch(None, True, True, True, timeout)
                if group == 2 else pilot.Launch(1 if group == 1 else 0, False, True, True, 0.1)
            )
        assert "aggregate" in command
        roots = [Path(command[i + 1]) for i, v in enumerate(command) if v == "--root"]
        result = aggregate_matrix(plan, roots)
        pilot._write(Path(command[command.index("--output") + 1]), result)
        return pilot.Launch(1, False, True, True, 0.1)

    monkeypatch.setattr(pilot, "_launch", launch)
    assert pilot.run_pilot(app, output, "a" * 64) == 1
    assert [timeout for _, timeout in calls] == [30, 1200, 1200, 600, 900]
    assert group == 3
    summary = pilot._read(output / "public/summary.json")
    aggregate = pilot._read(output / "public/aggregate.json")
    assert summary["status"] == "incomplete" and summary["aggregate_completed"]
    assert aggregate["claimed_trials"] == 35
    assert aggregate["counts"] == {
        "scored": 0, "unscored": 0, "failed": 2, "missing": 33, "invalid_evidence": 0,
    }
    assert summary["group_dispatches"][0]["independently_verified_group_counts"]["failed"] == 1
    assert summary["group_dispatches"][1]["independently_verified_group_counts"] is None
    assert summary["group_dispatches"][1]["timed_out"]
    assert summary["group_dispatches"][2]["started"]
    assert set(p.name for p in (output / "public").iterdir()) == {
        "aggregate.json", "summary.json",
    }
    assert '"world_config"' not in json.dumps(aggregate)
    assert '"policy_seed"' not in json.dumps(summary)


def test_unverified_timeout_cleanup_stops_new_processes(tmp_path, monkeypatch):
    app, entrant, output = _fake_app(tmp_path)
    monkeypatch.setattr(pilot, "_system_environment", lambda _: {})
    calls = []

    def launch(command, env, timeout):
        calls.append(command)
        if "marketworld.scenarios.baseline_matrix" in command:
            pilot._write(Path(command[command.index("--output") + 1]), _plan(entrant))
            return pilot.Launch(0, False, True, True, 0.1)
        return pilot.Launch(None, True, False, True, timeout)

    monkeypatch.setattr(pilot, "_launch", launch)
    assert pilot.run_pilot(app, output, "b" * 64) == 1
    assert len(calls) == 2  # planner + first group only
    summary = pilot._read(output / "public/summary.json")
    assert not summary["aggregate_completed"]
    assert summary["counts"]["missing"] == 35
    assert [row["started"] for row in summary["group_dispatches"]] == [True, False, False]
    assert not summary["group_dispatches"][0]["cleanup_verified"]


def test_public_validation_rejects_private_fields_and_forged_counts(tmp_path):
    draft, committed = tmp_path / "draft.json", tmp_path / "plan.json"
    pilot._write(draft, _plan(SCRIPT))
    plan = pilot._commit_pilot_plan(draft, committed, SCRIPT)
    report = aggregate_matrix(plan, [])
    pilot._validate_public(report, plan, set(), (str(tmp_path),))
    report["counts"]["missing"] = 0
    with pytest.raises(ValueError, match="coverage"):
        pilot._validate_public(report, plan, set(), (str(tmp_path),))
    report["counts"]["missing"] = 35
    report["dimensions"]["risk"][0]["private_token"] = "not public"
    with pytest.raises(ValueError, match="private field"):
        pilot._validate_public(report, plan, set(), (str(tmp_path),))
