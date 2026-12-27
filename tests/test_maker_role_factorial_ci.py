"""Synthetic verifier fixtures only. They never represent measured market results."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tools/maker_role_factorial_ci.py"
spec = importlib.util.spec_from_file_location("factorial_ci", SCRIPT)
assert spec and spec.loader
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)

SOURCE = "a" * 40
HASH = "b" * 64


def sample(scene="normal", seed=42, arm="legacy"):
    provenance = ci.file_provenance(SOURCE)
    inp = {
        **provenance,
        "scene": scene,
        "seed": seed,
        "arm": arm,
        "world": ci.EXPECTED_WORLD,
        "policy": "untraded-gap-probe",
        "policy_provenance": ci.POLICIES[arm],
        # This is a validator test input, not a real native run.
        "native_platform": "Windows",
        "architecture": "AMD64",
        "python_version": "3.12.9",
    }
    result = {
        **provenance,
        "scene": scene,
        "seed": seed,
        "arm": arm,
        "policy_provenance": ci.POLICIES[arm],
        "status": "completed_verified",
        "subprocess_exit_code": 0,
        "exogenous_observation_sha256": HASH,
        "report_sha256": HASH,
        "durable_database_sha256": HASH,
        "first": {"history_bars": 2400, "never_traded_prehistory_symbols": []},
        "initial_eligible_symbols": [],
        "probe_attempts": 0,
        "actual_complete_round_trips": 0,
        "positive_round_trips": 0,
        "next_window_sells": 0,
        "net_completed_round_trip_minor": 0,
        "gross_buy_completed_minor": 0,
        "net_completed_round_trip_return": None,
        "filled_unclosed_symbols": [],
        "observed_entrant_fill_count": 0,
        "probe_details": [],
        "durable_audit": {
            "database_sha256_before": HASH,
            "database_sha256_after": HASH,
            "hash_chain_verified": True,
            "durable_action_count": 45,
            "durable_trade_count": 3,
            "background_only_trade_count": 3,
            "entrant_action_count": 0,
            "entrant_accepted_count": 0,
            "entrant_fill_count": 0,
            "entrant_fills": [],
        },
        "full_report_fields": {
            "recovery_verified": True,
            "evaluation_error": None,
            "decision_windows": 180,
            "instrument_windows": 3600,
            "two_sided_instrument_windows": 3598,
            "public_projection_sha256": HASH,
            "state_fingerprint": HASH,
            "entrant_actions": 0,
            "entrant_accepted": 0,
            "entrant_fills_on_actions": 0,
            "background_submitted": 20,
            "background_cancelled": 15,
            "background_fills_on_actions": 2,
            "independent_metrics": {
                "start_tick": 120,
                "end_tick": 301,
                "observation_count": 182,
            },
            "wall_seconds": 12.0,
            "window_p95_ms": 12.0,
            "window_p99_ms": 20.0,
            "database_bytes": 80000,
            "storage_profile": {
                "durable_submit_cancel_actions": 45,
                "sampled_peak_workspace_bytes": 100000,
                "sampled_peak_rss_bytes": 500000,
            },
            "traded_prehistory": {
                **ci.POLICIES[arm],
                "mode": "continuous-v1",
                "recovery_verified": True,
                "continuous_with_formal_exchange": True,
                "history_days": 120,
                "formal_tick_offset": 120,
                "public_bars_sha256": HASH,
                "boundary_state_fingerprint": HASH,
                "actions": 10,
                "trade_count": 1,
            },
        },
        "phase_resources": {
            phase: {"cpu_seconds": 2.0, "wall_seconds": 3.0}
            for phase in (
                "continuous_traded_prehistory",
                "matching_and_decisions",
                "seal_and_independent_replay",
            )
        },
    }
    return inp, result


def write(root, inp, result):
    ci.save(root / "input.json", inp)
    ci.save(root / "result.json", result)


def fill_case():
    inp, r = sample()
    buy = {
        "side": "buy",
        "order_id": "probe-buy",
        "symbol": "F01",
        "price": 1928,
        "quantity": 1,
        "tick": 121,
        "trade_id": "F01-0",
    }
    sell = {
        **buy,
        "side": "sell",
        "order_id": "probe-sell",
        "price": 2011,
        "tick": 122,
        "trade_id": "F01-1",
    }
    r["durable_audit"].update(
        entrant_fill_count=2,
        entrant_fills=[buy, sell],
        entrant_action_count=2,
        entrant_accepted_count=2,
        durable_trade_count=5,
        durable_action_count=47,
    )
    f = r["full_report_fields"]
    f.update(entrant_actions=2, entrant_accepted=2, entrant_fills_on_actions=2)
    f["storage_profile"]["durable_submit_cancel_actions"] = 47
    actual = {
        "buy_qty": 1,
        "sell_qty": 1,
        "buy_notional": 1928,
        "sell_notional": 2011,
        "fees": 1,
        "buy_fills": [buy],
        "sell_fills": [sell],
    }
    r.update(
        probe_attempts=1,
        actual_complete_round_trips=1,
        positive_round_trips=1,
        next_window_sells=1,
        net_completed_round_trip_minor=82,
        gross_buy_completed_minor=1928,
        net_completed_round_trip_return=82 / 1928,
        observed_entrant_fill_count=2,
        probe_details=[
            {
                "symbol": "F01",
                "entry_round": 1,
                "entry": {
                    "symbol": "F01",
                    "last_trade_tick": None,
                    "halted": False,
                    "bid": [1924, 20],
                    "ask": [1928, 20],
                    "ask_discount_bps": 548,
                },
                "actual": actual,
                "complete_round_trip": True,
                "net_minor": 82,
                "next_window_sell_fill": True,
            },
        ],
    )
    return inp, r


def test_real_fill_arithmetic_verifier_contract():
    inp, r = fill_case()
    assert ci.verify_completed(r, inp, SOURCE)["net_completed_minor"] == 82
    r["probe_details"][0]["actual"]["fees"] = 0
    with pytest.raises(ci.InvalidEvidence, match="actual fee differs"):
        ci.verify_completed(r, inp, SOURCE)


def test_native_and_source_policy_gate():
    inp, r = sample()
    assert ci.verify_completed(r, inp, SOURCE)["completed_round_trips"] == 0
    inp["native_platform"] = "Linux"
    with pytest.raises(ci.InvalidEvidence, match="non-native Windows"):
        ci.verify_completed(r, inp, SOURCE)
    inp["native_platform"] = "Windows"
    r["policy_provenance"] = ci.POLICIES["combined"]
    with pytest.raises(ci.InvalidEvidence, match="policy/input mismatch"):
        ci.verify_completed(r, inp, SOURCE)


def test_exact_full_factorial_only_aggregates_all_60(tmp_path):
    for scene in ci.SCENES:
        for seed in ci.SEEDS:
            for arm in ci.ARMS:
                inp, r = sample(scene, seed, arm)
                write(tmp_path / f"{scene}-{seed}-{arm}", inp, r)
    summary = ci.aggregate(tmp_path, SOURCE)
    assert summary["status"] == "complete_verified"
    assert summary["counts"] == {
        "completed_verified": 60,
        "failed": 0,
        "invalid": 0,
        "missing": 0,
    }
    assert summary["paired_verified_cells"] == 15
    assert (
        summary["paired_effect_summary"]["completed_round_trips"]["interaction"]["mean"]
        == 0
    )
    # A single missing arm must block pooled efficacy.
    (tmp_path / "normal-42-legacy/result.json").unlink()
    partial = ci.aggregate(tmp_path, SOURCE)
    assert (
        partial["counts"]["missing"] == 1
        and partial["status"] == "incomplete_or_invalid"
    )
    assert "paired_effect_summary" not in partial


def test_duplicate_invalid_failed_and_projection_mismatch_retained(tmp_path):
    for arm in ci.ARMS:
        inp, r = sample(arm=arm)
        if arm == "combined":
            r["exogenous_observation_sha256"] = "c" * 64
        write(tmp_path / arm, inp, r)
    result = ci.aggregate(tmp_path, SOURCE)
    assert result["cells"][0]["status"] == "projection_mismatch"
    inp, r = sample()
    write(tmp_path / "duplicate", inp, r)
    inp, r = sample(scene="speculation")
    r["status"] = "failed"
    write(tmp_path / "failed", inp, r)
    # Corrupt identity type must record invalid artifact, not crash aggregation.
    inp, r = sample()
    inp["seed"] = []
    write(tmp_path / "malformed", inp, r)
    result = ci.aggregate(tmp_path, SOURCE)
    assert result["counts"]["failed"] == 1 and result["counts"]["invalid"] == 1
    assert len(result["invalid_artifacts"]) == 2
    assert result["status"] == "incomplete_or_invalid"
    assert "paired_effect_summary" not in result


def test_factorial_effect_sign_and_private_sanitization():
    values = dict(zip(ci.ARMS, ({"x": 8}, {"x": 1}, {"x": 3}, {"x": 0}), strict=True))
    effect = ci.effect_row(values)["x"]
    assert effect["anchor_when_cyclic"] == -7 and effect["anchor_when_stratified"] == -3
    assert effect["anchor_main_effect"] == -5 and effect["role_main_effect"] == -3
    assert effect["interaction"] == 4
    assert ci.sanitize(
        {
            "account": {"cash": 3},
            "nested": {"participant_id": "x", "actual": {"buy_qty": 1}},
        }
    ) == {"nested": {"actual": {"buy_qty": 1}}}
