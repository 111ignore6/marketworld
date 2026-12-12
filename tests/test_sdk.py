from __future__ import annotations

from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request

import pytest
from fastapi.testclient import TestClient

from marketworld.api.app import create_app
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.sdk import (
    MAX_RESPONSE_BYTES,
    MarketWorldClient,
    MarketWorldHTTPError,
    MarketWorldProtocolError,
)
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.sqlite import SQLiteStore


class _Response(BytesIO):
    def __init__(self, status: int, content: bytes) -> None:
        super().__init__(content)
        self.status = status

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def _client_bundle(tmp_path: Path) -> tuple[TestClient, str, str]:
    source = tmp_path / "source.sqlite3"
    target = tmp_path / "v10.sqlite3"
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.create_run(
            ExperimentConfig(
                run_id="run-api",
                seed=42,
                instruments=(InstrumentSpec("ACME", "Acme Corp", initial_price_ticks=100),),
                duration_ticks=100,
            )
        )
        buyer_token = manager.register_participant("run-api", "buyer", cash_minor=10_000)
        seller_token = manager.register_participant(
            "run-api", "seller", positions={"ACME": 10},
        )
        manager.start_run("run-api")
        head = manager.checkpoint_run("run-api")
    finally:
        store.close()
    build_hybrid_direct(source, target, "run-api", through_sequence=head, compact=True)
    return TestClient(create_app(v10_path=target)), buyer_token, seller_token


@pytest.fixture
def sdk_api(tmp_path: Path) -> Iterator[tuple[TestClient, str, str]]:
    client, buyer, seller = _client_bundle(tmp_path)
    with client:
        yield client, buyer, seller


def _bridge_to_test_client(
    client: TestClient, calls: list[tuple[Request, float]],
) -> Callable[..., _Response]:
    def open_request(request: Request, *, timeout: float) -> _Response:
        calls.append((request, timeout))
        response = client.request(
            method=request.get_method(),
            url=request.full_url,
            headers=dict(request.header_items()),
            content=request.data,
        )
        if response.status_code >= 400:
            raise HTTPError(
                request.full_url,
                response.status_code,
                "HTTP error",
                None,
                BytesIO(response.content),
            )
        return _Response(response.status_code, response.content)

    return open_request


def test_reference_sdk_runs_participant_http_lifecycle(
    monkeypatch: pytest.MonkeyPatch,
    sdk_api: tuple[TestClient, str, str],
) -> None:
    api, buyer_token, seller_token = sdk_api
    calls: list[tuple[Request, float]] = []
    monkeypatch.setattr(
        "marketworld.sdk._open_without_redirect", _bridge_to_test_client(api, calls),
    )
    buyer = MarketWorldClient("http://localhost", "run-api", buyer_token, timeout=3.0)
    seller = MarketWorldClient("http://localhost", "run-api", seller_token)

    assert buyer.protocol()["protocol_version"] == "1.1"
    assert buyer.observation()["run_id"] == "run-api"
    assert calls[0][0].get_header("Authorization") is None
    ask = seller.submit_order(
        order_id="ask-1",
        instrument_id="ACME",
        side=Side.SELL,
        price_ticks=105,
        quantity=2,
        idempotency_key="seller-ask-1",
    )
    bid = buyer.submit_order(
        order_id="bid-1",
        instrument_id="ACME",
        side="buy",
        price_ticks=110,
        quantity=1,
        idempotency_key="buyer-bid-1",
    )

    assert ask["accepted"] is True
    assert bid["accepted"] is True
    assert len(bid["trades"]) == 1
    assert seller.own_order("ask-1")["remaining_quantity"] == 1
    fills = seller.fills(sequence=1, trade_index=0, limit=16)
    assert len(fills["fills"]) == 1
    cancelled = seller.cancel_order("ask-1", idempotency_key="seller-cancel-1")
    assert cancelled["accepted"] is True
    assert seller.receipt("seller-cancel-1") == cancelled

    observation_request, timeout = calls[1]
    assert observation_request.full_url.endswith("/api/v1/runs/run-api/observation")
    assert observation_request.get_header("Authorization") == f"Bearer {buyer_token}"
    assert timeout == 3.0


def test_sdk_receipt_hides_internal_rejection_details(
    monkeypatch: pytest.MonkeyPatch,
    sdk_api: tuple[TestClient, str, str],
) -> None:
    api, buyer_token, seller_token = sdk_api
    monkeypatch.setattr(
        "marketworld.sdk._open_without_redirect", _bridge_to_test_client(api, []),
    )
    buyer = MarketWorldClient("http://localhost", "run-api", buyer_token)
    seller = MarketWorldClient("http://localhost", "run-api", seller_token)
    private_order_id = "seller-private-order"

    assert seller.submit_order(
        order_id=private_order_id,
        instrument_id="ACME",
        side="sell",
        price_ticks=105,
        quantity=1,
        idempotency_key="seller-private-order-action",
    )["accepted"]
    rejected = buyer.submit_order(
        order_id=private_order_id,
        instrument_id="ACME",
        side="buy",
        price_ticks=90,
        quantity=1,
        idempotency_key="buyer-collision-action",
    )
    replayed = buyer.receipt("buyer-collision-action")

    assert rejected["accepted"] is False
    assert rejected["error_message"] == "Action was rejected"
    assert private_order_id not in repr(rejected)
    assert replayed == rejected
    assert private_order_id not in repr(replayed)


def test_sdk_surfaces_http_status_without_echoing_credentials(
    monkeypatch: pytest.MonkeyPatch,
    sdk_api: tuple[TestClient, str, str],
) -> None:
    api, buyer_token, _ = sdk_api
    calls: list[tuple[Request, float]] = []
    monkeypatch.setattr(
        "marketworld.sdk._open_without_redirect", _bridge_to_test_client(api, calls),
    )
    buyer = MarketWorldClient("http://localhost", "run-api", buyer_token)
    buyer.submit_order(
        order_id="bid-1", instrument_id="ACME", side="buy", price_ticks=100,
        quantity=1, idempotency_key="same-key",
    )

    with pytest.raises(MarketWorldHTTPError) as raised:
        buyer.submit_order(
            order_id="different-order", instrument_id="ACME", side="buy",
            price_ticks=100, quantity=1, idempotency_key="same-key",
        )

    assert raised.value.status_code == 409
    assert "same-key" not in str(raised.value)
    assert buyer_token not in str(raised.value)


@pytest.mark.parametrize(
    "base_url",
    ["http://example.com", "http://user:password@example.com", "https://example.com?token=x"],
)
def test_sdk_rejects_unsafe_or_ambiguous_base_urls(base_url: str) -> None:
    with pytest.raises(ValueError):
        MarketWorldClient(base_url, "run-api", "participant-token")


def test_sdk_limits_and_json_response_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    client = MarketWorldClient("http://localhost:8000", "run-api", "participant-token")
    with pytest.raises(ValueError, match="sequence"):
        client.fills(sequence=0)
    with pytest.raises(ValueError, match="idempotency_key"):
        client.submit_order(
            order_id="bid", instrument_id="ACME", side="buy", price_ticks=1,
            quantity=1, idempotency_key="bad key",
        )

    monkeypatch.setattr(
        "marketworld.sdk._open_without_redirect",
        lambda request, *, timeout: _Response(200, b"[]"),
    )
    with pytest.raises(MarketWorldProtocolError, match="JSON object"):
        client.protocol()


def test_sdk_rejects_redirects_without_forwarding_bearer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    monkeypatch.setenv("no_proxy", "")
    monkeypatch.setattr("marketworld.sdk.build_opener", lambda *_: pytest.fail("proxy/TLS opener"))
    target_authorization: list[str | None] = []
    target_url = ""

    class TargetHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            target_authorization.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, _format: str, *args: object) -> None:
            return

    class RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(302)
            self.send_header("Location", target_url)
            self.end_headers()

        def log_message(self, _format: str, *args: object) -> None:
            return

    target_server = ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler)
    target_url = f"http://127.0.0.1:{target_server.server_address[1]}/steal"
    redirect_server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    target_thread = Thread(target=target_server.serve_forever, daemon=True)
    redirect_thread = Thread(target=redirect_server.serve_forever, daemon=True)
    target_thread.start()
    redirect_thread.start()
    try:
        client = MarketWorldClient(
            f"http://127.0.0.1:{redirect_server.server_address[1]}",
            "run-api",
            "sensitive-participant-token",
        )
        with pytest.raises(MarketWorldHTTPError) as raised:
            client.observation()
        assert raised.value.status_code == 302
        assert target_authorization == []
    finally:
        redirect_server.shutdown()
        target_server.shutdown()
        redirect_thread.join(timeout=2)
        target_thread.join(timeout=2)
        redirect_server.server_close()
        target_server.server_close()


def test_sdk_rejects_oversized_http_error_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MarketWorldClient("http://localhost:8000", "run-api", "participant-token")
    error = HTTPError(
        "http://localhost:8000/api/v1/protocol",
        500,
        "server error",
        None,
        BytesIO(b"x" * (MAX_RESPONSE_BYTES + 1)),
    )

    def raise_http_error(request: Request, *, timeout: float) -> _Response:
        raise error

    monkeypatch.setattr("marketworld.sdk._open_without_redirect", raise_http_error)
    with pytest.raises(MarketWorldProtocolError, match="16 MiB"):
        client.protocol()
