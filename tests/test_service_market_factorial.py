"""Research admission and exact pairing checks; native execution is separate."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from pydantic import ValidationError

from marketworld.control.economics import EconomicSettings
from marketworld.scenarios.economic_trial import (
    SERVICE_MARKET_COMPOSITION,
    SERVICE_MARKET_FACTORIAL,
    cash_baseline,
    run_economic_trial,
)
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_world import WORLD_MODEL

SCRIPT = Path(__file__).resolve().parents[1] / "tools/service_market_factorial_ci.py"
spec = importlib.util.spec_from_file_location("service_market_ci", SCRIPT)
assert spec and spec.loader
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)

COMMON = {
    "world_model": WORLD_MODEL,
    "maker_policy": "inventory-v1",
    "liquidity_profile": "notional-v1",
    "history_mode": "continuous-v1",
}
IMPROVED = {
    "service_market_composition": SERVICE_MARKET_COMPOSITION,
    "maker_quote_anchor_policy": "reference-on-untraded-v1",
    "background_role_allocation_policy": "seeded-stratified-v1",
    "willingness_policy": "bounded-willingness-v1",
}


def test_manifest_and_eight_exact_source_comparators():
    plan = ci.expected_plan()
    assert plan["new_prospective_seed"] == 637508283
    rows = ci.comparator_reports()
    assert len(rows) == 8
    assert rows[771236, "canonical-normal"]["independent_metrics"] is not None
    assert rows[771236, "improved-severe"]["independent_metrics"] is None


def test_factorial_refuses_partial_profile_and_typed_admission(tmp_path):
    cfg = WorldConfig(seed=71, firms=5, background_traders=10)
    with pytest.raises(ValueError, match="exact committed market arms"):
        run_economic_trial(
            cfg, tmp_path / "partial", cash_baseline,
            service_market_factorial=SERVICE_MARKET_FACTORIAL,
            willingness_policy="bounded-willingness-v1", **COMMON,
        )
    with pytest.raises(ValidationError):
        EconomicSettings(seed=71, service_market_factorial=SERVICE_MARKET_FACTORIAL)
    assert not list(tmp_path.iterdir())


def test_actual_four_arm_reports_rejected_and_paired(tmp_path):
    cfg = WorldConfig(seed=71, firms=5, background_traders=10)
    rows = []
    for arm in ci.ARMS:
        improved = arm.startswith("improved")
        severity = "severe" if arm.endswith("severe") else None
        report = run_economic_trial(
            cfg, tmp_path / arm, cash_baseline,
            service_market_factorial=SERVICE_MARKET_FACTORIAL,
            service_cost_research=severity, **COMMON, **(IMPROVED if improved else {}),
        )
        assert report["research_only"] is True
        assert report["score_eligible"] is False
        assert report["independent_metrics"] is None
        assert report["research_diagnostic_metrics"] is not None
        assert report["recovery_verified"]
        assert report["network_accounting"]["independent_recovery_verified"]
        ci.require_rejected(report)
        rows.append(report)
    cn, cs, imn, ims = rows
    assert cn["public_projection_sha256"] == imn["public_projection_sha256"]
    assert cs["public_projection_sha256"] == ims["public_projection_sha256"]
    assert cn["traded_prehistory"]["boundary_state_fingerprint"] == cs[
        "traded_prehistory"
    ]["boundary_state_fingerprint"]
    assert imn["traded_prehistory"]["boundary_state_fingerprint"] == ims[
        "traded_prehistory"
    ]["boundary_state_fingerprint"]


def test_pair_coverage_and_admission_guard_with_synthetic_fixture():
    seed = 637508283
    rows = [
        {
            "seed": seed, "arm": arm, "status": "verified", "research_only": True,
            "score_eligible": False, "official_report_admission_rejected": True,
            "independent_replay_and_public_evidence_verified": True, "formal_windows": 180,
            "entrant_fills_on_actions": 1, "background_fills_on_actions": 1,
            "history_fingerprint": arm.split("-")[0],
            "public_projection_sha256": arm.split("-")[1],
            "ledger_sha256": arm.split("-")[1], "cash_conserved_minor": 100,
            "source_reproduction": None, "diagnostic_entrant_return": 0.0,
            "diagnostic_max_drawdown": 0.0,
        } for arm in ci.ARMS
    ]
    assert ci.paired(rows, seed)
    effect = ci.interaction(rows)["diagnostic_entrant_return"]
    assert effect["interaction_difference_in_differences"] == 0
    rows[1]["official_report_admission_rejected"] = False
    assert not ci.paired(rows, seed)
