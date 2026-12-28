"""Installed accelerated product endpoint: public history and final own evidence."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from pathlib import Path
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

    def __init__(
        self,
        root: Path,
        model: str,
        plan_commitment: str,
        *,
        aggregate_top_depth: bool = False,
        market_shape: dict[str, Any] | None = None,
        role_sizing: dict[str, Any] | None = None,
        momentum_anchor: dict[str, Any] | None = None,
    ) -> None:
        self.momentum_anchor = momentum_anchor
        self.role_sizing = role_sizing
        self.market_shape = market_shape
        self.aggregate_top_depth = aggregate_top_depth
        self.depth_feed: list[dict[str, Any]] = []
        self.history_view: dict[str, Any] | None = None
        self._accepted_submit_ids: set[str] = set()
        super().__init__(root, model, plan_commitment)

    def publish_market_with_depth(
        self,
        number: int,
        tick: int,
        revision: int,
        public: dict[str, Any],
        quotes: list[dict[str, Any]],
        depth: list[dict[str, Any]],
        capture_elapsed_ns: int,
    ) -> dict[str, Any]:
        with self._lock:
            require(
                self.aggregate_top_depth and len(depth) == len(quotes),
                "depth mode/scope",
            )
            require(len(self.depth_feed) + 1 == number, "depth cursor differs")
            require(
                type(capture_elapsed_ns) is int and capture_elapsed_ns >= 0, "depth capture time"
            )
            for q, d in zip(quotes, depth, strict=True):
                require(
                    set(d) == {"instrument_id", "bid", "ask", "trading_halted"}
                    and d["instrument_id"] == q["instrument_id"]
                    and d["trading_halted"] == q["trading_halted"],
                    "depth instrument scope",
                )
                for side in ("bid", "ask"):
                    top = d[side]
                    best = q["best_" + side]
                    require((top is None) == (best is None), "depth availability differs")
                    if top is not None:
                        require(
                            set(top)
                            == {
                                "price_ticks",
                                "first_fifo_quantity",
                                "aggregate_quantity",
                            }
                            and [top["price_ticks"], top["first_fifo_quantity"]] == list(best)
                            and type(top["aggregate_quantity"]) is int
                            and top["aggregate_quantity"] >= top["first_fifo_quantity"] > 0,
                            "depth price/FIFO/aggregate differs",
                        )
            frozen = json.loads(
                canonical(
                    {
                        "version": "aggregate-top-depth-v1",
                        "market_window": number,
                        "logical_tick": tick,
                        "market_revision": revision,
                        "instruments": depth,
                        "capture_elapsed_ns": capture_elapsed_ns,
                    }
                )
            )
            market = super().publish_market(number, tick, revision, public, quotes)
            self.depth_feed.append(frozen)
            return market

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
                **({"market_shape": self.market_shape} if self.market_shape is not None else {}),
                **({"role_sizing": self.role_sizing} if self.role_sizing is not None else {}),
                **(
                    {"momentum_anchor": self.momentum_anchor}
                    if self.momentum_anchor is not None else {}
                ),
                "decision_schema": EconomicDecision.model_json_schema(),
                "new_submit_order_id_policy": (
                    "unique across session and within each batch; "
                    "exact accepted retry is idempotent; duplicate new ID returns409 before receipt"
                ),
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
                **(
                    {
                        "market_depth": {
                            "version": "aggregate-top-depth-v1",
                            "route": "GET /market-depth?after=<cursor>; bounded pages of 32",
                            "semantics": "gross resting at best price; includes own orders; halt is not executable; no deeper ladder",
                            "existing_best_bid_ask": "price ticks and first FIFO order remaining quantity",
                        }
                    }
                    if self.aggregate_top_depth
                    else {}
                ),
                "note": "full logical accelerated session; no actual-hour or delayed intent",
            }

        @app.get("/history")
        def history() -> dict[str, Any]:
            with self._lock:
                if self.history_view is None:
                    raise HTTPException(409, "public history not prepared")
                return self.history_view

        if self.aggregate_top_depth:

            @app.get("/market-depth")
            def market_depth(after: int = 0) -> dict[str, Any]:
                with self._lock:
                    if not 0 <= after <= len(self.depth_feed):
                        raise HTTPException(409, "cursor outside already released market depth")
                    return {
                        "version": "aggregate-top-depth-v1",
                        "after": after,
                        "latest_market_window": len(self.depth_feed),
                        "windows": self.depth_feed[after : after + self.feed_page_size],
                    }

        return app
