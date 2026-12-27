"""Version-specific independent reconstruction for unified research adapter."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, cast

from marketworld.evaluation.unified_research_scoring import RegeneratedProfile, VersionProof
from marketworld.scenarios.economic_trial import _init_manifest
from marketworld.scenarios.economic_world import EconomicWorld, WorldConfig, generate_world
from marketworld.scenarios.network_world import (
    NetworkWorld,
    generate_network_world,
    verify_network_ledger,
)
from marketworld.scenarios.research_edition_contract import (
    JOINT,
    SCHEDULE,
    SERVICE_COMPOSITION,
    V2,
    ResearchEditionPlan,
)
from marketworld.scenarios.research_joint import verify_joint_manifest
from marketworld.scenarios.research_schedule import independently_regenerate, schedule_commitment
from marketworld.scenarios.research_service_world import verify_research_service_ledger


def regenerate_profile(
    plan: ResearchEditionPlan,
    config: WorldConfig,
    root: Path,
) -> RegeneratedProfile:
    """Rebuild committed scenario using authoritative version-specific verifier."""
    if config != WorldConfig(**plan.config()):
        raise ValueError("unified profile configuration differs")
    fields: dict[str, Any] = {}
    if plan.profile == "service-cost-v2":
        if plan.severity not in ("elevated", "severe"):
            raise ValueError("service cost regime absent")
        digest, service = verify_research_service_ledger(
            config,
            cast(Literal["elevated", "severe"], plan.severity),
            root / "private-network-ledger.jsonl",
        )
        projection = service._projection
        fields["network_accounting"] = {
            **projection.summary,
            "ledger_sha256": digest,
            "independent_recovery_verified": True,
        }
        return RegeneratedProfile(projection, fields)
    if not plan.profile.startswith("stochastic-"):
        raise ValueError("canonical profile uses common verifier")
    world: EconomicWorld | NetworkWorld
    if plan.world_model == V2:
        original_network = generate_network_world(config, schedule_version=SCHEDULE)
        world = original_network
        digest, network = verify_network_ledger(
            original_network, root / "private-network-ledger.jsonl"
        )
        fields["network_accounting"] = {
            **network.summary,
            "ledger_sha256": digest,
            "independent_recovery_verified": True,
        }
    else:
        world = generate_world(config, schedule_version=SCHEDULE)
    rebuilt = independently_regenerate(
        world,
        root / "world-config.json",
        root / "private-research-schedule.json",
    )
    manifest = _init_manifest(
        rebuilt,
        1,
        "notional-v1",
        "continuous-v1",
        background_role_allocation_policy="seeded-stratified-v1",
    )
    settings = {
        key: plan.options()[key]
        for key in (
            "maker_quote_anchor_policy",
            "background_role_allocation_policy",
            "maker_policy",
            "liquidity_profile",
            "background_group_traders",
            "maker_depth_multiplier",
            "enable_public_sentiment",
            "history_mode",
            "range_codec",
            "compact_terminal_storage",
            "willingness_policy",
        )
    }
    settings.update(
        timing_mode="fast-forward",
        decision_timeout_seconds=30.0,
        research_edition_plan_sha256=plan.commitment,
    )
    joint = verify_joint_manifest(
        rebuilt,
        settings,
        manifest.model_dump(mode="json"),
        root / "private-research-joint.json",
        root / "market-manifest.json",
        joint_version=JOINT,
    )
    fields.update(
        research_schedule_commitment=schedule_commitment(rebuilt), research_joint_manifest=joint
    )
    return RegeneratedProfile(rebuilt, fields)


def profile_version_proof(plan: ResearchEditionPlan) -> VersionProof | None:
    if plan.profile.startswith("stochastic-"):
        return VersionProof(plan.profile, JOINT, regenerate_profile)
    if plan.profile == "service-cost-v2":
        return VersionProof(plan.profile, SERVICE_COMPOSITION, regenerate_profile)
    return None
