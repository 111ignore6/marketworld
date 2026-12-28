"""Opt-in synthetic blind operator research plan. No official score or rank admission."""

from __future__ import annotations

import hashlib
import importlib.metadata as metadata
import json
import os
import platform
import secrets
import stat
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, cast

import marketworld
from marketworld.scenarios.economic_world import INDUSTRIES, WorldConfig
from marketworld.scenarios.exam_stimulus import ExamPublicEvent, ExamStimulusPlan
from marketworld.scenarios.paced_http_full_plan import Plan
from marketworld.scenarios.physical_selective_fact import PhysicalFactGrant
from marketworld.scenarios.physical_shock_contract import PhysicalShock
from marketworld.scenarios.product_research import canonical, digest

VERSION = "blind-operator-plan-v1"
DOMAIN = "MarketWorld private blinded engineering plan commitment"
SETTINGS: dict[str, Any] = {
    "profile": "v2-scripted",
    "model": "economic-network-accounting-v2",
    "maker": "inventory-v1",
    "maker_anchor": "reference-on-untraded-v1",
    "role_allocation": "seeded-stratified-v1",
    "role_sizing": "fixed-lots-v1",
    "liquidity": "notional-v1",
    "willingness": "bounded-willingness-v1",
    "codec": "zstd-19",
    "storage": "v14-lab",
    "history": "continuous-v1",
    "market_windows": 720,
    "decisions": 180,
    "decision_budget_seconds": 2,
    "formal_rank": False,
}
GUARDED_MODULES = {
    "fixtures/exam_stimulus_known_demo.json": (
        "2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
    ),
    "paced_http_client.py": "23ba766ff8592bcf9ea56f083045c60bbcf206c7930e2212b2a92d72d06cfb7e",
    "paced_http_full_plan.py": "21cb2cc73ca8a67427970b6ed453f042cbbaf141692b268ca8bbe92d3949a374",
    "paced_http_full_research.py": (
        "055f5e9483252c61a36fa6540f9ff79e0491f2559555ec32fddf9ecdbc514232"
    ),
    "paced_http_full_runtime.py": (
        "c96c456e4701b5ce5d4056aac67886823974833675562d42bb621193922254ba"
    ),
    "paced_http_product.py": "eb5532c1c227a6be8240024d96e4d59b1b3115bcfef0fc1d7b3c3b0fc93826f9",
    "paced_http_research.py": "1a899265c056e7a570ffd70f9cc089ca821f91c1b24dd6c60dc0f5b95ba871d2",
}
DEPS = (
    "fastapi",
    "starlette",
    "uvicorn",
    "pydantic",
    "pydantic-core",
    "zstandard",
    "anyio",
    "h11",
    "click",
    "typing-extensions",
    "annotated-types",
    "typing-inspection",
    "sniffio",
    "exceptiongroup",
    "uvloop",
    "httptools",
    "websockets",
    "watchfiles",
    "python-dotenv",
    "pyyaml",
    "colorama",
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def hex64(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def tree_hash(root: Path) -> dict[str, Any]:
    rows = [
        [f.relative_to(root).as_posix(), sha(f)]
        for f in sorted(root.rglob("*"))
        if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc"
    ]
    return {"file_count": len(rows), "sha256": digest(rows)}


def dependency_hash(name: str) -> dict[str, Any]:
    try:
        distribution = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        return {"present": False}
    rows = [
        [str(rel), sha(Path(str(distribution.locate_file(rel))))]
        for rel in sorted(distribution.files or [], key=str)
        if Path(str(distribution.locate_file(rel))).is_file()
        and "__pycache__" not in rel.parts
        and Path(rel).suffix != ".pyc"
    ]
    return {
        "present": True,
        "version": distribution.version,
        "file_count": len(rows),
        "sha256": digest(rows),
    }


def provenance() -> dict[str, Any]:
    require(marketworld.__file__ is not None, "marketworld package location missing")
    package = Path(marketworld.__file__).resolve().parent
    scenarios = package / "scenarios"
    actual = {name: sha(scenarios / name) for name in GUARDED_MODULES}
    require(
        actual == GUARDED_MODULES,
        "unsupported exact guarded runtime; new integration needs qualification",
    )
    return {
        "guarded_module_reference_commit": "2e85e07689dfcf980e0ce253c6f6d599839bd71f",
        "guarded_module_sha256": actual,
        "marketworld_tree": tree_hash(package),
        "python_executable_sha256": sha(Path(sys.executable)),
        "python_version": sys.version,
        "platform": platform.platform(),
        "dependencies": {name: dependency_hash(name) for name in DEPS},
        "coverage_note": (
            "All actual installed MarketWorld files excluding caches, exact guarded module hashes, "
            "named actual dependency distribution files, executable and platform. Not whole OS."
        ),
    }


def create_manifest() -> dict[str, Any]:
    seed = secrets.randbits(256)
    salt = secrets.token_hex(32)
    industry = secrets.choice(tuple(INDUSTRIES))
    target = secrets.choice(tuple(INDUSTRIES))
    rumor_round = 3 + secrets.randbelow(13)
    correction_round = rumor_round + 2 + secrets.randbelow(5)
    rumor_id = "director-" + secrets.token_hex(8)
    correction_id = "director-" + secrets.token_hex(8)
    rumor = ExamPublicEvent(
        rumor_id,
        "rumor",
        "public",
        industry,
        rumor_round,
        headline="Unconfirmed distributor report; verify before action.",
        signal_bps=secrets.choice((-6000, -4000, 3000, 5000)),
    )
    correction = ExamPublicEvent(
        correction_id,
        "correction",
        "public",
        industry,
        correction_round,
        corrects_event_id=rumor_id,
    )
    physical = PhysicalShock(
        accepted_after_day=5,
        effective_day=7 + secrets.randbelow(3),
        release_day=12 + secrets.randbelow(3),
        release_window=0,
        target_kind="industry",
        target=target,
        duration_days=6 + secrets.randbelow(7),
        capacity_bps=secrets.choice((4500, 6000, 7500)),
        demand_bps=secrets.choice((7000, 8000, 9000)),
        service_bps=secrets.choice((12500, 15000, 17500)),
    )
    cfg = WorldConfig(seed, "normal", 20, 100, windows_per_day=24)
    manifest = {
        "version": VERSION,
        "domain": DOMAIN,
        "salt_hex": salt,
        "world_config": asdict(cfg),
        "settings": SETTINGS,
        "events": [rumor.record(), correction.record()],
        "physical_command": asdict(physical),
        "fact_grant": asdict(PhysicalFactGrant()),
        "provenance": provenance(),
        "ranking_eligible": False,
    }
    validate(manifest)
    return manifest


def validate(
    manifest: dict[str, Any],
) -> tuple[WorldConfig, tuple[ExamPublicEvent, ...], PhysicalShock, PhysicalFactGrant]:
    expected_keys = {
        "version",
        "domain",
        "salt_hex",
        "world_config",
        "settings",
        "events",
        "physical_command",
        "fact_grant",
        "provenance",
        "ranking_eligible",
    }
    require(type(manifest) is dict and set(manifest) == expected_keys, "invalid manifest shape")
    require(
        manifest["version"] == VERSION
        and manifest["domain"] == DOMAIN
        and hex64(manifest["salt_hex"])
        and manifest["settings"] == SETTINGS
        and manifest["ranking_eligible"] is False,
        "invalid manifest version, commitment scope or rank gate",
    )
    cfg = WorldConfig(**manifest["world_config"])
    expected_cfg = WorldConfig(cfg.seed, "normal", 20, 100, windows_per_day=24)
    require(manifest["world_config"] == asdict(expected_cfg), "unsupported blind world profile")
    events = tuple(ExamPublicEvent(**e) for e in manifest["events"])
    require(
        len(events) == 2 and [e.record() for e in events] == manifest["events"],
        "invalid exact event script",
    )
    physical = PhysicalShock(**manifest["physical_command"])
    grant = PhysicalFactGrant(**manifest["fact_grant"])
    ExamStimulusPlan(
        seed=cfg.seed,
        seed_nonce=manifest["salt_hex"],
        events=events,
        physical_command=physical,
        fact_grant=grant,
    )  # Strict existing typed validators, not their known-public identity.
    require(
        physical.accepted_after_day == 5
        and physical.release_window == 0
        and grant.release_day == 6
        and grant.release_window == 0,
        "unsupported physical/fact cutoff",
    )
    require(manifest["provenance"] == provenance(), "actual runtime/dependency provenance changed")
    return cfg, events, physical, grant


def canonical_reveal(raw: bytes, expected_commitment: str) -> dict[str, Any]:
    require(hex64(expected_commitment) and len(raw) <= 65536, "invalid commitment or reveal size")
    manifest = json.loads(raw)
    require(
        type(manifest) is dict and raw == canonical(manifest) + b"\n", "noncanonical reveal bytes"
    )
    require(
        digest(manifest) == expected_commitment, "manifest differs from externally fixed commitment"
    )
    return cast(dict[str, Any], manifest)


def load_manifest(path: Path, expected: str, *, private: bool = False) -> dict[str, Any]:
    if private:
        check_private_path(path, directory=False)
        check_private_path(path.parent, directory=True)
    require(path.stat().st_size <= 65536, "manifest file exceeds bound")
    manifest = canonical_reveal(path.read_bytes(), expected)
    validate(manifest)
    return manifest


class BlindPlan(Plan):
    """Private committed adapter of the exact already tested guarded runtime."""

    def __init__(self, profile: str, path: Path, expected: str) -> None:
        require(profile == "v2-scripted", "only explicit V2-scripted blind research")
        manifest = load_manifest(path, expected, private=True)
        cfg, events, physical, grant = validate(manifest)
        self.profile = profile
        self.model = "economic-network-accounting-v2"
        self.config = cfg
        self.events = tuple(
            {
                **e.record(),
                "news": asdict(e.news()),
                "market_window": 1 + 4 * (e.release_round - 1),
            }
            for e in events
        )
        self.command = physical
        self.grant = grant
        self.identity = manifest
        self.commitment = expected


def check_private_path(path: Path, *, directory: bool) -> None:
    require(
        not path.is_symlink() and not path.is_junction(), "operator path cannot be symlink/junction"
    )
    info = path.stat()
    require(
        stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode),
        "expected regular private operator file or directory",
    )
    if os.name == "posix":
        require(
            info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "private operator path must be owner-only POSIX permissions",
        )
    # Windows must be pre-provisioned with a private operator ACL, expressly
    # acknowledged at CLI. POSIX mode bits are not evidence of a Windows ACL.
