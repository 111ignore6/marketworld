"""Private per-arm client/artifact commitment for a future isolated blind host.

Actual retained SDK and participant bytes are checked; this is NOT process
launch/identity verification, isolation, admission, or an outer cohort seal.
No participant token, hidden seed, plan, or credential is part of public data.
"""
from __future__ import annotations

import json
import stat
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.runs.checkpoint import config_fingerprint
from marketworld.scenarios.blind_control_plan import PreparedBlindArmGenesisV1
from marketworld.scenarios.bound_policy_core import canonical, digest

VERSION = "marketworld-bound-blind-client-binding-v1"
INVOCATION_VERSION = "marketworld-bound-blind-client-invocation-v1"
R_POLICY_RNG_DOMAIN = b"marketworld-random-control-v1"
R_POLICY_SEED_ENV = "MW_POLICY_RNG_SEED_HEX"
R_POLICY_COMMITMENT_ENV = "MW_POLICY_RNG_SHA256"
_BASE_ENV_KEYS = frozenset({
    "MW_PRODUCT_URL", "MW_PRODUCT_ENTRANT_TOKEN", "MW_PRODUCT_EXPECTED_TRANSPORT_COMMITMENT",
    "MW_PRODUCT_EXPECTED_ADMISSION_COMMITMENT", "MW_PRODUCT_EXPECTED_CONTRACT_CORE_SHA256",
})


def _hex64(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def policy_rng_commitment(seed: bytes) -> str:
    """Exact separate frozen reference-R domain, not market actor RNG."""
    if type(seed) is not bytes or len(seed) != 32:
        raise ValueError("exact external 256-bit R policy seed required")
    return sha256(R_POLICY_RNG_DOMAIN + b"\x00seed-commitment\x00" + seed).hexdigest()


def _file_sha(path: Path) -> str:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or path.is_symlink() or path.is_junction():
        raise ValueError("expected actual retained regular client artifact")
    result = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def _invocation(raw: bytes, expected_sha256: str) -> dict[str, Any]:
    """Private reproducible invocation descriptor, not a launch proof.

    Credentials are runtime-injected, never frozen into argv or env values.
    The isolated external supervisor must independently verify the actual
    process command/env allowlist and forbid private operator paths.
    """
    if (type(raw) is not bytes or not 0 < len(raw) <= 65536
            or not _hex64(expected_sha256) or digest(raw) != expected_sha256):
        raise ValueError("externally frozen client invocation bytes differ")
    value = json.loads(raw)
    if type(value) is not dict or canonical(value) != raw or set(value) != {
        "version", "argv", "working_directory_role", "environment_keys", "runtime_identity_sha256",
    }:
        raise ValueError("unsupported exact invocation descriptor")
    args, keys = value["argv"], value["environment_keys"]
    if (value["version"] != INVOCATION_VERSION
            or value["working_directory_role"] != "isolated-participant-root"
            or type(args) is not list or not 1 <= len(args) <= 128
            or any(type(a) is not str or not 0 < len(a) <= 4096 or "\x00" in a for a in args)
            or type(keys) is not list or len(keys) > 128
            or any(type(k) is not str or not k or not k.isascii() or not k.replace("_", "").isalnum() for k in keys)
            or keys != sorted(set(keys)) or not _hex64(value["runtime_identity_sha256"])):
        raise ValueError("invalid client argument/environment-key/runtime commitment")
    return value


def validate_role_invocation_descriptor(kind: str, descriptor: dict[str, Any]) -> None:
    """Exact role and credential-key contract, also checked by external launcher."""
    if kind not in ("A", "B", "R", "H", "H0"):
        raise ValueError("unknown frozen client role")
    args, keys = descriptor["argv"], set(descriptor["environment_keys"])
    policy = {"A": "a", "B": "b", "R": "r", "H": "hold", "H0": "hold"}[kind]
    rng_keys = {R_POLICY_SEED_ENV, R_POLICY_COMMITMENT_ENV}
    if (args.count("--policy") != 1 or args.index("--policy") + 1 >= len(args)
            or args[args.index("--policy") + 1] != policy or "-I" not in args or "-B" not in args
            or not _BASE_ENV_KEYS <= keys
            or kind == "R" and not rng_keys <= keys
            or kind != "R" and bool(keys.intersection(rng_keys))):
        raise ValueError("actual frozen role-specific policy/isolated interpreter/environment keys differ")


@dataclass(frozen=True, slots=True)
class BlindClientBindingV1:
    """Exact private launch-artifact record, separate from economic arm SHA."""
    raw: bytes = field(repr=False)
    commitment: str
    sdk_artifact_sha256: str
    participant_artifact_sha256: str
    invocation_sha256: str
    private_policy_rng_commitment: str | None = None

    def record(self) -> dict[str, Any]:
        value = json.loads(self.raw)
        if type(value) is not dict or canonical(value) != self.raw or digest(self.raw) != self.commitment:
            raise ValueError("invalid private client binding bytes")
        return value


def derive_blind_client_binding_bytes(
    prepared: PreparedBlindArmGenesisV1, *, sdk_artifact_sha256: str,
    participant_artifact_sha256: str, invocation_sha256: str,
    private_policy_rng_commitment: str | None = None,
) -> bytes:
    """Owner preparation helper; no actual process or SDK artifact proof."""
    if (type(prepared) is not PreparedBlindArmGenesisV1
            or prepared.fee.expected_economic_plan_sha256 != prepared.arm.commitment
            or prepared.verified_runtime.lock_sha256 != prepared.arm.pair.common.expected_source_lock_sha256
            or any(not _hex64(v) for v in (sdk_artifact_sha256, participant_artifact_sha256, invocation_sha256))):
        raise ValueError("exact source-attested private arm/client identity required")
    if (prepared.arm.kind == "R" and not _hex64(private_policy_rng_commitment)
            or prepared.arm.kind != "R" and private_policy_rng_commitment is not None):
        raise ValueError("only exact R arm requires separate private policy RNG commitment")
    common = prepared.arm.pair.common.record()
    binding = prepared.fee.config.fee_execution_binding
    return canonical({
        "version": VERSION, "common_sha256": prepared.arm.pair.common.expected_sha256,
        "execution_sha256": prepared.arm.commitment, "seed_commitment": prepared.arm.pair.seed_commitment,
        "source_lock_sha256": prepared.verified_runtime.lock_sha256,
        "manifest_sha256": binding.manifest_sha256, "fee_edition_sha256": binding.edition_sha256,
        "bound_config_fingerprint": config_fingerprint(prepared.fee.config),
        "sdk_artifact_sha256": sdk_artifact_sha256,
        "participant_artifact_sha256": participant_artifact_sha256, "invocation_sha256": invocation_sha256,
        "private_policy_rng_commitment": private_policy_rng_commitment,
        "entitlement_sha256": common["entitlement_sha256"], "budget_sha256": common["budget_sha256"],
        "control_only": prepared.arm.is_control,
        "ranking_eligible": False, "score_eligible": False,
    })


def verify_retained_blind_client_binding(
    prepared: PreparedBlindArmGenesisV1, *, sdk_path: Path, participant_path: Path,
    invocation_bytes: bytes, expected_sdk_sha256: str, expected_participant_sha256: str,
    expected_invocation_sha256: str, expected_binding_bytes: bytes, expected_binding_sha256: str,
    private_policy_rng_seed: bytes | None = None,
    expected_private_policy_rng_commitment: str | None = None,
) -> BlindClientBindingV1:
    """Read actual retained client files before launch; no execution or admission."""
    if (type(prepared) is not PreparedBlindArmGenesisV1
            or type(expected_binding_bytes) is not bytes or not _hex64(expected_binding_sha256)
            or digest(expected_binding_bytes) != expected_binding_sha256):
        raise ValueError("external per-arm client binding differs")
    descriptor = _invocation(invocation_bytes, expected_invocation_sha256)
    validate_role_invocation_descriptor(prepared.arm.kind, descriptor)
    if prepared.arm.kind == "R":
        if (type(private_policy_rng_seed) is not bytes
                or not _hex64(expected_private_policy_rng_commitment)
                or policy_rng_commitment(private_policy_rng_seed) != expected_private_policy_rng_commitment
                or private_policy_rng_seed == prepared.arm.pair.seed.to_bytes(32, "big")
                or private_policy_rng_seed == bytes.fromhex(prepared.arm.pair.nonce_hex)):
            raise ValueError("actual separate externally frozen R policy RNG differs")
    elif private_policy_rng_seed is not None or expected_private_policy_rng_commitment is not None:
        raise ValueError("non-R arm must not receive separate random-control seed")
    observed_sdk, observed_participant = _file_sha(sdk_path), _file_sha(participant_path)
    if observed_sdk != expected_sdk_sha256 or observed_participant != expected_participant_sha256:
        raise ValueError("actual retained SDK or participant artifact differs from external commitment")
    actual = derive_blind_client_binding_bytes(
        prepared, sdk_artifact_sha256=observed_sdk, participant_artifact_sha256=observed_participant,
        invocation_sha256=expected_invocation_sha256,
        private_policy_rng_commitment=expected_private_policy_rng_commitment,
    )
    if actual != expected_binding_bytes:
        raise ValueError("actual private arm/client binding differs")
    return BlindClientBindingV1(actual, expected_binding_sha256, observed_sdk,
                                observed_participant, expected_invocation_sha256,
                                expected_private_policy_rng_commitment)
