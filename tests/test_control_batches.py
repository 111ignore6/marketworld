"""Trusted batch registration through the same operator API and supervisor."""

from __future__ import annotations

import json
import sys
from hashlib import sha256
from pathlib import Path

from fastapi.testclient import TestClient

from marketworld.control.api import control_app
from marketworld.control.batches import batch_progress, register_batch
from marketworld.control.cli import _worker_spec
from marketworld.control.registry import RunRegistry, RunState
from marketworld.control.worker import Supervisor

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "local-test-operator-32characters"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def make_plan(tmp_path: Path) -> Path:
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
        "schema_version": 1,
        "cases": [{"case_id": "case", "manifest": str(manifest), "seeds": [123, 456]}],
        "entrants": entrants,
    }), encoding="utf-8")
    return plan


def test_registered_batch_with_two_real_external_processes(tmp_path: Path) -> None:
    plan = make_plan(tmp_path)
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
            supervisor = Supervisor(registry, spec_for=_worker_spec(None))
            try:
                assert supervisor.run_until_idle(max_seconds=30)
                assert registry.get(run_id).state is RunState.COMPLETED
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
            assert registry.audit_summary()["intact"]
            updated = json.loads(plan.read_text(encoding="utf-8"))
            updated["cases"][0]["seeds"] = [999]
            plan.write_text(json.dumps(updated), encoding="utf-8")
            conflict = client.post("/control/runs/batches", json=payload, headers=AUTH)
            assert conflict.status_code == 409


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
