"""Distinct private blind/control external HTTP admission over actual bound fee.

Common scientific identity and per-arm execution/client binding are separate.
No raw seed, nonce, arm class, strategy or future truth crosses public wire.
All arm-local state requires that session's bearer. Exact parent ASGI final
response callbacks and receipt/ACK semantics are preserved; no old route or
qualified known profile is modified. Not a cohort launch/reveal or rank gate.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from secrets import compare_digest
from typing import Any, cast

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from starlette.middleware import Middleware
from starlette.types import ASGIApp, Receive, Scope, Send

from marketworld.evaluation.intraday_bound_quote_risk_v2 import risk_execution_identity
from marketworld.participants.bound_fee_live_projection import RESERVE_RULE
from marketworld.runs.checkpoint import config_fingerprint
from marketworld.scenarios.blind_client_binding import BlindClientBindingV1, derive_blind_client_binding_bytes
from marketworld.scenarios.blind_control_plan import PreparedBlindArmGenesisV1
from marketworld.scenarios.bound_admission_bridge import (
    HEADER_ADMISSION, HEADER_CONTRACT_CORE, MOMENTUM_ANCHOR, RECEIPT_VERSION, ROLE_SIZING,
    BoundAdmissionSessionBridge,
)
from marketworld.scenarios.bound_policy_core import (
    PRETERMINAL_READINESS_WAIT_SECONDS, TERMINAL_ACK_BUDGET_SECONDS, canonical, digest,
)
from marketworld.scenarios.economic_trial import EconomicDecision
from marketworld.scenarios.http_decider import TERMINAL_ACK_TIMEOUT_SECONDS
from marketworld.scenarios.paced_bound_fee_product import (
    VERSION as FEE_WIRE_VERSION, BoundFeePacedSessionBridge, bound_fee_transport_identity,
)
from marketworld.scenarios.paced_response_completion import ConfirmFinalResponse
from marketworld.scenarios.windows import ENTRANT

VERSION = "marketworld-bound-blind-admission-envelope-v1"
CONTRACT_CORE_VERSION = "marketworld-bound-blind-admission-public-contract-core-v1"
ARM_AUTH_VERSION = "marketworld-bound-blind-arm-local-bearer-v1"
_ALLOWED = frozenset({
    ("GET", "/contract"), ("POST", "/ready"), ("GET", "/history"),
    ("GET", "/window"), ("POST", "/decision"), ("GET", "/private-fills"),
    ("GET", "/market-feed"), ("GET", "/market-depth"), ("GET", "/status"),
    ("GET", "/terminal"), ("POST", "/terminal-ack"),
})


def _hash(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _record(raw: bytes) -> dict[str, Any]:
    import json
    value = json.loads(raw)
    if type(value) is not dict or canonical(value) != raw:
        raise ValueError("invalid exact blind admission record")
    return value


@dataclass(frozen=True, slots=True)
class PreparedBlindAdmissionV1:
    """Actual source-attested private arm+client input, unranked only."""
    genesis: PreparedBlindArmGenesisV1 = field(repr=False)
    client_binding: BlindClientBindingV1 = field(repr=False)
    transport_identity_bytes: bytes
    transport_commitment: str
    public_contract_core_bytes: bytes
    public_contract_core_sha256: str
    admission_envelope_bytes: bytes
    admission_commitment: str
    risk_execution_sha256: str

    def public_contract_core(self) -> dict[str, Any]:
        return _record(self.public_contract_core_bytes)

    def admission_envelope(self) -> dict[str, Any]:
        return _record(self.admission_envelope_bytes)


def derive_blind_admission_records(
    prepared: PreparedBlindArmGenesisV1, client: BlindClientBindingV1,
) -> tuple[bytes, bytes, bytes, str]:
    """Owner freeze helper only; no actual market, launch or cohort reveal."""
    if type(prepared) is not PreparedBlindArmGenesisV1 or type(client) is not BlindClientBindingV1:
        raise ValueError("exact source-attested private arm and retained client binding required")
    arm, fee = prepared.arm, prepared.fee
    common = arm.pair.common
    c = common.record()
    if (fee.expected_economic_plan_sha256 != arm.commitment
            or fee.expected_actual_source_sha256 != common.expected_source_lock_sha256
            or prepared.verified_runtime.lock_sha256 != common.expected_source_lock_sha256
            or derive_blind_client_binding_bytes(
                prepared, sdk_artifact_sha256=client.sdk_artifact_sha256,
                participant_artifact_sha256=client.participant_artifact_sha256,
                invocation_sha256=client.invocation_sha256,
                private_policy_rng_commitment=client.private_policy_rng_commitment,
            ) != client.raw or digest(client.raw) != client.commitment):
        raise ValueError("actual common/private arm/fee/client identities differ")
    binding = fee.config.fee_execution_binding
    transport = canonical(bound_fee_transport_identity(
        arm.commitment, binding, fee.config.fee_bps, RESERVE_RULE,
    ))
    risk_execution_sha = digest(canonical(risk_execution_identity(fee, ENTRANT, prepared.risk)))
    contract = canonical({
        "version": CONTRACT_CORE_VERSION, "fee_wire_version": FEE_WIRE_VERSION,
        "model_family": "economic-network-accounting-v2",
        "economic_profile": "economic-network-accounting-v2-nominal-physical-v1-research",
        "admission_payload_version": RECEIPT_VERSION,
        # Only commitment projection; no actual arm kind or hidden pair/seed.
        "private_core_commitment": arm.public_commitment(),
        "plan_commitment": arm.commitment,
        "common_commitment": common.expected_sha256,
        "seed_set_commitment": c["seed_set_sha256"],
        "entitlement_commitment": c["entitlement_sha256"],
        "budget_commitment": c["budget_sha256"],
        "metric_protocol_commitment": c["metric_protocol_sha256"],
        "client_binding_commitment": client.commitment,
        "transport_commitment": digest(transport),
        "fee_execution_binding": binding.record(),
        "market_windows": 720, "decisions": 180, "decision_stride": 4,
        "actual_decision_budget_seconds": 2,
        "preterminal_readiness_wait_seconds": PRETERMINAL_READINESS_WAIT_SECONDS,
        "terminal_ack_budget_seconds": TERMINAL_ACK_BUDGET_SECONDS,
        "preterminal_status_route": "/status",
        "nominal_market_period_seconds": 5, "nominal_decision_period_seconds": 20,
        "decision_schema": EconomicDecision.model_json_schema(),
        "role_sizing": ROLE_SIZING, "momentum_anchor": MOMENTUM_ANCHOR,
        "aggregate_top_depth": True, "same_window_private_fill_pages": True,
        "own_paid_fee_remainder": True, "terminal_receipt": "terminal-receipt-v2",
        "terminal_failure_retention": "terminal-failure-private-v1",
        "risk_policy_sha256": prepared.risk.commitment,
        "readiness_headers": [HEADER_ADMISSION, HEADER_CONTRACT_CORE],
        "arm_local_auth_version": ARM_AUTH_VERSION,
        "public_payload_scope": "arm-bearer-required-released-history-feed-depth; own-fact-and-fees-private",
        "allowed_routes": [list(x) for x in sorted(_ALLOWED)],
        "ranking_eligible": False, "score_eligible": False,
    })
    admission = canonical({
        "version": VERSION, "qualification_only": True,
        "core_sha256": arm.commitment, "common_sha256": common.expected_sha256,
        "source_lock_sha256": common.expected_source_lock_sha256,
        "seed_set_sha256": c["seed_set_sha256"], "entitlement_sha256": c["entitlement_sha256"],
        "budget_sha256": c["budget_sha256"], "metric_protocol_sha256": c["metric_protocol_sha256"],
        "client_binding_sha256": client.commitment,
        "manifest_sha256": binding.manifest_sha256, "fee_edition_sha256": binding.edition_sha256,
        "bound_config_fingerprint": config_fingerprint(fee.config),
        "transport_commitment": digest(transport), "public_contract_core_sha256": digest(contract),
        "risk_policy_sha256": prepared.risk.commitment, "risk_execution_sha256": risk_execution_sha,
        "ranking_eligible": False, "score_eligible": False,
    })
    return transport, contract, admission, risk_execution_sha


def prepare_blind_admission(
    prepared: PreparedBlindArmGenesisV1, client: BlindClientBindingV1, *,
    expected_transport_identity_bytes: bytes, expected_transport_commitment: str,
    expected_public_contract_core_bytes: bytes, expected_public_contract_core_sha256: str,
    expected_admission_envelope_bytes: bytes, expected_admission_commitment: str,
    expected_risk_execution_sha256: str,
) -> PreparedBlindAdmissionV1:
    """Require externally frozen exact arm/admission digests, never self-approve."""
    for raw, sha in (
        (expected_transport_identity_bytes, expected_transport_commitment),
        (expected_public_contract_core_bytes, expected_public_contract_core_sha256),
        (expected_admission_envelope_bytes, expected_admission_commitment),
    ):
        if type(raw) is not bytes or not _hash(sha) or digest(raw) != sha:
            raise ValueError("externally fixed blind admission bytes differ")
    if not _hash(expected_risk_execution_sha256):
        raise ValueError("externally fixed blind risk execution digest required")
    actual = derive_blind_admission_records(prepared, client)
    if actual != (
        expected_transport_identity_bytes, expected_public_contract_core_bytes,
        expected_admission_envelope_bytes, expected_risk_execution_sha256,
    ):
        raise ValueError("regenerated private blind admission differs")
    return PreparedBlindAdmissionV1(
        prepared, client, actual[0], expected_transport_commitment, actual[1],
        expected_public_contract_core_sha256, actual[2], expected_admission_commitment,
        expected_risk_execution_sha256,
    )


class BlindArmLocalAuth:
    """Pure ASGI arm bearer and allowlist, INSIDE qualified response confirmer."""
    def __init__(self, app: ASGIApp, *, bearer: str) -> None:
        if type(bearer) is not str or not bearer or not bearer.isascii():
            raise ValueError("actual arm-local bearer required")
        self.app = app
        self.expected = ("Bearer " + bearer).encode("ascii")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            raise RuntimeError("unsupported blind arm transport scope")
        headers = [v for k, v in scope["headers"] if k.lower() == b"authorization"]
        if len(headers) != 1 or not compare_digest(headers[0], self.expected):
            await JSONResponse({"detail": "arm-local credential required"}, status_code=401)(
                scope, receive, send,
            )
            return
        if (scope["method"], scope["path"]) not in _ALLOWED:
            await JSONResponse({"detail": "route unavailable in bound blind arm"}, status_code=404)(
                scope, receive, send,
            )
            return
        await self.app(scope, receive, send)


class BlindBoundAdmissionSessionBridge(BoundAdmissionSessionBridge):
    """Actual qualified inner fee/outer receipt transport, distinct blind scope."""

    def __init__(self, root: Path, admission: PreparedBlindAdmissionV1) -> None:
        if type(admission) is not PreparedBlindAdmissionV1:
            raise ValueError("exact external blind arm admission required")
        verified = prepare_blind_admission(
            admission.genesis, admission.client_binding,
            expected_transport_identity_bytes=admission.transport_identity_bytes,
            expected_transport_commitment=admission.transport_commitment,
            expected_public_contract_core_bytes=admission.public_contract_core_bytes,
            expected_public_contract_core_sha256=admission.public_contract_core_sha256,
            expected_admission_envelope_bytes=admission.admission_envelope_bytes,
            expected_admission_commitment=admission.admission_commitment,
            expected_risk_execution_sha256=admission.risk_execution_sha256,
        )
        if TERMINAL_ACK_TIMEOUT_SECONDS != TERMINAL_ACK_BUDGET_SECONDS:
            raise ValueError("actual inherited terminal ACK budget differs")
        self._blind_admission = verified
        # Same exact structural public contract/envelope/receipt methods,
        # but do not call/loosen known-profile admission constructor.
        self._admission = cast(Any, verified)
        self._operator_phase = "initializing"
        self._actual_ready_evidence: dict[str, Any] | None = None
        self._blind_control_only = verified.genesis.arm.is_control
        fee = verified.genesis.fee
        BoundFeePacedSessionBridge.__init__(
            self, root, "economic-network-accounting-v2", verified.genesis.arm.commitment,
            fee_execution_binding=fee.config.fee_execution_binding, fee_bps=fee.config.fee_bps,
            reserve_rule=RESERVE_RULE, expected_transport_commitment=verified.transport_commitment,
            role_sizing=_record(canonical(ROLE_SIZING)), momentum_anchor=_record(canonical(MOMENTUM_ANCHOR)),
        )

    def _app(self) -> FastAPI:
        app = super()._app()
        matches = [i for i, middleware in enumerate(app.user_middleware)
                   if middleware.cls is ConfirmFinalResponse]
        if matches != [0] or app.middleware_stack is not None:
            raise RuntimeError("qualified outer final-response confirmer missing/not outermost")
        # Starlette user_middleware order is outer-to-inner. Insert the pure
        # ASGI arm guard immediately INSIDE exact ConfirmFinalResponse; no
        # BaseHTTPMiddleware or response rewrap can falsely mark pages served.
        app.user_middleware.insert(1, Middleware(BlindArmLocalAuth, bearer=self.token))
        return app

    def _validate_new_submit_ids(self, decision: EconomicDecision) -> tuple[str, ...]:
        # Parent calls this BEFORE accepting/storing the actual decision and
        # returning HTTP202. Never consume IDs/pages/cursor on bad H/H0 action.
        if self._blind_control_only and decision.actions:
            raise HTTPException(409, "this session requires explicit hold actions: []")
        return super()._validate_new_submit_ids(decision)
