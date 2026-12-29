"""Authenticated, one-decision-per-window loopback HTTP entrant transport."""

import json
import math
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path
from secrets import compare_digest, token_urlsafe
from typing import Annotated, Any, Self

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.background import BackgroundTask

from marketworld.scenarios.process_decider import (
    MAX_REPLY_BYTES,
    MAX_REQUEST_BYTES,
    DecisionProcessError,
    DecisionTimeout,
)
from marketworld.scenarios.windows import MAX_ACTIONS, MAX_REPLY_CHARS


def _unique_object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate decision field")
        result[key] = value
    return result


TERMINAL_ACK_CAPABILITY = "v1"
TERMINAL_ACK_TIMEOUT_SECONDS = 5.0


class HTTPReadyTimeout(DecisionTimeout):
    """No authenticated external entrant acknowledged the session in time."""


class HTTPTerminalAckTimeout(DecisionTimeout):
    """Negotiated client did not acknowledge verified terminal completion."""


class HTTPDecisionBridge:
    """Only transports public observations and a single bounded entrant decision.

    It never receives a RunManager, private world, account credentials or
    transaction handle. The operator remains the sole authority that applies
    accepted decision actions. External participants control their own process.
    """

    # Only the trusted local product subclass opts in. Legacy routes retain
    # immediate no-window responses and no additional publication notifications.
    _idle_window_wait_seconds = 0.0

    def __init__(self, timeout_seconds: float = 30.0) -> None:
        if (
            isinstance(timeout_seconds, bool) or not math.isfinite(timeout_seconds)
            or not 0 < timeout_seconds <= 3600
        ):
            raise ValueError("invalid HTTP decision timeout")
        self.timeout_seconds = timeout_seconds
        self.token = token_urlsafe(32)
        self.url: str | None = None
        self.startup_seconds: float | None = None
        self._lock = threading.Condition()
        self._pending: bytes | None = None
        self._round = 0
        self._revision = 0
        self._protocol = ""
        self._deadline = 0.0
        self._reply: str | None = None
        self._reply_time: float | None = None
        self._closed = False
        self._ready = False
        self._terminal_ack_required = False
        self._completed_rounds: int | None = None
        self._terminal_acknowledged = False
        self._terminal_deadline = 0.0
        self._last_accepted_key: tuple[str, int, int] | None = None
        self._last_accepted_reply: str | None = None
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._server = uvicorn.Server(uvicorn.Config(
            self._app(), host="127.0.0.1", port=0, lifespan="off",
            log_level="warning", access_log=False,
        ))

    def _app(self) -> FastAPI:
        app = FastAPI(title="Economic HTTP decision transport", openapi_url=None)
        bearer = HTTPBearer(auto_error=False)

        participant_root = Path(__file__).resolve().parent / "participant_terminal"
        participant_assets = {
            "index.html": "text/html",
            "participant.css": "text/css",
            "participant.js": "text/javascript",
        }
        participant_headers = {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": (
                "default-src 'none'; script-src 'self'; style-src 'self'; "
                "img-src 'self' data:; connect-src 'self'; base-uri 'none'; "
                "frame-ancestors 'none'; form-action 'self'"
            ),
        }

        def participant_file(name: str) -> FileResponse:
            # This whitelist serves static code, never the session credential or
            # market state. All actual participant calls remain bearer guarded.
            if name not in participant_assets:
                raise HTTPException(404, detail="participant asset not found")
            path = participant_root / name
            if not path.is_file():
                raise HTTPException(404, detail="participant asset not installed")
            return FileResponse(
                path, media_type=participant_assets[name], headers=participant_headers,
            )

        @app.get("/participant", include_in_schema=False)
        @app.get("/participant/", include_in_schema=False)
        def participant() -> FileResponse:
            return participant_file("index.html")

        @app.get("/participant/{asset}", include_in_schema=False)
        def participant_asset(asset: str) -> FileResponse:
            return participant_file(asset)

        def authenticate(
            credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
        ) -> None:
            if (
                credentials is None or not 32 <= len(credentials.credentials) <= 128
                or not credentials.credentials.isascii()
                or not compare_digest(credentials.credentials, self.token)
            ):
                raise HTTPException(status_code=401, detail="entrant credential required")

        @app.post("/ready", dependencies=[Depends(authenticate)])
        def ready(request: Request) -> dict[str, str]:
            capability = request.headers.get("X-MarketWorld-Terminal-Ack")
            if capability is not None and capability != TERMINAL_ACK_CAPABILITY:
                raise HTTPException(400, detail="unsupported terminal acknowledgement capability")
            required = capability == TERMINAL_ACK_CAPABILITY
            with self._lock:
                if self._closed:
                    raise HTTPException(410, detail="decision transport closed")
                if self._ready and required != self._terminal_ack_required:
                    raise HTTPException(409, detail="readiness capability already fixed")
                self._terminal_ack_required = required
                self._ready = True
                self._lock.notify_all()
            return (
                {"status": "ready", "terminal_ack": TERMINAL_ACK_CAPABILITY}
                if required else {"status": "ready"}
            )

        @app.get("/window", dependencies=[Depends(authenticate)])
        def window() -> Response:
            with self._lock:
                if self._closed:
                    raise HTTPException(410, detail="decision transport closed")
                if self._completed_rounds is not None:
                    if not self._terminal_ack_required:
                        raise HTTPException(410, detail="decision transport completed")
                    return JSONResponse({
                        "terminal": "completed",
                        "completed_rounds": self._completed_rounds,
                    }, headers={"Cache-Control": "no-store"})
                if (
                    self._pending is None or self._reply is not None
                    or time.monotonic() >= self._deadline
                ):
                    return Response(status_code=204, headers={"Cache-Control": "no-store"})
                return Response(
                    self._pending, media_type="application/json",
                    headers={"Cache-Control": "no-store"},
                )

        @app.post("/decision", dependencies=[Depends(authenticate)], status_code=202)
        async def submit(request: Request) -> dict[str, str]:
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_REPLY_BYTES:
                    raise HTTPException(413, detail="decision exceeds byte budget")
                body.extend(chunk)
            try:
                raw = bytes(body).decode("utf-8")
                if len(raw) > MAX_REPLY_CHARS:
                    raise ValueError
                data = json.loads(raw, object_pairs_hook=_unique_object)
                if (
                    not isinstance(data, dict)
                    or set(data) != {"protocol", "round", "observed_revision", "actions"}
                    or type(data["round"]) is not int
                    or type(data["observed_revision"]) is not int
                    or not isinstance(data["protocol"], str)
                    or not isinstance(data["actions"], list) or len(data["actions"]) > MAX_ACTIONS
                ):
                    raise ValueError
                reply = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            except (UnicodeDecodeError, ValueError, TypeError):
                raise HTTPException(400, detail="invalid decision") from None
            with self._lock:
                now = time.monotonic()
                if self._closed:
                    raise HTTPException(410, detail="decision transport closed")
                key = (data["protocol"], data["round"], data["observed_revision"])
                # Retry only the exact last accepted transport message. The
                # operator may already have consumed it; never re-enqueue.
                if key == self._last_accepted_key:
                    if reply == self._last_accepted_reply:
                        return {"status": "already_received"}
                    raise HTTPException(409, detail="decision already received")
                if self._pending is None or now >= self._deadline:
                    raise HTTPException(409, detail="no active decision window")
                if (data["protocol"], data["round"], data["observed_revision"]) != (
                    self._protocol, self._round, self._revision,
                ):
                    raise HTTPException(409, detail="stale or future decision window")
                if self._reply is not None:
                    if self._reply == reply:
                        return {"status": "already_received"}
                    raise HTTPException(409, detail="decision already received")
                self._reply, self._reply_time = reply, now
                self._last_accepted_key = key
                self._last_accepted_reply = reply
                self._lock.notify_all()
            return {"status": "received"}

        def confirm_ack(rounds: int) -> None:
            # Runs after ASGI response send, not before the client can receive
            # its acknowledgement. Graceful server shutdown follows.
            with self._lock:
                if (
                    not self._closed and self._completed_rounds == rounds
                    and time.monotonic() <= self._terminal_deadline
                ):
                    self._terminal_acknowledged = True
                    self._lock.notify_all()

        @app.post("/terminal-ack", dependencies=[Depends(authenticate)])
        def terminal_ack(completed_rounds: int) -> Response:
            with self._lock:
                if self._closed:
                    raise HTTPException(410, detail="decision transport closed")
                if (
                    not self._terminal_ack_required or self._completed_rounds is None
                    or self._completed_rounds != completed_rounds
                ):
                    raise HTTPException(409, detail="terminal acknowledgement does not match")
                if not self._terminal_acknowledged and time.monotonic() > self._terminal_deadline:
                    raise HTTPException(410, detail="terminal acknowledgement deadline closed")
            return JSONResponse(
                {"status": "acknowledged"},
                background=BackgroundTask(confirm_ack, completed_rounds),
                headers={"Cache-Control": "no-store"},
            )

        return app

    def __enter__(self) -> Self:
        if self._thread is not None:
            raise RuntimeError("HTTP decision transport already entered")
        started = time.perf_counter()
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket = listener
        try:
            listener.bind(("127.0.0.1", 0))
            listener.listen(16)
            self.url = f"http://127.0.0.1:{listener.getsockname()[1]}"
            self._thread = threading.Thread(
                target=self._server.run, kwargs={"sockets": [listener]},
                daemon=True, name="mw-http-decision",
            )
            self._thread.start()
            deadline = time.monotonic() + 5.0
            while not self._server.started:
                if not self._thread.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError("HTTP decision service failed to start")
                time.sleep(0.01)
            self.startup_seconds = time.perf_counter() - started
            return self
        except BaseException:
            self.close()
            raise

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._pending = None
            self._lock.notify_all()
        self._server.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=5.0)
            if self._thread.is_alive():
                self._server.force_exit = True
                self._thread.join(timeout=1.0)
        if self._socket is not None:
            self._socket.close()
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("HTTP decision service failed to stop")
        self.url = None

    def finish(
        self, completed_rounds: int, *,
        check_ack_budget: Callable[[float], None] | None = None,
    ) -> bool:
        """Signal successful verified market completion and await negotiated ack.

        Legacy clients never promised acknowledgement. An enrolled client must
        acknowledge the exact completed round count before the operator returns
        a successful trial. No close/disconnect is itself a success signal.
        """
        with self._lock:
            if (
                type(completed_rounds) is not int or completed_rounds <= 0
                or completed_rounds != self._round or self._closed or not self._ready
                or self._pending is not None or self._completed_rounds is not None
                or self._last_accepted_key is None
                or self._last_accepted_key[1] != completed_rounds
            ):
                raise DecisionProcessError("HTTP terminal completion does not match session")
            # Reserve the entire negotiated interval before making the verified
            # market result visible. The operator owns trial-budget policy.
            if self._terminal_ack_required and check_ack_budget is not None:
                check_ack_budget(TERMINAL_ACK_TIMEOUT_SECONDS)
            deadline = time.monotonic() + TERMINAL_ACK_TIMEOUT_SECONDS
            self._completed_rounds = completed_rounds
            self._terminal_deadline = deadline
            self._lock.notify_all()
            if not self._terminal_ack_required:
                return False
            while not self._closed and not self._terminal_acknowledged:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._closed = True
                    raise HTTPTerminalAckTimeout(
                        "HTTP entrant did not acknowledge terminal completion",
                    )
                self._lock.wait(remaining)
            if self._closed:
                raise DecisionProcessError("HTTP transport closed before terminal acknowledgement")
            return True

    def __call__(self, request: dict[str, Any]) -> str:
        return self.decide_with_timeout(request, self.timeout_seconds)

    def wait_ready(self, timeout_seconds: float = 30.0) -> None:
        if (
            isinstance(timeout_seconds, bool) or not math.isfinite(timeout_seconds)
            or not 0 < timeout_seconds <= 300
        ):
            raise ValueError("invalid HTTP entrant readiness timeout")
        deadline = time.monotonic() + timeout_seconds
        with self._lock:
            while not self._closed and not self._ready:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._closed = True
                    raise HTTPReadyTimeout("HTTP entrant did not acknowledge readiness")
                self._lock.wait(remaining)
            if self._closed:
                raise DecisionProcessError("HTTP decision transport closed")

    def decide_with_timeout(self, request: dict[str, Any], timeout_seconds: float) -> str:
        if (
            isinstance(timeout_seconds, bool) or not math.isfinite(timeout_seconds)
            or not 0 < timeout_seconds <= 3600
        ):
            raise ValueError("invalid HTTP decision deadline")
        deadline = time.monotonic() + timeout_seconds
        try:
            payload = json.dumps(
                request, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
            ).encode("utf-8")
            number = request["round"]
            revision = request["observation"]["market_revision"]
            protocol = request["protocol"]
        except (KeyError, TypeError, ValueError) as exc:
            raise DecisionProcessError("invalid operator decision request") from exc
        if (
            len(payload) > MAX_REQUEST_BYTES or type(number) is not int
            or type(revision) is not int or not isinstance(protocol, str)
        ):
            raise DecisionProcessError("invalid or oversized operator decision request")
        with self._lock:
            if (
                self._closed or not self._ready or self.url is None or self._pending is not None
                or self._completed_rounds is not None
            ):
                raise DecisionProcessError("HTTP entrant is not available")
            if number != self._round + 1:
                raise DecisionProcessError("HTTP decision windows must be sequential")
            self._round, self._revision, self._protocol = number, revision, protocol
            self._pending, self._deadline = payload, deadline
            self._reply, self._reply_time = None, None
            if self._idle_window_wait_seconds > 0:
                # Wake an already authenticated, waiting local /window reader.
                # This does not change the original deadline or payload.
                self._lock.notify_all()
            try:
                while not self._closed and self._reply is None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    self._lock.wait(remaining)
                if self._reply is None or self._reply_time is None or self._reply_time > deadline:
                    self._closed = True
                    raise DecisionTimeout("HTTP entrant missed its decision deadline")
                if self._closed:
                    raise DecisionProcessError("HTTP decision transport closed")
                return self._reply
            finally:
                self._pending = None
                self._reply = None
                self._reply_time = None
                if self._closed and self._idle_window_wait_seconds > 0:
                    self._lock.notify_all()
