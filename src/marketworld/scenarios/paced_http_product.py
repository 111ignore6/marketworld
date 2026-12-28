"""Installed accelerated product endpoint: public history and final own evidence."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from secrets import token_urlsafe
from starlette.background import BackgroundTask
from secrets import compare_digest
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from marketworld.scenarios.paced_http_full_research import AcceleratedHTTPBridge
from marketworld.scenarios.product_research import canonical, digest, require

if TYPE_CHECKING:
    from marketworld.scenarios.economic_trial import EconomicDecision

VERSION = "marketworld-http-paced-accelerated-product-research-v1"


class ProductPacedSessionBridge(AcceleratedHTTPBridge):
    endpoint_version = VERSION

    def __init__(self, root: Path, model: str, plan_commitment: str, *, private_fill_paging_v1: bool = False) -> None:
        self.private_fill_paging_v1 = private_fill_paging_v1
        self._fill_snapshot: dict[str, Any] | None = None
        self._fill_pages: list[dict[str, Any]] = []
        self._fill_served = 0
        self.fill_coverage_trace: list[dict[str, Any]] = []
        self.history_view: dict[str, Any] | None = None
        self._accepted_submit_ids: set[str] = set()
        super().__init__(root, model, plan_commitment)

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

    def freeze_fill_pages(
        self, number: int, revision: int, head: int, pages: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Called by owner before publishing pending observation; never stores live manager."""
        require(self.private_fill_paging_v1 and 1 <= len(pages) <= 64, "invalid fill paging")
        frozen = json.loads(canonical(pages))
        require(all(p["has_more"] == (i < len(frozen) - 1)
                    for i, p in enumerate(frozen)), "incomplete frozen fill chain")
        with self._lock:
            require(self._pending is None and self._round + 1 == number,
                    "fill snapshot outside publication boundary")
            identity = {
                "snapshot_id": token_urlsafe(24),
                "round": number, "observed_revision": revision, "committed_head": head,
                "page_count": len(frozen), "pages_sha256": digest(frozen),
            }
            self._fill_snapshot = identity
            self._fill_pages = frozen
            self._fill_served = 1
            return dict(identity)

    def _validate_new_submit_ids(self, decision: EconomicDecision) -> tuple[str, ...]:
        if self.private_fill_paging_v1:
            snapshot = self._fill_snapshot
            if (snapshot is None or snapshot["round"] != decision.round
                    or snapshot["observed_revision"] != decision.observed_revision
                    or self._fill_served != len(self._fill_pages)):
                raise HTTPException(409, "same-window private fill coverage incomplete")
        ids = tuple(action.order_id for action in decision.actions if action.kind == "submit")
        if len(ids) != len(set(ids)) or self._accepted_submit_ids.intersection(ids):
            # No reply, ID consumption or partial execution. The same active
            # decision remains open for a valid corrected request.
            raise HTTPException(409, "duplicate new submit order_id; use unique IDs")
        return ids

    def _record_new_submit_ids(self, ids: tuple[str, ...]) -> None:
        self._accepted_submit_ids.update(ids)
        if self.private_fill_paging_v1:
            require(self._fill_snapshot is not None, "missing fill snapshot")
            self.fill_coverage_trace.append({
                **self._fill_snapshot, "continuation_pages_served": self._fill_served - 1,
            })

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
                **({"private_fill_paging_protocol": "same-window-private-fill-v1",
                    "private_fill_paging": "GET /private-fills?snapshot_id=<id>&round=<r>&observed_revision=<rev>&sequence=<seq>&trade_index=<i>; retrieve before decision"}
                   if self.private_fill_paging_v1 else {}),
                "public_history": "GET /history; wait until available before ready",
                "feed": "GET /market-feed?after=<cursor>; bounded pages of 32 released ticks",
                "entrant": {
                    "ready": "POST /ready with X-MarketWorld-Terminal-Ack: v1",
                    "window": "GET /window",
                    "decision": "POST /decision",
                    "status": "GET /status",
                    "terminal": "GET /terminal",
                    "ack": "POST /terminal-ack?completed_rounds=180",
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

        if self.private_fill_paging_v1:
            def mark_fill_page_served(snapshot_id: str, index: int) -> None:
                with self._lock:
                    if (self._fill_snapshot is not None
                            and self._fill_snapshot["snapshot_id"] == snapshot_id
                            and self._active() and index == self._fill_served):
                        self._fill_served += 1

            @app.get("/private-fills")
            def private_fills(
                request: Request, snapshot_id: str, round: int, observed_revision: int,
                sequence: int, trade_index: int
            ) -> Response:
                credential = request.headers.get("Authorization", "")
                if not credential.isascii() or not compare_digest(
                    credential, "Bearer " + self.token
                ):
                    raise HTTPException(401, "entrant credential required")
                with self._lock:
                    identity = self._fill_snapshot
                    if (self._closed or not self._active() or identity is None
                            or snapshot_id != identity["snapshot_id"]
                            or round != self._round or round != identity["round"]
                            or observed_revision != self._revision
                            or observed_revision != identity["observed_revision"]
                            or sequence < 1 or trade_index < 0):
                        raise HTTPException(409, "private fill snapshot outside active window")
                    index = next((i for i in range(1, len(self._fill_pages))
                                  if (self._fill_pages[i-1]["next_sequence"],
                                      self._fill_pages[i-1]["next_trade_index"])
                                  == (sequence, trade_index)), -1)
                    if index < 1 or index > self._fill_served:
                        raise HTTPException(409, "cursor outside served private fill chain")
                    return JSONResponse(
                        {**identity, "page": index + 1, **self._fill_pages[index]},
                        headers={"Cache-Control": "no-store"},
                        background=BackgroundTask(mark_fill_page_served, snapshot_id, index),
                    )
        return app
