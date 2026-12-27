"""Source-only reducer structural tests; native process checks are external."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

FILE = Path(__file__).resolve().parent.parent / "tools/unified_native_qualification.py"
SPEC = importlib.util.spec_from_file_location("unified_native_qualification_test_module", FILE)
assert SPEC is not None and SPEC.loader is not None
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

H = "a" * 64
SRC = "a" * 40
TREE = "b" * 40


def fixture_record(profile, inp):
    plan = mod.plan_for(profile)
    proof = {key: H for key in mod.COMMON_FILES | mod.EXTRA_FILES[profile]}
    return {
        "qualification_schema": "unified-research-native-arm-v1",
        "input": inp,
        "profile": profile,
        "plan": plan.identity(),
        "plan_sha256": plan.commitment,
        "world": mod.M["world"],
        "ranking_eligible": False,
        "score_eligible": False,
        "independent_proof_sha256": H,
        "artifact_commitment": proof,
        "native_research_completed": True,
        "negative_checks": {
            key: "rejected"
            for key in (
                "control",
                "matrix",
                "trusted_hash",
                "semantic_manifest",
                "semantic_curve",
                "official_file",
            )
        },
        "marked_period_count": 180,
        "actual_tape": {
            "ledger_and_tape_replayed": True,
            "all_artifact_hashes_unchanged": True,
            "durable_action_count": 1,
            "complete_tape_trade_count": 1,
            "complete_sealed_head_sequence": 1,
            "public_projection_sha256": H,
            "ordered_actions_and_trades_sha256": H,
            "complete_sealed_head_sha256": H,
        },
        "state_fingerprint": H,
        "official_report_present": False,
        "research_report_sha256": H,
        "resource_summary": {
            "wall_seconds": 1.0,
            "window_p95_ms": 1.0,
            "window_p99_ms": 2.0,
            "database_bytes": 1,
            "sampled_peak_rss_bytes": 1,
            "sampled_peak_workspace_bytes": 1,
            "resource_sample_count": 1,
            "formal_counts": {key: 0 for key in mod.RESOURCE_COUNTS},
        },
        "valuation_summary": {
            "marked_return": 0.0,
            "maximum_drawdown": 0.0,
            "full_liquidation_return": None,
            "marked_inventory_executable_fraction": None,
            "fully_executable": False,
        },
    }


@pytest.fixture
def evidence(tmp_path, monkeypatch):
    inp = {
        "source": SRC,
        "tree": TREE,
        "manifest_sha256": H,
        "qualification_tool_sha256": H,
        "loaded_modules": {},
        "entrant_sha256": H,
        "platform": "Windows",
        "machine": "AMD64",
        "pointer_bits": 8 * 8,
        "python": "3.12.10",
    }
    monkeypatch.setattr(mod, "attest", lambda source, tree: inp)
    for profile in mod.PROFILES:
        path = tmp_path / profile
        path.mkdir()
        record = fixture_record(profile, inp)
        (path / "arm.json").write_text(json.dumps(record), encoding="utf8")
        (path / "input.json").write_text(
            json.dumps(
                {key: record[key] for key in ("input", "profile", "plan", "plan_sha256", "world")}
            ),
            encoding="utf8",
        )
    focused = tmp_path / "focused"
    for suite, count in mod.M["focused_suites"].items():
        path = focused / suite
        path.mkdir(parents=True)
        (path / "status.json").write_text(
            json.dumps({"suite": suite, "status": "success", "source": SRC})
        )
        (path / "junit.xml").write_text(
            f'<testsuites><testsuite tests="{count}" errors="0" failures="0" '
            'skipped="0"/></testsuites>'
        )
        (path / "test.log").write_text("passed")
    return tmp_path


def test_complete_exact_five_profiles(evidence):
    out = evidence / "aggregate.json"
    mod.aggregate(SRC, TREE, evidence, out, evidence / "focused")
    assert json.loads(out.read_text())["status"] == "native-engineering-qualified-research-only"


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("ranking_eligible", True, "unqualified"),
        ("marked_period_count", 181, "unqualified"),
        ("artifact_commitment", {}, "artifact commitment"),
        ("negative_checks", {}, "negative evidence"),
        ("official_report_present", True, "unqualified"),
        ("state_fingerprint", "bad", "unqualified"),
    ],
)
def test_malformed_arm_fails(evidence, field, value, reason):
    path = evidence / "stochastic-v2" / "arm.json"
    r = json.loads(path.read_text())
    r[field] = value
    path.write_text(json.dumps(r), encoding="utf8")
    with pytest.raises(ValueError, match=reason):
        mod.aggregate(SRC, TREE, evidence, evidence / "aggregate.json", evidence / "focused")


def test_missing_profile_fails(evidence):
    (evidence / "service-cost-v2" / "arm.json").unlink()
    with pytest.raises(ValueError, match="missing"):
        mod.aggregate(SRC, TREE, evidence, evidence / "aggregate.json", evidence / "focused")


def test_input_identity_resource_and_failure_denials(evidence):
    path = evidence / "service-cost-v2"
    inp = path / "input.json"
    original = inp.read_text()
    changed = json.loads(original)
    changed["plan_sha256"] = "bad"
    inp.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="separate input"):
        mod.aggregate(SRC, TREE, evidence, evidence / "aggregate.json", evidence / "focused")
    inp.write_text(original)
    arm = path / "arm.json"
    original_arm = arm.read_text()
    changed = json.loads(original_arm)
    changed["resource_summary"]["wall_seconds"] = float("nan")
    arm.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="finite"):
        mod.aggregate(SRC, TREE, evidence, evidence / "aggregate.json", evidence / "focused")
    arm.write_text(original_arm)
    changed = json.loads(original_arm)
    changed["valuation_summary"]["full_liquidation_return"] = 0.0
    arm.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="liquidation return"):
        mod.aggregate(SRC, TREE, evidence, evidence / "aggregate.json", evidence / "focused")
    arm.write_text(original_arm)
    (path / "failure.json").write_text("{}")
    with pytest.raises(ValueError, match="failure/partial"):
        mod.aggregate(SRC, TREE, evidence, evidence / "aggregate.json", evidence / "focused")
    (path / "failure.json").unlink()
    (evidence / "focused" / "service-world" / "junit.xml").unlink()
    with pytest.raises(ValueError, match="focused shard raw evidence"):
        mod.aggregate(SRC, TREE, evidence, evidence / "aggregate.json", evidence / "focused")
