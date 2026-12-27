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
            if record.state is not RunState.COMPLETED:
                diagnostic = {"state": record.state.value, "failure_code": record.failure_code}
                failure_path = Path(record.workspace) / "world/failure.json"
                if failure_path.is_file():
                    failure = json.loads(failure_path.read_text(encoding="utf-8"))
                    diagnostic.update({key: failure.get(key) for key in (
                        "error_type", "completed_windows", "wall_seconds", "budget_exceeded",
                        "timing_failure", "resource_samples",
                    )})
                pytest.fail(json.dumps(diagnostic))
            result = client.get(f"/control/runs/{run}/economic-evaluation", headers=AUTH)
            assert result.status_code == 200, result.text
            verified = result.json()
            assert "world_model" not in verified and "network_accounting" not in verified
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


def test_network_model_explicit_admission_and_private_evidence(tmp_path: Path) -> None:
    from marketworld.control.economics import NETWORK_MODEL

    with RunRegistry(tmp_path / "registry") as registry:
        with TestClient(control_app(registry, token=TOKEN)) as client:
            base = {"request_id": "legacy-wire", "settings": {"seed": 42}}
            result = client.post("/control/runs/economic", json=base, headers=AUTH)
            assert result.status_code == 201
            legacy = registry.get(result.json()["run_id"])
            assert "world_model" not in legacy.config["settings"]
            explicit = {"request_id": "legacy-wire", "settings": {
                "seed": 42, "world_model": "economic-world-v1",
            }}
            repeat = client.post("/control/runs/economic", json=explicit, headers=AUTH)
            assert repeat.status_code == 200 and repeat.json()["run_id"] == legacy.run_id
            assert "--world-model" not in _worker_spec(None)(legacy).command
            bad = {"request_id": "bad-model", "settings": {
                "seed": 42, "world_model": "invented-world-v3",
            }}
            assert client.post("/control/runs/economic", json=bad, headers=AUTH).status_code == 422
            payload = {"request_id": "network-v2", "settings": {
                "seed": 42, "world_model": NETWORK_MODEL,
            }}
            created = client.post("/control/runs/economic", json=payload, headers=AUTH)
            assert created.status_code == 201
            run_id = created.json()["run_id"]
            record = registry.get(run_id)
            assert record.config["settings"]["world_model"] == NETWORK_MODEL
            command = _worker_spec(None)(record).command
            assert command[command.index("--world-model") + 1] == NETWORK_MODEL
            private = Path(record.workspace) / "world/private-network-ledger.jsonl"
            private.parent.mkdir()
            private.write_text('{"private":true}\n', encoding="utf-8")
            artifact_route = f"/control/runs/{run_id}/artifacts"
            assert client.get(artifact_route + "/world/private-network-ledger.jsonl",
                              headers=AUTH).status_code == 404
            manifest = client.post(artifact_route, headers=AUTH).json()
            assert not any(row["path"] == "world/private-network-ledger.jsonl"
                           for row in manifest["artifacts"])
            assert client.get(f"/control/runs/{run_id}/economic-evaluation",
                              headers=AUTH).status_code == 400
            schema = client.get("/openapi.json").json()["components"]["schemas"]
            assert "world_model" in schema["EconomicSettings"]["properties"]
            assert "network_accounting" in schema["EconomicEvaluationView"]["properties"]
            assert "ledger_sha256" in schema["NetworkAccountingEvaluation"]["properties"]
