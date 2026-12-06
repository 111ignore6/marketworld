import json
from concurrent.futures import ThreadPoolExecutor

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


def test_imported_app_does_not_open_a_database() -> None:
    assert app.state.run_manager is None


def test_request_observations_are_opt_in_and_exclude_request_contents(tmp_path) -> None:
    output = tmp_path / "private" / "requests.jsonl"
    _, manager, buyer_token, _ = make_client()
    assert not output.exists()

    with TestClient(create_app(
        manager,
        request_observations_path=output,
    )) as client:
        response = client.get(
            "/api/v1/runs/run-api/observation?secret=query-value",
            headers=auth(buyer_token),
        )
        unauthorized = client.get("/api/v1/runs/run-api/observation")

    assert response.status_code == 200
    assert unauthorized.status_code == 401
    rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert [row["status_code"] for row in rows] == [200, 401]
    assert rows[0]["route"] == "/api/v1/runs/{run_id}/observation"
    assert rows[0]["outcome"] == "success"
    assert rows[1]["outcome"] == "failed"
    assert all(row["duration_ns"] >= 0 for row in rows)
    serialized = output.read_text(encoding="utf-8")
    assert "buyer_token" not in serialized
    assert buyer_token not in serialized
    assert "run-api" not in serialized
    assert "secret" not in serialized
    assert "query-value" not in serialized


def test_request_observation_concurrent_lines_are_complete(tmp_path) -> None:
    output = tmp_path / "requests.jsonl"
    with TestClient(create_app(RunManager(), request_observations_path=output)) as client:

        def request_protocol() -> int:
            return client.get("/api/v1/protocol").status_code

        with ThreadPoolExecutor(max_workers=4) as pool:
            statuses = list(pool.map(lambda _: request_protocol(), range(12)))

    rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert statuses == [200] * 12
    assert len(rows) == 12
    assert all(row["route"] == "/api/v1/protocol" for row in rows)


def test_request_observation_write_failure_does_not_change_http_response(
    tmp_path, caplog
) -> None:
    blocked_parent = tmp_path / "file"
    blocked_parent.write_text("not a directory", encoding="utf-8")
    client = TestClient(create_app(
        RunManager(), request_observations_path=blocked_parent / "requests.jsonl",
        request_observations_mode="synchronous",
    ))

    response = client.get("/api/v1/protocol")

    assert response.status_code == 200
    assert "Request observation append failed" in caplog.text
    assert "not a directory" not in caplog.text


def test_request_observation_executor_submit_failure_does_not_change_response(
    tmp_path, monkeypatch, caplog
) -> None:
    import marketworld.api.request_observations as observations

    class BrokenExecutor:
        def submit(self, *_args, **_kwargs):
            raise RuntimeError("private submit failure")

    monkeypatch.setattr(observations, "_WRITER_EXECUTOR", BrokenExecutor())
    client = TestClient(create_app(
        RunManager(), request_observations_path=tmp_path / "requests.jsonl",
        request_observations_mode="synchronous",
    ))

    response = client.get("/api/v1/protocol")

    assert response.status_code == 200
    assert "Request observation append failed" in caplog.text
    assert "private submit failure" not in caplog.text
    assert observations._WRITER_SLOTS._value == observations.MAX_CONCURRENT_WRITES


def test_request_observation_marks_unhandled_api_error_status_unknown(
    tmp_path, monkeypatch
) -> None:
    output = tmp_path / "requests.jsonl"
    _, manager, buyer_token, _ = make_client()

    def unexpected_error(_principal):
        raise RuntimeError("private failure detail")

    monkeypatch.setattr(manager, "observation", unexpected_error)
    client = TestClient(
        create_app(
            manager, request_observations_path=output,
            request_observations_mode="synchronous",
        ),
        raise_server_exceptions=False,
    )

    response = client.get("/api/v1/runs/run-api/observation", headers=auth(buyer_token))

    assert response.status_code == 500
    assert "private failure detail" not in response.text
    record = json.loads(output.read_text(encoding="utf-8"))
    assert record["outcome"] == "failed"
    assert record["status_code"] is None
    assert record["response_completed"] is False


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
