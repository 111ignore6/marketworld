"""Private research admission envelope over the exact bound fee HTTP bridge.

No score, rank, product grant or legacy route modification. All actual source,
economic, fee, risk and transport commitments are acyclic and externally
frozen. The new bridge preserves parent's authentication and outer ASGI
completion callbacks; only successful responses get an immutable outer
admission payload receipt. The trusted host still owns actual settlement.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from marketworld.evaluation.intraday_bound_quote_risk_v2 import risk_execution_identity
from marketworld.participants.bound_fee_live_projection import RESERVE_RULE
from marketworld.runs.checkpoint import config_fingerprint
from marketworld.scenarios.bound_policy_core import (
    PRETERMINAL_READINESS_WAIT_SECONDS, TERMINAL_ACK_BUDGET_SECONDS,
    PreparedPolicyGenesis, canonical, digest,
)
from marketworld.scenarios.http_decider import TERMINAL_ACK_TIMEOUT_SECONDS
from marketworld.scenarios.economic_trial import EconomicDecision
from marketworld.scenarios.paced_bound_fee_product import (
    BoundFeePacedSessionBridge, VERSION as FEE_WIRE_VERSION, bound_fee_transport_identity,
)
from marketworld.scenarios.windows import ENTRANT

VERSION = "marketworld-bound-admission-envelope-v1"
CONTRACT_CORE_VERSION = "marketworld-bound-admission-public-contract-core-v1"
RECEIPT_VERSION = "marketworld-admission-payload-v1"
HEADER_ADMISSION = "X-MarketWorld-Admission"
HEADER_CONTRACT_CORE = "X-MarketWorld-Contract-Core"
OPERATOR_PHASES = (
    "initializing", "history", "waiting_ready", "formal_windows", "sealing",
    "independent_engine_replay", "independent_paid_risk_replay", "terminal_ready", "completed",
)
RECEIPT_FIELDS = frozenset({
    "admission_receipt_version", "admission_commitment", "public_contract_core_sha256",
    "admission_payload_sha256", "admission_receipt_sha256",
})
ROLE_SIZING = {"policy": "role-notional-sizing-v1", "activation_logical_tick": 121}
MOMENTUM_ANCHOR = {"policy": "prior-traded-close-v1", "activation_logical_tick": 121}


def _hash(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _record(raw: bytes) -> dict[str, Any]:
    result = json.loads(raw)
    if type(result) is not dict or canonical(result) != raw:
        raise ValueError("invalid canonical admission record")
    return result


@dataclass(frozen=True, slots=True)
class PreparedBoundAdmission:
    """Exact unranked qualification inputs; not product admission."""
    genesis: PreparedPolicyGenesis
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


def derive_bound_admission_records(
    prepared: PreparedPolicyGenesis,
) -> tuple[bytes, bytes, bytes, str]:
    """Owner freeze helper: no launch and no approval from calculated digests.

    A later launcher must compare each exact externally retained bytes/digest.
    """
    if type(prepared) is not PreparedPolicyGenesis:
        raise ValueError("exact prepared private policy genesis required")
    fee = prepared.fee
    core = prepared.core
    binding = fee.config.fee_execution_binding
    if (core.expected_core_sha256 != fee.expected_economic_plan_sha256
            or core.expected_source_lock_sha256 != fee.expected_actual_source_sha256
            or prepared.verified_runtime.lock_sha256 != core.expected_source_lock_sha256):
        raise ValueError("private core/source/fee identity differs")
    transport = canonical(bound_fee_transport_identity(
        core.expected_core_sha256, binding, fee.config.fee_bps, RESERVE_RULE,
    ))
    risk_execution_sha = digest(canonical(risk_execution_identity(fee, ENTRANT, prepared.risk)))
    contract = canonical({
        "version": CONTRACT_CORE_VERSION,
        "fee_wire_version": FEE_WIRE_VERSION,
        "model_family": "economic-network-accounting-v2",
        "economic_profile": "economic-network-accounting-v2-nominal-physical-v1-research",
        "admission_payload_version": RECEIPT_VERSION,
        "private_core_commitment": core.public_commitment(),
        "plan_commitment": core.expected_core_sha256,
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
        "public_payload_scope": "released-market-depth-history-only; private-own-fact-and-fees-in-decision",
        "ranking_eligible": False, "score_eligible": False,
    })
    admission = canonical({
        "version": VERSION, "qualification_only": True,
        "core_sha256": core.expected_core_sha256,
        "source_lock_sha256": core.expected_source_lock_sha256,
        "manifest_sha256": binding.manifest_sha256,
        "fee_edition_sha256": binding.edition_sha256,
        "bound_config_fingerprint": config_fingerprint(fee.config),
        "transport_commitment": digest(transport),
        "public_contract_core_sha256": digest(contract),
        "risk_policy_sha256": prepared.risk.commitment,
        "risk_execution_sha256": risk_execution_sha,
        "ranking_eligible": False, "score_eligible": False,
    })
    return transport, contract, admission, risk_execution_sha


def prepare_bound_admission(
    prepared: PreparedPolicyGenesis, *, expected_transport_identity_bytes: bytes,
    expected_transport_commitment: str, expected_public_contract_core_bytes: bytes,
    expected_public_contract_core_sha256: str, expected_admission_envelope_bytes: bytes,
    expected_admission_commitment: str, expected_risk_execution_sha256: str,
) -> PreparedBoundAdmission:
    """Exact external admission bytes are required before any run I/O."""
    for raw, sha in (
        (expected_transport_identity_bytes, expected_transport_commitment),
        (expected_public_contract_core_bytes, expected_public_contract_core_sha256),
        (expected_admission_envelope_bytes, expected_admission_commitment),
    ):
        if type(raw) is not bytes or not _hash(sha) or digest(raw) != sha:
            raise ValueError("externally frozen admission bytes/digest differs")
    if not _hash(expected_risk_execution_sha256):
        raise ValueError("externally frozen risk execution digest required")
    transport, contract, admission, risk_sha = derive_bound_admission_records(prepared)
    if (transport, contract, admission, risk_sha) != (
        expected_transport_identity_bytes, expected_public_contract_core_bytes,
        expected_admission_envelope_bytes, expected_risk_execution_sha256,
    ):
        raise ValueError("actual regenerated admission records differ from external commitment")
    return PreparedBoundAdmission(
        prepared, transport, expected_transport_commitment, contract,
        expected_public_contract_core_sha256, admission, expected_admission_commitment, risk_sha,
    )


def wrap_payload(
    body: dict[str, Any], admission_commitment: str, public_contract_core_sha256: str,
) -> dict[str, Any]:
    """Explicit immutable outer receipt, preserving inner parent protocol digests."""
    if (type(body) is not dict or RECEIPT_FIELDS.intersection(body)
            or not _hash(admission_commitment) or not _hash(public_contract_core_sha256)):
        raise ValueError("invalid or already wrapped admission payload")
    payload_sha = digest(canonical(body))
    outer = {
        "version": RECEIPT_VERSION, "admission_commitment": admission_commitment,
        "public_contract_core_sha256": public_contract_core_sha256, "payload_sha256": payload_sha,
    }
    return {
        **json.loads(canonical(body)),
        "admission_receipt_version": RECEIPT_VERSION,
        "admission_commitment": admission_commitment,
        "public_contract_core_sha256": public_contract_core_sha256,
        "admission_payload_sha256": payload_sha,
        "admission_receipt_sha256": digest(canonical(outer)),
    }


class BoundAdmissionSessionBridge(BoundFeePacedSessionBridge):
    """New externally committed research-only HTTP bridge; not old Plan."""

    def __init__(self, root: Path, admission: PreparedBoundAdmission) -> None:
        if type(admission) is not PreparedBoundAdmission:
            raise ValueError("exact external bound admission required")
        # Recreate the exact externally committed comparison. This is not an
        # arbitrary caller-provided identity or default old profile.
        verified = prepare_bound_admission(
            admission.genesis, expected_transport_identity_bytes=admission.transport_identity_bytes,
            expected_transport_commitment=admission.transport_commitment,
            expected_public_contract_core_bytes=admission.public_contract_core_bytes,
            expected_public_contract_core_sha256=admission.public_contract_core_sha256,
            expected_admission_envelope_bytes=admission.admission_envelope_bytes,
            expected_admission_commitment=admission.admission_commitment,
            expected_risk_execution_sha256=admission.risk_execution_sha256,
        )
        self._admission = verified
        self._operator_phase = "initializing"
        self._actual_ready_evidence: dict[str, Any] | None = None
        fee = verified.genesis.fee
        if TERMINAL_ACK_TIMEOUT_SECONDS != TERMINAL_ACK_BUDGET_SECONDS:
            raise ValueError("actual inherited terminal ACK budget differs")
        super().__init__(
            root, "economic-network-accounting-v2", verified.genesis.core.expected_core_sha256,
            fee_execution_binding=fee.config.fee_execution_binding, fee_bps=fee.config.fee_bps,
            reserve_rule=RESERVE_RULE, expected_transport_commitment=verified.transport_commitment,
            role_sizing=json.loads(canonical(ROLE_SIZING)),
            momentum_anchor=json.loads(canonical(MOMENTUM_ANCHOR)),
        )

    @property
    def wire_admission_commitment(self) -> str:
        return self._admission.admission_commitment

    @property
    def wire_contract_core_sha256(self) -> str:
        return self._admission.public_contract_core_sha256

    def wire_contract_core(self) -> dict[str, Any]:
        return self._admission.public_contract_core()

    def wire_admission_envelope(self) -> dict[str, Any]:
        return self._admission.admission_envelope()

    def wrap_actual_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        return wrap_payload(
            body, self.wire_admission_commitment, self.wire_contract_core_sha256,
        )

    def set_operator_phase(self, phase: str) -> None:
        """Trusted host progress only, monotonic actual phase (not entrant input)."""
        with self._lock:
            current = self._operator_phase
            if phase == "failed":
                self._operator_phase = "failed"
            elif (current in OPERATOR_PHASES and phase in OPERATOR_PHASES
                  and OPERATOR_PHASES.index(phase) == OPERATOR_PHASES.index(current) + 1):
                self._operator_phase = phase
            else:
                raise RuntimeError("invalid bound operator phase transition")

    def _status(self) -> dict[str, Any]:
        # Parent authenticated /status already holds lock. No additional lock
        # or new unauthenticated route; exact wrapper digest binds this status.
        return self.wrap_actual_payload({
            **super()._status(),
            "operator_phase": self._operator_phase,
            "terminal_preparation_failed": self._operator_phase == "failed",
            "preterminal_readiness_wait_seconds": PRETERMINAL_READINESS_WAIT_SECONDS,
        })

    def __exit__(self, *args: object) -> None:
        if args and args[0] is not None:
            self.set_operator_phase("failed")
        super().__exit__(*args)

    def _app(self) -> FastAPI:
        app = super()._app()

        def detach(path: str, method: str) -> APIRoute:
            matches = [
                r for r in app.router.routes
                if isinstance(r, APIRoute) and r.path == path and method in r.methods
            ]
            if len(matches) != 1:
                raise RuntimeError("unexpected or ambiguous parent admission route")
            route = matches[0]
            app.router.routes.remove(route)
            return route

        def wrapped_response(response: Response) -> Response:
            # Keep callback registration in the SAME request. Never mark a page
            # served ourselves; existing outer ASGI completion still controls it.
            if response.status_code != 200:
                return response
            data = json.loads(response.body)
            if type(data) is not dict:
                raise RuntimeError("unexpected parent successful response")
            if RECEIPT_FIELDS.intersection(data):
                if self.wrap_actual_payload({
                    k: v for k, v in data.items() if k not in RECEIPT_FIELDS
                }) != data:
                    raise RuntimeError("parent admitted response receipt differs")
                return response
            headers = {
                k: v for k, v in response.headers.items()
                if k.lower() not in ("content-length", "content-type")
            }
            return JSONResponse(
                self.wrap_actual_payload(data), status_code=response.status_code,
                headers=headers, background=response.background,
            )

        contract_route = detach("/contract", "GET")
        contract_endpoint = contract_route.endpoint
        ready_route = detach("/ready", "POST")
        ready_endpoint = ready_route.endpoint
        window_route = detach("/window", "GET")
        window_endpoint = window_route.endpoint
        page_route = detach("/private-fills", "GET")
        page_endpoint = page_route.endpoint
        history_route = detach("/history", "GET")
        history_endpoint = history_route.endpoint
        feed_route = detach("/market-feed", "GET")
        feed_endpoint = feed_route.endpoint
        depth_route = detach("/market-depth", "GET")
        depth_endpoint = depth_route.endpoint

        @app.get("/contract", dependencies=contract_route.dependencies)
        def contract() -> dict[str, Any]:
            parent = contract_endpoint()
            core = self.wire_contract_core()
            if (parent["plan_commitment"] != core["plan_commitment"]
                    or parent["transport_commitment"] != core["transport_commitment"]
                    or parent["decision_schema"] != core["decision_schema"]
                    or parent["role_sizing"] != core["role_sizing"]
                    or parent["momentum_anchor"] != core["momentum_anchor"]
                    or parent["version"] != core["fee_wire_version"]
                    or parent["model"] != core["model_family"]):
                raise RuntimeError("actual served parent contract differs from committed core")
            return {
                **parent, "public_contract_core": core,
                "model_family": core["model_family"], "economic_profile": core["economic_profile"],
                "model_identity_note": "model is legacy family label; economic_profile is exact new model",
                "preterminal_readiness_wait_seconds": core["preterminal_readiness_wait_seconds"],
                "terminal_ack_budget_seconds": core["terminal_ack_budget_seconds"],
                "preterminal_status_route": core["preterminal_status_route"],
                "public_contract_core_sha256": self.wire_contract_core_sha256,
                "admission_envelope": self.wire_admission_envelope(),
                "admission_commitment": self.wire_admission_commitment,
                "admission_receipt_version": RECEIPT_VERSION,
                "admission_readiness_headers": [HEADER_ADMISSION, HEADER_CONTRACT_CORE],
            }

        @app.post("/ready", dependencies=ready_route.dependencies)
        def ready(request: Request) -> dict[str, Any]:
            if (
                request.headers.get(HEADER_ADMISSION) != self.wire_admission_commitment
                or request.headers.get(HEADER_CONTRACT_CORE) != self.wire_contract_core_sha256
            ):
                raise HTTPException(409, "explicit external admission and contract core mismatch")
            response = self.wrap_actual_payload(ready_endpoint(request))
            record = {
                "actual_accepted_headers": {
                    "X-MarketWorld-Bound-Fee": request.headers.get("X-MarketWorld-Bound-Fee"),
                    "X-MarketWorld-Transport-Commitment": request.headers.get("X-MarketWorld-Transport-Commitment"),
                    "X-MarketWorld-Terminal-Ack": request.headers.get("X-MarketWorld-Terminal-Ack"),
                    HEADER_ADMISSION: request.headers.get(HEADER_ADMISSION),
                    HEADER_CONTRACT_CORE: request.headers.get(HEADER_CONTRACT_CORE),
                },
                "actual_ready_response_sha256": digest(canonical(response)),
                "actual_ready_response": response,
            }
            with self._lock:
                if self._actual_ready_evidence is not None and self._actual_ready_evidence != record:
                    raise RuntimeError("actual repeated readiness evidence differs")
                self._actual_ready_evidence = json.loads(canonical(record))
            return response

        @app.get("/window", dependencies=window_route.dependencies)
        def window(request: Request) -> Response:
            return wrapped_response(window_endpoint(request))

        @app.get("/private-fills", dependencies=page_route.dependencies)
        def private_fills(
            request: Request, snapshot_id: str, round: int, observed_revision: int,
            sequence: int, trade_index: int,
        ) -> Response:
            return wrapped_response(page_endpoint(
                request, snapshot_id, round, observed_revision, sequence, trade_index,
            ))

        @app.get("/history", dependencies=history_route.dependencies)
        def history() -> dict[str, Any]:
            return self.wrap_actual_payload(history_endpoint())

        @app.get("/market-feed", dependencies=feed_route.dependencies)
        def market_feed(after: int = 0) -> dict[str, Any]:
            return self.wrap_actual_payload(feed_endpoint(after))

        @app.get("/market-depth", dependencies=depth_route.dependencies)
        def market_depth(after: int = 0) -> dict[str, Any]:
            return self.wrap_actual_payload(depth_endpoint(after))

        # Parent /decision, /status, /terminal and /terminal-ack unchanged.
        # The terminal_view is wrapped BEFORE parent's terminal receipt
        # digest, so that inherited completion/ACK covers exact outer receipt.
        return app

    def decide_with_timeout(self, request: dict[str, Any], timeout_seconds: float) -> str:
        return super().decide_with_timeout(self.wrap_actual_payload(request), timeout_seconds)

    def actual_ready_evidence(self) -> dict[str, Any]:
        """Operator-only accepted server readiness record, excluding bearer."""
        with self._lock:
            if self._actual_ready_evidence is None:
                raise RuntimeError("actual accepted readiness evidence missing")
            return json.loads(canonical(self._actual_ready_evidence))

    def actual_terminal_ack_evidence(self) -> dict[str, Any]:
        """Parent ACK callback is the actual final-response authentication proof."""
        with self._lock:
            terminal = self.terminal_view
            if terminal is None:
                raise RuntimeError("actual wrapped terminal missing")
            expected = digest(canonical({
                "version": "terminal-receipt-v2", "plan_commitment": self.plan_commitment,
                "terminal": terminal,
            }))
            if self._terminal_acknowledged and (
                self._completed_rounds != 180 or self._terminal_served_sha256 != expected
            ):
                raise RuntimeError("actual parent terminal ACK evidence differs")
            return {
                "completed_rounds": self._completed_rounds,
                "actual_terminal_acknowledged": self._terminal_acknowledged,
                "terminal_served_sha256": self._terminal_served_sha256,
                "actual_wrapped_terminal_sha256": digest(canonical(terminal)),
                "expected_terminal_receipt_sha256": expected,
                "ack_scope": "authenticated-parent-successful-final-http-response-callback-v1",
            }

    def set_actual_terminal(self, body: dict[str, Any]) -> None:
        if self.terminal_view is not None:
            raise RuntimeError("terminal already prepared")
        self.terminal_view = self.wrap_actual_payload(body)
