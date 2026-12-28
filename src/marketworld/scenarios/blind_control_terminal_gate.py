"""Actual sealed fee/control terminal gate for the distinct blind arm engine.

Reuses the qualified live-page independent paid trace verifier. Does not
replace transport, full quote/risk replay, external client custody or cohort
qualification. Known-engineering positive-paid gate remains separate; real
blind active no-fill/carry-only outcomes remain observed research outcomes.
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
from marketworld.scenarios.windows import ENTRANT


def classify_verified_blind_active_execution(
    prepared: PreparedBlindArmGenesisV1, paid: dict[str, Any], *,
    actual_live_page_groups: Sequence[tuple[BoundFeeWindowCutV2, ...]],
    independent_risk: dict[str, Any], actual_terminal_settlement: dict[str, Any],
) -> str:
    """Actual independently matched fees/turnover and all own market cuts.

    No-fill is not an engineering success, nor a control, nor a reason to
    discard an otherwise valid blind observation. A real tiny paid trade may
    accrue carry yet pay no whole minor currency unit.
    """
    if type(prepared) is not PreparedBlindArmGenesisV1 or prepared.arm.is_control:
        raise ValueError("active blind execution outcome only")
    original = next(p for p in prepared.fee.genesis().participants if p.participant_id == ENTRANT)
    initial_cash = original.cash_minor
    if any(original.positions.values()) or initial_cash <= 0:
        raise ValueError("exact active research cash-only genesis required")
    final = independent_risk["actual_paid_settlement"]
    rows = independent_risk["rows"]
    fills, positive, fees, carry = (paid[k] for k in (
        "verified_own_receipts", "positive_paid_receipts", "actual_entrant_paid_fee_minor",
        "actual_entrant_remainder",
    ))
    turnover = final["paid_turnover_minor"]
    if (any(type(v) is not int or v < 0 for v in (fills, positive, fees, carry, turnover))
            or positive > fills or not 0 <= carry < 10000
            or (fees, carry) != divmod(turnover * prepared.fee.config.fee_bps, 10000)
            or final["paid_fees_minor"] != fees or final["fee_remainder"] != carry
            or actual_terminal_settlement["paid_fee_minor"] != fees
            or actual_terminal_settlement["fee_remainder"] != carry
            or actual_terminal_settlement["initial_cash_minor"] != initial_cash
            or final["cash_minor"] != actual_terminal_settlement["settled_cash_minor"]
            or final["positions"] != actual_terminal_settlement["positions"]
            or len(rows) != 721 or len(actual_live_page_groups) != 181
            or not all(actual_live_page_groups)):
        raise ValueError("actual blind receipt/turnover/carry and terminal settlement differ")
    if fills == 0:
        if (positive or fees or carry or turnover or (final["cash_minor"] != initial_cash)
                or any(final["positions"].values())
                or any(row["settled_cash_minor"] != initial_cash or row["paid_fees_minor"]
                       or row["paid_turnover_minor"] or row["actual_fee_remainder"]
                       or any(p["held_quantity"] for p in row["positions_and_prints"]) for row in rows)
                or any(page.own_cash_minor != initial_cash or page.own_fee_remainder
                       or page.own_cumulative_paid_fee_minor or page.receipts
                       for pages in actual_live_page_groups for page in pages)
                or (actual_terminal_settlement["fully_flat"]
                    and actual_terminal_settlement["actual_cash_only_pnl_minor"] != 0)
                or (not actual_terminal_settlement["fully_flat"]
                    and actual_terminal_settlement["actual_cash_only_pnl_minor"] is not None)):
            raise ValueError("no-own-fills active actual cash/inventory/turnover/fee/carry invariant differs")
        return "active-no-own-fills"
    if turnover <= 0 or (fees == 0) != (positive == 0):
        raise ValueError("actual active own fills require coherent turnover and paid fees")
    return "active-positive-paid-fee" if fees > 0 else "active-own-fills-zero-paid-fee"


def verify_actual_blind_terminal_fee_gate(
    prepared: PreparedBlindArmGenesisV1, artifacts: ControlArtifacts, *,
    actual_entrant_token: str,
    actual_live_page_groups: Sequence[tuple[BoundFeeWindowCutV2, ...]],
    actual_final: FormalFinal, independent_risk: dict[str, Any],
    actual_terminal_settlement: dict[str, Any],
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
        outcome = "control-explicit-hold"
    else:
        outcome = classify_verified_blind_active_execution(
            prepared, paid, actual_live_page_groups=actual_live_page_groups,
            independent_risk=independent_risk, actual_terminal_settlement=actual_terminal_settlement,
        )
    if _sha(artifacts.database) != artifacts.database_sha256:
        raise ValueError("actual blind terminal replay modified sealed DB")
    return {
        "version": "actual-bound-blind-terminal-fee-gate-v2",
        "execution_commitment": prepared.arm.commitment,
        "actual_paid": paid, "actual_hold_proof": asdict(hold) if hold is not None else None,
        "actual_execution_outcome": outcome,
        "control_only": prepared.arm.is_control, "terminal_ack": True,
        "ranking_eligible": False, "score_eligible": False,
    }
