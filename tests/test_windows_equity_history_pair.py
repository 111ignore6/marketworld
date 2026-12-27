"""Test the diagnostic's parity boundary; synthetic fixtures are not native evidence."""
from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "windows_equity_history_pair",
    Path(__file__).resolve().parents[1] / "tools/windows_equity_history_pair.py",
)
assert SPEC and SPEC.loader
pair = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = pair
SPEC.loader.exec_module(pair)


def test_business_event_excludes_only_storage_chain_fields():
    row = {
        "tick": 1, "event_type": "submit_order", "participant_id": "agent",
        "action_id": "x", "request_hash": "a", "payload": {"quantity": 1},
        "accepted": True, "response": {"executed": 1}, "trades": [{"price": 100}],
        "sequence": 13, "previous_hash": b"a", "event_hash": b"b", "hash_version": 2,
    }
    moved = {**row, "sequence": 14, "previous_hash": b"c", "event_hash": b"d"}
    assert pair.domain_event(row) == pair.domain_event(moved)
    assert pair.domain_event(row) != pair.domain_event({**row, "accepted": False})
    assert pair.domain_event(row) != pair.domain_event({**row, "trades": []})
    assert pair.domain_event(row) != pair.domain_event({**row, "payload": {"quantity": 2}})
    assert pair.domain_event({"event_type": "checkpoint_created"}) is None
    with pytest.raises(ValueError):
        pair.domain_event({**row, "unexpected": 1})


def _arm(head):
    return {
        "counts": {"submitted": 100},
        "live_state_fingerprint": "state",
        "sealed_oracle": {
            "counts": {"actions": 100, "accepted": 99, "fills": 33},
            "domain_evidence_sha256": "same",
            "state_fingerprint": "state",
            "equity_samples": 1001 * 60,
            "checkpoint_markers": [{"sequence": 10, "tick": 0}, {"sequence": 20, "tick": 2}],
            "chain_independently_verified": True,
            "head_hash": head,
        },
        "genesis_copy_replay": {"verified": True, "state_fingerprint": "state"},
    }


def test_exact_semantic_parity_not_raw_checkpoint_hash():
    a, b = _arm("legacy"), _arm("new")
    assert all(pair.compare(a, b).values())
    changed = copy.deepcopy(b)
    changed["sealed_oracle"]["domain_evidence_sha256"] = "changed"
    assert not pair.compare(a, changed)["domain_evidence"]
    b["sealed_oracle"]["head_hash"] = "legacy"
    assert not pair.compare(a, b)["separate_verified_chains"]


def test_failed_first_arm_still_executes_second(monkeypatch, tmp_path):
    calls = []

    def fake_launch(command, **_):
        arm = command[command.index("--arm") + 1]
        calls.append(arm)
        path = Path(command[command.index("--output") + 1])
        status = "failed" if arm == "reference" else "bounded_prefix_verified"
        path.write_text(json.dumps({
            "status": status, "completed_windows": 2 if arm == "reference" else 6,
        }), encoding="utf-8")
        return subprocess.CompletedProcess(command, 1 if arm == "reference" else 0)

    out = tmp_path / "public"
    monkeypatch.setattr(pair.subprocess, "run", fake_launch)
    monkeypatch.setattr(sys, "argv", ["pair", "--local-smoke", "--output", str(out)])
    assert pair.main() == 1
    assert calls == ["reference", "equity-history"]
    report = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert report["status"] == "bounded_arm_failed"
    assert "strict_parity" not in report
    assert report["arms"]["equity-history"]["completed_windows"] == 6
