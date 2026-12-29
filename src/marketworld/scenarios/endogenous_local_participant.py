"""Versioned trusted-owner endogenous participant wire/completion adapter.

No market or credentials are created by this module. Exact source/fee/core
verification remains the base operator's responsibility. The old B0 API and
qualification-only completion policy are deliberately not relaxed.
"""
from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from marketworld.scenarios.bound_admission_bridge import (
    BoundAdmissionSessionBridge,
    PreparedBoundAdmission,
    prepare_bound_admission,
)
from marketworld.scenarios.bound_local_preview_completion_v1 import (
    POLICY as COMPLETION_POLICY,
    PROFILE as COMPLETION_PROFILE,
    assert_local_terminal,
    derive_execution_outcome,
    digest as object_digest,
    fee_binding_ok,
    hash_ok,
    need,
    raw_sha,
    strict_record,
    verify_actual_server_ack,
)
from marketworld.scenarios.bound_policy_core import (
    ENDOGENOUS_PROFILE,
    canonical,
    digest,
    fixed_policy_record,
)

PROFILE = "endogenous-local-participant-v1"
CORE_VERSION = "marketworld-endogenous-local-participant-public-contract-core-v1"
ADMISSION_VERSION = "marketworld-endogenous-local-participant-admission-envelope-v1"
RESULT_VERSION = "marketworld-endogenous-local-participant-result-v1"
COMPLETED = "completed-endogenous-local-participant-unranked"


@dataclass(frozen=True, slots=True)
class FrozenEndogenousLocalAdmission:
    """Caller-retained local wire commitments independent of server response."""
    public_contract_core_bytes: bytes
    public_contract_core_sha256: str
    admission_envelope_bytes: bytes
    admission_commitment: str

    def __post_init__(self) -> None:
        strict_record(self.public_contract_core_bytes, self.public_contract_core_sha256)
        strict_record(self.admission_envelope_bytes, self.admission_commitment)


def derive_endogenous_local_records(
    *, base_contract_bytes: bytes, base_contract_sha256: str,
    base_admission_bytes: bytes, base_admission_sha256: str,
    base_transport_bytes: bytes, base_transport_sha256: str,
) -> tuple[bytes, bytes]:
    """Deterministic secondary records, NOT source attestation or launch permission.

    The trusted operator MUST first reconstruct the exact prepared base admission.
    The fee/decision transport is unchanged; the local wire identity is distinct.
    """
    co = strict_record(base_contract_bytes, base_contract_sha256)
    a = strict_record(base_admission_bytes, base_admission_sha256)
    t = strict_record(base_transport_bytes, base_transport_sha256)
    private = co.get("private_core_commitment")
    binding = co.get("fee_execution_binding")
    plan = co.get("plan_commitment")
    need(co.get("version") == "marketworld-bound-admission-public-contract-core-v1"
         and co.get("fee_wire_version") == "marketworld-bound-carry-paced-http-research-v2"
         and a.get("version") == "marketworld-bound-admission-envelope-v1"
         and a.get("qualification_only") is True
         and all(x.get("ranking_eligible") is False and x.get("score_eligible") is False
                 for x in (co, a))
         and hash_ok(plan) and plan == a.get("core_sha256") == t.get("plan_commitment")
         and a.get("public_contract_core_sha256") == base_contract_sha256
         and co.get("transport_commitment") == a.get("transport_commitment")
             == base_transport_sha256
         and hash_ok(a.get("source_lock_sha256"))
         and hash_ok(co.get("risk_policy_sha256"))
         and co.get("risk_policy_sha256") == a.get("risk_policy_sha256")
         and hash_ok(a.get("risk_execution_sha256"))
         and hash_ok(a.get("bound_config_fingerprint")),
         "exact base endogenous admission/transport identity differs")
    need(type(private) is dict
         and private.get("version") == "marketworld-integrated-admission-v1"
         and private.get("profile") == ENDOGENOUS_PROFILE
         and private.get("core_sha256") == plan and hash_ok(private.get("seed_commitment"))
         and private.get("ranking_eligible") is False
         and private.get("score_eligible") is False
         and fee_binding_ok(binding) and t.get("fee_execution_binding") == binding
         and a.get("manifest_sha256") == binding["manifest_sha256"]
         and a.get("fee_edition_sha256") == binding["edition_sha256"]
         and t.get("version") == "marketworld-bound-carry-paced-transport-v2"
         and t.get("fee_policy") == "account-carry-fee-v1"
         and t.get("reserve_rule") == "unit-share-ceil-v1"
         and t.get("settlement_provenance") == "authoritative-committed-journal-projection-v2"
         and type(t.get("fee_bps")) is int and t["fee_bps"] == 5
         and type(t.get("fee_denominator")) is int and t["fee_denominator"] == 10_000,
         "only exact opt-in endogenous physical source/core/fee may use local participant mode")
    actor_sha = digest(canonical(fixed_policy_record(profile=ENDOGENOUS_PROFILE)))
    policy = json.loads(canonical(COMPLETION_POLICY))
    local_core = canonical({
        **co, "version": CORE_VERSION, "participant_profile": PROFILE,
        "trusted_owner_local": True, "qualification_only": False,
        "endogenous_actor_policy_sha256": actor_sha,
        "terminal_completion_profile": policy,
        "internal_base_contract_core_sha256": base_contract_sha256,
        "internal_base_admission_commitment": base_admission_sha256,
    })
    local_admission = canonical({
        **a, "version": ADMISSION_VERSION, "participant_profile": PROFILE,
        "qualification_only": False, "trusted_owner_local": True,
        "endogenous_actor_policy_sha256": actor_sha,
        "terminal_completion_profile_sha256": object_digest(policy),
        "public_contract_core_sha256": raw_sha(local_core),
        "internal_base_admission_commitment": base_admission_sha256,
        "ranking_eligible": False, "score_eligible": False,
    })
    return local_core, local_admission


@dataclass(frozen=True, slots=True)
class PreparedEndogenousLocalAdmission:
    base: PreparedBoundAdmission
    frozen: FrozenEndogenousLocalAdmission

    def public_contract_core(self) -> dict[str, Any]:
        return strict_record(self.frozen.public_contract_core_bytes,
                             self.frozen.public_contract_core_sha256)

    def admission_envelope(self) -> dict[str, Any]:
        return strict_record(self.frozen.admission_envelope_bytes,
                             self.frozen.admission_commitment)


def prepare_endogenous_local_admission(
    base: PreparedBoundAdmission, frozen: FrozenEndogenousLocalAdmission,
) -> PreparedEndogenousLocalAdmission:
    """Revalidate actual base and exact local external commitments before any run I/O."""
    if (type(base) is not PreparedBoundAdmission
            or type(frozen) is not FrozenEndogenousLocalAdmission):
        raise ValueError("exact prepared base and external endogenous local records required")
    verified = prepare_bound_admission(
        base.genesis,
        expected_transport_identity_bytes=base.transport_identity_bytes,
        expected_transport_commitment=base.transport_commitment,
        expected_public_contract_core_bytes=base.public_contract_core_bytes,
        expected_public_contract_core_sha256=base.public_contract_core_sha256,
        expected_admission_envelope_bytes=base.admission_envelope_bytes,
        expected_admission_commitment=base.admission_commitment,
        expected_risk_execution_sha256=base.risk_execution_sha256,
    )
    if verified.genesis.core.record()["profile"] != ENDOGENOUS_PROFILE:
        raise ValueError("endogenous local participant mode requires opt-in actor profile")
    local_core, local_admission = derive_endogenous_local_records(
        base_contract_bytes=verified.public_contract_core_bytes,
        base_contract_sha256=verified.public_contract_core_sha256,
        base_admission_bytes=verified.admission_envelope_bytes,
        base_admission_sha256=verified.admission_commitment,
        base_transport_bytes=verified.transport_identity_bytes,
        base_transport_sha256=verified.transport_commitment,
    )
    if (frozen.public_contract_core_bytes != local_core
            or frozen.admission_envelope_bytes != local_admission
            or frozen.public_contract_core_sha256 != digest(local_core)
            or frozen.admission_commitment != digest(local_admission)):
        raise ValueError("actual local wire records differ from external commitments")
    return PreparedEndogenousLocalAdmission(verified, frozen)


class EndogenousLocalParticipantBridge(BoundAdmissionSessionBridge):
    """Existing actual fee transport, explicit local-only wire identity.

    Every existing wrapped route/readiness and terminal ACK uses these
    external local digests. No changes to matching, decision body or timers.
    This is not a sandbox against a malicious program run as the same owner.
    """
    def __init__(self, root: Path, local: PreparedEndogenousLocalAdmission) -> None:
        if type(local) is not PreparedEndogenousLocalAdmission:
            raise ValueError("exact prepared local participant admission required")
        self._local = prepare_endogenous_local_admission(local.base, local.frozen)
        super().__init__(root, self._local.base)

    @property
    def wire_admission_commitment(self) -> str:
        return self._local.frozen.admission_commitment

    @property
    def wire_contract_core_sha256(self) -> str:
        return self._local.frozen.public_contract_core_sha256

    def wire_contract_core(self) -> dict[str, Any]:
        return self._local.public_contract_core()

    def wire_admission_envelope(self) -> dict[str, Any]:
        return self._local.admission_envelope()


def derive_actual_local_outcome(
    local: PreparedEndogenousLocalAdmission, *, verified_receipts: Iterable[object],
    paid_audit: Mapping[str, Any], account: Mapping[str, Any],
    own_orders: Sequence[object], terminal_fee_state: Mapping[str, Any],
) -> dict[str, Any]:
    """Call after independent sealed fee/engine/risk replay, never before."""
    if type(local) is not PreparedEndogenousLocalAdmission:
        raise ValueError("exact prepared endogenous local participant identity required")
    base = local.base
    fee = base.genesis.fee
    return derive_execution_outcome(
        receipts=verified_receipts, paid_audit=paid_audit, account=account,
        own_orders=own_orders, terminal_fee_state=terminal_fee_state,
        expected_plan_commitment=base.genesis.core.expected_core_sha256,
        expected_transport_commitment=base.transport_commitment,
        expected_fee_execution_binding=fee.config.fee_execution_binding.record(),
    )


def validate_prepared_local_terminal(
    local: PreparedEndogenousLocalAdmission, wrapped: dict[str, Any],
    outcome: dict[str, Any],
) -> str:
    """Require the actual terminal payload and exact receipt identity before ACK."""
    if type(local) is not PreparedEndogenousLocalAdmission or type(wrapped) is not dict:
        raise ValueError("exact local wrapped terminal required")
    need(wrapped.get("participant_profile") == PROFILE
         and wrapped.get("terminal_completion_profile") == COMPLETION_PROFILE,
         "local endogenous terminal participant profile differs")
    return assert_local_terminal(
        wrapped, local_admission=local.frozen.admission_commitment,
        local_core=local.frozen.public_contract_core_sha256,
        plan=local.base.genesis.core.expected_core_sha256, outcome=outcome,
    )


def verify_local_actual_ack(
    local: PreparedEndogenousLocalAdmission, wrapped: dict[str, Any],
    outcome: dict[str, Any], served_sha256: str, server_ack: Mapping[str, Any],
) -> None:
    expected = validate_prepared_local_terminal(local, wrapped, outcome)
    need(served_sha256 == expected, "actual local served terminal digest differs")
    verify_actual_server_ack(wrapped=wrapped, terminal_sha=expected, server_ack=server_ack)
