"""Loopback-only browser control surface for a single trusted local run.

The router is intentionally independent of FastAPI application startup and the
run lifecycle implementation. The application must supply a backend that
serializes lifecycle operations and an authority derived from its configured
loopback listener. This module never reads forwarded headers and never logs
request bodies, participant tokens, bootstrap capabilities, or session values.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Protocol
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    ValidationError,
    model_validator,
)

from marketworld.api.schemas import ApiError
from marketworld.storage.v10_init import MAX_MANIFEST_BYTES, InitManifest
from marketworld.tokens import BASE64URL_TOKEN_PATTERN, is_base64url_token

BOOTSTRAP_TTL_SECONDS = 300.0
SESSION_TTL_SECONDS = 2 * 60 * 60.0
MAX_SESSION_BODY_BYTES = 2_048
MAX_CREATE_BODY_BYTES = MAX_MANIFEST_BYTES + 256 * 1024
MAX_ADVANCE_BODY_BYTES = 1_024
SESSION_COOKIE_NAME = "marketworld_local_session"
CSRF_HEADER_NAME = "x-marketworld-csrf-token"
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._~-]{1,128}$")

LocalErrorCode = Literal[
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
]


class LocalApiError(BaseModel):
    """Safe local-control error envelope with its actual response shape."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: LocalErrorCode
    detail: str


_LOCAL_ERROR_DESCRIPTIONS = {
    400: "The query, request body, or idempotency key is invalid.",
    401: "A local session or valid bootstrap capability is required.",
    403: "The same-origin or CSRF check failed.",
    409: "The requested run operation conflicts with its current state.",
    413: "The request body exceeds the route limit.",
    415: "The request must use application/json.",
    421: "The request Host does not match the configured loopback authority.",
    422: "The local request fields are invalid.",
    503: "The local run operation could not complete safely.",
}


def _local_error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """Describe route-local errors plus the application's generic 500 error."""
    responses: dict[int | str, dict[str, Any]] = {
        status: {
            "model": LocalApiError,
            "description": _LOCAL_ERROR_DESCRIPTIONS[status],
        }
        for status in statuses
    }
    responses[500] = {
        "model": ApiError,
        "description": "An unexpected service error occurred.",
    }
    return responses


def _local_html_error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """Describe JSON errors for the HTML page route without inheriting text/html."""
    responses = _local_error_responses(*statuses)
    for status, response in responses.items():
        schema_name = "ApiError" if status == 500 else "LocalApiError"
        response.pop("model", None)
        response["content"] = {
            "application/json": {
                "schema": {"$ref": f"#/components/schemas/{schema_name}"},
            },
        }
    return responses


class LocalControlBackend(Protocol):
    """Synchronous backend boundary; implementations own lifecycle locking."""

    def create_run(
        self,
        manifest: InitManifest,
        participant_tokens: dict[str, str],
        idempotency_key: str,
    ) -> dict[str, object]: ...

    def status(self) -> dict[str, object]: ...

    def results(self) -> dict[str, object]: ...

    def advance(self, until_tick: int, max_events: int) -> dict[str, object]: ...


@dataclass(frozen=True, slots=True)
class LocalControlAuthority:
    """Exact configured HTTP authority for the loopback preview listener."""

    host: str
    origin: str

    def __post_init__(self) -> None:
        match = re.fullmatch(r"127\.0\.0\.1:([0-9]{1,5})", self.host)
        if match is None:
            raise ValueError("local control host must be 127.0.0.1:<port>")
        port = int(match.group(1))
        if not 1 <= port <= 65535:
            raise ValueError("local control port must be between 1 and 65535")
        parsed = urlsplit(self.origin)
        if (
            parsed.scheme != "http"
            or parsed.netloc != self.host
            or parsed.path
            or parsed.query
            or parsed.fragment
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError("local control origin must exactly match its HTTP host")


class BootstrapExchange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    bootstrap_capability: SecretStr = Field(min_length=43, max_length=512)
    exchange_id: Annotated[
        str, StringConstraints(min_length=16, max_length=128, pattern=_REQUEST_ID_PATTERN.pattern)
    ]

    @model_validator(mode="after")
    def _capability_is_random_token_shaped(self) -> BootstrapExchange:
        capability = self.bootstrap_capability.get_secret_value()
        if not is_base64url_token(capability):
            raise ValueError("bootstrap capability must be a base64url random token")
        return self


class CreateRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    manifest: InitManifest
    participant_tokens: dict[str, SecretStr] = Field(min_length=1, max_length=1024)

    @model_validator(mode="after")
    def _tokens_match_manifest(self) -> CreateRunRequest:
        participant_ids = {item.participant_id for item in self.manifest.participants}
        supplied_ids = set(self.participant_tokens)
        if supplied_ids != participant_ids:
            raise ValueError("participant token IDs must exactly match the manifest")
        token_values = [token.get_secret_value() for token in self.participant_tokens.values()]
        if len(token_values) != len(set(token_values)):
            raise ValueError("participant tokens must be unique")
        if any(
            not is_base64url_token(value)
            for value in token_values
        ):
            raise ValueError("participant tokens must be base64url random tokens")
        return self


class AdvanceRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    until_tick: int = Field(ge=0, le=2**63 - 1)
    max_events: int = Field(ge=1, le=10_000)


class LocalSessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    csrf_token: str
    expires_in_seconds: int


class LocalCreateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    run_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    status: Annotated[str, StringConstraints(min_length=1, max_length=32)]
    participant_tokens: dict[
        Annotated[str, StringConstraints(min_length=1, max_length=128)],
        Annotated[
            str,
            StringConstraints(
                min_length=43, max_length=128, pattern=BASE64URL_TOKEN_PATTERN.pattern,
            ),
        ],
    ] = Field(min_length=1, max_length=1024)


class LocalStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    run_id: Annotated[str, StringConstraints(min_length=1, max_length=128)] | None = None
    status: Annotated[str, StringConstraints(min_length=1, max_length=32)]
    current_tick: int | None = Field(default=None, ge=0, le=2**63 - 1)
    duration_ticks: int | None = Field(default=None, ge=0, le=2**63 - 1)
    market_revision: int | None = Field(default=None, ge=0, le=2**63 - 1)


class LocalResultParticipant(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    participant_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    metrics: dict[
        Annotated[str, StringConstraints(min_length=1, max_length=128)],
        int | float | None,
    ] = Field(max_length=64)


class LocalResultsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    run_id: Annotated[str, StringConstraints(min_length=1, max_length=128)] | None = None
    status: Annotated[str, StringConstraints(min_length=1, max_length=32)]
    participants: list[LocalResultParticipant] = Field(default_factory=list, max_length=1024)


@dataclass(slots=True)
class _Session:
    cookie_value: str
    csrf_token: str
    expires_at: float


@dataclass(frozen=True, slots=True)
class _ExchangeRedemption:
    exchange_id_digest: bytes
    session: _Session


class _LocalControlState:
    def __init__(self, bootstrap_capability: str) -> None:
        if not is_base64url_token(bootstrap_capability):
            raise ValueError("bootstrap capability must be 43 to 128 base64url characters")
        self._bootstrap_digest = hashlib.sha256(
            bootstrap_capability.encode("utf-8"),
        ).digest()
        self._bootstrap_expires_at = time.monotonic() + BOOTSTRAP_TTL_SECONDS
        self._bootstrap_consumed = False
        self._redemption: _ExchangeRedemption | None = None
        self._sessions: dict[bytes, _Session] = {}
        self._lock = asyncio.Lock()

    async def exchange(self, capability: str, exchange_id: str) -> _Session | None:
        now = time.monotonic()
        capability_digest = hashlib.sha256(capability.encode("utf-8")).digest()
        exchange_digest = hashlib.sha256(exchange_id.encode("ascii")).digest()
        async with self._lock:
            redemption = self._redemption
            if redemption is not None:
                same_exchange = hmac.compare_digest(
                    redemption.exchange_id_digest, exchange_digest,
                )
                same_capability = hmac.compare_digest(
                    self._bootstrap_digest, capability_digest,
                )
                if (
                    same_exchange
                    and same_capability
                    and redemption.session.expires_at > now
                ):
                    return redemption.session
                return None

            matches = hmac.compare_digest(self._bootstrap_digest, capability_digest)
            if (
                not matches
                or self._bootstrap_consumed
                or now >= self._bootstrap_expires_at
            ):
                return None

            session = _Session(
                cookie_value=secrets.token_urlsafe(32),
                csrf_token=secrets.token_urlsafe(32),
                expires_at=now + SESSION_TTL_SECONDS,
            )
            self._bootstrap_consumed = True
            self._redemption = _ExchangeRedemption(exchange_digest, session)
            self._sessions[hashlib.sha256(session.cookie_value.encode("ascii")).digest()] = (
                session
            )
            return session

    async def session_for(self, cookie_value: str | None) -> _Session | None:
        if not cookie_value or len(cookie_value) > 256:
            return None
        digest = hashlib.sha256(cookie_value.encode("utf-8")).digest()
        now = time.monotonic()
        async with self._lock:
            session = self._sessions.get(digest)
            if session is None or session.expires_at <= now:
                self._sessions.pop(digest, None)
                return None
            return session

    async def rotate_csrf(self, cookie_value: str | None) -> _Session | None:
        if not cookie_value or len(cookie_value) > 256:
            return None
        digest = hashlib.sha256(cookie_value.encode("utf-8")).digest()
        now = time.monotonic()
        async with self._lock:
            session = self._sessions.get(digest)
            if session is None or session.expires_at <= now:
                self._sessions.pop(digest, None)
                return None
            session.csrf_token = secrets.token_urlsafe(32)
            return session


def _error(status: int, code: LocalErrorCode, detail: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"code": code, "detail": detail},
        headers={"Cache-Control": "no-store"},
    )


def _reject_query(request: Request) -> JSONResponse | None:
    if request.url.query:
        return _error(400, "local_query_not_allowed", "Query parameters are not accepted")
    return None


def _check_host(request: Request, authority: LocalControlAuthority) -> JSONResponse | None:
    if request.headers.get("host") != authority.host:
        return _error(421, "local_host_mismatch", "Use the configured loopback address")
    return None


def _check_origin(
    request: Request,
    authority: LocalControlAuthority,
    *,
    unsafe: bool,
) -> JSONResponse | None:
    origin = request.headers.get("origin")
    if unsafe:
        if origin != authority.origin:
            return _error(403, "local_origin_rejected", "Same-origin request required")
        return None
    if origin is not None:
        if origin != authority.origin:
            return _error(403, "local_origin_rejected", "Same-origin request required")
        return None
    # Browsers omit Origin on some same-origin GETs. Fetch Metadata is the
    # fallback; cross-site requests are rejected even if the Origin is absent.
    if request.headers.get("sec-fetch-site") != "same-origin":
        return _error(403, "local_origin_rejected", "Same-origin request required")
    return None


def _check_local_request(
    request: Request,
    authority: LocalControlAuthority,
    *,
    unsafe: bool,
) -> JSONResponse | None:
    host_error = _check_host(request, authority)
    if host_error is not None:
        return host_error
    return _check_origin(request, authority, unsafe=unsafe)


def _json_no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")


async def _read_json_limited(request: Request, maximum: int) -> object:
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise _RequestFailure(415, "json_content_type_required", "JSON content type required")
    content_length = request.headers.get("content-length")
    if content_length is not None:
        if not content_length.isdecimal():
            raise _RequestFailure(400, "invalid_content_length", "Invalid request length")
        if int(content_length) > maximum:
            raise _RequestFailure(413, "request_body_too_large", "Request body is too large")

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > maximum:
            raise _RequestFailure(413, "request_body_too_large", "Request body is too large")
        body.extend(chunk)
    try:
        return json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_json_no_duplicate_keys,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        raise _RequestFailure(400, "invalid_json", "Request body must be valid JSON") from None


class _RequestFailure(Exception):
    def __init__(self, status: int, code: LocalErrorCode, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail


def _validate_model(model: type[BaseModel], payload: object) -> BaseModel:
    try:
        if not isinstance(payload, dict):
            raise ValueError("body must be a JSON object")
        return model.model_validate(payload)
    except (ValidationError, ValueError, TypeError):
        # Do not return Pydantic's input values: create payloads contain secrets.
        raise _RequestFailure(422, "invalid_request", "Request fields are invalid") from None


def _script_page() -> tuple[str, str]:
    nonce = secrets.token_urlsafe(18)
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MarketWorld Local Preview</title>
</head><body>
<main><h1>MarketWorld Local Preview</h1>
<p>This page controls one trusted local run. Participant tokens stay in memory until copied.
After refresh, the page recovers the existing session from its HttpOnly cookie. The operator
session expires after {int(SESSION_TTL_SECONDS / 3600)} hours; after expiry or a server restart,
restart the local server and paste its new one-time capability. Credentials are never accepted
in a URL.</p>
<label for="bootstrap">One-time capability printed by the CLI, needed for a new
server session</label>
<input id="bootstrap" type="password" autocomplete="off" spellcheck="false">
<button id="connect">Connect using CLI capability</button>
<button id="recover">Recover existing session</button>
<button id="retry-session" disabled>Retry session exchange</button>
<label for="manifest">Run manifest JSON</label>
<textarea id="manifest" rows="24" cols="100" spellcheck="false">
{{"run_id":"local-demo","seed":1,"duration_ticks":100,
 "instruments":[{{"instrument_id":"ACME","name":"ACME","initial_price_ticks":100}}],
 "participants":[{{"participant_id":"agent-a","cash_minor":100000}},
                 {{"participant_id":"agent-b","cash_minor":100000}}]}}
</textarea>
<p><button id="create">Create and start</button>
<button id="retry" disabled>Retry same request</button>
<button id="refresh">Refresh status/results</button></p>
<label for="until-tick">Advance to target tick</label>
<input id="until-tick" type="number" min="0" max="9007199254740991" step="1" value="100">
<label for="max-events">Maximum events per advance</label>
<input id="max-events" type="number" min="1" max="10000" step="1" value="1000">
<button id="advance">Advance simulation clock</button>
<pre id="status" aria-live="polite"></pre><pre id="credentials" aria-live="polite"></pre></main>
<script nonce="{nonce}">
(() => {{
  const statusNode = document.getElementById("status");
  const credentialsNode = document.getElementById("credentials");
  const manifestNode = document.getElementById("manifest");
  const bootstrapNode = document.getElementById("bootstrap");
  let csrfToken = null;
  let pending = null;
  let pendingExchange = null;
  const b64url = (bytes) => {{
    let binary = "";
    for (const byte of bytes) binary += String.fromCharCode(byte);
    return btoa(binary).replace(/\\+/g, "-").replace(/\\//g, "_").replace(/=+$/g, "");
  }};
  const randomToken = () => {{
    const bytes = new Uint8Array(32);
    crypto.getRandomValues(bytes);
    return b64url(bytes);
  }};
  const show = (node, value) => {{
    node.textContent = JSON.stringify(value, null, 2);
  }};
  const api = async (path, options = {{}}) => {{
    const response = await fetch(path, {{credentials: "same-origin", ...options}});
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Local control request failed");
    return payload;
  }};
  const exchangePendingBootstrap = async () => {{
    if (!pendingExchange) {{
      throw new Error("Enter a one-time capability printed by the local CLI");
    }}
    document.getElementById("retry-session").disabled = false;
    const session = await api("/api/v1/local/session", {{
      method: "POST", headers: {{"Content-Type": "application/json"}},
      body: JSON.stringify(pendingExchange)
    }});
    csrfToken = session.csrf_token;
    pendingExchange = null;
    bootstrapNode.value = "";
    document.getElementById("retry-session").disabled = true;
    statusNode.textContent = "Local operator session ready.";
  }};
  const beginBootstrapExchange = async (capability) => {{
    const exchangeBytes = new Uint8Array(24);
    crypto.getRandomValues(exchangeBytes);
    pendingExchange = {{bootstrap_capability: capability, exchange_id: b64url(exchangeBytes)}};
    await exchangePendingBootstrap();
  }};
  const recoverSession = async () => {{
    const session = await api("/api/v1/local/session");
    csrfToken = session.csrf_token;
    statusNode.textContent = "Recovered the existing local operator session.";
  }};
  const create = async () => {{
    if (!csrfToken) throw new Error("Open the one-time local control URL first");
    if (!pending) {{
      const manifest = JSON.parse(manifestNode.value);
      const participantTokens = {{}};
      for (const participant of manifest.participants || []) {{
        participantTokens[participant.participant_id] = randomToken();
      }}
      pending = {{manifest, participant_tokens: participantTokens}};
      document.getElementById("retry").disabled = false;
    }}
    const result = await api("/api/v1/local/runs", {{
      method: "POST",
      headers: {{"Content-Type": "application/json", "X-MarketWorld-CSRF-Token": csrfToken,
                 "Idempotency-Key": pending.manifest.run_id}},
      body: JSON.stringify(pending)
    }});
    show(credentialsNode, result.participant_tokens);
    show(statusNode, result);
  }};
  const refresh = async () => {{
    if (!csrfToken) throw new Error("Local operator session is not active");
    const headers = {{"X-MarketWorld-CSRF-Token": csrfToken}};
    const status = await api("/api/v1/local/runs/current", {{headers}});
    show(statusNode, status);
    if (status.status === "completed") {{
      const results = await api(
        "/api/v1/local/runs/current/results", {{headers}},
      );
      show(credentialsNode, results);
    }}
  }};
  const advance = async () => {{
    if (!csrfToken) throw new Error("Recover the local operator session first");
    const untilTick = Number(document.getElementById("until-tick").value);
    const maxEvents = Number(document.getElementById("max-events").value);
    if (!Number.isSafeInteger(untilTick) || untilTick < 0) {{
      throw new Error("Target tick must be a non-negative safe integer");
    }}
    if (!Number.isSafeInteger(maxEvents) || maxEvents < 1 || maxEvents > 10000) {{
      throw new Error("Maximum events must be an integer from 1 to 10000");
    }}
    await api("/api/v1/local/runs/current/advance", {{
      method: "POST",
      headers: {{"Content-Type": "application/json", "X-MarketWorld-CSRF-Token": csrfToken}},
      body: JSON.stringify({{until_tick: untilTick, max_events: maxEvents}})
    }});
    await refresh();
  }};
  document.getElementById("create").addEventListener("click", async () => {{
    try {{ await create(); }} catch (error) {{ statusNode.textContent = String(error); }}
  }});
  document.getElementById("retry").addEventListener("click", async () => {{
    try {{ await create(); }} catch (error) {{ statusNode.textContent = String(error); }}
  }});
  document.getElementById("refresh").addEventListener("click", async () => {{
    try {{ await refresh(); }} catch (error) {{ statusNode.textContent = String(error); }}
  }});
  document.getElementById("advance").addEventListener("click", async () => {{
    try {{ await advance(); }} catch (error) {{ statusNode.textContent = String(error); }}
  }});
  document.getElementById("connect").addEventListener("click", async () => {{
    try {{
      await beginBootstrapExchange(bootstrapNode.value);
    }} catch (error) {{
      statusNode.textContent = String(error);
    }}
  }});
  document.getElementById("recover").addEventListener("click", async () => {{
    try {{
      await recoverSession();
    }} catch (error) {{
      statusNode.textContent = String(error);
    }}
  }});
  document.getElementById("retry-session").addEventListener("click", async () => {{
    try {{
      await exchangePendingBootstrap();
    }} catch (error) {{
      statusNode.textContent = String(error);
    }}
  }});
  recoverSession().catch(() => {{
    statusNode.textContent = "No active session. Paste the one-time capability " +
      "printed by the local CLI.";
  }});
}})();
</script></body></html>"""
    csp = (
        "default-src 'none'; "
        f"script-src 'nonce-{nonce}'; "
        "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    )
    return html, csp


def create_local_control_router(
    backend: LocalControlBackend,
    bootstrap_capability: str,
    authority: LocalControlAuthority,
) -> APIRouter:
    """Create a local-only router; the caller mounts it on the application.

    ``authority`` must come from the configured listener, never from request
    headers. The caller is responsible for serving only on loopback and for
    acquiring the process-wide lifecycle lock before mounting this router.
    """
    state = _LocalControlState(bootstrap_capability)
    router = APIRouter()

    @router.get(
        "/local",
        response_class=HTMLResponse,
        responses=_local_html_error_responses(400, 403, 421),
    )
    async def local_page(request: Request) -> Response:
        query_error = _reject_query(request)
        if query_error is not None:
            return query_error
        error = _check_host(request, authority)
        if error is not None:
            return error
        origin_error = _check_origin(request, authority, unsafe=False)
        if origin_error is not None and (
            request.headers.get("origin") is not None
            or request.headers.get("sec-fetch-site") not in {None, "none"}
        ):
            return origin_error
        page, csp = _script_page()
        return HTMLResponse(
            page,
            headers={
                "Content-Security-Policy": csp,
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-store",
            },
        )

    @router.get(
        "/api/v1/local/session",
        response_model=LocalSessionResponse,
        responses=_local_error_responses(400, 401, 403, 421),
    )
    async def recover_session(request: Request, response: Response) -> Any:
        query_error = _reject_query(request)
        if query_error is not None:
            return query_error
        error = _check_local_request(request, authority, unsafe=False)
        if error is not None:
            return error
        session = await state.rotate_csrf(request.cookies.get(SESSION_COOKIE_NAME))
        if session is None:
            return _error(
                401, "local_session_required", "Local session is missing or expired",
            )
        response.headers["Cache-Control"] = "no-store"
        return LocalSessionResponse(
            csrf_token=session.csrf_token,
            expires_in_seconds=max(
                0, int(session.expires_at - time.monotonic()),
            ),
        )

    @router.post(
        "/api/v1/local/session",
        response_model=LocalSessionResponse,
        responses=_local_error_responses(400, 401, 403, 413, 415, 421, 422),
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {
                    "schema": BootstrapExchange.model_json_schema(),
                }},
            },
        },
    )
    async def exchange_session(request: Request, response: Response) -> Any:
        query_error = _reject_query(request)
        if query_error is not None:
            return query_error
        error = _check_local_request(request, authority, unsafe=True)
        if error is not None:
            return error
        try:
            payload = await _read_json_limited(request, MAX_SESSION_BODY_BYTES)
            body = _validate_model(BootstrapExchange, payload)
        except _RequestFailure as failure:
            return _error(failure.status, failure.code, failure.detail)
        assert isinstance(body, BootstrapExchange)
        session = await state.exchange(
            body.bootstrap_capability.get_secret_value(), body.exchange_id,
        )
        if session is None:
            return _error(
                401,
                "bootstrap_rejected",
                "Local bootstrap capability is invalid or expired",
            )
        response.headers["Cache-Control"] = "no-store"
        parsed_origin = urlsplit(authority.origin)
        response.set_cookie(
            SESSION_COOKIE_NAME,
            session.cookie_value,
            max_age=int(SESSION_TTL_SECONDS),
            httponly=True,
            secure=parsed_origin.scheme == "https",
            samesite="strict",
            path="/api/v1/local",
        )
        return LocalSessionResponse(
            csrf_token=session.csrf_token,
            expires_in_seconds=int(SESSION_TTL_SECONDS),
        )

    async def authorized_session(
        request: Request,
    ) -> tuple[_Session | None, JSONResponse | None]:
        query_error = _reject_query(request)
        if query_error is not None:
            return None, query_error
        error = _check_local_request(
            request,
            authority,
            unsafe=request.method not in {"GET", "HEAD"},
        )
        if error is not None:
            return None, error
        session = await state.session_for(request.cookies.get(SESSION_COOKIE_NAME))
        if session is None:
            return None, _error(
                401, "local_session_required", "Local session is missing or expired",
            )
        if request.method not in {"GET", "HEAD"}:
            provided = request.headers.get(CSRF_HEADER_NAME, "")
            if (
                len(provided) != 43
                or not is_base64url_token(provided)
                or not hmac.compare_digest(provided, session.csrf_token)
            ):
                return None, _error(403, "csrf_rejected", "CSRF token is missing or invalid")
        return session, None

    @router.post(
        "/api/v1/local/runs/current/advance",
        response_model=LocalStatusResponse,
        responses=_local_error_responses(400, 401, 403, 409, 413, 415, 421, 422, 503),
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {
                    "schema": AdvanceRunRequest.model_json_schema(),
                }},
            },
        },
    )
    async def advance_run(request: Request, response: Response) -> Any:
        _, error = await authorized_session(request)
        if error is not None:
            return error
        response.headers["Cache-Control"] = "no-store"
        try:
            payload = await _read_json_limited(request, MAX_ADVANCE_BODY_BYTES)
            body = _validate_model(AdvanceRunRequest, payload)
        except _RequestFailure as failure:
            return _error(failure.status, failure.code, failure.detail)
        assert isinstance(body, AdvanceRunRequest)
        try:
            result = await run_in_threadpool(
                backend.advance,
                body.until_tick,
                body.max_events,
            )
        except ValueError:
            return _error(
                409, "advance_conflict", "The requested clock advance conflicts with run state",
            )
        except Exception:
            return _error(503, "advance_unavailable", "Clock advance did not complete")
        try:
            allowed = {
                key: result[key]
                for key in (
                    "run_id", "status", "current_tick", "duration_ticks", "market_revision",
                )
                if key in result
            }
            return LocalStatusResponse.model_validate(allowed)
        except Exception:
            return _error(503, "advance_unavailable", "Clock advance result is unavailable")

    @router.post(
        "/api/v1/local/runs",
        response_model=LocalCreateResponse,
        responses=_local_error_responses(400, 401, 403, 409, 413, 415, 421, 422, 503),
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {
                    "schema": CreateRunRequest.model_json_schema(),
                }},
            },
        },
    )
    async def create_run(request: Request, response: Response) -> Any:
        _, error = await authorized_session(request)
        if error is not None:
            return error
        response.headers["Cache-Control"] = "no-store"
        idempotency_key = request.headers.get("idempotency-key", "")
        if _REQUEST_ID_PATTERN.fullmatch(idempotency_key) is None:
            return _error(400, "idempotency_key_required", "A valid Idempotency-Key is required")
        try:
            payload = await _read_json_limited(request, MAX_CREATE_BODY_BYTES)
            body = _validate_model(CreateRunRequest, payload)
        except _RequestFailure as failure:
            return _error(failure.status, failure.code, failure.detail)
        assert isinstance(body, CreateRunRequest)
        if idempotency_key != body.manifest.run_id:
            return _error(
                409,
                "idempotency_key_mismatch",
                "Idempotency-Key must match manifest run_id",
            )
        tokens = {
            participant_id: secret.get_secret_value()
            for participant_id, secret in body.participant_tokens.items()
        }
        try:
            result = await run_in_threadpool(
                backend.create_run,
                body.manifest,
                tokens,
                idempotency_key,
            )
        except ValueError:
            return _error(
                409,
                "run_creation_conflict",
                "Run creation conflicts with existing state",
            )
        except Exception:
            return _error(503, "run_creation_unavailable", "Run creation did not complete")
        run_id = result.get("run_id")
        status = result.get("status")
        if (
            run_id != body.manifest.run_id
            or not isinstance(status, str)
            or not 1 <= len(status) <= 32
        ):
            return _error(503, "run_creation_unavailable", "Run creation result is unavailable")
        # Tokens come from this validated retry request. The backend response is
        # never trusted to re-disclose credentials or arbitrary internal fields.
        return LocalCreateResponse(
            run_id=run_id,
            status=status,
            participant_tokens=tokens,
        )

    @router.get(
        "/api/v1/local/runs/current",
        response_model=LocalStatusResponse,
        responses=_local_error_responses(400, 401, 403, 421, 503),
    )
    async def current_status(request: Request, response: Response) -> Any:
        _, error = await authorized_session(request)
        if error is not None:
            return error
        response.headers["Cache-Control"] = "no-store"
        try:
            result = await run_in_threadpool(backend.status)
            allowed = {
                key: result[key]
                for key in ("run_id", "status", "current_tick", "duration_ticks", "market_revision")
                if key in result
            }
            return LocalStatusResponse.model_validate(allowed)
        except Exception:
            return _error(503, "run_status_unavailable", "Run status is unavailable")

    @router.get(
        "/api/v1/local/runs/current/results",
        response_model=LocalResultsResponse,
        responses=_local_error_responses(400, 401, 403, 421, 503),
    )
    async def current_results(request: Request, response: Response) -> Any:
        _, error = await authorized_session(request)
        if error is not None:
            return error
        response.headers["Cache-Control"] = "no-store"
        try:
            result = await run_in_threadpool(backend.results)
            # Narrow the response to participant IDs and independent metrics.
            payload = {
                "run_id": result.get("run_id"),
                "status": result.get("status"),
                "participants": result.get("participants", []),
            }
            return LocalResultsResponse.model_validate(payload)
        except Exception:
            return _error(503, "run_results_unavailable", "Run results are unavailable")

    return router
