"""Trusted batch registration through the same operator API and supervisor."""

from __future__ import annotations

import json
import sqlite3
import sys
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from time import monotonic

import pytest
from control_batch_diagnostics import batch_diagnostics, diagnostic_worker_spec
from fastapi.testclient import TestClient

from marketworld.control.api import control_app
from marketworld.control.batches import batch_progress, register_batch
from marketworld.control.cli import _worker_spec
from marketworld.control.registry import RunRegistry, RunState
from marketworld.control.worker import Supervisor

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "local-test-operator-32characters"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def make_plan(tmp_path: Path, schema_version: int = 1) -> Path:
    entrants = []
    for name, flags in (("a", ["--agent"]), ("b", [])):
        script = ROOT / "examples" / "entrants" / f"entrant_{name}.py"
        entrants.append({
            "entrant_id": f"entrant-{name}",
            "command": [sys.executable, "-I", "-S", str(script), *flags],
            "timeout_seconds": 10,
            "artifacts": [{"path": str(script), "sha256": sha256(script.read_bytes()).hexdigest()}],
        })
    manifest = ROOT / "scenarios/reference-liquidity-halt-v1.json"
    plan = tmp_path / "private-plan.json"
    plan.write_text(json.dumps({
        "schema_version": schema_version,
        "cases": [
            {"case_id": "v1", "manifest": str(manifest), "seeds": [123]},
            {"case_id": "v2", "manifest": str(manifest), "seeds": [456],
             "information": str(ROOT / "scenarios/information-shock-v1.json")},
        ],
        "entrants": entrants,
    }), encoding="utf-8")
    return plan


@pytest.mark.parametrize("schema_version", [1, 2])
def test_registered_batch_with_two_real_external_processes(
    tmp_path: Path, schema_version: int,
) -> None:
    plan = make_plan(tmp_path, schema_version=schema_version)
    with RunRegistry(tmp_path / "registry") as registry:
        with TestClient(control_app(registry, token=TOKEN)) as client:
            payload = {"request_id": "batch-1", "plan_path": str(plan)}
            assert client.post("/control/runs/batches", json=payload).status_code == 401
            create = client.post("/control/runs/batches", json=payload, headers=AUTH)
            assert create.status_code == 201, create.text
            run_id = create.json()["run_id"]
            duplicate = client.post("/control/runs/batches", json=payload, headers=AUTH)
            assert duplicate.status_code == 200 and duplicate.json()["run_id"] == run_id
            url = f"/control/runs/{run_id}/batch-status"
            assert client.get(url).status_code == 401
            queued = client.get(url, headers=AUTH).json()
            assert queued["batch_state"] == "pending" and queued["planned_trials"] == 4
            supervisor = Supervisor(registry, spec_for=diagnostic_worker_spec)
            started = monotonic()
            try:
                assert supervisor.run_until_idle(max_seconds=30), batch_diagnostics(
                    registry, run_id, started,
                )
                assert registry.get(run_id).state is RunState.COMPLETED, batch_diagnostics(
                    registry, run_id, started,
                )
            finally:
                supervisor.shutdown()
            response = client.get(url, headers=AUTH)
            assert response.status_code == 200, response.text
            result = response.json()
            assert result["batch_state"] == "completed"
            assert result["terminal_trials"] == result["counts"]["scored"] == 4
            assert len(result["trials"]) == 4
            assert all("seed" not in row for row in result["trials"])
            assert str(plan) not in response.text
            # Replay scores independently without using live plan files or modifying DBs.
            workspace = Path(create.json()["workspace"]) / "batch"
            dbs = sorted(workspace.glob("trial-*/world/market.sqlite3"))
            assert len(dbs) == 4
            for db in dbs:
                with closing(sqlite3.connect(db)) as sql:
                    assert sql.execute("PRAGMA user_version").fetchone()[0] == (
                        8 if schema_version == 1 else 14
                    )
            old_hashes = [sha256(db.read_bytes()).hexdigest() for db in dbs]
            evaluation_url = f"/control/runs/{run_id}/batch-evaluation"
            assert client.get(evaluation_url).status_code == 401
            score = client.get(evaluation_url, headers=AUTH)
            assert score.status_code == 200, score.text
            scored = score.json()
            assert scored["scored_trials"] == scored["independently_replayed_trials"] == 4
            assert all(case["ranking_eligible"] for case in scored["case_comparisons"])
            assert [sha256(db.read_bytes()).hexdigest() for db in dbs] == old_hashes
            assert str(plan) not in score.text and '"seed":' not in score.text
            # Tampering with a terminal result plus its derived report does not create a score.
            row_path = workspace / "trial-0001/result.json"
            report_path = workspace / "batch-report.json"
            original_row, original_report = row_path.read_bytes(), report_path.read_bytes()
            world_path = workspace / "trial-0001/world/report.json"
            original_world = world_path.read_bytes()
            row = json.loads(original_row)
            report = json.loads(original_report)
            metric = next(key for key, val in row["metrics"].items() if isinstance(val, float))
            row["metrics"][metric] += 10
            report["trials"][0] = row
            row_path.write_text(json.dumps(row), encoding="utf-8")
            report_path.write_text(json.dumps(report), encoding="utf-8")
            world_report = json.loads(original_world)
            world_report["independent_metrics"] = row["metrics"]
            world_path.write_text(json.dumps(world_report), encoding="utf-8")
            assert client.get(evaluation_url, headers=AUTH).status_code == 409
            row_path.write_bytes(original_row)
            report_path.write_bytes(original_report)
            world_path.write_bytes(original_world)
            # Catalog seed mutation cannot be authorized by merely repeating the old fingerprint.
            catalog_path = workspace / "batch-identity.json"
            original_catalog = catalog_path.read_bytes()
            catalog = json.loads(original_catalog)
            catalog["trials"][0]["seed"] += 1
            catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
            assert client.get(evaluation_url, headers=AUTH).status_code == 409
            catalog_path.write_bytes(original_catalog)
            assert registry.audit_summary()["intact"]
            updated = json.loads(plan.read_text(encoding="utf-8"))
            updated["cases"][0]["seeds"] = [999]
            plan.write_text(json.dumps(updated), encoding="utf-8")
            conflict = client.post("/control/runs/batches", json=payload, headers=AUTH)
            assert conflict.status_code == 409
            assert client.get(evaluation_url, headers=AUTH).status_code == 200
            plan.unlink()
            assert client.get(evaluation_url, headers=AUTH).status_code == 200


def test_registered_batch_rejects_changed_plan_before_worker_launch(tmp_path: Path) -> None:
    plan = make_plan(tmp_path)
    with RunRegistry(tmp_path / "registry") as registry:
        record = register_batch(registry, request_id="changed", plan_path=plan)
        data = json.loads(plan.read_text(encoding="utf-8"))
        data["cases"][0]["seeds"] = [789]
        plan.write_text(json.dumps(data), encoding="utf-8")
        supervisor = Supervisor(registry, spec_for=_worker_spec(None))
        try:
            assert supervisor.run_until_idle(max_seconds=10)
            failed = registry.get(record.run_id)
            assert failed.state is RunState.FAILED
            assert failed.failure_code == "worker_spec_invalid"
            assert not (Path(record.workspace) / "batch").exists()
            assert batch_progress(registry, record.run_id).batch_state == "unavailable"
        finally:
            supervisor.shutdown()


def test_failed_terminal_batch_reports_no_invented_score(tmp_path: Path) -> None:
    plan = make_plan(tmp_path)
    data = json.loads(plan.read_text(encoding="utf-8"))
    data["entrants"][1] = {"entrant_id": "bad", "command": [sys.executable, "-c", "pass"],
                           "timeout_seconds": 10.0}
    plan.write_text(json.dumps(data), encoding="utf-8")
    with RunRegistry(tmp_path / "registry") as registry:
        record = register_batch(registry, request_id="failed-trials", plan_path=plan)
        supervisor = Supervisor(registry, spec_for=_worker_spec(None))
        try:
            assert supervisor.run_until_idle(max_seconds=30)
            assert registry.get(record.run_id).state is RunState.FAILED
        finally:
            supervisor.shutdown()
        with TestClient(control_app(registry, token=TOKEN)) as client:
            result = client.get(f"/control/runs/{record.run_id}/batch-evaluation", headers=AUTH)
            assert result.status_code == 200, result.text
            view = result.json()
            assert view["scored_trials"] == view["independently_replayed_trials"] == 2
            assert view["failed_trials"] == 2
            assert view["control_state"] == "failed"
            assert not view["case_comparisons"][0]["ranking_eligible"]
            assert all(not dim["ranking"] for dim in view["case_comparisons"][0]["dimensions"])
