"""Synthetic harness fixtures only: never count these as native research cells."""

import copy
import json
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

import stochastic_joint_research_aggregate as agg  # noqa: E402
import stochastic_joint_research_validation as val  # noqa: E402

SOURCE = "a" * 40


@pytest.fixture
def cells(tmp_path):
    ref = val.read_json(TOOLS / "stochastic_joint_reference.json")
    modules = val.source_hashes(verify_committed=False)
    for i, old in enumerate(ref["results"]):
        inp = {
            "scene": old["scene"],
            "model": old["model"],
            "seed": old["seed"],
            "source": SOURCE,
            "platform": "Windows",
            "machine": "AMD64",
            "pointer_bits": 64,
            "firms": 20,
            "background_traders": 100,
            "history_days": 120,
            "formal_windows": 180,
            "joint_version": agg.JOINT_VERSION,
            "schedule_commitment": old["schedule_commitment"],
        }
        evidence_keys = set(val.EVIDENCE_FILES)
        if old["model"] == "economic-network-accounting-v2":
            evidence_keys.add("private-network-ledger.jsonl")
        row = {
            "input": inp,
            "status": "research-completed",
            "recovery_verified": True,
            "offline_read_only_replay_verified": True,
            "joint_manifest_verified": True,
            "no_official_report": True,
            "matrix_admission_rejected": True,
            "public_prefix_verified": True,
            "observations": {
                "seen": 180,
                "hidden_keys": 0,
                "actions": old["entrant_actions"],
                "news": old["news"],
                "world_projection_sha256": old["world_projection_sha256"],
            },
            "joint_manifest": {
                "joint_version": agg.JOINT_VERSION,
                "market_policy_settings": {
                    "maker_quote_anchor_policy": agg.JOINT_ANCHOR,
                    "background_role_allocation_policy": agg.JOINT_ROLES,
                },
                "market_genesis_manifest_sha256": "b" * 64,
                "schedule": old["schedule_commitment"],
                "source_module_sha256": modules,
            },
            "eligibility": old["eligibility"],
            "durable_actions": old["durable_actions"],
            "database_bytes": old["database_bytes"],
            "sampled_peak_rss_bytes": 1_000_000,
            "sampled_peak_workspace_bytes": 100_000_000,
            "wall_seconds": 30.0,
            "state_fingerprint": "c" * 64,
            "evidence_sha256": {name: "d" * 64 for name in evidence_keys},
        }
        d = tmp_path / str(i)
        d.mkdir()
        (d / "input.json").write_text(json.dumps(inp), encoding="utf-8")
        (d / "result.json").write_text(json.dumps(row), encoding="utf-8")
    return tmp_path, ref, modules


def write_cell(directory, row):
    (directory / "result.json").write_text(json.dumps(row), encoding="utf-8")
    (directory / "input.json").write_text(json.dumps(row["input"]), encoding="utf-8")


def test_valid_complete_harness_fixture(cells):
    root, ref, modules = cells
    result = agg.aggregate(root, SOURCE, ref, modules)
    assert result["cells"] == 4 and result["observations"] == 720


def test_duplicate_and_missing_cells(cells):
    root, ref, modules = cells
    row = val.read_json(root / "0" / "result.json")
    extra = root / "duplicate"
    extra.mkdir()
    write_cell(extra, row)
    with pytest.raises(ValueError, match="duplicate"):
        agg.aggregate(root, SOURCE, ref, modules)
    (extra / "result.json").unlink()
    (root / "0" / "result.json").unlink()
    with pytest.raises(ValueError, match="missing"):
        agg.aggregate(root, SOURCE, ref, modules)


@pytest.mark.parametrize(
    "mutation,match",
    [
        ("forged-source", "source or platform"),
        ("forged-module", "module hashes differ"),
        ("wrong-module-key", "module hashes differ"),
        ("forged-input", "separate input"),
        ("bad-digest", "invalid retained evidence"),
        ("negative-db", "invalid counter"),
        ("infinite-wall", "nonfinite JSON constant"),
        ("wrong-machine", "native Windows x64"),
        ("zero-rss", "invalid counter"),
        ("bool-actions", "invalid counter"),
    ],
)
def test_rejects_forged_cell(cells, mutation, match):
    root, ref, modules = cells
    directory = root / "0"
    row = val.read_json(directory / "result.json")
    if mutation == "forged-input":
        inp = copy.deepcopy(row["input"])
        inp["seed"] = "wrong"
        (directory / "input.json").write_text(json.dumps(inp), encoding="utf-8")
    else:
        if mutation == "forged-source":
            row["input"]["source"] = "e" * 40
        elif mutation == "forged-module":
            row["joint_manifest"]["source_module_sha256"]["economic_trial.py"] = "e" * 64
        elif mutation == "wrong-module-key":
            hashes = row["joint_manifest"]["source_module_sha256"]
            hashes["fake.py"] = hashes.pop("economic_trial.py")
        elif mutation == "bad-digest":
            row["evidence_sha256"]["market.sqlite3"] = "no"
        elif mutation == "negative-db":
            row["database_bytes"] = -1
        elif mutation == "infinite-wall":
            row["wall_seconds"] = float("inf")
        elif mutation == "wrong-machine":
            row["input"]["machine"] = "x86"
        elif mutation == "zero-rss":
            row["sampled_peak_rss_bytes"] = 0
        elif mutation == "bool-actions":
            row["durable_actions"] = True
        write_cell(directory, row)
    with pytest.raises(ValueError, match=match):
        agg.aggregate(root, SOURCE, ref, modules)


def test_native_checkout_gate_rejects_wrong_sha_machine_and_os(monkeypatch):
    monkeypatch.setattr(val.subprocess, "check_output", lambda *a, **k: SOURCE + "\n")
    monkeypatch.setattr(val.platform, "system", lambda: "Windows")
    monkeypatch.setattr(val.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(val.struct, "calcsize", lambda _: 8)
    assert val.verify_native_checkout(SOURCE)["pointer_bits"] == 64
    with pytest.raises(ValueError, match="HEAD differs"):
        val.verify_native_checkout("b" * 40)
    monkeypatch.setattr(val.platform, "system", lambda: "Linux")
    with pytest.raises(ValueError, match="native Windows x64"):
        val.verify_native_checkout(SOURCE)
    monkeypatch.setattr(val.platform, "system", lambda: "Windows")
    monkeypatch.setattr(val.platform, "machine", lambda: "x86")
    with pytest.raises(ValueError, match="native Windows x64"):
        val.verify_native_checkout(SOURCE)


def test_forged_module_hashes_even_if_consistent_across_all_cells(cells):
    root, ref, modules = cells
    for cell in root.iterdir():
        row = val.read_json(cell / "result.json")
        row["joint_manifest"]["source_module_sha256"]["research_joint.py"] = "f" * 64
        write_cell(cell, row)
    with pytest.raises(ValueError, match="module hashes differ from exact checkout"):
        agg.aggregate(root, SOURCE, ref, modules)


def test_checkout_raw_blob_mismatch_is_rejected(monkeypatch):
    monkeypatch.setattr(val.subprocess, "check_output", lambda *a, **k: b"forged blob")
    with pytest.raises(ValueError, match="checkout source bytes differ from committed blob"):
        val.source_hashes()
