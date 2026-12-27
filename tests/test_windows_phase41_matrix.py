"""Bounded orchestration and public folding; no actual trades in these tests."""
from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "windows_phase41_matrix",
    Path(__file__).resolve().parents[1] / "tools/windows_phase41_matrix.py",
)
assert SPEC and SPEC.loader
matrix = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = matrix
SPEC.loader.exec_module(matrix)

SOURCE = "1" * 40
PACKAGE = "2" * 64


@pytest.fixture
def plan(tmp_path):
    artifact = tmp_path / "entrant.py"
    artifact.write_text("# fixture only\n")
    return matrix.make_plan(artifact, sys.executable, tmp_path)


def fixture_shard(plan, scenario, *, failed=False):
    """Synthetic unit fixture: exercise folding, not actual replay certification."""
    from marketworld.scenarios.economic_matrix_dispatch import _contrast

    pairs = tuple(f"{scenario}-pair-{i:02d}" for i in range(1, 6))
    claimed = matrix._selected(plan, pairs)
    evidence = {
        key: {"status": "scored", "projection": "same-pair-projection", "metrics": {
            "total_return": i / 1000, "maximum_drawdown": 0.01,
            "marked_inventory_executable_fraction": None,
        }}
        for i, key in enumerate(claimed)
    }
    if failed:
        evidence[claimed[0]] = {"status": "failed"}
    empty = matrix.aggregate_matrix(plan, [])
    status = {row["trial_id"]: evidence.get(row["trial_id"], {}).get("status", "missing")
              for row in plan.trials}
    contrasts = _contrast(plan, evidence)
    empty.update({
        "claimed_trials": len(claimed), "counts": matrix._counts(status, status),
        "claimed_counts": matrix._counts(claimed, status),
        "trials": [{"trial_id": key, "status": st} for key, st in status.items()],
        "contrasts": contrasts,
        "dimensions": matrix.economic_dimensions(
            plan.trials, evidence, set(claimed), contrasts, scenarios=matrix.SCENARIOS,
            strategies=matrix.STRATEGIES, seeds_per_scenario=5,
        ),
    })
    groups = [matrix._group_record(
        i + 1, len(group) * 7, matrix.Launch(1 if failed else 0, False, True, True, 1), True,
    ) for i, group in enumerate(matrix.GROUPS)]
    return matrix._envelope(plan, SOURCE, PACKAGE, scenario, empty, claimed, groups, True)


def test_exact_portable_commitment(plan, tmp_path):
    other = tmp_path / "other-runner"
    other.mkdir()
    artifact = other / "entrant.py"
    artifact.write_bytes(plan.artifact.read_bytes())
    other_plan = matrix.make_plan(artifact, sys.executable, other)
    assert other_plan.digest != plan.digest
    assert matrix.portable_commitment(plan, SOURCE, PACKAGE) == matrix.portable_commitment(
        other_plan, SOURCE, PACKAGE,
    )
    assert len(plan.trials) == 175 and plan.settings["background_group_traders"] == 64
    selected = [matrix._selected(plan, matrix.pairs_for(s, i))
                for s in matrix.SCENARIOS for i in range(3)]
    assert [len(x) for x in selected] == [14, 14, 7] * 5
    assert len({key for group in selected for key in group}) == 175


def test_complete_synthetic_projection(plan):
    rows = {s: [fixture_shard(plan, s)] for s in matrix.SCENARIOS}
    result = matrix.combine(plan, SOURCE, PACKAGE, rows)
    assert result["engineering_matrix_complete"]
    assert result["counts"]["scored"] == 175
    assert all(row["complete_all_scenarios"]
               for row in result["dimensions"]["cross_scenario_robustness"])
    assert not result["formal_holdout_certified"]


def test_partial_missing_and_failed_arms(plan):
    rows = {"normal": [fixture_shard(plan, "normal", failed=True)],
            "speculation": [fixture_shard(plan, "speculation")]}
    result = matrix.combine(plan, SOURCE, PACKAGE, rows)
    assert result["counts"] == {
        "scored": 69, "failed": 1, "missing": 105, "unscored": 0, "invalid_evidence": 0,
    }
    assert len(result["missing_scenarios"]) == 3 and not result["engineering_matrix_complete"]
    assert all(not row["complete_all_scenarios"]
               for row in result["dimensions"]["cross_scenario_robustness"])


@pytest.mark.parametrize("case", [
    "wrong_package", "wrong_source", "wrong_scenario", "wrong_version", "bad_digest",
    "overlap", "wrong_settings", "nonlocal_replay", "forged_contrast", "foreign_score",
])
def test_reject_bad_shard(plan, case):
    shard = fixture_shard(plan, "normal")
    if case == "wrong_package":
        shard["package_sha256"] = "3" * 64
    elif case == "wrong_source":
        shard["source_commit"] = "3" * 40
    elif case == "wrong_scenario":
        shard["scenario"] = "transition"
    elif case == "wrong_version":
        shard["plan_version"] = 2
    elif case == "bad_digest":
        shard["aggregate_sha256"] = "3" * 64
    elif case == "wrong_settings":
        shard["settings"] = {**shard["settings"], "range_codec": "zstd-3"}
    elif case == "nonlocal_replay":
        shard["local_independent_replay_completed"] = False
    elif case == "forged_contrast":
        row = shard["aggregate"]["contrasts"][0]
        row["metrics"]["total_return"]["cross_seed_summary"]["mean"] = 9
        shard["aggregate_sha256"] = matrix.sha256(matrix._canonical(shard["aggregate"])).hexdigest()
    elif case == "foreign_score":
        shard["aggregate"]["trials"][-1]["status"] = "scored"
        shard["aggregate_sha256"] = matrix.sha256(matrix._canonical(shard["aggregate"])).hexdigest()
    rows = [shard, copy.deepcopy(shard)] if case == "overlap" else [shard]
    result = matrix.combine(plan, SOURCE, PACKAGE, {"normal": rows})
    assert result["invalid_scenarios"] == ["normal"]
    assert result["counts"]["scored"] == 0 and result["counts"]["missing"] == 175
    assert not result["engineering_matrix_complete"]
