"""Cross-platform subprocess deadlines and independent batch contracts."""

import json
import sys
from hashlib import sha256
from pathlib import Path

import pytest
from pydantic import ValidationError

from marketworld.scenarios.batch import BatchPlan, run_batch
from marketworld.scenarios.batch_state import canonical, request_batch_cancel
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
    assert result["planned_trial_count"] == 4
    assert result["pending_trial_count"] == 0
    assert result["status"] == "completed"
    assert result["scored_trials"] == 4
    assert result["failed_trials"] == result["timeout_trials"] == 0
    assert result["resource_usage"]["measured_trials"] == 4
    assert result["resource_usage"]["agent_child_process_included"] is False
    assert result["resource_usage"]["sampled_peak_workspace_bytes"] > 0
    for seed in (11, 12):
        rows = [row for row in result["trials"] if row["seed"] == seed]
        assert len(rows) == 2
        assert rows[0]["manifest_sha256"] == rows[1]["manifest_sha256"]
        assert all(row["recovery_verified"] is True for row in rows)
        assert all(row["resource_usage"]["sample_count"] >= 1 for row in rows)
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
    assert legacy_plan.pop("storage_engine") == "v8"
    assert all("storage_engine" not in trial for trial in identity["trials"])
    for entrant in legacy_plan["entrants"]:
        entrant.pop("environment_allowlist", None)
        entrant.pop("environment_revision", None)
        entrant.pop("artifacts", None)
    expected = sha256(canonical({
        "plan": legacy_plan,
        "trials": identity["trials"],
    }).encode("utf-8")).hexdigest()
    assert identity["plan_fingerprint"] == expected



def test_schema_two_default_is_lab_and_binds_engine(tmp_path: Path) -> None:
    from marketworld.scenarios.batch import prepare_catalog

    baseline = _plan(tmp_path, [{
        "entrant_id": "hold", "command": _command(HOLD), "timeout_seconds": 5.0,
    }], [1])
    raw = baseline.model_dump(mode="json")
    raw.pop("storage_engine")
    raw["schema_version"] = 2
    product = BatchPlan.model_validate_json(json.dumps(raw))
    assert product.storage_engine == "v14-lab"
    _, prior = prepare_catalog(baseline, tmp_path)
    _, identity = prepare_catalog(product, tmp_path)
    assert identity["plan_fingerprint"] != prior["plan_fingerprint"]
    assert identity["trials"][0]["storage_engine"] == "v14-lab"
    assert BatchPlan.model_validate_json(product.model_dump_json()) == product
    raw["storage_engine"] = "v8"
    with pytest.raises(ValueError, match="requires the V14 Lab"):
        BatchPlan.model_validate_json(json.dumps(raw))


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


def test_batch_cancel_waits_for_trial_boundary_and_resume_archives_signal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    from marketworld.scenarios import batch
    from marketworld.scenarios.batch_status import inspect_batch

    plan = _plan(tmp_path, [
        {"entrant_id": "hold", "command": _command(HOLD), "timeout_seconds": 5.0},
    ], [21, 22, 23])
    root = tmp_path / "batch-cancel"
    original = batch.run_windows
    executed: list[int] = []

    def cancel_during_trial(manifest, *args, **kwargs):
        if not executed:
            assert request_batch_cancel(root) == {
                "cancel_requested": True, "already_requested": False,
            }
        report = original(manifest, *args, **kwargs)
        executed.append(manifest.seed)
        return report

    monkeypatch.setattr(batch, "run_windows", cancel_during_trial)
    partial = run_batch(plan, tmp_path, root)
    assert partial["status"] == "cancelled"
    assert partial["planned_trial_count"] == 3
    assert partial["trial_count"] == 1
    assert partial["pending_trial_count"] == 2
    assert [row["seed"] for row in partial["trials"]] == [21]
    assert executed == [21]
    assert (root / ".cancel-request").is_file()
    status = inspect_batch(root)
    assert status["status"] == "cancelled"
    assert status["cancel_requested"] is True
    assert status["counts"]["pending"] == 2

    batch.main(["--cancel", "--workdir", str(root)])
    assert json.loads(capsys.readouterr().out) == {
        "already_requested": True, "cancel_requested": True,
    }

    monkeypatch.setattr(batch, "run_windows", original)
    complete = run_batch(plan, tmp_path, root, resume=True)
    assert complete["status"] == "completed"
    assert complete["trial_count"] == complete["planned_trial_count"] == 3
    assert complete["pending_trial_count"] == 0
    assert [row["seed"] for row in complete["trials"]] == [21, 22, 23]
    assert not (root / ".cancel-request").exists()
    archived = list((root / ".control-history").glob("cancel-request-*.signal"))
    assert len(archived) == 1
    assert inspect_batch(root)["status"] == "completed"
    with pytest.raises(RuntimeError, match="already completed"):
        request_batch_cancel(root)


def test_cancel_during_partial_resume_keeps_saved_results_and_exact_pending_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.scenarios import batch
    from marketworld.scenarios.batch_status import inspect_batch

    plan = _plan(tmp_path, [
        {"entrant_id": "hold", "command": _command(HOLD), "timeout_seconds": 5.0},
    ], [31, 32, 33])
    root = tmp_path / "batch-partial-resume"
    original = batch.run_windows

    def cancel_first_trial(manifest, *args, **kwargs):
        report = original(manifest, *args, **kwargs)
        if manifest.seed == 31:
            assert request_batch_cancel(root)["cancel_requested"] is True
        return report

    monkeypatch.setattr(batch, "run_windows", cancel_first_trial)
    initial = run_batch(plan, tmp_path, root)
    assert initial["status"] == "cancelled"
    assert initial["trial_count"] == 1 and initial["pending_trial_count"] == 2
    saved_result = (root / "trial-0001" / "result.json").read_bytes()

    requested = False
    original_check = batch.cancellation_requested

    def cancel_as_resume_reaches_pending(root_arg: Path) -> bool:
        nonlocal requested
        if not requested:
            requested = True
            assert request_batch_cancel(root_arg) == {
                "cancel_requested": True, "already_requested": False,
            }
        return original_check(root_arg)

    def unexpected_trial(*args, **kwargs):
        raise AssertionError("new trial must not start after cancellation")

    monkeypatch.setattr(batch, "cancellation_requested", cancel_as_resume_reaches_pending)
    monkeypatch.setattr(batch, "run_windows", unexpected_trial)
    partial = run_batch(plan, tmp_path, root, resume=True)
    assert requested is True
    assert partial["status"] == "cancelled"
    assert partial["trial_count"] == 1
    assert partial["planned_trial_count"] == 3
    assert partial["pending_trial_count"] == 2
    assert [row["seed"] for row in partial["trials"]] == [31]
    assert (root / "trial-0001" / "result.json").read_bytes() == saved_result
    status = inspect_batch(root)
    assert status["status"] == "cancelled"
    assert status["counts"]["scored"] == 1
    assert status["counts"]["pending"] == 2


def test_cancel_after_last_trial_result_is_rejected_before_report_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.scenarios import batch

    plan = _plan(tmp_path, [
        {"entrant_id": "hold", "command": _command(HOLD), "timeout_seconds": 5.0},
    ], [41])
    root = tmp_path / "batch-final-cancel-race"
    original_atomic_json = batch.atomic_json
    attempted = False

    def cancel_before_report(path: Path, value: object) -> None:
        nonlocal attempted
        if path.name == "batch-report.json":
            attempted = True
            with pytest.raises(RuntimeError, match="already completed"):
                request_batch_cancel(root)
        original_atomic_json(path, value)

    monkeypatch.setattr(batch, "atomic_json", cancel_before_report)
    completed = run_batch(plan, tmp_path, root)
    assert attempted is True
    assert completed["status"] == "completed"
    assert completed["trial_count"] == completed["planned_trial_count"] == 1
    assert completed["pending_trial_count"] == 0
    assert not (root / ".cancel-request").exists()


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


def test_holdout_commitment_and_public_boundary(tmp_path: Path) -> None:
    from marketworld.scenarios.holdout import prepare_holdout, run_holdout

    template = _plan(tmp_path, [
        {"entrant_id": "hold", "command": ["python", "-m", "marketworld.scenarios.reference_agent"],
         "timeout_seconds": 5.0},
        {"entrant_id": "broken", "command": _command("pass"), "timeout_seconds": 5.0},
    ], [11])
    private = tmp_path / "secret"
    commitment = prepare_holdout(template, tmp_path, private)
    with pytest.raises(FileExistsError):
        prepare_holdout(template, tmp_path, private)
    with pytest.raises(ValueError, match="commitment"):
        run_holdout(private, tmp_path, "wrong")
    assert not (private / "batch").exists()
    public = run_holdout(private, tmp_path, commitment)
    raw = json.dumps(public)
    report = json.loads((private / "batch/batch-report.json").read_text(encoding="utf8"))
    seed, paired = [trial["seed"] for trial in report["trials"]]
    assert seed == paired and seed != 11
    assert all(value not in raw for value in (
        str(seed), "scenario.json", "test", "state_fingerprint", "secret", "command",
    ))
    assert public["commitment"] == commitment
    good, bad = public["groups"]
    assert good["scored"] == 1 and len(good["metrics"]) == 5
    assert bad["failed_including_timeouts"] == 1 and bad["scored"] == 0
    assert all(metric["mean"] is None for metric in bad["metrics"].values())


def test_resume_rejects_matching_forged_scores_without_changing_database(tmp_path: Path) -> None:
    plan = _plan(tmp_path, [
        {"entrant_id": "buy", "command": _command(BUY), "timeout_seconds": 5.0},
    ], [11])
    root = tmp_path / "batch"
    run_batch(plan, tmp_path, root)
    trial = root / "trial-0001"
    database = trial / "world/market.sqlite3"
    before = sha256(database.read_bytes()).digest()
    for path, key in (
        (trial / "result.json", "metrics"),
        (trial / "world/report.json", "independent_metrics"),
    ):
        row = json.loads(path.read_text(encoding="utf8"))
        row[key]["total_return"] += 0.25
        path.write_text(canonical(row), encoding="utf8")
    with pytest.raises(ValueError, match="database replay"):
        run_batch(plan, tmp_path, root, resume=True)
    assert sha256(database.read_bytes()).digest() == before


def test_external_stdlib_agent_needs_no_operator_package_or_files(tmp_path: Path) -> None:
    source = PACK.parents[1] / "examples/decision_client.py"
    script = tmp_path / "independent client.py"
    script.write_bytes(source.read_bytes())
    plan = _plan(tmp_path, [{
        "entrant_id": "stdlib",
        "command": [sys.executable, "-I", "-S", str(script), "--agent"],
        "timeout_seconds": 5.0,
    }], [11])
    result = run_batch(plan, tmp_path, tmp_path / "batch")
    trial, = result["trials"]
    assert trial["status"] == "scored"
    assert trial["entrant_accepted"] == 1
    assert trial["recovery_verified"] is True


def test_declared_entrant_artifacts_bind_code_without_publishing_paths(tmp_path: Path) -> None:
    from marketworld.scenarios.batch import prepare_catalog
    from marketworld.scenarios.holdout import prepare_holdout, run_holdout

    script = tmp_path / "private-agent-source.py"
    script.write_text(HOLD, encoding="utf-8")
    digest = sha256(script.read_bytes()).hexdigest()
    plan = _plan(tmp_path, [{
        "entrant_id": "hold", "command": [sys.executable, str(script)],
        "timeout_seconds": 5.0,
        "artifacts": [{"path": script.name, "sha256": digest}],
    }], [1])
    _, identity = prepare_catalog(plan, tmp_path)
    assert identity["trials"][0]["entrant_artifact_sha256"] == [digest]
    root = tmp_path / "batch"
    result = run_batch(plan, tmp_path, root)
    assert result["scored_trials"] == 1
    assert result["entrant_artifact_sha256"] == {"hold": [digest]}
    assert script.name not in json.dumps(result)
    assert script.name not in (root / "batch-identity.json").read_text(encoding="utf-8")
    resumed = run_batch(plan, tmp_path, root, resume=True)
    assert resumed["trials"] == result["trials"]
    private = tmp_path / "holdout"
    commitment = prepare_holdout(plan, tmp_path, private)
    publication = run_holdout(private, tmp_path, commitment)
    assert publication["entrant_artifact_sha256"] == {"hold": [digest]}
    assert script.name not in json.dumps(publication)
    script.write_text(HOLD + "\n# changed", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 differs"):
        run_batch(plan, tmp_path, root, resume=True)
    with pytest.raises(ValueError, match="SHA-256 differs"):
        run_batch(plan, tmp_path, tmp_path / "new-batch")
    assert not (tmp_path / "new-batch").exists()


def test_declared_entrant_artifact_changed_during_trial_is_unscored(tmp_path: Path) -> None:
    artifact = tmp_path / "declared.txt"
    artifact.write_text("original", encoding="utf-8")
    digest = sha256(artifact.read_bytes()).hexdigest()
    script = f"from pathlib import Path\nPath({str(artifact)!r}).write_text('changed')\n" + HOLD
    plan = _plan(tmp_path, [{
        "entrant_id": "mutator", "command": _command(script), "timeout_seconds": 5.0,
        "artifacts": [{"path": artifact.name, "sha256": digest}],
    }], [1])
    result = run_batch(plan, tmp_path, tmp_path / "batch")
    assert result["scored_trials"] == 0
    assert result["failed_trials"] == 1
    assert result["trials"][0]["error_type"] == "EntrantArtifactMismatch"
    assert result["trials"][0]["metrics"] is None
    assert (tmp_path / "batch/trial-0001/world/market.sqlite3").is_file()


def test_declared_artifact_regular_file_and_alias_checks(tmp_path: Path) -> None:
    from marketworld.scenarios.batch import prepare_catalog

    artifact = tmp_path / "file"
    artifact.write_bytes(b"abc")
    digest = sha256(artifact.read_bytes()).hexdigest()
    plan = _plan(tmp_path, [{
        "entrant_id": "duplicate", "command": _command(HOLD), "timeout_seconds": 5.0,
        "artifacts": [{"path": "file", "sha256": digest},
                      {"path": "./file", "sha256": digest}],
    }], [1])
    with pytest.raises(ValueError, match="duplicate resolved"):
        prepare_catalog(plan, tmp_path)
    artifact.unlink()
    artifact.mkdir()
    with pytest.raises(ValueError, match="regular file"):
        prepare_catalog(plan, tmp_path)
    artifact.rmdir()
    with pytest.raises(ValueError, match="missing or unreadable"):
        prepare_catalog(plan, tmp_path)


def test_independently_authored_example_entrants_score(tmp_path: Path) -> None:
    from marketworld.scenarios.holdout import prepare_holdout, run_holdout

    repo = Path(__file__).resolve().parents[1]
    entrants = []
    for name, flags in (("a", ["--agent"]), ("b", [])):
        script = repo / "examples" / "entrants" / f"entrant_{name}.py"
        entrants.append({
            "entrant_id": f"entrant-{name}",
            "command": [sys.executable, "-I", "-S", str(script), *flags],
            "timeout_seconds": 5.0,
            "artifacts": [{"path": str(script), "sha256": sha256(script.read_bytes()).hexdigest()}],
        })
    plan = BatchPlan.model_validate_json(json.dumps({
        "schema_version": 1,
        "cases": [
            {"case_id": "v1", "manifest": str(PACK), "seeds": [11]},
            {"case_id": "v2", "manifest": str(PACK), "seeds": [12],
             "information": str(repo / "scenarios/information-shock-v1.json")},
        ],
        "entrants": entrants,
    }))
    private = tmp_path / "holdout"
    commitment = prepare_holdout(plan, tmp_path, private)
    publication = run_holdout(private, tmp_path, commitment)
    assert len(publication["groups"]) == 4
    assert all(group["planned"] == group["scored"] == 1 for group in publication["groups"])
    report = json.loads((private / "batch/batch-report.json").read_text(encoding="utf-8"))
    assert report["scored_trials"] == 4
    assert all(trial["recovery_verified"] for trial in report["trials"])
    assert all(case["ranking_eligible"] for case in report["case_comparisons"])
    assert sum(trial["entrant_accepted"] for trial in report["trials"]) > 0
