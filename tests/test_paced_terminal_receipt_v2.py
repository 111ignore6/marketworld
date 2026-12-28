"""Experimental terminal receipt regression; no simulated market or clock claim."""
from pathlib import Path
import time

from fastapi.testclient import TestClient
from marketworld.scenarios.paced_http_product import ProductPacedSessionBridge
from marketworld.scenarios.product_research import digest


def test_terminal_receipt_requires_served_snapshot(tmp_path: Path) -> None:
    bridge = ProductPacedSessionBridge(
        tmp_path, "economic-world-v1", "a" * 64, terminal_receipt_v2=True
    )
    # Isolate endpoint authority from the unrelated 180-round engine.
    with bridge._lock:
        bridge._completed_rounds = 180
        bridge._terminal_ack_required = True
        bridge._terminal_deadline = time.monotonic() + 30
        bridge.terminal_view = {
            "completed_rounds": 180, "own_account": {"cash_minor": 9699},
            "own_fills": [{"fill_id": 1}], "fill_cursor": 122,
        }
    expected = digest({
        "version": "terminal-receipt-v2",
        "plan_commitment": bridge.plan_commitment,
        "terminal": bridge.terminal_view,
    })
    with TestClient(bridge._app()) as client:
        headers = {"Authorization": "Bearer " + bridge.token}
        path = "/terminal-ack?completed_rounds=180&terminal_sha256="
        assert client.post(path + expected, headers=headers).status_code == 409
        assert client.get("/terminal").status_code == 401
        assert not bridge._terminal_acknowledged
        response = client.get("/terminal", headers=headers)
        assert response.status_code == 200
        assert response.json()["terminal_receipt_sha256"] == expected
        assert bridge.terminal_served_sha256 == expected
        assert client.post(path + "b" * 64, headers=headers).status_code == 409
        assert client.post("/terminal-ack?completed_rounds=180", headers=headers).status_code == 409
        assert not bridge._terminal_acknowledged
        assert client.post(path + expected, headers=headers).status_code == 200
        assert bridge._terminal_acknowledged
        assert client.post(path + expected, headers=headers).status_code == 200


def test_legacy_round_count_ack_remains_compatible(tmp_path: Path) -> None:
    bridge = ProductPacedSessionBridge(tmp_path, "economic-world-v1", "a" * 64)
    with bridge._lock:
        bridge._completed_rounds = 180
        bridge._terminal_ack_required = True
        bridge._terminal_deadline = time.monotonic() + 30
    with TestClient(bridge._app()) as client:
        headers = {"Authorization": "Bearer " + bridge.token}
        assert client.post("/terminal-ack?completed_rounds=180", headers=headers).status_code == 200
        assert bridge._terminal_acknowledged
