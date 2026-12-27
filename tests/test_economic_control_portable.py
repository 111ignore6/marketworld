"""Exercise the portable smoke's evidence gate without claiming native Windows proof."""
from __future__ import annotations

import copy
import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "economic_control_portable",
    Path(__file__).resolve().parents[1] / "tools/test_economic_control_portable.py",
)
assert SPEC and SPEC.loader
smoke = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(smoke)


def evidence():
    report = {
        "status": "completed", "recovery_verified": True,
        "companies": 12, "background_traders": 50, "trade_days": 30,
        "decision_windows": 180, "liquidity_profile": "notional-v1",
        "history_mode": "continuous-v1", "formal_tick_offset": 120,
        "traded_prehistory": {
            "continuous_with_formal_exchange": True, "recovery_verified": True,
        },
        "entrant_accepted": 7, "entrant_fills_on_actions": 5,
        "state_fingerprint": "a" * 64,
        "independent_metrics": {
            "start_tick": 120, "end_tick": 301, "observation_count": 182,
            "total_return": 0.1,
        },
        "terminal_liquidation": {"settled_cash_minor": 100},
        "public_information_http": {
            "published_windows": 300, "published_records": 1000,
            "published_financial_statements": 12,
            "financial_statement_release_sha256": "b" * 64,
        },
        "wall_seconds": 15,
    }
    score = {
        "formal_tick_offset": 120, "database_sha256": "c" * 64, "evaluation_error": None,
        "worker_reported_storage": {"retained_database_bytes": 1000},
        "worker_reported_timing": {
            "transport": "http", "mode": "budgeted", "decision_budget_seconds": 10,
        },
        **{key: copy.deepcopy(report[key]) for key in (
            "state_fingerprint", "independent_metrics", "terminal_liquidation",
        )},
    }
    return report, score


def test_acceptance_evidence_formal_only():
    report, score = evidence()
    result = smoke.verify_result(report, score, "c" * 64, "c" * 64, True)
    assert result["independently_replayed"] and result["formal_observation_count"] == 182
    assert result["entrant_accepted"] == 7


@pytest.mark.parametrize("case", [
    "mutated_db", "prehistory", "score_mismatch", "no_fills", "deadline", "no_statements",
    "not_continuous", "worker_failed",
])
def test_reject_incomplete_or_invalid_acceptance(case):
    report, score = evidence()
    after = "c" * 64
    if case == "mutated_db":
        after = "d" * 64
    elif case == "prehistory":
        report["independent_metrics"]["start_tick"] = 1
        score["independent_metrics"]["start_tick"] = 1
    elif case == "score_mismatch":
        score["independent_metrics"]["total_return"] = 0.2
    elif case == "no_fills":
        report["entrant_fills_on_actions"] = 0
    elif case == "deadline":
        score["worker_reported_timing"]["decision_budget_seconds"] = 30
    elif case == "no_statements":
        report["public_information_http"]["published_financial_statements"] = 0
    elif case == "not_continuous":
        report["traded_prehistory"]["continuous_with_formal_exchange"] = False
    elif case == "worker_failed":
        report["status"] = "failed"
    with pytest.raises(smoke.AcceptanceFailure):
        smoke.verify_result(report, score, "c" * 64, after, True)
