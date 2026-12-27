"""Independent joint provenance and fail-closed official admission."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from marketworld.control.economics import EconomicSettings
from marketworld.scenarios.economic_matrix_dispatch import _validate_report
from marketworld.scenarios.economic_trial import cash_baseline, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig, generate_world
from marketworld.scenarios.research_joint import (
    JOINT_ANCHOR,
    JOINT_ROLES,
    JOINT_VERSION,
    joint_manifest,
    verify_joint_manifest,
)
from marketworld.scenarios.stochastic_schedule import SCHEDULE_VERSION


@pytest.mark.parametrize(
    "options",
    [
        {"research_schedule_version": SCHEDULE_VERSION, "maker_quote_anchor_policy": JOINT_ANCHOR},
        {
            "research_schedule_version": SCHEDULE_VERSION,
            "background_role_allocation_policy": JOINT_ROLES,
        },
        {"research_joint_version": JOINT_VERSION, "research_schedule_version": SCHEDULE_VERSION},
        {
            "research_joint_version": JOINT_VERSION,
            "maker_quote_anchor_policy": JOINT_ANCHOR,
            "background_role_allocation_policy": JOINT_ROLES,
        },
        {
            "research_joint_version": JOINT_VERSION,
            "research_schedule_version": SCHEDULE_VERSION,
            "maker_quote_anchor_policy": JOINT_ANCHOR,
            "background_role_allocation_policy": JOINT_ROLES,
            "history_mode": "continuous-v1",
            "maker_policy": "inventory-v1",
            "liquidity_profile": "notional-v1",
        },
    ],
)
def test_joint_admission_requires_explicit_process_and_policy(options, tmp_path: Path):
    root = tmp_path / "never"
    with pytest.raises(ValueError, match="research schedule requires|joint research requires"):
        run_economic_trial(WorldConfig(42, firms=5), root, cash_baseline, **options)
    assert not root.exists()


def test_joint_manifest_source_policy_genesis_tamper(tmp_path: Path):
    world = generate_world(
        WorldConfig(42, "information_noise", firms=5), schedule_version=SCHEDULE_VERSION
    )
    settings = {
        "maker_quote_anchor_policy": JOINT_ANCHOR,
        "background_role_allocation_policy": JOINT_ROLES,
    }
    market = {"fixture": "operator-only genesis"}
    p = tmp_path / "joint.json"
    q = tmp_path / "genesis.json"
    expected = joint_manifest(world, settings, market)
    p.write_text(json.dumps(expected), encoding="utf-8")
    q.write_text(json.dumps(market), encoding="utf-8")
    assert verify_joint_manifest(world, settings, market, p, q) == expected
    for field in ("market_genesis_manifest_sha256", "joint_version", "source_module_sha256"):
        damaged = dict(expected)
        damaged[field] = "altered"
        p.write_text(json.dumps(damaged), encoding="utf-8")
        with pytest.raises(ValueError, match="joint research manifest differs"):
            verify_joint_manifest(world, settings, market, p, q)
    p.write_text(json.dumps(expected), encoding="utf-8")
    with pytest.raises(ValueError, match="anchor policy mismatch"):
        verify_joint_manifest(
            world, dict(settings, maker_quote_anchor_policy="initial-or-last-v1"), market, p, q
        )
    q.write_text(json.dumps({"fixture": "changed"}), encoding="utf-8")
    with pytest.raises(ValueError, match="retained market manifest differs"):
        verify_joint_manifest(world, settings, market, p, q)


def test_joint_result_cannot_enter_typed_or_matrix_apis():
    for field, val in [
        ("research_joint_version", JOINT_VERSION),
        ("research_schedule_version", SCHEDULE_VERSION),
        ("maker_quote_anchor_policy", JOINT_ANCHOR),
        ("background_role_allocation_policy", JOINT_ROLES),
    ]:
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            EconomicSettings.model_validate({"seed": 42, field: val})
    with pytest.raises(ValueError, match="standalone research evidence"):
        _validate_report({"status": "completed", "research_joint_version": JOINT_VERSION}, {}, {})
