"""Actual sealed fee/control terminal gate for the distinct blind arm engine.

Reuses the qualified live-page independent paid trace verifier. Does not
replace transport, full quote/risk replay, external client custody or cohort
qualification. Zero-paid acceptance exists only for proved H/H0 controls.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from typing import Any, cast

from marketworld.participants.bound_fee_live_projection import BoundFeeWindowCutV2
from marketworld.scenarios.blind_control_evidence import (
    ControlArtifacts, _record, _sha, verify_actual_control_hold,
)
from marketworld.scenarios.blind_control_plan import PreparedBlindArmGenesisV1
from marketworld.scenarios.bound_formal_engine import FormalFinal
from marketworld.scenarios.bound_operator_runtime import _verify_live_fee_pages


def verify_actual_blind_terminal_fee_gate(
    prepared: PreparedBlindArmGenesisV1, artifacts: ControlArtifacts, *,
    actual_entrant_token: str,
    actual_live_page_groups: Sequence[tuple[BoundFeeWindowCutV2, ...]],
    actual_final: FormalFinal,
) -> dict[str, Any]:
    """One actual fee/hold gate; independent client/market/risk gates still apply."""
    if (type(prepared) is not PreparedBlindArmGenesisV1 or type(artifacts) is not ControlArtifacts
            or type(actual_final) is not FormalFinal or type(actual_entrant_token) is not str
            or not actual_entrant_token or _sha(artifacts.database) != artifacts.database_sha256):
        raise ValueError("actual sealed blind arm evidence required")
    terminal = _record(artifacts.terminal_evidence, artifacts.terminal_evidence_sha256)
    ack = terminal.get("actual_server_terminal_ack")
    if (terminal.get("terminal_ack") is not True or terminal.get("recovery_verified") is not True
            or terminal.get("full_logical_session_completed") is not True
            or terminal.get("actual_final_head") != asdict(actual_final.cut)
            or actual_final.cut.logical_tick != 841
            or type(ack) is not dict or ack.get("actual_terminal_acknowledged") is not True
            or ack.get("completed_rounds") != 180
            or ack.get("terminal_served_sha256") != ack.get("expected_terminal_receipt_sha256")
            or terminal.get("terminal_receipt_sha256") != ack.get("terminal_served_sha256")
            or type(ack.get("terminal_served_sha256")) is not str):
        raise ValueError("exact actual blind terminal auth/receipt evidence missing")
    # Qualified helper consumes only the exact PreparedFeeExecution and real
    # own cut tuples. New verified private arm supplies the same typed fee
    # context; no fake known-plan identity or alternate fee provider.
    paid = _verify_live_fee_pages(
        artifacts.database, cast(Any, prepared), actual_entrant_token,
        actual_live_page_groups, actual_final,
    )
    hold = None
    if prepared.arm.is_control:
        # A label or zero result alone cannot pass; independently demonstrate
        # the actual accepted 180 explicit holds, no own actions/fills and
        # exact cash-only carry/settlement on a sealed completed exchange.
        hold = verify_actual_control_hold(prepared, artifacts)
        if (paid["positive_paid_receipts"] != 0 or paid["verified_own_receipts"] != 0
                or paid["actual_entrant_paid_fee_minor"] != 0 or paid["actual_entrant_remainder"] != 0
                or hold.explicit_hold_decisions != 180 or hold.entrant_actions != 0
                or hold.entrant_party_fills != 0 or hold.entrant_paid_fee_minor != 0):
            raise ValueError("actual control live/independent zero-paid proof differs")
    elif (paid["positive_paid_receipts"] <= 0 or paid["verified_own_receipts"] <= 0
          or paid["actual_entrant_paid_fee_minor"] <= 0):
        # Same meaningful actual positive-paid research gate as known host;
        # do not silently treat a noncontrol as a hold control or reroll it.
        raise ValueError("competitor actual positive own paid research settlement missing")
    if _sha(artifacts.database) != artifacts.database_sha256:
        raise ValueError("actual blind terminal replay modified sealed DB")
    return {
        "version": "actual-bound-blind-terminal-fee-gate-v1",
        "execution_commitment": prepared.arm.commitment,
        "actual_paid": paid, "actual_hold_proof": asdict(hold) if hold is not None else None,
        "control_only": prepared.arm.is_control, "terminal_ack": True,
        "ranking_eligible": False, "score_eligible": False,
    }
