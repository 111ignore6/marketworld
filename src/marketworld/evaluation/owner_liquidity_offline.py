"""Opt-in offline replay driver for a separately identified owner-local evaluator.

No launch, no trading, no source-lock bypass in the original product. The
owner-package bridge authenticates the original primary result before use.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.evaluation.intraday_bound_quote_risk_v2 import (
    BoundQuoteRiskPolicyV2, replay_fee_bound_quote_risk_v2,
)
from marketworld.evaluation.standardized_book_liquidity_research import (
    LiquidityDiagnostic, LiquidityPolicy,
)
from marketworld.storage.fee_execution_init import PreparedFeeExecution


def file_sha(path: Path) -> str:
    with path.open("rb") as stream:
        return sha256_file(stream)


def sha256_file(stream: Any) -> str:
    h = sha256()
    for block in iter(lambda: stream.read(1 << 20), b""):
        h.update(block)
    return h.hexdigest()


def evaluate_diagnostic(
    database: Path, context: PreparedFeeExecution, entrant: str,
    risk_policy: BoundQuoteRiskPolicyV2, liquidity_policy: LiquidityPolicy, *,
    expected_liquidity_policy_sha256: str, expected_risk_policy_sha256: str,
    expected_risk_execution_sha256: str, expected_db_sha256: str,
    expected_head_sequence: int, expected_head_sha256: str,
    expected_state_fingerprint: str, expected_risk_rows_sha256: str,
) -> dict[str, Any]:
    """Re-run the same immutable verifier; publish only separate aggregates.

    Every observed closed cut is independently reconciled; the existing
    accounting/risk outputs must still match the retained primary identity.
    """
    if (
        liquidity_policy.start_tick != risk_policy.formal_start_tick
        or liquidity_policy.end_tick != risk_policy.end
        or liquidity_policy.stride != 1
        or liquidity_policy.maximum_quote_age_ticks != risk_policy.maximum_quote_age_ticks
        or file_sha(database) != expected_db_sha256
    ):
        raise ValueError("original sealed DB or complete diagnostic grid differs")
    observer = LiquidityDiagnostic(
        context.config, entrant, liquidity_policy,
        expected_policy_sha256=expected_liquidity_policy_sha256,
    )
    old = replay_fee_bound_quote_risk_v2(
        database, context, entrant, risk_policy,
        expected_risk_policy_sha256=expected_risk_policy_sha256,
        expected_risk_execution_sha256=expected_risk_execution_sha256,
        liquidity_diagnostic=observer,
    )
    trace = old["fee_trace_identity"]
    result = observer.result()
    if (
        old["state_fingerprint"] != expected_state_fingerprint
        or old["rows_sha256"] != expected_risk_rows_sha256
        or trace["verified_head_sequence"] != expected_head_sequence
        or trace["verified_head_sha256"] != expected_head_sha256
        or result["verified_trace_identity"] != trace
        or old["coverage"]["expected_market_points"] != risk_policy.market_windows + 1
        or result["symbol_cells"] !=
            (risk_policy.market_windows + 1) * len(context.config.instruments)
        or result["ranking_eligible"] is not False or result["score_eligible"] is not False
        or file_sha(database) != expected_db_sha256
    ):
        raise ValueError("original independent replay or diagnostic grid differs")
    return {
        **result, "original_db_sha256": expected_db_sha256,
        "original_risk_rows_sha256": expected_risk_rows_sha256,
        "original_risk_execution_sha256": expected_risk_execution_sha256,
        "original_state_fingerprint": expected_state_fingerprint,
        "original_verified_head_sequence": expected_head_sequence,
        "original_verified_head_sha256": expected_head_sha256,
        "original_db_unchanged": True,
    }
