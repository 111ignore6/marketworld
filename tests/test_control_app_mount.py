"""The application can expose the multi-run control plane behind a token."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marketworld.api.app import create_app
from marketworld.participants.service import RunManager

TOKEN = "app-operator-token-0123456789"


def test_control_routes_are_absent_by_default() -> None:
    with TestClient(create_app(RunManager())) as client:
        response = client.get("/control/runs")

    assert response.status_code == 404


def test_control_routes_require_the_operator_token(tmp_path: Path) -> None:
    app = create_app(
        RunManager(), control_root=tmp_path / "control", control_operator_token=TOKEN,
    )
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(app) as client:
        anonymous = client.get("/control/runs")
        authorised = client.get("/control/runs", headers=headers)
        created = client.post(
            "/control/runs",
            headers=headers,
            json={"request_id": "req-1", "config": {"seed": 3}},
        )

    assert anonymous.status_code == 401
    assert authorised.status_code == 200
    assert authorised.json() == []
    assert created.status_code == 201
    assert created.json()["state"] == "queued"


def test_the_control_registry_persists_across_requests(tmp_path: Path) -> None:
    root = tmp_path / "control"
    headers = {"Authorization": f"Bearer {TOKEN}"}
    app = create_app(RunManager(), control_root=root, control_operator_token=TOKEN)
    with TestClient(app) as client:
        client.post(
            "/control/runs", headers=headers,
            json={"request_id": "req-1", "config": {}},
        )

    app = create_app(RunManager(), control_root=root, control_operator_token=TOKEN)
    with TestClient(app) as client:
        listed = client.get("/control/runs", headers=headers)

    assert [item["request_id"] for item in listed.json()] == ["req-1"]


def test_control_mount_requires_both_arguments(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        create_app(RunManager(), control_root=tmp_path / "control")
    with pytest.raises(ValueError):
        create_app(RunManager(), control_operator_token=TOKEN)
