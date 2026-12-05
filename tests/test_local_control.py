from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

import marketworld.api.local_control as local_control
from marketworld.api.local_control import (
    LocalControlAuthority,
    create_local_control_router,
)

HOST = "127.0.0.1:8000"
ORIGIN = f"http://{HOST}"
BOOTSTRAP = "B" * 43
TOKEN_A = "A" * 43
TOKEN_B = "C" * 43
CSRF_HEADER = local_control.CSRF_HEADER_NAME


class FakeBackend:
    def __init__(self) -> None:
        self.created: list[tuple[object, dict[str, str], str]] = []
        self.advances: list[tuple[int, int]] = []
        self.advance_error: Exception | None = None

    def create_run(
        self,
        manifest: object,
        participant_tokens: dict[str, str],
        idempotency_key: str,
    ) -> dict[str, object]:
        self.created.append((manifest, participant_tokens, idempotency_key))
        run_id = manifest.run_id
        return {
            "run_id": run_id,
            "status": "running",
            "participant_tokens": {"backend-must-not-control": "x"},
            "database_path": "private.sqlite3",
        }

    def status(self) -> dict[str, object]:
        return {
            "run_id": "run-local",
            "status": "running",
            "current_tick": 3,
            "duration_ticks": 100,
            "market_revision": 9,
            "database_path": "private.sqlite3",
            "participant_tokens": {"agent-a": TOKEN_A},
        }

    def results(self) -> dict[str, object]:
        return {
            "run_id": "run-local",
            "status": "completed",
            "participants": [
                {"participant_id": "agent-a", "metrics": {"sharpe": 1.25}},
            ],
            "operator_token": "must-not-be-returned",
            "database_path": "private.sqlite3",
        }

    def advance(self, until_tick: int, max_events: int) -> dict[str, object]:
        if self.advance_error is not None:
            raise self.advance_error
        self.advances.append((until_tick, max_events))
        return {
            "run_id": "run-local",
            "status": "running",
            "current_tick": until_tick,
            "duration_ticks": 100,
            "market_revision": 12,
            "database_path": "private.sqlite3",
        }


def _app(backend: FakeBackend | None = None) -> tuple[TestClient, FakeBackend]:
    selected = backend or FakeBackend()
    app = FastAPI()
    app.include_router(
        create_local_control_router(
            selected,
            BOOTSTRAP,
            LocalControlAuthority(HOST, ORIGIN),
        )
    )
    return TestClient(app), selected


def _headers(**extra: str) -> dict[str, str]:
    return {"Host": HOST, "Origin": ORIGIN, **extra}


def _manifest() -> dict[str, Any]:
    return {
        "run_id": "run-local",
        "seed": 7,
        "duration_ticks": 100,
        "instruments": [
            {"instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100},
        ],
        "participants": [
            {"participant_id": "agent-a", "cash_minor": 10_000},
            {"participant_id": "agent-b", "cash_minor": 10_000},
        ],
    }


def test_local_routes_publish_error_status_and_model_contracts() -> None:
    client, _ = _app()
    openapi = client.app.openapi()
    expected_statuses = {
        ("/local", "get"): {"400", "403", "421", "500"},
        ("/api/v1/local/session", "get"): {"400", "401", "403", "421", "500"},
        ("/api/v1/local/session", "post"): {
            "400", "401", "403", "413", "415", "421", "422", "500",
        },
        ("/api/v1/local/runs/current/advance", "post"): {
            "400", "401", "403", "409", "413", "415", "421", "422", "500", "503",
        },
        ("/api/v1/local/runs", "post"): {
            "400", "401", "403", "409", "413", "415", "421", "422", "500", "503",
        },
        ("/api/v1/local/runs/current", "get"): {
            "400", "401", "403", "421", "500", "503",
        },
        ("/api/v1/local/runs/current/results", "get"): {
            "400", "401", "403", "421", "500", "503",
        },
    }
    for (path, method), expected in expected_statuses.items():
        responses = openapi["paths"][path][method]["responses"]
        assert expected <= responses.keys()
        for status in expected:
            content = responses[status]["content"]["application/json"]["schema"]
            model = "ApiError" if status == "500" else "LocalApiError"
            assert content["$ref"] == f"#/components/schemas/{model}"

    local_error_codes = {
        "local_query_not_allowed",
        "local_host_mismatch",
        "local_origin_rejected",
        "local_session_required",
        "bootstrap_rejected",
        "json_content_type_required",
        "invalid_content_length",
        "request_body_too_large",
        "invalid_json",
        "invalid_request",
        "csrf_rejected",
        "advance_conflict",
        "advance_unavailable",
        "idempotency_key_required",
        "idempotency_key_mismatch",
        "run_creation_conflict",
        "run_creation_unavailable",
        "run_status_unavailable",
        "run_results_unavailable",
    }
    schema_codes = set(
        openapi["components"]["schemas"]["LocalApiError"]
        ["properties"]["code"]["enum"]
    )
    assert schema_codes == local_error_codes


def _exchange(client: TestClient, *, exchange_id: str = "exchange-id-123456") -> Any:
    return client.post(
        "/api/v1/local/session",
        headers=_headers(),
        json={
            "bootstrap_capability": BOOTSTRAP,
            "exchange_id": exchange_id,
        },
    )


def _create_request(client: TestClient, csrf: str, *, tokens: dict[str, str] | None = None):
    manifest = _manifest()
    response = client.post(
        "/api/v1/local/runs",
        headers=_headers(
            **{
                "X-MarketWorld-CSRF-Token": csrf,
                "Idempotency-Key": manifest["run_id"],
            },
        ),
        json={
            "manifest": manifest,
            "participant_tokens": tokens or {"agent-a": TOKEN_A, "agent-b": TOKEN_B},
        },
    )
    return response


def test_authority_requires_exact_loopback_host_and_origin() -> None:
    for host, origin in (
        ("localhost:8000", "http://localhost:8000"),
        ("127.0.0.1:0", "http://127.0.0.1:0"),
        ("127.0.0.1:8000", "http://127.0.0.1:8000/"),
        ("127.0.0.1:8000", "https://127.0.0.1:8000"),
    ):
        try:
            LocalControlAuthority(host, origin)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted invalid authority: {host!r} {origin!r}")


def test_local_page_is_no_store_csp_protected_and_uses_safe_dom_output() -> None:
    client, _ = _app()
    response = client.get("/local", headers={"Host": HOST})

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "access-control-allow-origin" not in response.headers
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "script-src 'nonce-" in response.headers["content-security-policy"]
    assert "crypto.getRandomValues" in response.text
    assert "textContent" in response.text
    assert "Retry session exchange" in response.text
    assert "Connect using CLI capability" in response.text
    assert "Recover existing session" in response.text
    assert "Advance simulation clock" in response.text
    assert "/api/v1/local/runs/current/advance" in response.text
    assert "recovers the existing session from its HttpOnly cookie" in response.text
    assert "expires after 2 hours" in response.text
    assert "location.hash" not in response.text
    assert "URLSearchParams" not in response.text
    assert "innerHTML" not in response.text
    assert "localStorage" not in response.text
    assert "sessionStorage" not in response.text
    assert BOOTSTRAP not in response.text


def test_every_control_route_rejects_query_parameters() -> None:
    client, backend = _app()
    page = client.get(f"/local?bootstrap={BOOTSTRAP}", headers={"Host": HOST})
    exchange = client.post(
        f"/api/v1/local/session?bootstrap={BOOTSTRAP}",
        headers=_headers(),
        json={"bootstrap_capability": BOOTSTRAP, "exchange_id": "exchange-id-123456"},
    )

    assert page.status_code == 400
    assert exchange.status_code == 400
    assert BOOTSTRAP not in page.text
    assert BOOTSTRAP not in exchange.text
    assert _exchange(client).status_code == 200
    csrf = _exchange(client).json()["csrf_token"]

    create = client.post(
        "/api/v1/local/runs?token=must-not-be-accepted",
        headers=_headers(
            **{
                "X-MarketWorld-CSRF-Token": csrf,
                "Idempotency-Key": "run-local",
            },
        ),
        json={"manifest": _manifest(), "participant_tokens": {"agent-a": TOKEN_A}},
    )
    status = client.get("/api/v1/local/runs/current?token=must-not-be-accepted", headers=_headers())
    results = client.get(
        "/api/v1/local/runs/current/results?token=must-not-be-accepted",
        headers=_headers(),
    )
    recovered = client.get("/api/v1/local/session?token=must-not-be-accepted", headers=_headers())
    advance = client.post(
        "/api/v1/local/runs/current/advance?token=must-not-be-accepted",
        headers=_headers(**{"X-MarketWorld-CSRF-Token": csrf}),
        json={"until_tick": 50, "max_events": 100},
    )

    assert create.status_code == 400
    assert status.status_code == 400
    assert results.status_code == 400
    assert recovered.status_code == 400
    assert advance.status_code == 400
    assert backend.created == []
    assert backend.advances == []


def test_session_recovery_rotates_csrf_and_invalidates_the_previous_token() -> None:
    client, backend = _app()
    initial = _exchange(client)
    assert initial.status_code == 200
    old_csrf = initial.json()["csrf_token"]

    recovered = client.get("/api/v1/local/session", headers=_headers())

    assert recovered.status_code == 200
    assert recovered.headers["cache-control"] == "no-store"
    new_csrf = recovered.json()["csrf_token"]
    assert new_csrf != old_csrf
    assert 0 < recovered.json()["expires_in_seconds"] <= local_control.SESSION_TTL_SECONDS

    stale_write = _create_request(client, old_csrf)
    current_write = _create_request(client, new_csrf)

    assert stale_write.status_code == 403
    assert current_write.status_code == 200
    assert len(backend.created) == 1


def test_session_recovery_requires_cookie_and_same_origin() -> None:
    client, backend = _app()
    initial = _exchange(client)
    assert initial.status_code == 200
    old_csrf = initial.json()["csrf_token"]

    cross_origin = client.get(
        "/api/v1/local/session",
        headers={"Host": HOST, "Origin": "http://evil.example"},
    )
    wrong_host = client.get(
        "/api/v1/local/session",
        headers={"Host": "evil.example", "Origin": ORIGIN},
    )

    assert cross_origin.status_code == 403
    assert wrong_host.status_code == 421
    assert _create_request(client, old_csrf).status_code == 200
    assert len(backend.created) == 1

    client.cookies.clear()
    missing_cookie = client.get("/api/v1/local/session", headers=_headers())
    assert missing_cookie.status_code == 401


def test_rejects_wrong_host_and_ignores_forwarded_host() -> None:
    client, _ = _app()
    wrong_host = client.post(
        "/api/v1/local/session",
        headers={"Host": "evil.example", "Origin": ORIGIN},
        json={"bootstrap_capability": BOOTSTRAP, "exchange_id": "exchange-id-123456"},
    )
    forwarded_only = client.post(
        "/api/v1/local/session",
        headers={
            "Host": "evil.example",
            "Origin": ORIGIN,
            "X-Forwarded-Host": HOST,
            "Forwarded": f"host={HOST};proto=http",
        },
        json={"bootstrap_capability": BOOTSTRAP, "exchange_id": "exchange-id-123456"},
    )

    assert wrong_host.status_code == 421
    assert forwarded_only.status_code == 421


def test_rejects_cross_origin_bootstrap_and_same_host_spoof() -> None:
    client, _ = _app()
    response = client.post(
        "/api/v1/local/session",
        headers={"Host": HOST, "Origin": "http://evil.example"},
        json={"bootstrap_capability": BOOTSTRAP, "exchange_id": "exchange-id-123456"},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "local_origin_rejected"


def test_bootstrap_is_single_exchange_and_retry_is_idempotent() -> None:
    client, _ = _app()
    first = _exchange(client)
    repeated = _exchange(client)
    second_exchange = _exchange(client, exchange_id="another-exchange-id-123")

    assert first.status_code == 200
    assert first.json()["expires_in_seconds"] == int(local_control.SESSION_TTL_SECONDS)
    assert local_control.SESSION_TTL_SECONDS == 2 * 60 * 60
    assert "httponly" in first.headers["set-cookie"].lower()
    assert "samesite=strict" in first.headers["set-cookie"].lower()
    assert repeated.status_code == 200
    assert repeated.json()["csrf_token"] == first.json()["csrf_token"]
    assert repeated.headers["set-cookie"] == first.headers["set-cookie"]
    assert second_exchange.status_code == 401
    assert BOOTSTRAP not in first.text


def test_rejects_expired_bootstrap_capability(monkeypatch) -> None:
    current = 100.0
    monkeypatch.setattr(local_control.time, "monotonic", lambda: current)
    client, _ = _app()
    current += local_control.BOOTSTRAP_TTL_SECONDS + 1

    response = _exchange(client)

    assert response.status_code == 401
    assert response.json()["code"] == "bootstrap_rejected"


def test_create_requires_csrf_and_never_calls_backend_on_csrf_failure() -> None:
    client, backend = _app()
    session = _exchange(client)
    assert session.status_code == 200
    csrf = session.json()["csrf_token"]

    missing = client.post(
        "/api/v1/local/runs",
        headers=_headers(**{"Idempotency-Key": "run-local"}),
        json={"manifest": _manifest(), "participant_tokens": {"agent-a": TOKEN_A}},
    )
    wrong = _create_request(client, "bad-csrf")

    assert missing.status_code == 403
    assert wrong.status_code == 403
    assert backend.created == []
    assert csrf not in missing.text


def test_rejects_cross_origin_create_before_backend_call() -> None:
    client, backend = _app()
    session = _exchange(client)
    assert session.status_code == 200
    headers = {
        "Host": HOST,
        "Origin": "http://evil.example",
        "X-MarketWorld-CSRF-Token": session.json()["csrf_token"],
        "Idempotency-Key": "run-local",
    }
    response = client.post(
        "/api/v1/local/runs",
        headers=headers,
        json={"manifest": _manifest(), "participant_tokens": {"agent-a": TOKEN_A}},
    )

    assert response.status_code == 403
    assert backend.created == []


def test_expired_session_and_cookie_do_not_authorize_status() -> None:
    client, _ = _app()
    session = _exchange(client)
    assert session.status_code == 200
    client.cookies.clear()
    client.cookies.set(
        local_control.SESSION_COOKIE_NAME,
        "invalid-expired-cookie-value",
        domain="127.0.0.1",
        path="/api/v1/local",
    )

    response = client.get(
        "/api/v1/local/runs/current",
        headers=_headers(),
    )

    assert response.status_code == 401
    assert response.json()["code"] == "local_session_required"


def test_expired_session_is_rejected(monkeypatch) -> None:
    current = 100.0
    monkeypatch.setattr(local_control.time, "monotonic", lambda: current)
    client, _ = _app()
    session = _exchange(client)
    assert session.status_code == 200
    current += local_control.SESSION_TTL_SECONDS + 1

    response = client.get(
        "/api/v1/local/runs/current",
        headers=_headers(),
    )

    assert response.status_code == 401


def test_status_requires_same_origin_for_fetch_without_origin() -> None:
    client, _ = _app()
    session = _exchange(client)
    assert session.status_code == 200
    response = client.get(
        "/api/v1/local/runs/current",
        headers={"Host": HOST, "Sec-Fetch-Site": "cross-site"},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "local_origin_rejected"


def test_valid_create_returns_only_tokens_from_idempotent_request() -> None:
    client, backend = _app()
    session = _exchange(client)
    assert session.status_code == 200

    response = _create_request(client, session.json()["csrf_token"])

    assert response.status_code == 200
    assert response.json() == {
        "run_id": "run-local",
        "status": "running",
        "participant_tokens": {"agent-a": TOKEN_A, "agent-b": TOKEN_B},
    }
    assert len(backend.created) == 1
    manifest, tokens, idempotency_key = backend.created[0]
    assert manifest.run_id == "run-local"
    assert tokens == {"agent-a": TOKEN_A, "agent-b": TOKEN_B}
    assert idempotency_key == "run-local"
    assert "database_path" not in response.text
    assert "operator_token" not in response.text


def test_create_rejects_manifest_token_mismatch_without_echoing_secrets() -> None:
    client, backend = _app()
    session = _exchange(client)
    assert session.status_code == 200
    secret = "Z" * 43
    manifest = _manifest()
    response = client.post(
        "/api/v1/local/runs",
        headers=_headers(
            **{
                "X-MarketWorld-CSRF-Token": session.json()["csrf_token"],
                "Idempotency-Key": "run-local",
            },
        ),
        json={"manifest": manifest, "participant_tokens": {"agent-a": secret}},
    )

    assert response.status_code == 422
    assert secret not in response.text
    assert backend.created == []


def test_valid_status_and_results_are_narrowed_to_safe_fields() -> None:
    client, _ = _app()
    session = _exchange(client)
    assert session.status_code == 200
    headers = _headers()

    status = client.get("/api/v1/local/runs/current", headers=headers)
    results = client.get("/api/v1/local/runs/current/results", headers=headers)

    assert status.status_code == 200
    assert status.json() == {
        "run_id": "run-local",
        "status": "running",
        "current_tick": 3,
        "duration_ticks": 100,
        "market_revision": 9,
    }
    assert results.status_code == 200
    assert results.json() == {
        "run_id": "run-local",
        "status": "completed",
        "participants": [
            {"participant_id": "agent-a", "metrics": {"sharpe": 1.25}},
        ],
    }
    assert "operator_token" not in results.text
    assert "database_path" not in results.text


def test_body_size_limit_rejects_before_model_validation() -> None:
    client, backend = _app()
    session = _exchange(client)
    assert session.status_code == 200
    response = client.post(
        "/api/v1/local/runs",
        headers=_headers(
            **{
                "X-MarketWorld-CSRF-Token": session.json()["csrf_token"],
                "Idempotency-Key": "run-local",
                "Content-Length": str(local_control.MAX_CREATE_BODY_BYTES + 1),
                "Content-Type": "application/json",
            },
        ),
        content=json.dumps({"manifest": _manifest()}).encode(),
    )

    assert response.status_code == 413
    assert backend.created == []


def test_advance_moves_clock_and_returns_only_safe_status_fields() -> None:
    client, backend = _app()
    session = _exchange(client)
    assert session.status_code == 200
    response = client.post(
        "/api/v1/local/runs/current/advance",
        headers=_headers(**{"X-MarketWorld-CSRF-Token": session.json()["csrf_token"]}),
        json={"until_tick": 40, "max_events": 25},
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "access-control-allow-origin" not in response.headers
    assert response.json() == {
        "run_id": "run-local",
        "status": "running",
        "current_tick": 40,
        "duration_ticks": 100,
        "market_revision": 12,
    }
    assert backend.advances == [(40, 25)]
    assert "database_path" not in response.text


def test_advance_rejects_missing_csrf_and_cross_origin() -> None:
    client, backend = _app()
    session = _exchange(client)
    assert session.status_code == 200
    body = {"until_tick": 40, "max_events": 25}
    csrf = session.json()["csrf_token"]

    missing_csrf = client.post(
        "/api/v1/local/runs/current/advance",
        headers=_headers(),
        json=body,
    )
    wrong_csrf = client.post(
        "/api/v1/local/runs/current/advance",
        headers=_headers(**{"X-MarketWorld-CSRF-Token": "wrong-csrf-token"}),
        json=body,
    )
    cross_origin = client.post(
        "/api/v1/local/runs/current/advance",
        headers={
            "Host": HOST,
            "Origin": "http://evil.example",
            "X-MarketWorld-CSRF-Token": csrf,
        },
        json=body,
    )
    wrong_host = client.post(
        "/api/v1/local/runs/current/advance",
        headers={
            "Host": "evil.example",
            "Origin": ORIGIN,
            "X-MarketWorld-CSRF-Token": csrf,
        },
        json=body,
    )

    assert missing_csrf.status_code == 403
    assert wrong_csrf.status_code == 403
    assert cross_origin.status_code == 403
    assert wrong_host.status_code == 421
    assert backend.advances == []


def test_advance_rejects_invalid_bounds_shape_and_oversized_body() -> None:
    client, backend = _app()
    session = _exchange(client)
    assert session.status_code == 200
    csrf = session.json()["csrf_token"]
    invalid_bodies = (
        {"until_tick": -1, "max_events": 25},
        {"until_tick": 2**63, "max_events": 25},
        {"until_tick": 40, "max_events": 0},
        {"until_tick": 40, "max_events": 10_001},
        {"until_tick": True, "max_events": 25},
        {"until_tick": 40},
        {"until_tick": 40, "max_events": 25, "database_path": "private.sqlite3"},
    )
    for body in invalid_bodies:
        response = client.post(
            "/api/v1/local/runs/current/advance",
            headers=_headers(**{"X-MarketWorld-CSRF-Token": csrf}),
            json=body,
        )
        assert response.status_code == 422
    too_large = client.post(
        "/api/v1/local/runs/current/advance",
        headers=_headers(
            **{
                "X-MarketWorld-CSRF-Token": csrf,
                "Content-Type": "application/json",
                "Content-Length": str(local_control.MAX_ADVANCE_BODY_BYTES + 1),
            },
        ),
        content=b"{}",
    )

    assert too_large.status_code == 413
    assert backend.advances == []


def test_advance_conflicts_and_backend_failures_do_not_leak_details() -> None:
    client, backend = _app()
    session = _exchange(client)
    assert session.status_code == 200
    headers = _headers(**{"X-MarketWorld-CSRF-Token": session.json()["csrf_token"]})
    body = {"until_tick": 40, "max_events": 25}

    backend.advance_error = ValueError("private.sqlite3 secret details")
    conflict = client.post(
        "/api/v1/local/runs/current/advance", headers=headers, json=body,
    )
    backend.advance_error = RuntimeError("operator credential leaked")
    unavailable = client.post(
        "/api/v1/local/runs/current/advance", headers=headers, json=body,
    )

    assert conflict.status_code == 409
    assert unavailable.status_code == 503
    assert "private.sqlite3" not in conflict.text
    assert "operator credential" not in unavailable.text
    assert backend.advances == []
