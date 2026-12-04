"""V10 participant and operator HTTP lifecycle against real persisted fixtures."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_group_commit import RUN, candidate

from marketworld.api.app import create_app
from marketworld.storage.group_commit import open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import _HybridWriteStore
from marketworld.storage.sqlite import StorageError

OPERATOR = "op-" + "x" * 40
BASE = f"/api/v1/runs/{RUN}"
CONTROL = "/api/v1/operator"


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def order(client: TestClient, token: str, action: str, side: str, *, qty: int = 1):
    return client.post(
        BASE + "/orders", headers={**auth(token), "Idempotency-Key": action},
        json={
            "order_id": action, "instrument_id": "ACME", "side": side,
            "price_ticks": 100, "quantity": qty,
        },
    )


def test_v10_http_round_trip(tmp_path: Path) -> None:
    path, buyer, seller = candidate(tmp_path)
    app = create_app(v10_path=path, operator_token=OPERATOR)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get(BASE + "/observation").status_code == 401
        assert client.get(BASE + "/observation", headers=auth(OPERATOR)).status_code == 401
        assert client.get(CONTROL + "/run", headers=auth(buyer)).status_code == 401
        assert client.get(CONTROL + "/run", headers=auth(OPERATOR)).json()["status"] == "running"
        with pytest.raises(StorageError, match="writer lock"):
            with open_group_writer(path, RUN):
                pass
        ask = order(client, seller, "ask", "sell", qty=2)
        assert ask.status_code == 200 and ask.json()["accepted"]
        bid = order(client, buyer, "bid", "buy")
        assert bid.status_code == 200 and len(bid.json()["trades"]) == 1
        assert order(client, buyer, "bid", "buy").json() == bid.json()
        assert order(client, buyer, "bid", "buy", qty=2).status_code == 409
        assert client.get(BASE + "/orders/ask", headers=auth(buyer)).status_code == 404
        assert client.get(BASE + "/orders/ask", headers=auth(seller)).json()[
            "remaining_quantity"
        ] == 1
        assert client.get(BASE + "/receipts/bid", headers=auth(seller)).status_code == 404
        fills = client.get(BASE + "/fills", headers=auth(seller))
        assert fills.status_code == 200 and len(fills.json()["fills"]) == 1
        cancel = client.post(
            BASE + "/orders/ask/cancel",
            headers={**auth(seller), "Idempotency-Key": "cancel"}, json={},
        )
        assert cancel.status_code == 200 and cancel.json()["accepted"]
        assert client.post(CONTROL + "/pause", headers=auth(OPERATOR)).status_code == 200
        assert client.post(CONTROL + "/pause", headers=auth(OPERATOR)).status_code == 409
        assert client.post(
            CONTROL + "/advance", headers=auth(OPERATOR), json={"until_tick": 2},
        ).status_code == 409
        assert client.post(CONTROL + "/resume", headers=auth(OPERATOR)).status_code == 200
        advance = client.post(
            CONTROL + "/advance", headers=auth(OPERATOR), json={"until_tick": 10},
        )
        assert advance.status_code == 200 and advance.json()["status"] == "completed"
        checkpoint = client.post(CONTROL + "/checkpoint", headers=auth(OPERATOR))
        assert checkpoint.status_code == 200
        head = checkpoint.json()["checkpoint_sequence"]
        assert client.post(CONTROL + "/seal", headers=auth(buyer)).status_code == 401
        sealed = client.post(CONTROL + "/seal", headers=auth(OPERATOR))
        assert sealed.status_code == 200 and sealed.json()["verified"]
        assert sealed.json()["sealed_through"] == head
        assert sealed.json()["new_blocks"] > 0
        assert client.post(CONTROL + "/seal", headers=auth(OPERATOR)).json()["new_blocks"] == 0
        assert order(client, buyer, "bid", "buy").json() == bid.json()
        assert client.get("/health").status_code == 200
    assert not path.with_name(path.name + ".writer-lock").exists()
    before = recover_hybrid(path)
    assert before["runs"][RUN]["head_sequence"] == head
    with TestClient(create_app(v10_path=path, operator_token=OPERATOR)) as client:
        assert order(client, buyer, "bid", "buy").json() == bid.json()
        assert client.get(BASE + "/receipts/bid", headers=auth(buyer)).json() == bid.json()
        assert client.get(BASE + "/fills", headers=auth(seller)).json()["fills"] == (
            fills.json()["fills"]
        )
        assert client.get(CONTROL + "/run", headers=auth(OPERATOR)).json()["status"] == "completed"
    assert recover_hybrid(path) == before


def test_v10_http_external_commit_fails_closed(tmp_path: Path) -> None:
    path, buyer, _ = candidate(tmp_path)
    with TestClient(create_app(v10_path=path, operator_token=OPERATOR)) as client:
        assert client.get(BASE + "/observation", headers=auth(buyer)).status_code == 200
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE runs SET updated_at='external' WHERE run_id=?", (RUN,))
        assert client.get("/health").status_code == 503
        assert order(client, buyer, "bid", "buy").status_code == 503
        assert client.get(CONTROL + "/run", headers=auth(OPERATOR)).status_code == 503
    assert recover_hybrid(path)["verified"] is True


def test_v10_http_disabled_operator_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, buyer, _ = candidate(tmp_path)
    monkeypatch.delenv("MARKETWORLD_OPERATOR_TOKEN", raising=False)
    with TestClient(create_app(v10_path=path)) as client:
        assert client.get(CONTROL + "/run").status_code == 404
        assert order(client, buyer, "oversized", "buy", qty=2**63).status_code == 422
        assert client.get("/health").status_code == 200
        assert order(client, buyer, "valid", "buy").status_code == 200


def test_v10_invalid_action_errors_do_not_echo_value_error_details(tmp_path: Path) -> None:
    path, buyer, _ = candidate(tmp_path)
    long_order_id = "private-order-" + "x" * 4096
    with TestClient(create_app(v10_path=path)) as client:
        submit = client.post(
            BASE + "/orders",
            headers={**auth(buyer), "Idempotency-Key": "invalid-submit"},
            json={
                "order_id": long_order_id,
                "instrument_id": "ACME",
                "side": "buy",
                "price_ticks": 100,
                "quantity": 1,
            },
        )
        cancel = client.post(
            BASE + f"/orders/{long_order_id}/cancel",
            headers={**auth(buyer), "Idempotency-Key": "invalid-cancel"},
            json={},
        )

    for response in (submit, cancel):
        assert response.status_code == 422
        payload = response.json()
        assert payload["code"] == "invalid_action"
        assert payload["detail"] == "Invalid action"
        assert "action identifier exceeds bounds" not in response.text
        assert long_order_id not in response.text


@pytest.mark.parametrize("version", [8, 9])
def test_v10_http_refuses_other_versions(tmp_path: Path, version: int) -> None:
    path, _, _ = candidate(tmp_path, compact=False)
    if version == 8:
        path = tmp_path / "initial.sqlite3"
    with pytest.raises(StorageError):
        with TestClient(create_app(v10_path=path)):
            pytest.fail("wrong schema must not serve")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == version
    assert not path.with_name(path.name + ".writer-lock").exists()


def test_v10_evaluation_after_completion(tmp_path: Path) -> None:
    path, buyer, seller = candidate(tmp_path, sampling_interval=2)
    url = CONTROL + "/evaluation/buyer"
    with TestClient(create_app(v10_path=path, operator_token=OPERATOR)) as client:
        assert client.get(url, headers=auth(buyer)).status_code == 401
        assert client.get(url, headers=auth(OPERATOR)).status_code == 409
        assert order(client, seller, "ask", "sell").status_code == 200
        assert order(client, buyer, "bid", "buy").status_code == 200
        assert client.post(
            CONTROL + "/advance", headers=auth(OPERATOR), json={"until_tick": 10},
        ).status_code == 200
        response = client.get(url, headers=auth(OPERATOR))
        assert response.status_code == 200
        metrics = response.json()["metrics"]
        assert metrics["total_return"] == 0
        assert metrics["maximum_drawdown"] == 0
        assert metrics["end_tick"] == 10
        missing = client.get(CONTROL + "/evaluation/missing", headers=auth(OPERATOR))
        assert missing.status_code == 422
        assert client.get("/health").status_code == 200


def test_v10_failed_write_never_exposes_speculative_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, buyer, _ = candidate(tmp_path)
    before = recover_hybrid(path)

    def fail(*args, **kwargs):
        raise StorageError("injected durable write failure")

    with TestClient(create_app(v10_path=path)) as client:
        with monkeypatch.context() as patch:
            patch.setattr(_HybridWriteStore, "record_action", fail)
            response = order(client, buyer, "failed", "buy")
            assert response.status_code == 503
            assert "injected" not in response.text
            assert "accepted" not in response.json()
            assert client.get("/health").status_code == 503
    assert recover_hybrid(path) == before
    with TestClient(create_app(v10_path=path)) as client:
        assert client.get(BASE + "/receipts/failed", headers=auth(buyer)).status_code == 404
        assert order(client, buyer, "failed", "buy").json()["accepted"]
