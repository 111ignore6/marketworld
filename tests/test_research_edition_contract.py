import json
import subprocess
import sys
from pathlib import Path

import pytest

from marketworld.scenarios.research_edition_contract import (
    BASE_POLICIES,
    EDITION_VERSION,
    JOINT,
    PROFILES,
    REPORT_SCHEMA,
    SCHEDULE,
    SERVICE_COMPOSITION,
    SERVICE_MODEL,
    V1,
    V2,
    resolve_profile,
    validate_quarantined_payload,
    validate_runner_contract,
    verify_quarantine_location,
)


@pytest.mark.parametrize(
    "profile,world,actual,scenario,severity",
    [
        ("canonical-normal-v1", V1, V1, "normal", None),
        ("canonical-normal-v2", V2, V2, "normal", None),
        ("stochastic-v1", V1, V1, "supply_crisis", None),
        ("stochastic-v2", V2, V2, "information_noise", None),
        ("service-cost-v2", V2, SERVICE_MODEL, "normal", "elevated"),
    ],
)
def test_profiles_fixed_common_policy(profile, world, actual, scenario, severity):
    plan = resolve_profile(profile, seed=42, scenario=scenario, severity=severity)
    from marketworld.scenarios.economic_world import WorldConfig

    assert WorldConfig(**plan.config()).seed == 42
    assert plan.world_model == world and plan.actual_world_model == actual
    assert all(plan.options()[k] == v for k, v in BASE_POLICIES)
    assert plan.identity()["ranking_eligible"] is False
    assert (
        plan.commitment
        == resolve_profile(profile, seed=42, scenario=scenario, severity=severity).commitment
    )
    assert (
        plan.commitment
        != resolve_profile(profile, seed=43, scenario=scenario, severity=severity).commitment
    )
    opts = plan.options()
    assert ("research_schedule_version" in opts) == profile.startswith("stochastic-")
    assert ("service_cost_research" in opts) == (profile == "service-cost-v2")


@pytest.mark.parametrize(
    "profile,scenario,severity",
    [
        ("canonical-normal-v1", "supply_crisis", None),
        ("canonical-normal-v2", "normal", "elevated"),
        ("stochastic-v2", "normal", "elevated"),
        ("service-cost-v2", "normal", None),
        ("service-cost-v2", "supply_crisis", "severe"),
        ("invalid", "normal", None),
    ],
)
def test_invalid_combinations(profile, scenario, severity):
    with pytest.raises(ValueError):
        resolve_profile(profile, seed=42, scenario=scenario, severity=severity)


def payload(plan):
    p = dict(
        status="research-completed",
        research_only=True,
        score_eligible=False,
        ranking_eligible=False,
        research_edition_version=EDITION_VERSION,
        research_edition_profile=plan.profile,
        research_report_schema=REPORT_SCHEMA,
        research_edition_plan_sha256=plan.commitment,
        research_edition_plan=plan.identity(),
        world_model=plan.actual_world_model,
        scenario=plan.scenario,
        companies=20,
        background_traders=100,
        decision_windows=180,
        trade_days=30,
        formal_tick_offset=120,
        background_group_traders=16,
        maker_depth_multiplier=1,
        background_uses_public_sentiment=True,
        paced=False,
        recovery_verified=True,
        research_metrics=None,
        research_terminal_liquidation=None,
        **dict(BASE_POLICIES),
    )
    if plan.world_model == V2:
        p["network_accounting"] = {"independent_recovery_verified": True}
    if plan.profile.startswith("stochastic-"):
        p.update(
            research_schedule_version=SCHEDULE,
            research_schedule_regeneration_verified=True,
            research_joint_version=JOINT,
            research_joint_manifest_verified=True,
            research_joint_manifest={"market_policy_settings": dict(BASE_POLICIES)},
        )
    if plan.profile == "service-cost-v2":
        p.update(
            service_cost_research=plan.severity, service_market_composition=SERVICE_COMPOSITION
        )
    return p


@pytest.mark.parametrize("profile", PROFILES)
def test_only_exact_quarantined_payload_admitted(profile, tmp_path: Path):
    plan = resolve_profile(
        profile, seed=42, severity="severe" if profile == "service-cost-v2" else None
    )
    good = payload(plan)
    validate_quarantined_payload(plan, good)
    (tmp_path / "research-report.json").write_text(json.dumps(good), encoding="utf-8")
    verify_quarantine_location(plan, tmp_path)
    (tmp_path / "report.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="official report"):
        verify_quarantine_location(plan, tmp_path)
    for field, value in (
        ("status", "completed"),
        ("ranking_eligible", True),
        ("score_eligible", True),
        ("willingness_policy", "unbounded"),
        ("research_edition_plan_sha256", "x"),
        ("research_edition_plan", {}),
        ("background_group_traders", 4),
        ("formal_tick_offset", 0),
        ("service_market_factorial", "service-cost-market-factorial-v1"),
        ("independent_metrics", None),
        ("terminal_liquidation", None),
    ):
        with pytest.raises(ValueError):
            validate_quarantined_payload(plan, {**good, field: value})


def test_stochastic_commitment_must_bind_willingness_and_no_service():
    plan = resolve_profile("stochastic-v2", seed=42)
    good = payload(plan)
    del good["research_joint_manifest"]["market_policy_settings"]["willingness_policy"]
    with pytest.raises(ValueError, match="willingness"):
        validate_quarantined_payload(plan, good)
    with pytest.raises(ValueError, match="service-cost"):
        validate_quarantined_payload(plan, {**payload(plan), "service_cost_research": "severe"})


def test_service_cannot_admit_stochastic_or_unverified_ledger():
    plan = resolve_profile("service-cost-v2", seed=42, severity="elevated")
    good = payload(plan)
    with pytest.raises(ValueError, match="stochastic"):
        validate_quarantined_payload(plan, {**good, "research_schedule_version": SCHEDULE})
    with pytest.raises(ValueError, match="ledger"):
        validate_quarantined_payload(plan, {**good, "network_accounting": {}})


def test_cli_direct_identity_and_no_launch(tmp_path):
    base = [
        sys.executable,
        "-m",
        "marketworld.scenarios.research_edition_contract",
        "--profile",
        "stochastic-v2",
        "--seed",
        "42",
        "--scenario",
        "supply_crisis",
    ]
    result = subprocess.run(base, capture_output=True, text=True, check=True, cwd=tmp_path)
    plan = resolve_profile("stochastic-v2", seed=42, scenario="supply_crisis")
    assert json.loads(result.stdout) == {**plan.identity(), "plan_sha256": plan.commitment}
    checked = subprocess.run(
        base + ["--check-runner"], capture_output=True, text=True, cwd=tmp_path
    )
    assert checked.returncode == 0 and json.loads(checked.stdout) == json.loads(result.stdout)
    assert not list(tmp_path.iterdir())
    with pytest.raises(ValueError, match="not integrated/quarantined"):
        validate_runner_contract(plan, lambda **kwargs: None)
    denied_combo = subprocess.run(
        base + ["--severity", "elevated"], capture_output=True, text=True, cwd=tmp_path
    )
    assert denied_combo.returncode != 0


def test_direct_trial_rejects_untrusted_transport_before_output(tmp_path):
    from marketworld.scenarios.economic_trial import cash_baseline, run_economic_trial
    from marketworld.scenarios.economic_world import WorldConfig

    plan = resolve_profile("canonical-normal-v2", seed=42)
    output = tmp_path / "must-not-exist"
    with pytest.raises(ValueError, match="independent"):
        run_economic_trial(
            WorldConfig(**plan.config()),
            output,
            cash_baseline,
            research_edition_plan=plan,
            **plan.options(),
        )
    assert not output.exists()


def test_profile_actual_cli_refuses_mixed_scenario_and_service(tmp_path):
    path = tmp_path / "no-world"
    p = subprocess.run(
        [
            sys.executable,
            "-m",
            "marketworld.scenarios.run_unified_research",
            "--profile",
            "stochastic-v2",
            "--seed",
            "42",
            "--severity",
            "elevated",
            "--output",
            str(path),
            "--entrant-command",
            '["python","-c","pass"]',
        ],
        capture_output=True,
        text=True,
    )
    assert p.returncode != 0 and not path.exists()


def test_direct_subclass_and_invalid_frozen_plan_rejected_before_launch(tmp_path):
    from marketworld.scenarios.economic_trial import cash_baseline, run_economic_trial
    from marketworld.scenarios.economic_world import WorldConfig
    from marketworld.scenarios.research_edition_contract import ResearchEditionPlan
    from marketworld.scenarios.run_unified_research import run_unified_research

    class UnapprovedPlan(ResearchEditionPlan):
        pass

    bad = UnapprovedPlan("canonical-normal-v1", 42, "normal")
    out = tmp_path / "no-world"
    with pytest.raises(ValueError, match="exact ResearchEditionPlan"):
        run_unified_research(bad, out, ["python", "-c", "pass"])
    with pytest.raises(ValueError, match="exact ResearchEditionPlan"):
        run_economic_trial(
            WorldConfig(**bad.config()),
            out,
            cash_baseline,
            research_edition_plan=bad,
            **bad.options(),
        )
    assert not out.exists()
    invalid = resolve_profile("canonical-normal-v1", seed=42)
    object.__setattr__(invalid, "severity", "severe")
    with pytest.raises(ValueError, match="service cost cannot compose"):
        run_unified_research(invalid, out, ["python", "-c", "pass"])
    assert not out.exists()
