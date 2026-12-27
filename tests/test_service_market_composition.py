"""Local source-only guard and paired smoke checks; not native qualification."""
from pathlib import Path

import pytest

from marketworld.scenarios.economic_trial import (
    SERVICE_MARKET_COMPOSITION,
    cash_baseline,
    run_economic_trial,
)
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_world import WORLD_MODEL

POLICIES = {
    "world_model": WORLD_MODEL,
    "maker_policy": "inventory-v1",
    "liquidity_profile": "notional-v1",
    "history_mode": "continuous-v1",
    "maker_quote_anchor_policy": "reference-on-untraded-v1",
    "background_role_allocation_policy": "seeded-stratified-v1",
    "willingness_policy": "bounded-willingness-v1",
}


def test_composition_rejects_partial_or_uncommitted_policies(tmp_path: Path):
    config = WorldConfig(seed=71, firms=5, background_traders=10)
    with pytest.raises(ValueError, match="exactly the committed"):
        run_economic_trial(config, tmp_path / "partial", cash_baseline,
                           service_market_composition=SERVICE_MARKET_COMPOSITION,
                           world_model=WORLD_MODEL)
    with pytest.raises(ValueError, match="isolated policy"):
        run_economic_trial(config, tmp_path / "uncommitted", cash_baseline,
                           service_cost_research="severe", **POLICIES)
    with pytest.raises(ValueError, match="isolated policy"):
        run_economic_trial(
            config, tmp_path / "willingness-only", cash_baseline,
            service_cost_research="severe", world_model=WORLD_MODEL,
            willingness_policy="bounded-willingness-v1",
        )
    with pytest.raises(ValueError, match="isolated policy"):
        run_economic_trial(
            WorldConfig(seed=71, scenario="transition", firms=5, background_traders=10),
            tmp_path / "wrong-scene", cash_baseline,
            service_market_composition=SERVICE_MARKET_COMPOSITION, **POLICIES,
        )
    assert not list(tmp_path.iterdir())


def test_composition_pair_recovers_but_never_emits_official_score(tmp_path: Path):
    config = WorldConfig(seed=71, firms=5, background_traders=10)
    reports = [
        run_economic_trial(
            config, tmp_path / name, cash_baseline,
            service_market_composition=SERVICE_MARKET_COMPOSITION,
            service_cost_research=severity, **POLICIES,
        )
        for name, severity in (("normal", None), ("severe", "severe"))
    ]
    for report in reports:
        assert report["research_only"] is True
        assert report["score_eligible"] is False
        assert report["independent_metrics"] is None
        assert report["research_diagnostic_metrics"] is not None
        assert report["recovery_verified"] is True
        assert report["network_accounting"]["independent_recovery_verified"] is True
        assert report["service_market_composition"] == SERVICE_MARKET_COMPOSITION
        assert report["decision_windows"] == 180
    normal, severe = reports
    assert normal["world_model"] == WORLD_MODEL
    assert normal["public_projection_sha256"] != severe["public_projection_sha256"]
    assert normal["traded_prehistory"]["boundary_state_fingerprint"] == severe[
        "traded_prehistory"
    ]["boundary_state_fingerprint"]
    assert normal["network_accounting"]["initial_money_minor"] == severe[
        "network_accounting"
    ]["final_money_minor"]
