"""Synthetic admission fixtures only; no claim of measured native Windows outcomes."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools/service_cost_research_ci.py"
spec = importlib.util.spec_from_file_location("service_cost_ci", SCRIPT)
assert spec and spec.loader
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)
SOURCE = "a" * 40


def fixture(seed):
    return {
        "source": SOURCE,
        "manifest_sha256": ci.digest(ci.MANIFEST),
        "seed": seed,
        "platform": "Windows",
        "status": "verified",
        "arms": [
            {
                "seed": seed, "arm": arm, "status": "verified", "research_only": True,
                "score_eligible": False, "independent_replay_and_public_evidence_verified": True,
                "formal_windows": 180, "entrant_fills_on_actions": 1,
                "history_fingerprint": "synthetic-test-only",
            } for arm in ci.expected_plan()["arms"]
        ],
    }


def prepare(tmp_path, *, mutate=None):
    plan = ci.expected_plan()
    for seed in (*plan["held_out_seeds"], plan["reproduction_seed"]):
        result = fixture(seed)
        if mutate:
            mutate(result)
        ci.write(tmp_path / str(seed) / "result.json", result)
    return tmp_path / "aggregate.json"


def test_manifest_seed_rule_and_complete_exact_coverage(tmp_path):
    assert ci.expected_plan()["held_out_seeds"] == [1262515133, 1837748126, 1879929603]
    output = prepare(tmp_path)
    assert ci.aggregate(SOURCE, tmp_path, output) == 0
    assert json.loads(output.read_text())["expected_arms"] == 12


def test_aggregate_rejects_official_score_eligibility(tmp_path):
    output = prepare(tmp_path, mutate=lambda row: row["arms"][2].update(score_eligible=True))
    assert ci.aggregate(SOURCE, tmp_path, output) == 1


def test_aggregate_rejects_missing_or_mixed_source(tmp_path):
    output = prepare(tmp_path, mutate=lambda row: row.update(source="b" * 40))
    assert ci.aggregate(SOURCE, tmp_path, output) == 1


def test_aggregate_rejects_non_windows(tmp_path):
    output = prepare(tmp_path, mutate=lambda row: row.update(platform="Linux"))
    assert ci.aggregate(SOURCE, tmp_path, output) == 1
