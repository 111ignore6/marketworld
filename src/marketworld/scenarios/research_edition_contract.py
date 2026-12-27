"""Source-only proposed unified research edition admission.

This module describes and validates a versioned contract. It does not itself launch
trials or reinterpret pre-existing research/official reports. The local source-only
runner invokes the actual economic trial with this explicit fail-closed contract.
"""

from __future__ import annotations

import argparse
import inspect
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any, Final

EDITION_VERSION: Final = "marketworld-unified-research-v1"
REPORT_SCHEMA: Final = "marketworld-unified-research-report-v1"
QUARANTINE_FILE: Final = "research-report.json"
V1: Final = "economic-world-v1"
V2: Final = "economic-network-accounting-v2"
SERVICE_MODEL: Final = "economic-network-accounting-v2-service-cost-research-v2"
SCHEDULE: Final = "stochastic-shock-v1-research"
# New version required: PR31's old joint manifest did not bind willingness.
JOINT: Final = "joint-schedule-anchor-role-willingness-v2-research"
SERVICE_COMPOSITION: Final = "service-cost-market-composition-v1"
PROFILES: Final = (
    "canonical-normal-v1",
    "canonical-normal-v2",
    "stochastic-v1",
    "stochastic-v2",
    "service-cost-v2",
)
SCENARIOS: Final = ("normal", "speculation", "supply_crisis", "information_noise", "transition")
BASE_POLICIES: Final = (
    ("maker_policy", "inventory-v1"),
    ("maker_quote_anchor_policy", "reference-on-untraded-v1"),
    ("background_role_allocation_policy", "seeded-stratified-v1"),
    ("willingness_policy", "bounded-willingness-v1"),
    ("liquidity_profile", "notional-v1"),
    ("history_mode", "continuous-v1"),
)


def _digest(payload: object) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ResearchEditionPlan:
    profile: str
    seed: int
    scenario: str
    severity: str | None = None

    def __post_init__(self) -> None:
        if (
            type(self.profile) is not str
            or type(self.scenario) is not str
            or (self.severity is not None and type(self.severity) is not str)
            or self.profile not in PROFILES
            or self.scenario not in SCENARIOS
        ):
            raise ValueError("unsupported research edition profile/scenario")
        if type(self.seed) is not int or not 0 <= self.seed < 2**256:
            raise ValueError("invalid seed")
        if not self.profile.startswith("stochastic-") and self.scenario != "normal":
            raise ValueError("canonical and service-cost profiles require normal comparator")
        if self.profile == "service-cost-v2":
            if self.severity not in ("elevated", "severe"):
                raise ValueError("explicit service cost severity required")
        elif self.severity is not None:
            raise ValueError("service cost cannot compose with stochastic/canonical profile")

    @property
    def world_model(self) -> str:
        return V1 if self.profile.endswith("-v1") else V2

    @property
    def actual_world_model(self) -> str:
        return SERVICE_MODEL if self.profile == "service-cost-v2" else self.world_model

    def config(self) -> dict[str, Any]:
        # Standard engineering scale only, not a future pressure-mode claim.
        return {
            "seed": self.seed,
            "scenario": self.scenario,
            "firms": 20,
            "background_traders": 100,
            "history_days": 120,
            "trading_days": 30,
            "windows_per_day": 6,
            "initial_participant_cash_minor": 100_000_000,
            "fee_bps": 5,
            "real_seconds": 3600,
            "settlement": "T+0",
        }

    def options(self) -> dict[str, Any]:
        settings = dict(BASE_POLICIES)
        result: dict[str, Any] = {
            **settings,
            "world_model": self.world_model,
            "maker_depth_multiplier": 1,
            "background_group_traders": 16,
            "range_codec": "zstd-19",
            "enable_public_sentiment": True,
            "compact_terminal_storage": True,
            "public_information_http": False,
            "public_statements_http": False,
            "experimental_large_background_groups": False,
            "experimental_verified_count_fusion": False,
            "experimental_phase_progress": False,
            "experimental_terminal_copy_seal": False,
        }
        if self.profile.startswith("stochastic-"):
            result.update(research_schedule_version=SCHEDULE, research_joint_version=JOINT)
        if self.profile == "service-cost-v2":
            result.update(
                service_cost_research=self.severity, service_market_composition=SERVICE_COMPOSITION
            )
        return result

    def identity(self) -> dict[str, Any]:
        return {
            "edition_version": EDITION_VERSION,
            "report_schema": REPORT_SCHEMA,
            "profile": self.profile,
            "world_config": self.config(),
            "options": self.options(),
            "timing_mode": "fast-forward",
            "required_transport": "independent-process",
            "ranking_eligible": False,
            "qualification": "local-source-research-only-native-unqualified",
        }

    @property
    def commitment(self) -> str:
        return _digest(self.identity())


def resolve_profile(
    profile: str,
    *,
    seed: int,
    scenario: str = "normal",
    severity: str | None = None,
) -> ResearchEditionPlan:
    """Direct entry shares exactly the CLI's validation."""
    return ResearchEditionPlan(profile, seed, scenario, severity)


def validate_exact_plan(plan: ResearchEditionPlan) -> None:
    """Do not accept subclass-overridden policy/identity methods."""
    if type(plan) is not ResearchEditionPlan:
        raise ValueError("exact ResearchEditionPlan required")
    resolved = resolve_profile(
        plan.profile,
        seed=plan.seed,
        scenario=plan.scenario,
        severity=plan.severity,
    )
    if (
        plan != resolved
        or plan.identity() != resolved.identity()
        or plan.commitment != resolved.commitment
    ):
        raise ValueError("research edition plan differs from canonical resolution")


def validate_runner_contract(plan: ResearchEditionPlan, runner: Callable[..., Any]) -> None:
    """Structural check only; never launches or claims native qualification."""
    validate_exact_plan(plan)
    required = set(plan.options()) | {"research_edition_plan", "timing"}
    params = inspect.signature(runner).parameters
    missing = sorted(required - params.keys())
    if missing:
        raise ValueError(f"research edition runner not integrated/quarantined: {missing}")


def validate_unified_entry(
    plan: ResearchEditionPlan,
    *,
    config: Mapping[str, Any],
    runtime: Mapping[str, Any],
    process_decider: bool,
    decision_timeout: float | None,
    timing_mode: str,
) -> None:
    """Run before world directory creation. No extra research knobs allowed."""
    validate_exact_plan(plan)
    if dict(config) != plan.config():
        raise ValueError("research edition config differs from exact committed profile")
    if not process_decider or decision_timeout != 30.0 or timing_mode != "fast-forward":
        raise ValueError("research edition requires independent 30s process and six-window clock")
    expected = plan.options()
    for key, v in expected.items():
        actual = runtime.get(key)
        if type(actual) is not type(v) or actual != v:
            raise ValueError(f"research edition policy mismatch: {key}")
    for key in (
        "research_schedule_version",
        "research_joint_version",
        "service_cost_research",
        "service_market_composition",
        "service_market_factorial",
    ):
        if key not in expected and runtime.get(key) is not None:
            raise ValueError(f"unsupported research edition cross-composition: {key}")
    if runtime.get("checkpoint_layout") != "lab-reservation-history-v1":
        raise ValueError("research edition requires standard checkpoint layout")
    if runtime.get("operator_progress") is not False:
        raise ValueError("research edition admission excludes extra progress mode")


SOURCE_HEADS: Final = (
    "7499191d297dc031ef07d41f7595c9461d870083",
    "119540bf33ecb3981f93c7c3851066298eb6e583",
    "f954e4ad16809e992b684d7beb8bfda09c67987b",
)
SOURCE_FILES: Final = (
    "scenarios/research_edition_contract.py",
    "scenarios/economic_trial.py",
    "scenarios/economic_world.py",
    "scenarios/network_world.py",
    "scenarios/network_accounting.py",
    "scenarios/research_service_world.py",
    "scenarios/stochastic_schedule.py",
    "scenarios/research_schedule.py",
    "scenarios/research_joint.py",
    "scenarios/background_market.py",
    "scenarios/continuous_history.py",
    "scenarios/randomness.py",
    "evaluation/unified_research_scoring.py",
    "evaluation/research_scoring.py",
    "scenarios/run_unified_research.py",
    "scenarios/unified_research_profiles.py",
    "scenarios/traded_history.py",
    "scenarios/network_statements.py",
    "scenarios/process_decider.py",
    "market/models.py",
    "market/market.py",
    "market/exchange.py",
    "market/order_book.py",
    "market/compact_book.py",
    "runs/state_stream.py",
    "storage/hybrid_recovery.py",
    "storage/hybrid_writer.py",
    "participants/service.py",
    "evaluation/liquidation.py",
    "evaluation/metrics.py",
    "control/economics.py",
    "scenarios/economic_matrix_dispatch.py",
)


def edition_manifest(
    plan: ResearchEditionPlan,
    market_manifest: Mapping[str, Any],
    public_digest: str,
) -> dict[str, Any]:
    validate_exact_plan(plan)
    package = Path(__file__).resolve().parent.parent
    return {
        "edition_plan": plan.identity(),
        "edition_plan_sha256": plan.commitment,
        "source_parent_heads": list(SOURCE_HEADS),
        "source_file_sha256": {
            name: sha256((package / name).read_bytes()).hexdigest() for name in SOURCE_FILES
        },
        "market_genesis_manifest_sha256": _digest(dict(market_manifest)),
        "public_projection_sha256": public_digest,
    }


def validate_quarantined_payload(plan: ResearchEditionPlan, report: Mapping[str, Any]) -> None:
    """Structural guard for future writer before any research report is emitted.

    Provenance claims still require independent ledger/manifest replay; this
    does not certify a completed report or trust caller-supplied metrics.
    """
    validate_exact_plan(plan)
    expected = {
        "status": "research-completed",
        "research_only": True,
        "score_eligible": False,
        "ranking_eligible": False,
        "research_edition_version": EDITION_VERSION,
        "research_edition_profile": plan.profile,
        "research_report_schema": REPORT_SCHEMA,
        "research_edition_plan_sha256": plan.commitment,
        "research_edition_plan": plan.identity(),
        "world_model": plan.actual_world_model,
        "scenario": plan.scenario,
        "companies": 20,
        "background_traders": 100,
        "decision_windows": 180,
        "trade_days": 30,
        "formal_tick_offset": 120,
        "background_group_traders": 16,
        "maker_depth_multiplier": 1,
        "background_uses_public_sentiment": True,
        "paced": False,
        "recovery_verified": True,
        **dict(BASE_POLICIES),
    }
    for k, v in expected.items():
        actual = report.get(k)
        if type(actual) is not type(v) or actual != v:
            raise ValueError(f"research report identity mismatch: {k}")
    # Even null legacy metrics under official names are prohibited in the new schema.
    if {"independent_metrics", "terminal_liquidation", "official_score"} & report.keys():
        raise ValueError("official metric fields forbidden in research quarantine")
    if not {"research_metrics", "research_terminal_liquidation"} <= report.keys():
        raise ValueError("research diagnostics must be explicit (possibly unavailable)")
    if plan.world_model == V2:
        ledger = report.get("network_accounting")
        if (
            not isinstance(ledger, Mapping)
            or ledger.get("independent_recovery_verified") is not True
        ):
            raise ValueError("missing V2 independent ledger evidence")
    if plan.profile.startswith("stochastic-"):
        if (
            report.get("research_schedule_version") != SCHEDULE
            or report.get("research_schedule_regeneration_verified") is not True
            or report.get("research_joint_version") != JOINT
            or report.get("research_joint_manifest_verified") is not True
        ):
            raise ValueError("missing versioned stochastic joint evidence")
        manifest = report.get("research_joint_manifest")
        settings = manifest.get("market_policy_settings") if isinstance(manifest, Mapping) else None
        if not isinstance(settings, Mapping) or any(settings.get(k) != v for k, v in BASE_POLICIES):
            raise ValueError("joint commitment must bind all market policies including willingness")
    elif (
        report.get("research_schedule_version") is not None
        or report.get("research_joint_version") is not None
    ):
        raise ValueError("stochastic evidence not admitted to non-stochastic profile")
    if report.get("service_market_factorial") is not None:
        raise ValueError("legacy factorial labels forbidden in unified research edition")
    if plan.profile == "service-cost-v2":
        if (
            report.get("service_cost_research") != plan.severity
            or report.get("service_market_composition") != SERVICE_COMPOSITION
        ):
            raise ValueError("service-cost research identity mismatch")
    elif (
        report.get("service_cost_research") is not None
        or report.get("service_market_composition") is not None
    ):
        raise ValueError("service-cost evidence not admitted to other profiles")


def verify_quarantine_location(plan: ResearchEditionPlan, root: Path) -> None:
    """Guard against misleading official artifacts; no file writes."""
    if (root / "report.json").exists() or (root / "report.json").is_symlink():
        raise ValueError("official report.json forbidden in research edition")
    path = root / QUARANTINE_FILE
    if path.is_symlink() or not path.is_file():
        raise ValueError("missing research-report.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("invalid research report")
    validate_quarantined_payload(plan, payload)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True, choices=PROFILES)
    parser.add_argument("--seed", required=True, type=int)
    parser.add_argument("--scenario", choices=SCENARIOS, default="normal")
    parser.add_argument("--severity", choices=("elevated", "severe"))
    parser.add_argument(
        "--check-runner",
        action="store_true",
        help="validate existing runner contract; never launches",
    )
    args = parser.parse_args(argv)
    try:
        plan = resolve_profile(
            args.profile, seed=args.seed, scenario=args.scenario, severity=args.severity
        )
        if args.check_runner:
            from marketworld.scenarios.economic_trial import run_economic_trial

            validate_runner_contract(plan, run_economic_trial)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps({**plan.identity(), "plan_sha256": plan.commitment}, indent=2))


if __name__ == "__main__":
    main()
