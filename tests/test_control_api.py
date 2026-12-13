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
