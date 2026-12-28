"""Additive terminal verifier adapter; existing full qualification verifier unchanged.

The full independent sealed-ledger/page/action/risk/clock verifier must supply
its actually reconstructed owner records to this function. It does NOT convert
caller flags into independent replay or read/verify a DB itself.
"""
from __future__ import annotations
from typing import Any, Iterable, Mapping, Sequence

from marketworld.scenarios.bound_local_preview_completion_v1 import (
    ADMISSION_VERSION, CONTRACT, CORE_VERSION, OUTCOME_VERSION, POLICY, PROFILE,
    RESULT_VERSION, canonical, derive_execution_outcome, digest, hash_ok, need,
    strict_record, assert_local_terminal, verify_actual_server_ack, derive_local_admission_records,
)


def verify_local_completion_extension(*, expected_contract_core_bytes: bytes,
    expected_contract_core_sha256: str, expected_admission_bytes: bytes,
    expected_admission_sha256: str, expected_transport_commitment: str,
    expected_base_contract_bytes: bytes, expected_base_contract_sha256: str,
    expected_base_admission_bytes: bytes, expected_base_admission_sha256: str,
    expected_base_transport_bytes: bytes,
    actual_contract: dict[str,Any], independent_receipts: Iterable[object],
    independent_paid_audit: Mapping[str,Any], independently_recovered_account: dict[str,Any],
    independently_verified_own_orders: Sequence[object],
    independently_verified_terminal_fee_state: dict[str,Any],
    actual_wrapped_terminal: dict[str,Any], client_terminal_trace: dict[str,Any],
    client_ack_trace: dict[str,Any], actual_server_ack: dict[str,Any],
    local_host_completion: dict[str,Any], host_exit_code: int, client_exit_code: int,
) -> dict[str,Any]:
    """Recompute local outcome and cross-check actual independently verified inputs.

    Caller must already independently reconstruct actual world, all-owner cuts,
    receipts, account, orders, fee_state, actual complete application/trace and
    timing; this extension has no boolean bypass for missing full evidence.
    """
    co=strict_record(expected_contract_core_bytes,expected_contract_core_sha256)
    a=strict_record(expected_admission_bytes,expected_admission_sha256)
    regenerated_core,regenerated_admission=derive_local_admission_records(
        base_contract_bytes=expected_base_contract_bytes,base_contract_sha256=expected_base_contract_sha256,
        base_admission_bytes=expected_base_admission_bytes,base_admission_sha256=expected_base_admission_sha256,
        base_transport_bytes=expected_base_transport_bytes,base_transport_sha256=expected_transport_commitment,
    )
    base_transport=strict_record(expected_base_transport_bytes,expected_transport_commitment)
    need(regenerated_core==expected_contract_core_bytes and regenerated_admission==expected_admission_bytes,
         "local admission differs from externally committed underlying canonical records")
    need(co.get("version")==CORE_VERSION and a.get("version")==ADMISSION_VERSION
         and co.get("terminal_completion_profile")==POLICY
         and a.get("terminal_completion_profile_sha256")==digest(POLICY)
         and a.get("qualification_only") is False and a.get("trusted_owner_local") is True
         and a.get("public_contract_core_sha256")==expected_contract_core_sha256
         and co.get("transport_commitment")==a.get("transport_commitment")==expected_transport_commitment
         and hash_ok(expected_transport_commitment)
         and all(v.get("ranking_eligible") is False and v.get("score_eligible") is False for v in (co,a)),
         "expected local profile/contract links differ")
    need(type(actual_contract) is dict and actual_contract.get("version")==CONTRACT
         and actual_contract.get("mode")=="trusted-owner-bound-local-preview"
         and actual_contract.get("terminal_completion_profile")==POLICY
         and actual_contract.get("trusted_owner_local") is True
         and actual_contract.get("qualification_only") is False
         and actual_contract.get("ranking_eligible") is False and actual_contract.get("score_eligible") is False
         and actual_contract.get("public_contract_core")==co and actual_contract.get("admission_envelope")==a
         and actual_contract.get("public_contract_core_sha256")==expected_contract_core_sha256
         and actual_contract.get("admission_commitment")==expected_admission_sha256
         and actual_contract.get("transport_commitment")==expected_transport_commitment
         and actual_contract.get("transport_identity")==base_transport
         and type(actual_contract.get("fee_execution")) is dict
         and actual_contract["fee_execution"].get("binding")==co["fee_execution_binding"],
         "actual local contract differs from external freeze")
    need(type(host_exit_code) is int and type(client_exit_code) is int
         and host_exit_code==client_exit_code==0,"independent host/client completion exits differ")
    need(actual_wrapped_terminal.get("actual_account")==independently_recovered_account
         and actual_wrapped_terminal.get("own_orders")==independently_verified_own_orders
         and actual_wrapped_terminal.get("execution_fee_state")==independently_verified_terminal_fee_state
         and actual_wrapped_terminal.get("transport_commitment")==expected_transport_commitment,
         "terminal own records differ from independent actual replay")
    outcome=derive_execution_outcome(
        receipts=independent_receipts,paid_audit=independent_paid_audit,
        account=independently_recovered_account,own_orders=independently_verified_own_orders,
        terminal_fee_state=independently_verified_terminal_fee_state,
        expected_plan_commitment=co["plan_commitment"],expected_transport_commitment=expected_transport_commitment,
        expected_fee_execution_binding=co["fee_execution_binding"],
    )
    td=assert_local_terminal(
        actual_wrapped_terminal,local_admission=expected_admission_sha256,
        local_core=expected_contract_core_sha256,plan=co["plan_commitment"],outcome=outcome,
    )
    need(type(client_terminal_trace) is dict and client_terminal_trace.get("kind")=="terminal"
         and client_terminal_trace.get("value")=={**actual_wrapped_terminal,"terminal_receipt_sha256":td}
         and client_terminal_trace.get("calculated_digest")==td,"actual client terminal receipt differs")
    need(type(client_ack_trace) is dict and client_ack_trace.get("kind")=="ack"
         and type(client_ack_trace.get("completed_rounds")) is int and client_ack_trace["completed_rounds"]==180 and client_ack_trace.get("digest")==td
         and type(client_ack_trace.get("status")) is int and client_ack_trace["status"]==200 and client_ack_trace.get("value")=={
             "status":"acknowledged","terminal_receipt_sha256":td},
         "actual client ACK receipt differs")
    verify_actual_server_ack(wrapped=actual_wrapped_terminal,terminal_sha=td,server_ack=actual_server_ack)
    expected_host={
        "version":RESULT_VERSION,"status":"completed-local-preview-unranked",
        "terminal_completion_profile":PROFILE,"execution_outcome":outcome,
        "admission_commitment":expected_admission_sha256,
        "public_contract_core_sha256":expected_contract_core_sha256,
        "transport_commitment":expected_transport_commitment,
        "terminal_receipt_sha256":td,"actual_server_terminal_ack":actual_server_ack,
        "ranking_eligible":False,"score_eligible":False,"qualification_only":False,
    }
    need(local_host_completion==expected_host,"local host completion record differs")
    # Adapter evidence only: outer full verifier still owns coverage/timing/source.
    return {**expected_host,"terminal_extension_verified":True,
            "actual_host_exit_code":host_exit_code,"actual_client_exit_code":client_exit_code,
            "external_full_replay_claimed_by_this_adapter":False}
