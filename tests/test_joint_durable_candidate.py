"""Fail-closed policy labels and reproducible joint-profile admission."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import pytest

from marketworld.evaluation.research_durable import (
    FILES,
    _designated_high_sell_decision,
    _joint_conditions,
    artifact_commitment,
    durable_research,
    joint_reproduced_durable_research,
    reproduced_durable_research,
)
from marketworld.scenarios.economic_world import WorldConfig


@pytest.mark.parametrize("old_combined", [False, True])
@pytest.mark.parametrize("location", ["main", "history", "both"])
def test_old_verifier_rejects_bounded_labels_before_database(tmp_path, old_combined, location):
    for name in FILES:
        (tmp_path / name).write_bytes(b"intentionally not a database")
    world = WorldConfig(42, "normal", firms=20, background_traders=100)
    report = {
        "status": "completed",
        "storage_engine": "v14-lab",
        "history_mode": "continuous-v1",
        "formal_tick_offset": 120,
        "decision_windows": 180,
        "paced": False,
        "world_model": "economic-world-v1",
        "maker_quote_anchor_policy": (
            "reference-on-untraded-v1" if old_combined else "initial-or-last-v1"
        ),
        "background_role_allocation_policy": (
            "seeded-stratified-v1" if old_combined else "cyclic-v1"
        ),
        "traded_prehistory": {},
    }
    if location in ("main", "both"):
        report["willingness_policy"] = "bounded-willingness-v1"
    if location in ("history", "both"):
        report["traded_prehistory"]["willingness_policy"] = "bounded-willingness-v1"
    (tmp_path / "world-config.json").write_text(json.dumps(asdict(world)), encoding="utf8")
    (tmp_path / "report.json").write_text(json.dumps(report), encoding="utf8")
    commitment = artifact_commitment(tmp_path)
    reproduction = tmp_path / "must-not-create"
    with pytest.raises(ValueError, match="supported completed research evidence scope"):
        if old_combined:
            reproduced_durable_research(tmp_path, commitment, reproduction)
        else:
            durable_research(tmp_path, commitment)
    assert not reproduction.exists()
    assert commitment == artifact_commitment(tmp_path)


def test_joint_requires_fresh_output_and_fixed_scope(tmp_path):
    cfg = WorldConfig(42, "normal", firms=20, background_traders=100)
    assert _joint_conditions(cfg, "held-position-v1") == ("notional-v1", 64, "zstd-9")
    with pytest.raises(ValueError, match="fixed study"):
        _joint_conditions(cfg, "designated-high-sell-v1")
    with pytest.raises(ValueError, match="fixed 20/100"):
        _joint_conditions(
            WorldConfig(42, "normal", firms=5, background_traders=5), "held-position-v1"
        )
    with pytest.raises(ValueError, match="fresh reproduction"):
        joint_reproduced_durable_research(
            tmp_path, {}, tmp_path, arm="combined-bounded", profile="held-position-v1"
        )


def test_frozen_probe_fresh_state_and_observed_execution():
    q = {"instrument_id": "F01", "best_ask": [100, 1], "trading_halted": False}
    req = {
        "protocol": "marketworld-economic-window-v1",
        "round": 1,
        "observation": {
            "account": {
                "available_cash_minor": 0,
                "positions": [{"instrument_id": "F01", "available_quantity": 2}],
            },
            "instruments": [
                q,
                *[
                    {"instrument_id": f"F{i:02d}", "best_ask": None, "trading_halted": True}
                    for i in range(2, 21)
                ],
            ],
            "market_revision": 1,
        },
        "world": {"reference_ticks": [["F01", 100]]},
        "execution_updates": {"fills": []},
    }
    a, b = _designated_high_sell_decision(), _designated_high_sell_decision()
    first = json.loads(a(req))
    assert first == json.loads(b(req))
    assert first["actions"] == [
        {
            "kind": "submit",
            "order_id": "h-F01-1",
            "instrument_id": "F01",
            "side": "sell",
            "price_ticks": 1000,
            "quantity": 1,
        }
    ]
    # Separate worlds get independently empty posting state; a repeated call in
    # the same world cannot invent a second owned high sell before a real fill.
    assert json.loads(a(req))["actions"] == []
    req["execution_updates"]["fills"] = [{"order_id": "h-F01-1"}]
    assert json.loads(a(req))["actions"] == first["actions"]


@pytest.mark.parametrize("eol", [b"\n", b"\r\n"])
def test_legacy_text_commitment_only_portable_eol(monkeypatch, eol):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools"))
    from joint_native_qualification import legacy_text_commitment

    canonical = b'{"a": 1}\n{"b": 2}\n'
    raw = canonical.replace(b"\n", eol)
    expected = hashlib.sha256(canonical).hexdigest()
    raw_sha = hashlib.sha256(raw).hexdigest()
    result = legacy_text_commitment(raw, raw_sha, expected)
    assert result == {
        "raw_sha256": raw_sha,
        "canonical_lf_sha256": expected,
        "archived_lf_sha256": expected,
        "eol": "LF" if eol == b"\n" else "CRLF",
        "newline_count": 2,
        "raw_bytes": len(raw),
        "canonical_lf_bytes": len(canonical),
    }


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (b'{"a": 9}\r\n{"b": 2}\r\n', "historical released evidence differs"),
        (b'{"a": 1}\r\n{"b": 2}\n', "mixed line endings or stray CR"),
        (b'{"a": 1}\r\r\n{"b": 2}\r\n', "mixed line endings or stray CR"),
    ],
)
def test_legacy_text_commitment_rejects_recommitted_changes(monkeypatch, raw, message):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools"))
    from joint_native_qualification import legacy_text_commitment
    from maker_role_factorial_ci import InvalidEvidence

    expected = hashlib.sha256(b'{"a": 1}\n{"b": 2}\n').hexdigest()
    with pytest.raises(InvalidEvidence, match=message):
        legacy_text_commitment(raw, hashlib.sha256(raw).hexdigest(), expected)
    with pytest.raises(InvalidEvidence, match="raw evidence commitment differs"):
        legacy_text_commitment(raw, "0" * 64, expected)
