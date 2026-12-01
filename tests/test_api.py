from fastapi.testclient import TestClient

from marketworld.api.app import app, create_app
from marketworld.market.instruments import InstrumentSpec
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig


def make_client(
    buyer_scopes: tuple[str, ...] = ("observation:read", "market:trade"),
) -> tuple[TestClient, RunManager, str, str]:
    manager = RunManager()
    manager.create_run(
        ExperimentConfig(
            run_id="run-api",
            seed=42,
            instruments=(InstrumentSpec("ACME", "Acme Corp", initial_price_ticks=100),),
            duration_ticks=100,
        )
    )
    buyer_token = manager.register_participant(
        "run-api", "buyer", cash_minor=10_000, scopes=buyer_scopes
    )
    seller_token = manager.register_participant(
        "run-api", "seller", positions={"ACME": 10}
    )
    manager.start_run("run-api")
    return TestClient(create_app(manager)), manager, buyer_token, seller_token


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_imported_app_uses_in_memory_store() -> None:
    assert app.state.run_manager._store.path == ":memory:"


def test_observation_is_scoped_to_authenticated_participant() -> None:
    client, _, buyer_token, _ = make_client()
    response = client.get("/api/v1/runs/run-api/observation", headers=auth(buyer_token))

    assert response.status_code == 200
    body = response.json()
    assert body["run_id"] == "run-api"
    assert body["account"]["cash_minor"] == 10_000
    assert body["account"]["positions"][0]["quantity"] == 0
    assert "seller" not in str(body)


def test_order_submission_and_retry_return_the_same_receipt() -> None:
    client, manager, buyer_token, seller_token = make_client()
    ask = client.post(
        "/api/v1/runs/run-api/orders",
        headers={**auth(seller_token), "Idempotency-Key": "ask-action"},
        json={
            "order_id": "ask-1",
            "instrument_id": "ACME",
            "side": "sell",
            "price_ticks": 105,
            "quantity": 2,
        },
    )
    assert ask.status_code == 200
    assert ask.json()["accepted"] is True

    payload = {
        "order_id": "bid-1",
        "instrument_id": "ACME",
        "side": "buy",
        "price_ticks": 110,
        "quantity": 1,
    }
    headers = {**auth(buyer_token), "Idempotency-Key": "bid-action"}
    first = client.post("/api/v1/runs/run-api/orders", headers=headers, json=payload)
    revision_after_first = manager.get_run("run-api").market_revision
    second = client.post("/api/v1/runs/run-api/orders", headers=headers, json=payload)

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["accepted"] is True
    assert len(first.json()["trades"]) == 1
    assert manager.get_run("run-api").market_revision == revision_after_first
    assert manager.get_run("run-api").account("buyer").positions["ACME"] == 1


def test_reusing_idempotency_key_with_different_payload_conflicts() -> None:
    client, _, buyer_token, _ = make_client()
    headers = {**auth(buyer_token), "Idempotency-Key": "same-action"}
    first = client.post(
        "/api/v1/runs/run-api/orders",
        headers=headers,
        json={
            "order_id": "bid-1",
            "instrument_id": "ACME",
            "side": "buy",
            "price_ticks": 100,
            "quantity": 1,
        },
    )
    second = client.post(
        "/api/v1/runs/run-api/orders",
        headers=headers,
        json={
            "order_id": "bid-2",
            "instrument_id": "ACME",
            "side": "buy",
            "price_ticks": 100,
            "quantity": 1,
        },
    )

    assert first.status_code == 200
    assert second.status_code == 409


def test_stale_observation_is_recorded_as_a_rejected_receipt() -> None:
    client, _, buyer_token, seller_token = make_client()
    observation = client.get(
        "/api/v1/runs/run-api/observation", headers=auth(buyer_token)
    ).json()

    client.post(
        "/api/v1/runs/run-api/orders",
        headers={**auth(seller_token), "Idempotency-Key": "seller-action"},
        json={
            "order_id": "ask-1",
            "instrument_id": "ACME",
            "side": "sell",
            "price_ticks": 105,
            "quantity": 1,
        },
    )
    response = client.post(
        "/api/v1/runs/run-api/orders",
        headers={**auth(buyer_token), "Idempotency-Key": "stale-bid"},
        json={
            "order_id": "bid-1",
            "instrument_id": "ACME",
            "side": "buy",
            "price_ticks": 110,
            "quantity": 1,
            "expected_revision": observation["market_revision"],
        },
    )

    assert response.status_code == 200
    assert response.json()["accepted"] is False
    assert response.json()["error_code"] == "stale_observation"


def test_read_only_participant_cannot_submit_orders() -> None:
    client, _, buyer_token, _ = make_client(("observation:read",))
    response = client.post(
        "/api/v1/runs/run-api/orders",
        headers={**auth(buyer_token), "Idempotency-Key": "forbidden"},
        json={
            "order_id": "bid-1",
            "instrument_id": "ACME",
            "side": "buy",
            "price_ticks": 100,
            "quantity": 1,
        },
    )

    assert response.status_code == 403


def test_bearer_token_is_required() -> None:
    client, _, _, _ = make_client()
    response = client.get("/api/v1/runs/run-api/observation")
    assert response.status_code == 401


def test_cancel_order_returns_receipt_and_can_be_queried() -> None:
    client, _, buyer_token, _ = make_client()
    submit = client.post(
        "/api/v1/runs/run-api/orders",
        headers={**auth(buyer_token), "Idempotency-Key": "place-bid"},
        json={
            "order_id": "bid-1",
            "instrument_id": "ACME",
            "side": "buy",
            "price_ticks": 100,
            "quantity": 2,
        },
    )
    assert submit.json()["accepted"] is True

    cancelled = client.post(
        "/api/v1/runs/run-api/orders/bid-1/cancel",
        headers={**auth(buyer_token), "Idempotency-Key": "cancel-bid"},
        json={},
    )
    receipt = client.get(
        "/api/v1/runs/run-api/receipts/cancel-bid", headers=auth(buyer_token)
    )

    assert cancelled.status_code == 200
    assert cancelled.json()["accepted"] is True
    assert cancelled.json()["released_cash_minor"] == 200
    assert receipt.json() == cancelled.json()



def test_participant_cannot_cancel_another_participants_order() -> None:
    client, _, buyer_token, seller_token = make_client()
    placed = client.post(
        "/api/v1/runs/run-api/orders",
        headers={**auth(buyer_token), "Idempotency-Key": "place-own"},
        json={
            "order_id": "protected-bid",
            "instrument_id": "ACME",
            "side": "buy",
            "price_ticks": 100,
            "quantity": 2,
        },
    )
    assert placed.json()["accepted"] is True
    denied = client.post(
        "/api/v1/runs/run-api/orders/protected-bid/cancel",
        headers={**auth(seller_token), "Idempotency-Key": "cancel-other"},
        json={},
    )
    assert denied.status_code == 200
    assert denied.json()["accepted"] is False
    assert denied.json()["market_revision"] == placed.json()["market_revision"]
    observation = client.get("/api/v1/runs/run-api/observation", headers=auth(buyer_token))
    assert observation.json()["account"]["reserved_cash_minor"] == 200
    allowed = client.post(
        "/api/v1/runs/run-api/orders/protected-bid/cancel",
        headers={**auth(buyer_token), "Idempotency-Key": "cancel-own"},
        json={},
    )
    assert allowed.json()["accepted"] is True

def test_private_live_order_tracks_partial_fill_and_completion() -> None:
    client, _, buyer, seller = make_client()
    url = "/api/v1/runs/run-api/orders"
    placed = client.post(url, headers={**auth(seller), "Idempotency-Key": "ask"}, json={
        "order_id": "private-ask", "instrument_id": "ACME",
        "side": "sell", "price_ticks": 105, "quantity": 2,
    })
    assert placed.json()["accepted"] is True
    point = url + "/private-ask"
    own = client.get(point, headers=auth(seller))
    assert own.status_code == 200
    assert own.json()["remaining_quantity"] == 2
    assert own.json()["side"] == "sell"
    assert own.json()["reserved_cash_minor"] == 0
    assert client.get(point, headers=auth(buyer)).json() == client.get(
        url + "/missing", headers=auth(buyer),
    ).json()
    assert client.get(point, headers=auth(buyer)).status_code == 404
    assert client.get(point).status_code == 401
    for index in range(2):
        receipt = client.post(url, headers={
            **auth(buyer), "Idempotency-Key": f"buy-{index}",
        }, json={
            "order_id": f"bid-{index}", "instrument_id": "ACME",
            "side": "buy", "price_ticks": 105, "quantity": 1,
        }).json()
        assert receipt["accepted"] is True
        response = client.get(point, headers=auth(seller))
        if index == 0:
            assert response.json()["remaining_quantity"] == 1
            assert response.json()["market_revision"] == receipt["market_revision"]
        else:
            assert response.status_code == 404


def test_private_order_cancel_removes_live_reservation() -> None:
    client, _, buyer, _ = make_client()
    url = "/api/v1/runs/run-api/orders"
    assert client.post(url, headers={
        **auth(buyer), "Idempotency-Key": "place",
    }, json={
        "order_id": "bid", "instrument_id": "ACME",
        "side": "buy", "price_ticks": 100, "quantity": 2,
    }).json()["accepted"]
    assert client.get(url + "/bid", headers=auth(buyer)).json()["reserved_cash_minor"] == 200
    assert client.post(url + "/bid/cancel", headers={
        **auth(buyer), "Idempotency-Key": "cancel",
    }, json={}).json()["accepted"]
    assert client.get(url + "/bid", headers=auth(buyer)).status_code == 404
