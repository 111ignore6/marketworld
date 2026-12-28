"""Precommit and public board conformance before actual paired exam qualification."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from marketworld.scenarios.exam_launch import (
    BUDGET,
    ENDPOINT,
    VERSION,
    canonical,
    digest,
    host_source_files,
    validate_launch,
)
from marketworld.scenarios.exam_stimulus import load_exam_plan
from marketworld.scenarios.live_physical_operator import LiveOperatorChannel
from marketworld.scenarios.product_client import call
from marketworld.scenarios.product_research import ProductBridge

ROOT = Path(__file__).resolve().parents[1]
PLAN_SHA = "2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
BOARD_SHA = "9741fa13c47a1892763850d318c9aa1de31cb16905ca526c8b80ea284093f1df"


def fixture():
    p = load_exam_plan(ROOT / "tools/exam_stimulus_known_demo.json", PLAN_SHA)
    # Test-only placeholder commit/tree, real installed module hash. Actual two
    # entrant launches will bind the published host source outside its own hash.
    launch = {
        "schema": VERSION,
        "host_source_commit": "a" * 40,
        "host_source_tree": "b" * 40,
        "host_source_sha256": digest(host_source_files()),
        "plan_sha256": p.commitment,
        "plan_edition_sha256": p.edition_sha256,
        "script_sha256": p.script_sha256,
        "seed_commitment": p.seed_commitment,
        "endpoint": ENDPOINT,
        "budget": BUDGET,
        "entrants": [
            {"solver_id": "first", "artifact_sha256": "c" * 64, "invocation_sha256": "d" * 64},
            {"solver_id": "second", "artifact_sha256": "e" * 64, "invocation_sha256": "f" * 64},
        ],
        "ranking_eligible": False,
        "score_eligible": False,
    }
    return p, launch


def test_exact_launch_edition_rejects_tampering():
    p, e = fixture()
    raw = canonical(e) + b"\n"
    sha = hashlib.sha256(raw).hexdigest()
    assert validate_launch(raw, sha, p) == e
    for altered in (
        {**e, "host_source_sha256": "0" * 64},
        {**e, "ranking_eligible": True},
        {**e, "budget": {**BUDGET, "decision_ms": 30001}},
        {**e, "entrants": [e["entrants"][0], e["entrants"][0]]},
    ):
        b = canonical(altered) + b"\n"
        with pytest.raises(ValueError):
            validate_launch(b, hashlib.sha256(b).hexdigest(), p)
    with pytest.raises(ValueError):
        validate_launch(raw + b"\n", sha, p)


def test_scripted_mode_actual_http_scope_and_precommit(tmp_path):
    p, e = fixture()
    private = tmp_path / "private"
    private.mkdir()
    channel = LiveOperatorChannel(private, b"a" * 32)
    run = tmp_path / "run"
    run.mkdir()
    with ProductBridge(run, "scripted-exam-demo", 30, channel, p, e["entrants"][0], e) as b:
        b.initialize_exam()
        assert (run / "private-exam-manifest.json").read_bytes() == p.canonical_bytes()
        assert b.journal_count == 1
        c, contract = call(b.url, "/contract")
        assert c == 200 and contract["version"] == ENDPOINT
        ec = contract["exam_commitment"]
        assert (
            ec["plan_sha256"] == PLAN_SHA and ec["launch_edition_sha256"] == b.launch_edition_sha256
        )
        assert set(ec) == {
            "version",
            "mode",
            "profile",
            "plan_sha256",
            "seed_commitment",
            "ranking_eligible",
            "launch_edition_sha256",
        }
        assert "seed" not in ec and "events" not in ec and "fact_grant" not in ec
        assert call(b.url, "/operator/events", b.operator_token, {"test": "only"})[0] == 403
        assert call(b.url, "/operator/physical", b.operator_token, {"test": "only"})[0] == 403
        assert call(b.url, "/ready", b.token, post=True)[0] == 400
        assert call(b.url, "/ready", b.token, ready=True)[0] == 200
        assert call(b.url, "/v1/research/leaderboards")[1]["boards"] == []
    with pytest.raises(ValueError):
        ProductBridge(run, "scripted-exam-demo", 30, channel, p, e["entrants"][0], None)


def test_actual_readonly_board_query_and_hash_tamper(tmp_path):
    raw = (ROOT / "docs/research/exam-cohort-demo-linux-board.json").read_bytes()
    file = tmp_path / "public.json"
    file.write_bytes(raw)
    with ProductBridge(
        tmp_path / "trial", "simulator", publications={"known-demo": (file, BOARD_SHA)}
    ) as b:
        assert call(b.url, "/v1/research/leaderboards")[1]["boards"] == ["known-demo"]
        c, board = call(b.url, "/v1/research/leaderboards/known-demo")
        assert c == 200 and board["public_board"]["ranking_eligible"] is False
        assert call(b.url, "/v1/research/leaderboards/not-allowed")[0] == 404
        file.write_bytes(raw + b"\n")
        assert call(b.url, "/v1/research/leaderboards/known-demo")[0] == 409
