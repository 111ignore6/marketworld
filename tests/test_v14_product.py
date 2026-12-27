"""Actual product paths for schema 14 plus the reservation-history checkpoint."""
import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_decision_windows import _small
from test_v10_init import manifest

from marketworld.api.app import create_app
from marketworld.cli import main
from marketworld.scenarios.windows import PROTOCOL, replay_scores, run_windows
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import _HybridWriteStore
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest, initialize_v10


def test_v14_lab_http_seal_restart_and_hot_suffix(tmp_path: Path) -> None:
    path = tmp_path / "lab.db"
    init = initialize_v10(path, InitManifest.model_validate(manifest()), engine="v14-lab")
    assert init["version"] == 14
    tokens = init["participant_tokens"]
    assert isinstance(tokens, dict)
    operator = "operator-token-with-at-least-32-characters"
    headers = {"Authorization": f"Bearer {operator}"}
    def order(client, side, participant, identifier, quantity):
        response = client.post(
            "/api/v1/runs/single/orders",
            headers={"Authorization": f"Bearer {tokens[participant]}",
                     "Idempotency-Key": identifier},
            json={"order_id": identifier, "instrument_id": "ACME", "side": side,
                  "price_ticks": 100, "quantity": quantity},
        )
        assert response.status_code == 200, response.text
        return response.json()
    with TestClient(create_app(v10_path=path, operator_token=operator)) as client:
        ask = order(client, "sell", "seller", "ask", 2)
        bid = order(client, "buy", "buyer", "bid", 1)
        assert ask["accepted"] and len(bid["trades"]) == 1
        assert client.post("/api/v1/operator/checkpoint", headers=headers).status_code == 200
        seal = client.post("/api/v1/operator/seal", headers=headers)
        assert seal.status_code == 200 and seal.json()["verified"]
        assert order(client, "buy", "buyer", "bid", 1) == bid
    prior = recover_hybrid(path)
    with TestClient(create_app(v10_path=path, operator_token=operator)) as client:
        assert order(client, "buy", "buyer", "bid", 1) == bid
        assert recover_hybrid(path) == prior
        later = order(client, "buy", "buyer", "next-bid", 1)
        assert later["accepted"] and len(later["trades"]) == 1
        assert client.post("/api/v1/operator/checkpoint", headers=headers).status_code == 200
        assert client.post("/api/v1/operator/seal", headers=headers).json()["verified"]
    with closing(sqlite3.connect(path)) as sql:
        assert sql.execute("PRAGMA user_version").fetchone()[0] == 14
        assert sql.execute("SELECT DISTINCT compression FROM checkpoints").fetchall() == [
            ("lab-reservation-history-v1",),
        ]
        assert sql.execute("SELECT COUNT(*) FROM timeline").fetchone()[0] == 0
    assert recover_hybrid(path)["verified"]


def test_v14_lab_decision_world_same_business_state_as_v8(tmp_path: Path) -> None:
    def decide(request):
        observation = request["observation"]
        actions = []
        if request["round"] == 1:
            actions = [{"kind": "submit", "order_id": "buy-one", "instrument_id": "ACME",
                        "side": "buy", "price_ticks": observation["instruments"][0]["best_ask"][0],
                        "quantity": 1},
                       {"kind": "cancel", "order_id": "missing"}]
        return json.dumps({"protocol": PROTOCOL, "round": request["round"],
                           "observed_revision": observation["market_revision"], "actions": actions})
    scenario = _small()
    base = run_windows(scenario, tmp_path / "v8", decide)
    lab = run_windows(scenario, tmp_path / "lab", decide, storage_engine="v14-lab")
    for key in ("state_fingerprint", "independent_metrics", "entrant_actions",
                "entrant_accepted", "entrant_action_fills", "provider_actions", "market"):
        assert lab[key] == base[key]
    assert lab["storage_engine"] == "v14-lab"
    db = tmp_path / "lab/market.sqlite3"
    before = sha256(db.read_bytes()).hexdigest()
    assert replay_scores(db, scenario, storage_engine="v14-lab")[0] == lab["state_fingerprint"]
    assert sha256(db.read_bytes()).hexdigest() == before
    with pytest.raises(ValueError, match="storage version"):
        replay_scores(db, scenario)


def test_operator_default_init_is_v14_lab(tmp_path: Path, capsys) -> None:
    config = tmp_path / "manifest.json"
    config.write_text(json.dumps(manifest()), encoding="utf-8")
    db = tmp_path / "default.db"
    main(["init", "--manifest", str(config), "--output", str(db)])
    assert json.loads(capsys.readouterr().out)["version"] == 14
    assert recover_hybrid(db)["verified"]


def test_v14_failed_write_after_seal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "lab.db"
    result = initialize_v10(target, InitManifest.model_validate(manifest()), engine="v14-lab")
    token = result["participant_tokens"]["buyer"]
    operator = "operator-token-with-at-least-32-characters"
    headers = {"Authorization": f"Bearer {operator}"}
    user_headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "first"}
    payload = {"order_id": "first", "instrument_id": "ACME", "side": "buy",
               "price_ticks": 100, "quantity": 1}
    base = "/api/v1/runs/single"
    with TestClient(create_app(v10_path=target, operator_token=operator)) as client:
        assert client.post(base + "/orders", headers=user_headers, json=payload).json()["accepted"]
        assert client.post("/api/v1/operator/checkpoint", headers=headers).status_code == 200
        assert client.post("/api/v1/operator/seal", headers=headers).json()["verified"]
    before = recover_hybrid(target)
    fail_headers = {**user_headers, "Idempotency-Key": "failed"}
    fail_payload = {**payload, "order_id": "failed"}

    def fail(*args, **kwargs):
        raise StorageError("injected durable write failure")

    with TestClient(create_app(v10_path=target, operator_token=operator)) as client:
        with monkeypatch.context() as patch:
            patch.setattr(_HybridWriteStore, "record_action", fail)
            response = client.post(base + "/orders", headers=fail_headers, json=fail_payload)
            assert response.status_code == 503 and "accepted" not in response.json()
            assert "injected" not in response.text
            assert client.get("/health").status_code == 503
    assert recover_hybrid(target) == before
    with TestClient(create_app(v10_path=target, operator_token=operator)) as client:
        assert client.get(base + "/receipts/failed", headers=user_headers).status_code == 404
        response = client.post(base + "/orders", headers=fail_headers, json=fail_payload)
        assert response.status_code == 200 and response.json()["accepted"]
