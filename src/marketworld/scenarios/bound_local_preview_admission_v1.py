"""Explicit local-preview admission/terminal adapter; not an integrated runner.

Underlying base admission is independently validated as an internal economic
and fee identity only. Separate externally frozen local core/envelope change the
completion scope. No old qualification bridge, default, or wire route is patched.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
import json
from pathlib import Path
from typing import Any, Iterable, Mapping

from fastapi import FastAPI
from fastapi.routing import APIRoute
from marketworld.scenarios.bound_admission_bridge import (
    BoundAdmissionSessionBridge, PreparedBoundAdmission, prepare_bound_admission,
)
from marketworld.scenarios.bound_local_preview_completion_v1 import (
    CONTRACT, PROFILE, POLICY, RESULT_VERSION, canonical, derive_execution_outcome,
    derive_local_admission_records, need, raw_sha, strict_record, assert_local_terminal,
    verify_actual_server_ack,
)

LOCAL_MODE="trusted-owner-bound-local-preview"


@dataclass(frozen=True,slots=True)
class FrozenLocalCompletionAdmission:
    """Explicit external byte commitments, never derive-and-approve in launch."""
    public_contract_core_bytes: bytes
    public_contract_core_sha256: str
    admission_envelope_bytes: bytes
    admission_commitment: str


def prepare_local_completion_admission(
    base: PreparedBoundAdmission, external: FrozenLocalCompletionAdmission,
) -> PreparedBoundAdmission:
    need(type(base) is PreparedBoundAdmission and type(external) is FrozenLocalCompletionAdmission,
         "explicit base and local admission required")
    verified=prepare_bound_admission(
        base.genesis,
        expected_transport_identity_bytes=base.transport_identity_bytes,
        expected_transport_commitment=base.transport_commitment,
        expected_public_contract_core_bytes=base.public_contract_core_bytes,
        expected_public_contract_core_sha256=base.public_contract_core_sha256,
        expected_admission_envelope_bytes=base.admission_envelope_bytes,
        expected_admission_commitment=base.admission_commitment,
        expected_risk_execution_sha256=base.risk_execution_sha256,
    )
    strict_record(external.public_contract_core_bytes,external.public_contract_core_sha256)
    strict_record(external.admission_envelope_bytes,external.admission_commitment)
    co,a=derive_local_admission_records(
        base_contract_bytes=verified.public_contract_core_bytes,
        base_contract_sha256=verified.public_contract_core_sha256,
        base_admission_bytes=verified.admission_envelope_bytes,
        base_admission_sha256=verified.admission_commitment,
        base_transport_bytes=verified.transport_identity_bytes,
        base_transport_sha256=verified.transport_commitment,
    )
    need(co==external.public_contract_core_bytes and a==external.admission_envelope_bytes,
         "regenerated local completion admission differs from external freeze")
    # Preserve the parent's internal economic genesis and exact fee transport;
    # its outward identity is replaced only in THIS separately named bridge.
    return replace(verified,public_contract_core_bytes=co,
                   public_contract_core_sha256=external.public_contract_core_sha256,
                   admission_envelope_bytes=a,admission_commitment=external.admission_commitment)


class LocalCompletionSessionBridge(BoundAdmissionSessionBridge):
    """Opt-in local preview only. Caller still owns full actual replay."""
    mode_label=LOCAL_MODE
    endpoint_version=CONTRACT

    def __init__(self, root: Path, base: PreparedBoundAdmission,
                 external: FrozenLocalCompletionAdmission) -> None:
        local=prepare_local_completion_admission(base,external)
        # Existing parent's constructor validates BASE and constructs its app,
        # never starts listener. Its request closures read self._admission at
        # request time; install the validated local identity before entering.
        self._local_outcome: dict[str,Any]|None=None
        super().__init__(root,base)
        self._admission=local

    def _app(self) -> FastAPI:
        app=super()._app()
        matches=[r for r in app.router.routes if isinstance(r,APIRoute)
                 and r.path=="/contract" and "GET" in r.methods]
        need(len(matches)==1,"expected one bound contract route")
        route=matches[0];app.router.routes.remove(route)
        parent=route.endpoint

        @app.get("/contract",dependencies=route.dependencies)
        def contract()->dict[str,Any]:
            view=parent()
            need(view["public_contract_core"]["terminal_completion_profile"]==POLICY
                 and view["admission_envelope"]["qualification_only"] is False
                 and view["admission_envelope"]["trusted_owner_local"] is True,
                 "actual local contract scope differs")
            return {**view,"version":CONTRACT,"mode":LOCAL_MODE,
                    "terminal_completion_profile":json.loads(canonical(POLICY)),
                    "qualification_only":False,"trusted_owner_local":True,
                    "ranking_eligible":False,"score_eligible":False}
        return app

    def set_actual_terminal(self, body: dict[str,Any]) -> None:
        # The old qualification entrypoint cannot accidentally publish this
        # profile; there is no caller controlled do-not-check-fees flag.
        raise ValueError("explicit local independently replayed terminal required")

    def set_local_terminal(self, body: dict[str,Any], *, independent_receipts: Iterable[object],
                           independent_paid_audit: Mapping[str,Any]) -> dict[str,Any]:
        """Called only by trusted host AFTER actual independent full replay."""
        need(self._local_outcome is None and self.terminal_view is None,
             "local terminal already prepared")
        normalized=json.loads(canonical(body))
        need(type(normalized) is dict and "execution_outcome" not in normalized
             and normalized.get("status")=="bound-local-preview-independently-replayed"
             and normalized.get("terminal_completion_profile")==PROFILE
             and normalized.get("transport_commitment")==self.transport_commitment,
             "explicit local terminal body required")
        outcome=derive_execution_outcome(
            receipts=independent_receipts,paid_audit=independent_paid_audit,
            account=normalized["actual_account"],own_orders=normalized["own_orders"],
            terminal_fee_state=normalized["execution_fee_state"],
            expected_plan_commitment=self.plan_commitment,expected_transport_commitment=self.transport_commitment,
            expected_fee_execution_binding=self._admission.genesis.fee.config.fee_execution_binding.record(),
        )
        payload={**normalized,"execution_outcome":outcome}
        # Validate all profile/coverage and digest fields BEFORE publication.
        wrapped=self.wrap_actual_payload(payload)
        assert_local_terminal(
            wrapped,local_admission=self._admission.admission_commitment,
            local_core=self._admission.public_contract_core_sha256,
            plan=self.plan_commitment,outcome=outcome,
        )
        super().set_actual_terminal(payload)
        self._local_outcome=json.loads(canonical(outcome))
        return json.loads(canonical(outcome))

    def actual_local_host_completion_after_ack(self) -> dict[str,Any]:
        """Host-only result; external verifier still checks trace and both exits."""
        need(self._local_outcome is not None and self.terminal_view is not None,
             "local independently replayed terminal not available")
        wrapped=self.terminal_view
        outcome=self._local_outcome
        assert outcome is not None and wrapped is not None
        terminal_sha=assert_local_terminal(
            wrapped,local_admission=self._admission.admission_commitment,
            local_core=self._admission.public_contract_core_sha256,
            plan=self.plan_commitment,outcome=outcome,
        )
        evidence=self.actual_terminal_ack_evidence()
        verify_actual_server_ack(wrapped=wrapped,terminal_sha=terminal_sha,server_ack=evidence)
        return {
            "version":RESULT_VERSION,"status":"completed-local-preview-unranked",
            "terminal_completion_profile":PROFILE,"execution_outcome":json.loads(canonical(outcome)),
            "admission_commitment":self._admission.admission_commitment,
            "public_contract_core_sha256":self._admission.public_contract_core_sha256,
            "transport_commitment":self._admission.transport_commitment,
            "terminal_receipt_sha256":terminal_sha,"actual_server_terminal_ack":evidence,
            "ranking_eligible":False,"score_eligible":False,"qualification_only":False,
        }
