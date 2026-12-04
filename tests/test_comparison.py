"""Independent dimensions require comparable seed coverage and preserve ties."""

import pytest

from marketworld.evaluation.comparison import compare_trials
from marketworld.evaluation.metrics import METRIC_DEFINITIONS


def row(entrant, seed, value, *, status="scored"):
    metrics = {"metric_version": "marketworld-equity-v1"}
    metrics.update({definition.metric_id: value for definition in METRIC_DEFINITIONS})
    return {
        "case_id": "case", "scenario_id": "test", "entrant_id": entrant,
        "seed": seed, "manifest_sha256": str(seed), "information_sha256": None,
        "timeout_seconds_per_window": 5.0,
        "status": status, "recovery_verified": status == "scored",
        "metrics": metrics if status == "scored" else None,
    }


def test_complete_rank_direction_and_ties():
    trials = [row(name, seed, value) for seed in (1, 2)
              for name, value in (("a", 1), ("b", 2), ("c", 2))]
    case = compare_trials(trials)[0]
    assert case["ranking_eligible"]
    ret, draw = case["dimensions"][:2]
    assert [(r["entrant_id"], r["rank"]) for r in ret["ranking"]] == [
        ("b", 1), ("c", 1), ("a", 3),
    ]
    assert [(r["entrant_id"], r["rank"]) for r in draw["ranking"]] == [
        ("a", 1), ("b", 2), ("c", 2),
    ]
    pair = ret["paired_comparisons"][0]
    assert pair["mean_advantage_a"] == -1
    assert pair["wins_b"] == 2


def test_failure_disables_cohort_rank_but_keeps_pair_coverage():
    case = compare_trials([
        row("a", 1, 1), row("a", 2, 3), row("b", 1, 2),
        row("b", 2, 0, status="interrupted"),
    ])[0]
    assert not case["ranking_eligible"]
    assert all(not d["ranking"] for d in case["dimensions"])
    pair = case["dimensions"][0]["paired_comparisons"][0]
    assert pair["scored_pairs"] == 1
    assert pair["planned_pairs"] == 2
    assert pair["mean_advantage_a"] == -1


def test_rejects_missing_duplicate_and_incomparable_trials():
    a = row("a", 1, 0)
    with pytest.raises(ValueError, match="duplicate"):
        compare_trials([a, a])
    with pytest.raises(ValueError, match="seed matrix"):
        compare_trials([a, row("b", 2, 0)])
    with pytest.raises(ValueError, match="incomparable"):
        compare_trials([a, {**row("b", 1, 0), "manifest_sha256": "different"}])
