"""Explicit joint research provenance; separate from isolated stochastic runs."""

import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.scenarios.research_schedule import ResearchWorld, hash_bytes, schedule_commitment

JOINT_VERSION = "joint-schedule-anchor-role-v1-research"
JOINT_WILLINGNESS_VERSION = "joint-schedule-anchor-role-willingness-v2-research"
JOINT_ANCHOR = "reference-on-untraded-v1"
JOINT_ROLES = "seeded-stratified-v1"
SOURCE_MODULES = (
    "research_joint.py",
    "research_schedule.py",
    "stochastic_schedule.py",
    "economic_trial.py",
    "economic_world.py",
    "network_world.py",
    "background_market.py",
    "continuous_history.py",
    "randomness.py",
)


def joint_manifest(
    world: ResearchWorld,
    settings: dict[str, Any],
    market_manifest: dict[str, Any],
    *, joint_version: str = JOINT_VERSION,
) -> dict[str, Any]:
    if settings["maker_quote_anchor_policy"] != JOINT_ANCHOR:
        raise ValueError("joint research anchor policy mismatch")
    if settings["background_role_allocation_policy"] != JOINT_ROLES:
        raise ValueError("joint research roles policy mismatch")
    if joint_version not in (JOINT_VERSION, JOINT_WILLINGNESS_VERSION):
        raise ValueError("unsupported joint commitment")
    if joint_version == JOINT_WILLINGNESS_VERSION:
        if settings.get("willingness_policy") != "bounded-willingness-v1":
            raise ValueError("joint willingness policy must be committed")
        if not isinstance(settings.get("research_edition_plan_sha256"), str):
            raise ValueError("joint edition plan commitment required")
    local = Path(__file__).parent
    modules = SOURCE_MODULES + (
        ("research_edition_contract.py", "network_accounting.py", "research_service_world.py")
        if joint_version == JOINT_WILLINGNESS_VERSION else ()
    )
    sources = {name: sha256((local / name).read_bytes()).hexdigest() for name in modules}
    return {
        "joint_version": joint_version,
        "schedule": schedule_commitment(world),
        "market_policy_settings": settings,
        "market_genesis_manifest_sha256": hash_bytes(market_manifest),
        "source_module_sha256": sources,
    }


def verify_joint_manifest(
    world: ResearchWorld,
    settings: dict[str, Any],
    market_manifest: dict[str, Any],
    joint_path: Path,
    retained_market_path: Path,
    *, joint_version: str = JOINT_VERSION,
) -> dict[str, Any]:
    raw = joint_path.read_bytes()
    market_raw = retained_market_path.read_bytes()
    if json.loads(market_raw) != market_manifest:
        raise ValueError("joint research retained market manifest differs")
    expected = joint_manifest(world, settings, market_manifest, joint_version=joint_version)
    if json.loads(raw) != expected:
        raise ValueError("joint research manifest differs")
    if joint_path.read_bytes() != raw or retained_market_path.read_bytes() != market_raw:
        raise ValueError("joint research manifest modified")
    return expected
