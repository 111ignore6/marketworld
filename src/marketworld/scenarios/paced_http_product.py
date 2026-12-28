"""Installed accelerated product endpoint: public history and final own evidence."""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from secrets import compare_digest
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.background import BackgroundTask

from marketworld.scenarios.paced_http_full_research import AcceleratedHTTPBridge
from marketworld.scenarios.product_research import canonical, digest, require

if TYPE_CHECKING:
    from marketworld.scenarios.economic_trial import EconomicDecision

VERSION = "marketworld-http-paced-accelerated-product-research-v1"


class ProductPacedSessionBridge(AcceleratedHTTPBridge):
    endpoint_version = VERSION

    def __init__(
        self, root: Path, model: str, plan_commitment: str, *, terminal_receipt_v2: bool = False
    ) -> None:
        if type(terminal_receipt_v2) is not bool:
            raise ValueError("invalid terminal receipt capability")
        self.terminal_receipt_v2 = terminal_receipt_v2
        self._terminal_served_sha256: str | None = None
        self.history_view: dict[str, Any] | None = None
        self._accepted_submit_ids: set[str] = set()
        super().__init__(root, model, plan_commitment)

    @property
    def terminal_served_sha256(self) -> str | None:
        with self._lock:
            return self._terminal_served_sha256

    def publish_history(
        self, reference: list[dict[str, Any]], traded: list[dict[str, Any]]
    ) -> None:
        with self._lock:
            require(
                self.history_view is None and len(reference) == 120 and len(traded) == 2400,
                "expected complete released continuous history",
            )
            require(
                all(set(row) == {"day", "reference_ticks", "index_levels"} for row in reference),
                "reference history field scope",
            )
            require(
                all(
                    set(row)
                    == {
                        "symbol",
                        "day",
                        "open_ticks",
                        "high_ticks",
                        "low_ticks",
                        "close_ticks",
                        "trade_count",
                        "volume",
                    }
                    for row in traded
                )
                and [row["day"] for row in reference] == list(range(-120, 0))
                and {(row["day"], row["symbol"]) for row in traded}
                == {(day, p["symbol"]) for day in range(-120, 0) for p in self.company_profiles},
                "traded history scope or coordinates differ",
            )
            body = {
                "reference_history": reference,
                "traded_history": traded,
                "history_sessions": 120,
                "basis": {
                    "continuous_with_formal_exchange": True,
                    "missing_trades_are_null": True,
                    "reference_is_not_traded_price": True,
                    "volume_unit": "shares",
                },
            }
            self.history_view = json.loads(canonical({**body, "history_sha256": digest(body)}))

    def _validate_new_submit_ids(self, decision: EconomicDecision) -> tuple[str, ...]:
        ids = tuple(action.order_id for action in decision.actions if action.kind == "submit")
        if len(ids) != len(set(ids)) or self._accepted_submit_ids.intersection(ids):
            # No reply, ID consumption or partial execution. The same active
            # decision remains open for a valid corrected request.
            raise HTTPException(409, "duplicate new submit order_id; use unique IDs")
        return ids

    def _record_new_submit_ids(self, ids: tuple[str, ...]) -> None:
        self._accepted_submit_ids.update(ids)

    def _app(self) -> FastAPI:
        from marketworld.scenarios.economic_trial import EconomicDecision

        app = super()._app()
        app.router.routes = [
            r for r in app.router.routes if getattr(r, "path", None) != "/contract"
        ]

        @app.middleware("http")
        async def require_history_before_ready(
            request: Request, call_next: Callable[[Request], Awaitable[Response]]
        ) -> Response:
            if request.method == "POST" and request.url.path == "/ready":
                header = request.headers.get("Authorization", "")
                if not header.isascii() or not compare_digest(header, "Bearer " + self.token):
                    return JSONResponse({"detail": "entrant credential required"}, status_code=401)
                with self._lock:
                    if self.history_view is None:
                        return JSONResponse(
                            {"detail": "public history not prepared; read /history before ready"},
                            status_code=409,
                        )
            return await call_next(request)

        @app.get("/contract")
        def contract() -> dict[str, Any]:
            return {
                "version": VERSION,
                "mode": "http-paced-accelerated-research",
                "research_only": True,
                "ranking_eligible": False,
                "score_eligible": False,
                "market_windows": 720,
                "decisions": 180,
                "nominal_market_period_seconds": 5,
                "nominal_decision_period_seconds": 20,
                "actual_decision_budget_seconds": 2,
                "clock_mode": "accelerated-no-real-window-wait",
                "model": self.model_label,
                "plan_commitment": self.plan_commitment,
                "decision_schema": EconomicDecision.model_json_schema(),
                "new_submit_order_id_policy": (
                    "unique across session and within each batch; "
                    "exact accepted retry is idempotent; duplicate new ID returns409 before receipt"
                ),
                "public_history": "GET /history; wait until available before ready",
                **({"terminal_receipt_protocol": "terminal-receipt-v2",
                    "terminal_receipt_ack": "POST /terminal-ack?completed_rounds=180&terminal_sha256=<digest>"}
                   if self.terminal_receipt_v2 else {}),
                "feed": "GET /market-feed?after=<cursor>; bounded pages of 32 released ticks",
                "entrant": {
                    "ready": "POST /ready with X-MarketWorld-Terminal-Ack: v1",
                    "window": "GET /window",
                    "decision": "POST /decision",
                    "status": "GET /status",
                    "terminal": "GET /terminal",
                    "ack": ("POST /terminal-ack?completed_rounds=180&terminal_sha256=<digest>"
                            if self.terminal_receipt_v2 else "POST /terminal-ack?completed_rounds=180"),
                    "explicit_hold": "actions: []",
                },
                "note": "full logical accelerated session; no actual-hour or delayed intent",
            }

        @app.get("/history")
        def history() -> dict[str, Any]:
            with self._lock:
                if self.history_view is None:
                    raise HTTPException(409, "public history not prepared")
                return self.history_view

        if self.terminal_receipt_v2:
            app.router.routes = [
                r for r in app.router.routes
                if getattr(r, "path", None) not in ("/terminal", "/terminal-ack")
            ]

            def authenticate_terminal(request: Request) -> None:
                credential = request.headers.get("Authorization", "")
                if not credential.isascii() or not compare_digest(
                    credential, "Bearer " + self.token
                ):
                    raise HTTPException(401, "entrant credential required")

            def terminal_digest() -> str:
                # Caller holds lock; binds completed count, all final private data and cursor.
                return digest({
                    "version": "terminal-receipt-v2",
                    "plan_commitment": self.plan_commitment,
                    "terminal": self.terminal_view,
                })

            def mark_served(sha: str) -> None:
                with self._lock:
                    if (not self._closed and self._completed_rounds is not None
                            and terminal_digest() == sha):
                        self._terminal_served_sha256 = sha

            @app.get("/terminal")
            def receipt_terminal(request: Request) -> Response:
                authenticate_terminal(request)
                with self._lock:
                    if self._closed:
                        raise HTTPException(410, "session closed")
                    if self._completed_rounds is None or self.terminal_view is None:
                        raise HTTPException(409, "terminal not verified")
                    sha = terminal_digest()
                    return JSONResponse(
                        {**self.terminal_view, "terminal_receipt_sha256": sha},
                        headers={"Cache-Control": "no-store"},
                        background=BackgroundTask(mark_served, sha),
                    )

            def confirm_receipt(rounds: int, sha: str) -> None:
                with self._lock:
                    if (not self._closed and self._completed_rounds == rounds
                            and self._terminal_served_sha256 == sha
                            and terminal_digest() == sha
                            and time.monotonic() <= self._terminal_deadline):
                        self._terminal_acknowledged = True
                        self._lock.notify_all()

            @app.post("/terminal-ack")
            def receipt_ack(
                request: Request, completed_rounds: int, terminal_sha256: str = ""
            ) -> Response:
                authenticate_terminal(request)
                with self._lock:
                    if self._closed:
                        raise HTTPException(410, "session closed")
                    if (not self._terminal_ack_required or self._completed_rounds is None
                            or self._completed_rounds != completed_rounds
                            or self.terminal_view is None
                            or self._terminal_served_sha256 is None
                            or terminal_sha256 != self._terminal_served_sha256
                            or terminal_digest() != terminal_sha256):
                        raise HTTPException(409, "terminal receipt not served or digest differs")
                    if (not self._terminal_acknowledged
                            and time.monotonic() > self._terminal_deadline):
                        raise HTTPException(410, "terminal acknowledgement deadline closed")
                    return JSONResponse(
                        {"status": "acknowledged", "terminal_receipt_sha256": terminal_sha256},
                        headers={"Cache-Control": "no-store"},
                        background=BackgroundTask(confirm_receipt, completed_rounds, terminal_sha256),
                    )

        return app
