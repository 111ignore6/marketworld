"""Optional operator bearer token in front of the control plane."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from marketworld.control.api import MIN_OPERATOR_TOKEN_LENGTH, build_control_router
from marketworld.control.registry import RunRegistry

TOKEN = "operator-token-0123456789"


@pytest.fixture()
def registry(tmp_path: Path) -> Iterator[RunRegistry]:
    instance = RunRegistry(tmp_path)
    try:
        yield instance
    finally:
        instance.close()


def _client(registry: RunRegistry, token: str | None) -> TestClient:
    app = FastAPI()
    app.include_router(build_control_router(registry, operator_token=token))
    return TestClient(app)


def test_requests_without_a_token_are_rejected(registry: RunRegistry) -> None:
    with _client(registry, TOKEN) as client:
        response = client.get("/control/runs")

    assert response.status_code == 401
    assert "required" in response.json()["detail"]


def test_a_wrong_token_is_rejected(registry: RunRegistry) -> None:
    with _client(registry, TOKEN) as client:
        response = client.get("/control/runs", headers={"Authorization": "Bearer wrong-token"})

    assert response.status_code == 401
    assert "invalid" in response.json()["detail"]


def test_the_exact_token_authorises_every_route(registry: RunRegistry) -> None:
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with _client(registry, TOKEN) as client:
        created = client.post(
            "/control/runs",
            headers=headers,
            json={"request_id": "req-1", "config": {"seed": 1}},
        )
        listed = client.get("/control/runs", headers=headers)
        audit = client.get("/control/runs/audit", headers=headers)
        missing = client.get("/control/runs/run-absent", headers=headers)

    assert created.status_code == 201
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert audit.status_code == 200
    assert missing.status_code == 404


def test_artifacts_are_protected_too(registry: RunRegistry) -> None:
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with _client(registry, TOKEN) as client:
        run_id = client.post(
            "/control/runs", headers=headers, json={"request_id": "req-1", "config": {}},
        ).json()["run_id"]
        anonymous = client.get(f"/control/runs/{run_id}/artifacts")
        authorised = client.post(f"/control/runs/{run_id}/artifacts", headers=headers)

    assert anonymous.status_code == 401
    assert authorised.status_code == 201


def test_short_tokens_are_refused_at_construction(registry: RunRegistry) -> None:
    with pytest.raises(ValueError):
        build_control_router(registry, operator_token="x" * (MIN_OPERATOR_TOKEN_LENGTH - 1))


def test_no_token_keeps_the_trusted_local_behaviour(registry: RunRegistry) -> None:
    with _client(registry, None) as client:
        response = client.post(
            "/control/runs", json={"request_id": "req-1", "config": {}},
        )

    assert response.status_code == 201


def test_economic_series_requires_operator_and_bounds_query(registry: RunRegistry) -> None:
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with _client(registry, TOKEN) as client:
        result = client.post(
            "/control/runs/economic", headers=headers,
            json={"request_id": "series-auth", "settings": {"seed": 42, "profile": "phase4"}},
        )
        assert result.status_code == 201
        path = f"/control/runs/{result.json()['run_id']}/economic-series"
        query = {"symbol": "F01", "basis": "prehistory-traded"}
        assert client.get(path, params=query).status_code == 401
        assert client.get(
            path, params=query, headers={"Authorization": "Bearer wrong-token"},
        ).status_code == 401
        response = client.get(path, params=query, headers=headers)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert response.json()["status"] in {"not-ready", "unsupported"}
        assert response.json()["bars"] == []
        assert client.get(path, params={**query, "limit": 129}, headers=headers).status_code == 422
        assert client.get(
            path, params={**query, "symbol": "F99"}, headers=headers,
        ).status_code == 400


def test_economic_progress_requires_operator_and_does_not_invent_counts(
    registry: RunRegistry,
) -> None:
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with _client(registry, TOKEN) as client:
        result = client.post(
            "/control/runs/economic", headers=headers,
            json={"request_id": "progress-auth", "settings": {"seed": 42, "profile": "phase4"}},
        )
        assert result.status_code == 201
        path = f"/control/runs/{result.json()['run_id']}/economic-progress"
        assert client.get(path).status_code == 401
        result = client.get(path, headers=headers)
        assert result.status_code == 200
        assert result.headers["Cache-Control"] == "no-store"
        assert result.json()["state"] == "queued"
        assert result.json()["market_completed"] is None
        assert result.json()["stale"] is True
        assert "worker_pid" not in result.json()


def test_typed_operator_cannot_fabricate_worker_lifecycle(registry: RunRegistry) -> None:
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with _client(registry, TOKEN) as client:
        run = client.post(
            "/control/runs/economic", headers=headers,
            json={"request_id": "operator-lifecycle", "settings": {"seed": 42}},
        ).json()["run_id"]
        path = f"/control/runs/{run}/actions"
        for action in ("start", "pause", "resume", "complete", "fail"):
            result = client.post(path, json={"action": action}, headers=headers)
            assert result.status_code == 409
            assert registry.get(run).state.value == "queued"
        assert client.post(path, json={"action": "cancel"}, headers=headers).status_code == 200
        assert registry.get(run).state.value == "cancelled"
