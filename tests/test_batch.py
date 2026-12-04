"""Cross-platform subprocess deadlines and independent batch contracts."""

import json
import sys
from hashlib import sha256
from pathlib import Path

import pytest
from pydantic import ValidationError

from marketworld.scenarios.batch import BatchPlan, run_batch
from marketworld.scenarios.batch_state import canonical
from marketworld.scenarios.process_decider import (
    DecisionProcessError,
    DecisionTimeout,
    ProcessDecider,
)

PACK = Path(__file__).resolve().parents[1] / "scenarios/reference-liquidity-halt-v1.json"
HOLD = """
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    print(json.dumps({
        "protocol": request["protocol"],
        "round": request["round"],
        "observed_revision": request["observation"]["market_revision"],
        "actions": [],
    }), flush=True)
"""
BUY = HOLD.replace('"actions": [],', '''
        "actions": [{
            "kind": "submit", "order_id": "first-buy",
            "instrument_id": "ACME", "side": "buy",
            "price_ticks": request["observation"]["instruments"][0]["best_ask"][0],
            "quantity": 1,
        }] if request["round"] == 1 else [],
''')


def _command(script: str) -> list[str]:
    return [sys.executable, "-u", "-c", script]


def test_process_transport_persistent_and_deadline(tmp_path: Path) -> None:
    with ProcessDecider(_command(
        "import sys; [print(line.strip(), flush=True) for line in sys.stdin]"
    ), tmp_path, 5.0) as agent:
        assert json.loads(agent({"x": 1})) == {"x": 1}
        assert json.loads(agent({"x": 2})) == {"x": 2}
    with ProcessDecider(_command(
        "import time; time.sleep(10)"
    ), tmp_path, 0.1) as agent:
        with pytest.raises(DecisionTimeout):
            agent({"round": 1})
        with pytest.raises(DecisionProcessError, match="closed"):
            agent({"round": 2})


@pytest.mark.parametrize("script", [
    "print('x' * 70000, flush=True)",
    "import sys; sys.stdout.buffer.write(b'\\xff\\n'); sys.stdout.flush()",
    "pass",
])
def test_process_transport_rejects_invalid_output(tmp_path: Path, script: str) -> None:
    with ProcessDecider(_command(script), tmp_path, 5.0) as agent:
        with pytest.raises(DecisionProcessError):
            agent({"round": 1})


def _plan(tmp_path: Path, entrants: list[dict], seeds: list[int]) -> BatchPlan:
    scenario = json.loads(PACK.read_text(encoding="utf-8"))
    scenario["duration_ticks"] = 4
    scenario["events"] = []
    (tmp_path / "scenario.json").write_text(json.dumps(scenario), encoding="utf-8")
    return BatchPlan.model_validate_json(json.dumps({
        "schema_version": 1,
        "cases": [{"case_id": "test", "manifest": "scenario.json", "seeds": seeds}],
        "entrants": entrants,
    }))


def test_independent_batch_same_seeds_and_no_composite(tmp_path: Path) -> None:
    plan = _plan(tmp_path, [
        {"entrant_id": "hold", "command": _command(HOLD), "timeout_seconds": 5.0},
        {"entrant_id": "buy", "command": _command(BUY), "timeout_seconds": 5.0},
    ], [11, 12])
    result = run_batch(plan, tmp_path, tmp_path / "batch")
    assert result["trial_count"] == 4
    assert result["scored_trials"] == 4
    assert result["failed_trials"] == result["timeout_trials"] == 0
    for seed in (11, 12):
        rows = [row for row in result["trials"] if row["seed"] == seed]
        assert len(rows) == 2
        assert rows[0]["manifest_sha256"] == rows[1]["manifest_sha256"]
        assert all(row["recovery_verified"] is True for row in rows)
        assert rows[0]["entrant_actions"] == 0
        assert rows[1]["entrant_actions"] == 1
    for summary in result["summaries"]:
        assert summary["scored_trials"] == 2
        assert summary["failed_trials"] == 0
        assert all(metric["n"] == 2 for metric in summary["metrics"].values())
        assert "score" not in summary
        assert "rank" not in summary
    lines = (tmp_path / "batch" / "trials.jsonl").read_text().splitlines()
    assert [json.loads(line) for line in lines] == result["trials"]
    with pytest.raises(FileExistsError):
        run_batch(plan, tmp_path, tmp_path / "batch")


def test_batch_child_receives_only_allowlisted_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MARKETWORLD_OPERATOR_TOKEN", "operator-secret-test")
    monkeypatch.setenv("MARKETWORLD_DATABASE_PATH", "operator-db-test")
    monkeypatch.setenv("OPENAI_API_KEY", "entrant-secret-test")
    script = """
import json, os, sys
if os.environ.get("OPENAI_API_KEY") != "entrant-secret-test":
    sys.exit(19)
if "MARKETWORLD_OPERATOR_TOKEN" in os.environ:
    sys.exit(20)
if "MARKETWORLD_DATABASE_PATH" in os.environ:
    sys.exit(21)
for line in sys.stdin:
    request = json.loads(line)
    print(json.dumps({
        "protocol": request["protocol"],
        "round": request["round"],
        "observed_revision": request["observation"]["market_revision"],
        "actions": [],
    }), flush=True)
"""
    plan = _plan(tmp_path, [{
        "entrant_id": "isolated-env",
        "command": _command(script),
        "timeout_seconds": 5.0,
        "environment_allowlist": ["OPENAI_API_KEY"],
        "environment_revision": "v1",
    }], [1])
    result = run_batch(plan, tmp_path, tmp_path / "batch")

    assert result["scored_trials"] == 1
    report_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (tmp_path / "batch").rglob("*.json")
    )
    assert "operator-secret-test" not in report_text
    assert "operator-db-test" not in report_text
    assert "entrant-secret-test" not in report_text


def test_batch_environment_allowlist_rejects_operator_secrets(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="reserved"):
        _plan(tmp_path, [{
            "entrant_id": "invalid-env",
            "command": _command(HOLD),
            "timeout_seconds": 5.0,
            "environment_allowlist": ["MARKETWORLD_OPERATOR_TOKEN"],
            "environment_revision": "v1",
        }], [1])
    with pytest.raises(ValidationError, match="reserved"):
        _plan(tmp_path, [{
            "entrant_id": "invalid-encoding-env",
            "command": _command(HOLD),
            "timeout_seconds": 5.0,
            "environment_allowlist": ["PYTHONIOENCODING"],
            "environment_revision": "v1",
        }], [1])


def test_empty_environment_allowlist_preserves_legacy_resume_fingerprint(
    tmp_path: Path,
) -> None:
    plan = _plan(tmp_path, [{
        "entrant_id": "hold", "command": _command(HOLD), "timeout_seconds": 5.0,
    }], [1])
    root = tmp_path / "batch"
    run_batch(plan, tmp_path, root)
    identity = json.loads((root / "batch-identity.json").read_text(encoding="utf-8"))
    legacy_plan = plan.model_dump(mode="json")
    for entrant in legacy_plan["entrants"]:
        entrant.pop("environment_allowlist", None)
        entrant.pop("environment_revision", None)
    expected = sha256(canonical({
        "plan": legacy_plan,
        "trials": identity["trials"],
    }).encode("utf-8")).hexdigest()
    assert identity["plan_fingerprint"] == expected


def test_batch_retains_failures_without_fake_scores(tmp_path: Path) -> None:
    plan = _plan(tmp_path, [
        {"entrant_id": "timeout", "command": _command("import time; time.sleep(10)"),
         "timeout_seconds": 0.1},
        {"entrant_id": "invalid", "command": _command("print('invalid', flush=True)"),
         "timeout_seconds": 0.1},
    ], [1])
    result = run_batch(plan, tmp_path, tmp_path / "batch")
    assert result["trial_count"] == 2
    assert result["scored_trials"] == 0
    assert result["failed_trials"] + result["timeout_trials"] == 2
    assert all(row["metrics"] is None for row in result["trials"])
    assert all(
        metric["mean"] is None
        for summary in result["summaries"] for metric in summary["metrics"].values()
    )


def test_batch_rejects_unequal_deadlines(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="same decision timeout"):
        _plan(tmp_path, [
            {"entrant_id": "hold", "command": _command(HOLD), "timeout_seconds": 1.0},
            {"entrant_id": "buy", "command": _command(BUY), "timeout_seconds": 2.0},
        ], [1])

def test_resume_retains_completed_and_interrupted_trials(tmp_path: Path, monkeypatch) -> None:
    from marketworld.scenarios import batch
    from marketworld.scenarios.batch_status import inspect_batch

    plan = _plan(tmp_path, [
        {"entrant_id": "hold", "command": _command(HOLD), "timeout_seconds": 5.0},
    ], [11, 12, 13])
    root = tmp_path / "batch"
    original = batch.run_windows
    calls = []

    def interrupt(manifest, *args, **kwargs):
        calls.append(manifest.seed)
        if manifest.seed == 12:
            raise KeyboardInterrupt
        return original(manifest, *args, **kwargs)

    monkeypatch.setattr(batch, "run_windows", interrupt)
    with pytest.raises(KeyboardInterrupt):
        run_batch(plan, tmp_path, root)
    saved = (root / "trial-0001" / "result.json").read_bytes()
    assert not (root / "trial-0002" / "result.json").exists()
    assert not (root / "batch-report.json").exists()
    assert calls == [11, 12]
    status = inspect_batch(root)
    assert status["terminal_trials"] == 1
    assert status["counts"]["started_without_result"] == 1
    assert status["counts"]["pending"] == 1
    (root / "trials.jsonl").write_text("damaged derived view")
    report = run_batch(plan, tmp_path, root, resume=True)
    assert calls == [11, 12, 13]
    assert report["scored_trials"] == 2
    assert report["failed_trials"] == report["interrupted_trials"] == 1
    assert inspect_batch(root)["terminal_trials"] == 3
    assert inspect_batch(root)["counts"]["interrupted"] == 1
    assert report["trials"][1]["status"] == "interrupted"
    assert report["trials"][1]["metrics"] is None
    assert report["trials"][1]["wall_seconds"] is None
    assert (root / "trial-0001" / "result.json").read_bytes() == saved
    assert run_batch(plan, tmp_path, root, resume=True)["trials"] == report["trials"]
    assert calls == [11, 12, 13]
    assert [json.loads(line) for line in (root / "trials.jsonl").read_text().splitlines()] == (
        report["trials"]
    )
    (root / ".operator-lock").mkdir()
    with pytest.raises(RuntimeError, match="locked"):
        run_batch(plan, tmp_path, root, resume=True)
    (root / ".operator-lock").rmdir()
    scenario = tmp_path / "scenario.json"
    data = json.loads(scenario.read_text())
    data["fee_bps"] += 1
    scenario.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="fingerprint differs"):
        run_batch(plan, tmp_path, root, resume=True)


def test_resume_rejects_mismatched_saved_report(tmp_path: Path) -> None:
    plan = _plan(tmp_path, [
        {"entrant_id": "hold", "command": _command(HOLD), "timeout_seconds": 5.0},
    ], [11])
    root = tmp_path / "batch"
    run_batch(plan, tmp_path, root)
    report = root / "trial-0001" / "world" / "report.json"
    data = json.loads(report.read_text())
    data["state_fingerprint"] = "invalid"
    report.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="world report differs"):
        run_batch(plan, tmp_path, root, resume=True)


def test_batch_allowlisted_environment_requires_safe_revision(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValidationError, match="environment_revision"):
        _plan(tmp_path, [{
            "entrant_id": "missing-revision",
            "command": _command(HOLD),
            "timeout_seconds": 5.0,
            "environment_allowlist": ["OPENAI_API_KEY"],
        }], [1])
    with pytest.raises(ValidationError, match="revision"):
        _plan(tmp_path, [{
            "entrant_id": "invalid-revision",
            "command": _command(HOLD),
            "timeout_seconds": 5.0,
            "environment_allowlist": ["OPENAI_API_KEY"],
            "environment_revision": "sk-pretend-secret",
        }], [1])


def test_batch_resume_rejects_environment_revision_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "first-entrant-secret")
    first = _plan(tmp_path, [{
        "entrant_id": "versioned-env",
        "command": _command(HOLD),
        "timeout_seconds": 5.0,
        "environment_allowlist": ["OPENAI_API_KEY"],
        "environment_revision": "v1",
    }], [1])
    root = tmp_path / "batch"
    result = run_batch(first, tmp_path, root)
    assert result["scored_trials"] == 1
    assert result["entrant_environment_revisions"] == {"versioned-env": "v1"}

    monkeypatch.setenv("OPENAI_API_KEY", "rotated-entrant-secret")
    second = _plan(tmp_path, [{
        "entrant_id": "versioned-env",
        "command": _command(HOLD),
        "timeout_seconds": 5.0,
        "environment_allowlist": ["OPENAI_API_KEY"],
        "environment_revision": "v2",
    }], [1])
    with pytest.raises(ValueError, match="fingerprint differs"):
        run_batch(second, tmp_path, root, resume=True)


def test_batch_missing_allowlisted_environment_fails_before_workspace_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MW_TEST_ENTRANT_KEY", raising=False)
    plan = _plan(tmp_path, [{
        "entrant_id": "missing-env",
        "command": _command(HOLD),
        "timeout_seconds": 5.0,
        "environment_allowlist": ["MW_TEST_ENTRANT_KEY"],
        "environment_revision": "v1",
    }], [1])
    root = tmp_path / "batch"
    with pytest.raises(ValueError, match="is unset"):
        run_batch(plan, tmp_path, root)
    assert not root.exists()
