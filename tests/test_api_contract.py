"""OpenAPI and machine-readable error contract for Participant/Operator APIs."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from marketworld.api.app import create_app
from marketworld.market.instruments import InstrumentSpec
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.sqlite import SQLiteStore


def _running_manager(store: SQLiteStore | None = None) -> tuple[RunManager, str, str]:
    manager = RunManager(store)
    manager.create_run(ExperimentConfig(
        run_id="contract-run",
        seed=7,
        instruments=(InstrumentSpec("ACME", "Acme", initial_price_ticks=100),),
        duration_ticks=5,
    ))
    token = manager.register_participant(
        "contract-run", "agent", cash_minor=10_000, positions={"ACME": 10},
    )
    seller_token = manager.register_participant(
        "contract-run", "seller", cash_minor=10_000, positions={"ACME": 10},
    )
    manager.start_run("contract-run")
    return manager, token, seller_token


def test_openapi_exposes_typed_v1_and_single_run_operator_contract() -> None:
    manager, _, _ = _running_manager()
    schema = create_app(manager).openapi()
    paths = schema["paths"]

    for path_item in paths.values():
        for operation in path_item.values():
            responses = operation["responses"]
            assert "200" in responses
            assert "application/json" in responses["200"]["content"]
            assert responses["200"]["content"]["application/json"]["schema"]
            assert responses["500"]["content"]["application/json"]["schema"] == {
                "$ref": "#/components/schemas/ApiError",
            }

    assert "/api/v1/runs/{run_id}/observation" in paths
    assert "/api/v1/runs/{run_id}/fills" in paths
    assert "/api/v1/runs/{run_id}/orders" in paths
    assert "/api/v1/operator/run" in paths
    assert "/api/v1/operator/advance" in paths
    assert "/api/v1/operator/evaluation/{participant_id}" in paths
    assert paths["/api/v1/protocol"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ProtocolResponse",
    }
    assert schema["components"]["schemas"]["ProtocolResponse"]["properties"][
        "protocol_version"
    ]["const"] == "1.1"

    post_order = paths["/api/v1/runs/{run_id}/orders"]["post"]
    assert post_order["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ActionReceiptResponse",
    }
    assert post_order["responses"]["409"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ApiError",
    }
    assert post_order["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/SubmitOrderBody",
    }
    assert any(
        item["name"] == "Idempotency-Key" and item["in"] == "header"
        and item["required"] is True
        for item in post_order["parameters"]
    )
    assert paths["/api/v1/operator/run"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/OperatorStatusResponse",
    }
    assert "HTTPBearer" in schema["components"]["securitySchemes"]
    assert "requestBody" in paths["/api/v1/operator/advance"]["post"]
    trade_schema = schema["components"]["schemas"]["ParticipantTradeView"]["properties"]
    assert set(trade_schema) == {
        "trade_id", "instrument_id", "side", "order_id", "price_ticks", "quantity",
        "executed_at",
    }
    assert not {"buyer_id", "seller_id", "buy_order_id", "sell_order_id"} & set(trade_schema)
    error_codes = set(schema["components"]["schemas"]["ApiError"]["properties"]["code"][
        "enum"
    ])
    assert {"idempotency_conflict", "request_validation_error", "internal_error"} <= error_codes


def test_participant_validation_uses_safe_machine_readable_error_envelope() -> None:
    manager, token, _ = _running_manager()
    with TestClient(create_app(manager)) as client:
        missing_auth = client.get("/api/v1/runs/contract-run/observation")
        assert missing_auth.status_code == 401
        assert missing_auth.json() == {
            "detail": "Bearer authentication required",
            "code": "participant_authentication_required",
        }
        assert missing_auth.headers["www-authenticate"] == "Bearer"

        invalid_body = client.post(
            "/api/v1/runs/contract-run/orders",
            headers={
                "Authorization": f"Bearer {token}",
                "Idempotency-Key": "invalid-action",
            },
            json={
                "order_id": "bad",
                "instrument_id": "ACME",
                "side": "buy",
                "price_ticks": 0,
                "quantity": 1,
            },
        )
        assert invalid_body.status_code == 422
        payload = invalid_body.json()
        assert payload["code"] == "request_validation_error"
        assert payload["detail"]
        assert all(set(issue) == {"loc", "message", "type"} for issue in payload["detail"])


def test_operator_routes_remain_in_openapi_but_fail_closed_when_disabled() -> None:
    manager, _, _ = _running_manager()
    with TestClient(create_app(manager)) as client:
        response = client.get("/api/v1/operator/run")
        missing_route = client.get("/path-that-is-not-an-api")

    assert response.status_code == 404
    assert response.json() == {
        "detail": "Operator API is disabled",
        "code": "operator_api_disabled",
    }
    assert missing_route.status_code == 404
    assert missing_route.json()["code"] == "resource_not_found"


def test_unexpected_errors_return_generic_contract_without_exception_details(
    monkeypatch,
) -> None:
    manager, token, _ = _running_manager()

    def fail(_principal) -> None:
        raise RuntimeError("do-not-return-this-secret")

    monkeypatch.setattr(manager, "observation", fail)
    with TestClient(create_app(manager), raise_server_exceptions=False) as client:
        response = client.get(
            "/api/v1/runs/contract-run/observation",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 500
    assert response.json() == {
        "detail": "Internal service error",
        "code": "internal_error",
    }
    assert "do-not-return-this-secret" not in response.text


def test_buy_and_sell_receipts_match_private_fill_views_without_counterparties(
    tmp_path: Path,
) -> None:
    store = SQLiteStore(tmp_path / "receipt-privacy.sqlite3")
    manager, buyer_token, seller_token = _running_manager(store)
    with TestClient(create_app(manager)) as client:
        base = "/api/v1/runs/contract-run"

        def submit(token: str, action_id: str, order_id: str, side: str, price: int):
            return client.post(
                base + "/orders",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Idempotency-Key": action_id,
                },
                json={
                    "order_id": order_id,
                    "instrument_id": "ACME",
                    "side": side,
                    "price_ticks": price,
                    "quantity": 1,
                },
            )

        assert submit(seller_token, "seller-ask", "seller-ask", "sell", 105).json()[
            "accepted"
        ]
        buy_action = submit(buyer_token, "buyer-take", "buyer-take", "buy", 105)
        assert buy_action.status_code == 200
        assert buy_action.json()["trades"][0]["side"] == "buy"
        assert buy_action.json()["trades"][0]["order_id"] == "buyer-take"

        assert submit(buyer_token, "buyer-bid", "buyer-bid", "buy", 95).json()["accepted"]
        sell_action = submit(seller_token, "seller-take", "seller-take", "sell", 95)
        assert sell_action.status_code == 200
        assert sell_action.json()["trades"][0]["side"] == "sell"
        assert sell_action.json()["trades"][0]["order_id"] == "seller-take"

        for token, action_id in (
            (buyer_token, "buyer-take"),
            (seller_token, "seller-take"),
        ):
            auth = {"Authorization": f"Bearer {token}"}
            receipt = client.get(base + f"/receipts/{action_id}", headers=auth).json()
            fill_page = client.get(base + "/fills", headers=auth).json()
            assert len(receipt["trades"]) == 1
            view = receipt["trades"][0]
            fill = next(item for item in fill_page["fills"] if item["trade_id"] == view[
                "trade_id"
            ])
            assert {
                field: view[field]
                for field in (
                    "trade_id", "instrument_id", "side", "order_id", "price_ticks",
                    "quantity", "executed_at",
                )
            } == {
                field: fill[field]
                for field in (
                    "trade_id", "instrument_id", "side", "order_id", "price_ticks",
                    "quantity", "executed_at",
                )
            }
            assert not {"buyer_id", "seller_id", "buy_order_id", "sell_order_id"} & set(view)
    assert store.verify_hash_chain("contract-run")
    store.close()


def test_rejected_duplicate_order_receipt_hides_counterparty_order_id(
    tmp_path: Path,
) -> None:
    private_order_id = "counterparty-private-order"
    store = SQLiteStore(tmp_path / "rejected-receipt-privacy.sqlite3")
    manager, buyer_token, seller_token = _running_manager(store)
    base = "/api/v1/runs/contract-run"
    with TestClient(create_app(manager)) as client:
        seller_order = client.post(
            base + "/orders",
            headers={
                "Authorization": f"Bearer {seller_token}",
                "Idempotency-Key": "seller-private-order",
            },
            json={
                "order_id": private_order_id,
                "instrument_id": "ACME",
                "side": "sell",
                "price_ticks": 105,
                "quantity": 1,
            },
        )
        assert seller_order.status_code == 200 and seller_order.json()["accepted"]

        rejected = client.post(
            base + "/orders",
            headers={
                "Authorization": f"Bearer {buyer_token}",
                "Idempotency-Key": "buyer-collision",
            },
            json={
                "order_id": private_order_id,
                "instrument_id": "ACME",
                "side": "buy",
                "price_ticks": 90,
                "quantity": 1,
            },
        )
        assert rejected.status_code == 200
        assert rejected.json()["accepted"] is False
        assert rejected.json()["error_message"] == "Action was rejected"
        assert private_order_id not in rejected.text

        receipt = client.get(
            base + "/receipts/buyer-collision",
            headers={"Authorization": f"Bearer {buyer_token}"},
        )
        assert receipt.status_code == 200
        assert receipt.json()["error_message"] == "Action was rejected"
        assert private_order_id not in receipt.text

    principal = manager.authenticate("contract-run", buyer_token)
    persisted = manager.receipt(principal, "buyer-collision")
    assert persisted.error_message == f"duplicate order id: {private_order_id}"
    assert store.verify_hash_chain("contract-run")
    store.close()
