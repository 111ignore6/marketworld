"""HTTP contract for the multi-run control plane."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from marketworld.control.api import build_control_router
from marketworld.control.registry import RunRegistry, RunState


@pytest.fixture()
def registry(tmp_path: Path) -> Iterator[RunRegistry]:
    instance = RunRegistry(tmp_path)
    try:
        yield instance
    finally:
        instance.close()


@pytest.fixture()
def client(registry: RunRegistry) -> Iterator[TestClient]:
    app = FastAPI()
    app.include_router(build_control_router(registry))
    with TestClient(app) as test_client:
        yield test_client


def _create(client: TestClient, request_id: str = "req-1") -> dict[str, object]:
    response = client.post(
        "/control/runs",
        json={"request_id": request_id, "config": {"scenario": "default", "seed": 11}},
    )
    assert response.status_code == 201, response.text
    payload: dict[str, object] = response.json()
    return payload


def test_create_returns_the_registered_run(client: TestClient) -> None:
    payload = _create(client)

    assert payload["state"] == RunState.QUEUED.value
    assert payload["request_id"] == "req-1"
    assert payload["config"] == {"scenario": "default", "seed": 11}
    assert payload["created_at"]
    assert payload["started_at"] is None


def test_repeated_create_is_reported_as_not_created(client: TestClient) -> None:
    first = _create(client)
    response = client.post(
        "/control/runs",
        json={"request_id": "req-1", "config": {"seed": 11, "scenario": "default"}},
    )

    assert response.status_code == 200
    assert response.json()["run_id"] == first["run_id"]


def test_conflicting_configuration_is_rejected(client: TestClient) -> None:
    _create(client)
    response = client.post(
        "/control/runs", json={"request_id": "req-1", "config": {"seed": 99}},
    )

    assert response.status_code == 409
    assert "different configuration" in response.json()["detail"]


def test_unknown_fields_are_rejected(client: TestClient) -> None:
    response = client.post(
        "/control/runs", json={"request_id": "req-1", "config": {}, "unexpected": True},
    )

    assert response.status_code == 422


def test_read_list_and_summary(client: TestClient) -> None:
    created = _create(client)
    run_id = created["run_id"]

    single = client.get(f"/control/runs/{run_id}")
    assert single.status_code == 200
    assert single.json()["run_id"] == run_id

    listed = client.get("/control/runs")
    assert listed.status_code == 200
    assert [item["run_id"] for item in listed.json()] == [run_id]

    filtered = client.get("/control/runs", params={"state": "running"})
    assert filtered.json() == []

    summary = client.get("/control/runs/summary")
    assert summary.status_code == 200
    assert summary.json() == {"queued": 1}


def test_missing_run_is_a_404(client: TestClient) -> None:
    assert client.get("/control/runs/run-absent").status_code == 404
    missing_action = client.post("/control/runs/run-absent/actions", json={"action": "start"})
    assert missing_action.status_code == 404


def test_actions_drive_the_lifecycle(client: TestClient) -> None:
    run_id = _create(client)["run_id"]

    started = client.post(f"/control/runs/{run_id}/actions", json={"action": "start"})
    assert started.status_code == 200
    assert started.json()["state"] == RunState.RUNNING.value
    assert started.json()["started_at"]

    paused = client.post(f"/control/runs/{run_id}/actions", json={"action": "pause"})
    assert paused.json()["state"] == RunState.PAUSED.value

    completed = client.post(f"/control/runs/{run_id}/actions", json={"action": "complete"})
    assert completed.status_code == 409

    resumed = client.post(f"/control/runs/{run_id}/actions", json={"action": "resume"})
    assert resumed.json()["state"] == RunState.RUNNING.value

    finished = client.post(f"/control/runs/{run_id}/actions", json={"action": "complete"})
    assert finished.json()["state"] == RunState.COMPLETED.value
    assert finished.json()["finished_at"]


def test_action_rejects_unknown_lifecycle_names(client: TestClient) -> None:
    run_id = _create(client)["run_id"]
    response = client.post(f"/control/runs/{run_id}/actions", json={"action": "explode"})

    assert response.status_code == 422


def test_event_log_is_exposed(client: TestClient) -> None:
    run_id = _create(client)["run_id"]
    client.post(f"/control/runs/{run_id}/actions", json={"action": "start"})

    response = client.get(f"/control/runs/{run_id}/events")
    assert response.status_code == 200
    kinds = [event["kind"] for event in response.json()]
    assert kinds == ["created", "transition:start"]
    assert response.json()[-1]["detail"] == {"from": "queued", "to": "running"}


def test_http_action_request_id_replays_and_rejects_conflicts(client: TestClient) -> None:
    run_id = _create(client)["run_id"]
    path = f"/control/runs/{run_id}/actions"
    request = {"action": "start", "request_id": "act-start"}
    first = client.post(path, json=request)
    assert first.status_code == 200
    assert client.post(path, json={"action": "pause"}).status_code == 200
    assert client.post(path, json=request).json() == first.json()
    assert client.post(path, json={**request, "action": "resume"}).status_code == 409
    assert client.get(f"/control/runs/{run_id}").json()["state"] == "paused"
    assert len(client.get(f"/control/runs/{run_id}/events").json()) == 3


def test_evaluation_replays_completed_database_and_ignores_report(
    registry: RunRegistry, client: TestClient,
) -> None:
    import hashlib
    import json

    from marketworld.demo import run_demo

    record = registry.create(
        request_id="verified-demo", config={"result_database": "output/market.sqlite3"},
    )
    path = f"/control/runs/{record.run_id}/evaluation"
    assert client.get(path).status_code == 409
    liquidation_path = f"/control/runs/{record.run_id}/terminal-liquidation"
    assert client.get(liquidation_path).status_code == 409
    registry.transition(record.run_id, "start")
    output = Path(record.workspace) / "output"
    scenario = json.loads(
        Path("scenarios/reference-liquidity-halt-v1.json").read_text(encoding="utf-8")
    )
    scenario.update(duration_ticks=4, events=[])
    scenario_path = output.parent / "short.json"
    scenario_path.write_text(json.dumps(scenario), encoding="utf-8")
    report = run_demo(output, scenario_path=scenario_path)
    registry.transition(record.run_id, "complete")
    (output / "metrics.json").write_text("{}", encoding="utf-8")
    (output / "report.json").write_text("{}", encoding="utf-8")
    database = output / "market.sqlite3"
    before = hashlib.sha256(database.read_bytes()).digest()
    response = client.get(path)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["head_sequence"] == report["head_sequence"]
    assert result["state_fingerprint"] == report["state_fingerprint"]
    metrics = report["independent_metrics"]
    assert isinstance(metrics, dict)
    assert result["metrics"] == {key: value["metrics"] for key, value in metrics.items()}
    liquidation = client.get(liquidation_path)
    assert liquidation.status_code == 200, liquidation.text
    terminal = liquidation.json()
    assert terminal["state_fingerprint"] == result["state_fingerprint"]
    assert terminal["head_sequence"] == result["head_sequence"]
    assert set(terminal["participants"]) == set(metrics)
    for score in terminal["participants"].values():
        assert score["policy_version"] == "marketworld-terminal-bid-liquidation-v1"
        assert score["logical_tick"] == 4
        assert score["fully_executable"] == (score["full_liquidation_equity_minor"] is not None)
        for position in score["positions"]:
            assert position["held_quantity"] == (
                position["executable_quantity"] + position["residual_quantity"]
            )
        if not score["fully_executable"]:
            assert score["full_liquidation_return"] is None
    assert hashlib.sha256(database.read_bytes()).digest() == before
    from marketworld.evaluation.html_report import write_report

    html = output / "analysis.html"
    audit = write_report(database, html)
    assert audit["state_fingerprint"] == result["state_fingerprint"]
    content = html.read_text(encoding="utf8")
    assert content.count("<polyline") == 2
    assert content.count("<dd>") == 10
    assert "<script" not in content
    with pytest.raises(FileExistsError):
        write_report(database, html)
    assert hashlib.sha256(database.read_bytes()).digest() == before
    schema = client.get("/openapi.json").json()["components"]["schemas"]
    assert "maximum_drawdown" in schema["EvaluationResult"]["properties"]
    assert "total_return" in schema["EvaluationResult"]["properties"]
    database.write_bytes(b"invalid database")
    assert client.get(path).status_code == 409
    assert client.get(liquidation_path).status_code == 409


def test_resources_do_not_heartbeat_or_reuse_terminal_pid(
    registry: RunRegistry, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.control.resources import TREE_UNIT, ResourceSample

    run = registry.create(request_id="usage", config={})
    route = f"/control/runs/{run.run_id}/resources"
    assert client.get("/control/runs/unknown/resources").status_code == 404
    assert client.get(route).json()["current"] is None
    (Path(run.workspace) / "output").write_bytes(b"demo")
    registry.transition(run.run_id, "start")
    record = registry.heartbeat(run.run_id, owner_pid=4567)
    head = registry.audit_head()
    monkeypatch.setattr(
        "marketworld.control.resources.sample_tree",
        lambda pid: ResourceSample(pid, 128, 0.25, TREE_UNIT),
    )
    payload = client.get(route).json()
    assert payload["heartbeat_at"] == record.heartbeat_at
    assert payload["workspace_bytes"] == 4
    assert payload["current"]["pid"] == 4567
    assert payload["current"]["rss_bytes"] == 128
    assert payload["last_recorded"] is None
    assert registry.audit_head() == head
    registry.record_resources(run.run_id, peak_rss_bytes=512, cpu_seconds=1.0, samples=5)
    registry.transition(run.run_id, "complete")
    payload = client.get(route).json()
    assert payload["current"] is None
    assert payload["last_recorded"]["peak_rss_bytes"] == 512
    assert payload["last_recorded"]["peak_workspace_bytes"] is None
