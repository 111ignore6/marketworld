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
from marketworld.control.economic_series import economic_series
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
            assert registry.get(run).config["settings"]["background_group_traders"] == 64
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
            report_path = Path(record.workspace) / "world/report.json"
            raw_report = report_path.read_bytes()
            report = json.loads(raw_report)
            assert report["background_group_traders"] == 64
            series = economic_series(registry, run, "F01", "prehistory-traded")
            assert series.verification == "report-digest-matched"
            assert series.available_points == 120 and series.bars[-1].day == -1
            assert economic_series(registry, run, "F01", "intraday-quotes").status == "unsupported"
            report["background_group_traders"] = 16
            report_path.write_text(json.dumps(report), encoding="utf-8")
            try:
                assert client.get(
                    f"/control/runs/{run}/economic-evaluation", headers=AUTH,
                ).status_code == 400
            finally:
                report_path.write_bytes(raw_report)
            for field, candidate in (
                ("maker_quote_anchor_policy", "reference-on-untraded-v1"),
                ("background_role_allocation_policy", "seeded-stratified-v1"),
                ("willingness_policy", "bounded-willingness-v1"),
            ):
                altered = json.loads(raw_report)
                altered[field] = candidate
                report_path.write_text(json.dumps(altered), encoding="utf-8")
                try:
                    assert client.get(
                        f"/control/runs/{run}/economic-evaluation", headers=AUTH,
                    ).status_code == 400
                finally:
                    report_path.write_bytes(raw_report)
            # Historical reports do not carry new policy fields.
            historical = json.loads(raw_report)
            historical.pop("maker_quote_anchor_policy")
            historical.pop("background_role_allocation_policy")
            historical.pop("willingness_policy")
            report_path.write_text(json.dumps(historical), encoding="utf-8")
            try:
                assert client.get(
                    f"/control/runs/{run}/economic-evaluation", headers=AUTH,
                ).status_code == 200
            finally:
                report_path.write_bytes(raw_report)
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


def test_versioned_group_defaults_preserve_persisted_request_identity(tmp_path):
    from marketworld.control.economics import (
        SETTINGS_DEFAULTS_KEY,
        SETTINGS_DEFAULTS_VERSION,
        EconomicSettings,
        settings_for,
    )
    from marketworld.control.registry import InvalidRequest

    root = tmp_path / "registry"
    with RunRegistry(root) as registry:
        old = {}
        for group in (16, 32, 64):
            settings = EconomicSettings(seed=42, background_group_traders=group).model_dump()
            settings.pop("world_model")
            record = registry.create(
                request_id=f"old-{group}", seed=42,
                config={"kind": "economic-v1", "settings": settings,
                        "result_database": "world/market.sqlite3"},
            )
            old[group] = (record.run_id, record.config_fingerprint)
        # The old resolution path also survives deserializing sparse historical
        # settings without reinterpreting an absent value via the new schema.
        sparse = registry.create(
            request_id="sparse", seed=42,
            config={"kind": "economic-v1", "settings": {"seed": 42},
                    "result_database": "world/market.sqlite3"},
        )
        assert settings_for(sparse).background_group_traders == 16
        invalid = registry.create(
            request_id="invalid-version", seed=42,
            config={"kind": "economic-v1", "settings": {"seed": 42},
                    "result_database": "world/market.sqlite3",
                    SETTINGS_DEFAULTS_KEY: SETTINGS_DEFAULTS_VERSION},
        )
        with pytest.raises(InvalidRequest):
            settings_for(invalid)
    # Reopen the pre-upgrade registry: old fingerprints and settings remain exact.
    with RunRegistry(root) as registry:
        with TestClient(control_app(registry, token=TOKEN)) as client:
            route = "/control/runs/economic"

            def post(request_id, group=None, seed=42):
                settings = {"seed": seed}
                if group is not None:
                    settings["background_group_traders"] = group
                return client.post(route, headers=AUTH, json={
                    "request_id": request_id, "settings": settings,
                })

            for group, (run_id, fingerprint) in old.items():
                replay = post(f"old-{group}", group)
                assert replay.status_code == 200 and replay.json()["run_id"] == run_id
                assert post(f"old-{group}").status_code == (200 if group == 16 else 409)
                assert post(f"old-{group}", group, seed=43).status_code == 409
                persisted = registry.get(run_id)
                assert persisted.config_fingerprint == fingerprint
                assert SETTINGS_DEFAULTS_KEY not in persisted.config
                assert settings_for(persisted).background_group_traders == group
                command = _worker_spec(None)(persisted).command
                assert command[command.index("--background-group-traders") + 1] == str(group)

            for name, provided, expected in (
                ("new-default", None, 64), ("new-explicit-16", 16, 16),
                ("new-explicit-32", 32, 32), ("new-explicit-64", 64, 64),
            ):
                response = post(name, provided)
                assert response.status_code == 201
                run_id = response.json()["run_id"]
                persisted = registry.get(run_id)
                assert persisted.config[SETTINGS_DEFAULTS_KEY] == SETTINGS_DEFAULTS_VERSION
                assert persisted.config["settings"]["background_group_traders"] == expected
                command = _worker_spec(None)(persisted).command
                assert command[command.index("--background-group-traders") + 1] == str(expected)
                exact = post(name, expected)
                assert exact.status_code == 200 and exact.json()["run_id"] == run_id
                assert post(name).status_code == (200 if expected == 64 else 409)
                assert post(name, expected, seed=43).status_code == 409
            schemas = client.get("/openapi.json").json()["components"]["schemas"]
            defaults = schemas["EconomicSettings"]
            assert defaults["properties"]["background_group_traders"]["default"] == 64
