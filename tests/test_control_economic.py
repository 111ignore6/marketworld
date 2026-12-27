"""Typed operator control admission and actual independently verified economic worker."""

from __future__ import annotations

import json
import time
from pathlib import Path
from secrets import token_urlsafe

import pytest
from fastapi.testclient import TestClient

from marketworld.control.api import control_app
from marketworld.control.artifacts import ArtifactManager, ArtifactNotFound
from marketworld.control.cli import _worker_spec
from marketworld.control.economics import SESSION_NAME
from marketworld.control.registry import RunRegistry, RunState
from marketworld.control.worker import Supervisor

TOKEN = "test-operator-credential-only"
AUTH = {"Authorization": "Bearer " + TOKEN}


def test_economic_operator_admission_and_private_session(tmp_path: Path) -> None:
    with RunRegistry(tmp_path / "registry") as registry:
        with TestClient(control_app(registry, token=TOKEN)) as client:
            payload = {"request_id": "economic", "settings": {
                "seed": 42, "profile": "phase4", "entrant": "http",
            }}
            assert client.post("/control/runs/economic", json=payload).status_code == 401
            invalid = {"request_id": "invalid", "settings": {
                "seed": 42, "command": ["anything"],
            }}
            invalid_response = client.post("/control/runs/economic", json=invalid, headers=AUTH)
            assert invalid_response.status_code == 422
            created = client.post("/control/runs/economic", json=payload, headers=AUTH)
            assert created.status_code == 201
            run = created.json()["run_id"]
            replay = client.post("/control/runs/economic", json=payload, headers=AUTH)
            assert replay.status_code == 200 and replay.json()["run_id"] == run
            spec = _worker_spec(None)(registry.get(run))
            assert "--http-entrant-session" in spec.command
            assert SESSION_NAME in spec.command
            session_path = Path(registry.get(run).workspace) / SESSION_NAME
            token = token_urlsafe(32)
            session_path.write_text(json.dumps({
                "protocol": "marketworld-economic-window-v1",
                "url": "http://127.0.0.1:9000", "entrant_token": token,
            }), encoding="utf-8")
            session_route = f"/control/runs/{run}/economic-session"
            assert client.get(session_route, headers=AUTH).status_code == 400
            registry.transition(run, "start")
            denied = client.post(
                f"/control/runs/{run}/actions", json={"action": "pause"}, headers=AUTH,
            )
            assert denied.status_code == 409
            session = client.get(session_route, headers=AUTH)
            assert session.status_code == 200 and session.json()["entrant_token"] == token
            assert session.headers["cache-control"] == "no-store"
            with pytest.raises(ArtifactNotFound):
                ArtifactManager(registry).open_artifact(run, SESSION_NAME)
            assert all(
                item["path"] != SESSION_NAME
                for item in ArtifactManager(registry).collect(run)["artifacts"]
            )
            registry.transition(run, "cancel")
            assert client.get(session_route, headers=AUTH).status_code == 400


@pytest.mark.integration
def test_economic_control_dispatch_and_replay_actual_worker(tmp_path: Path) -> None:
    with RunRegistry(tmp_path / "registry") as registry:
        supervisor = Supervisor(registry, spec_for=_worker_spec(None))
        with TestClient(control_app(registry, token=TOKEN, supervisor=supervisor)) as client:
            registered = client.post("/control/runs/economic", headers=AUTH, json={
                "request_id": "actual-economic", "settings": {
                    "seed": 42, "profile": "phase4", "history_mode": "continuous-v1",
                    "public_information_http": True, "public_statements_http": True,
                    "entrant": "cash", "max_wall_seconds": 180,
                },
            })
            assert registered.status_code == 201
            run = registered.json()["run_id"]
            deadline = time.monotonic() + 190
            while not registry.get(run).terminal:
                if time.monotonic() > deadline:
                    pytest.fail("economic control worker did not finish within its bound")
                time.sleep(0.1)
            record = registry.get(run)
            assert record.state is RunState.COMPLETED, record.failure_code
            result = client.get(f"/control/runs/{run}/economic-evaluation", headers=AUTH)
            assert result.status_code == 200, result.text
            verified = result.json()
            assert verified["formal_tick_offset"] == 120
            assert verified["independent_metrics"]["observation_count"] == 182
            assert verified["independent_metrics"]["total_return"] == 0
            assert verified["worker_reported_storage"]["durable_submit_cancel_actions"] > 10_000
            assert client.get(f"/control/runs/{run}/evaluation", headers=AUTH).status_code == 409


def test_economic_control_openapi_declares_typed_private_handoff_and_scores(tmp_path: Path):
    with RunRegistry(tmp_path / "registry") as registry:
        schema = control_app(registry, token=TOKEN).openapi()
        paths = schema["paths"]
        responses = schema["components"]["schemas"]
        for route, model in (
            ("economic-session", "EconomicSessionView"),
            ("economic-evaluation", "EconomicEvaluationView"),
        ):
            operation = paths["/control/runs/{run_id}/" + route]["get"]
            returned = operation["responses"]["200"]["content"]["application/json"]["schema"]
            assert returned["$ref"] == "#/components/schemas/" + model
            assert {"ControlOperator": []} in operation["security"]
        assert "entrant_token" in responses["EconomicSessionView"]["properties"]
        result = responses["EconomicEvaluationView"]["properties"]
        assert "independent_metrics" in result and "terminal_liquidation" in result
        assert "worker_reported_storage" in result and "worker_reported_timing" in result
        assert result["terminal_liquidation"]["$ref"] == "#/components/schemas/TerminalLiquidation"
