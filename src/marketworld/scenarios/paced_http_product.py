"""Installed accelerated product endpoint: public history and final own evidence."""

from __future__ import annotations

from hashlib import sha256
import json
import time
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path
from secrets import compare_digest, token_urlsafe
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from marketworld.scenarios.paced_http_full_research import AcceleratedHTTPBridge
from marketworld.scenarios.paced_response_completion import (
    ConfirmFinalResponse, after_successful_response,
)
from marketworld.scenarios.product_research import canonical, digest, require

if TYPE_CHECKING:
    from marketworld.scenarios.economic_trial import EconomicDecision

VERSION = "marketworld-http-paced-accelerated-product-research-v1"
COMPLETION_SOURCE_SHA = "d30ac15a4da321422cf3bf8eaabdc6d289979e364504f6f6df3b03c95cf68f32"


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
        terminal_receipt_v2: bool = False,
        private_fill_paging_v1: bool = False,
    ) -> None:
        if type(terminal_receipt_v2) is not bool or type(private_fill_paging_v1) is not bool:
            raise ValueError("invalid optional transport capability")
        self.terminal_receipt_v2 = terminal_receipt_v2
        self.private_fill_paging_v1 = private_fill_paging_v1
        self._terminal_served_sha256: str | None = None
        self._fill_snapshot: dict[str, Any] | None = None
        self._fill_pages: list[dict[str, Any]] = []
        self._fill_served = 0
        self.fill_coverage_trace: list[dict[str, Any]] = []
        if terminal_receipt_v2 or private_fill_paging_v1:
            source = Path(__file__).resolve().with_name("paced_response_completion.py")
            if sha256(source.read_bytes()).hexdigest() != COMPLETION_SOURCE_SHA:
                raise ValueError("optional response completion source differs")
        self.transport_identity = {
            "version": "marketworld-paced-optional-transport-v1",
            "plan_commitment": plan_commitment,
            "terminal_receipt": "terminal-receipt-v2" if terminal_receipt_v2 else "round-count-v1",
            "private_fill_paging": "same-window-private-fill-v1" if private_fill_paging_v1 else "single-page-v1",
            "completion_evidence": "outer-asgi-final-body-success-v1",
            "completion_source_sha256": COMPLETION_SOURCE_SHA,
        } if terminal_receipt_v2 or private_fill_paging_v1 else None
        self.transport_commitment = digest(self.transport_identity) if self.transport_identity else None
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

    def terminal_transport_fields(self) -> dict[str, Any]:
        """Private final view binds negotiated transport and latest accepted fill coverage."""
        result: dict[str, Any] = {}
        if self.transport_identity is not None:
            result["transport_commitment"] = self.transport_commitment
        if self.private_fill_paging_v1:
            require(bool(self.fill_coverage_trace), "no accepted private fill coverage")
            result["latest_accepted_fill_snapshot"] = json.loads(canonical(self.fill_coverage_trace[-1]))
        return result

    @property
    def terminal_served_sha256(self) -> str | None:
        with self._lock:
            return self._terminal_served_sha256

    def freeze_fill_pages(
        self, number: int, revision: int, head: int, pages: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Called by owner before publishing pending observation; never stores live manager."""
        require(self.private_fill_paging_v1 and 1 <= len(pages) <= 64, "invalid fill paging")
        frozen = json.loads(canonical(pages))
        require(all(p["has_more"] == (i < len(frozen) - 1)
                    for i, p in enumerate(frozen)), "incomplete frozen fill chain")
        require(all(
            set(page) == {"fills", "has_more", "next_sequence", "next_trade_index"}
            for page in frozen
        ), "invalid frozen fill page fields")
        require(all(
            (a["next_sequence"], a["next_trade_index"]) <
            (b["next_sequence"], b["next_trade_index"])
            for a, b in zip(frozen, frozen[1:])
        ), "private fill cursor did not advance")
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
            self._fill_served = 0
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
            final_page = self._fill_pages[-1]
            self.fill_coverage_trace.append({
                **self._fill_snapshot,
                "first_page_served": True,
                "continuation_pages_served": self._fill_served - 1,
                "final_cursor": [final_page["next_sequence"], final_page["next_trade_index"]],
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
                **({
                    "transport_identity": self.transport_identity,
                    "transport_commitment": self.transport_commitment,
                } if self.transport_identity is not None else {}),
                **({
                    "terminal_receipt_protocol": "terminal-receipt-v2",
                    "terminal_receipt_ack": "POST /terminal-ack?completed_rounds=180&terminal_sha256=<digest>",
                } if self.terminal_receipt_v2 else {}),
                **({
                    "private_fill_paging_protocol": "same-window-private-fill-v1",
                    "private_fill_paging": "GET /private-fills?snapshot_id=<id>&round=<r>&observed_revision=<rev>&sequence=<seq>&trade_index=<i>; retrieve before decision",
                } if self.private_fill_paging_v1 else {}),
                "public_history": "GET /history; wait until available before ready",
                "feed": "GET /market-feed?after=<cursor>; bounded pages of 32 released ticks",
                "entrant": {
                    "ready": "POST /ready with X-MarketWorld-Terminal-Ack: v1",
                    "window": "GET /window",
                    "decision": "POST /decision",
                    "status": "GET /status",
                    "terminal": "GET /terminal",
                    "ack": (
                        "POST /terminal-ack?completed_rounds=180&terminal_sha256=<digest>"
                        if self.terminal_receipt_v2 else "POST /terminal-ack?completed_rounds=180"
                    ),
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

        if self.private_fill_paging_v1:
            def mark_fill_page_served(snapshot_id: str, index: int) -> None:
                with self._lock:
                    if (self._fill_snapshot is not None
                            and self._fill_snapshot["snapshot_id"] == snapshot_id
                            and self._active() and index == self._fill_served):
                        self._fill_served += 1

            app.router.routes = [
                r for r in app.router.routes if getattr(r, "path", None) != "/window"
            ]

            @app.get("/window")
            def paged_window(request: Request) -> Response:
                credential = request.headers.get("Authorization", "")
                if not credential.isascii() or not compare_digest(
                    credential, "Bearer " + self.token
                ):
                    raise HTTPException(401, "entrant credential required")
                with self._lock:
                    # Trusted-local only: an authenticated idle read may
                    # wait for the original publication notification instead
                    # of waking both processes every 25 ms. Condition.wait
                    # releases the lock, and the bound cannot be extended by
                    # spurious wakeups. Do not wait on a stale/expired or
                    # already accepted pending decision, or before readiness.
                    wait = self._idle_window_wait_seconds
                    if wait > 0 and self._ready and not self._closed and self._pending is None and self._completed_rounds is None:
                        until = time.monotonic() + min(wait, 0.25)
                        while not self._closed and self._ready and self._pending is None and self._completed_rounds is None:
                            remaining = until - time.monotonic()
                            if remaining <= 0:
                                break
                            self._lock.wait(remaining)
                    if self._closed:
                        raise HTTPException(410, "decision transport closed")
                    if self._completed_rounds is not None:
                        if not self._terminal_ack_required:
                            raise HTTPException(410, "decision transport completed")
                        return JSONResponse({
                            "terminal": "completed",
                            "completed_rounds": self._completed_rounds,
                        }, headers={"Cache-Control": "no-store"})
                    if not self._active():
                        return Response(status_code=204, headers={"Cache-Control": "no-store"})
                    identity = self._fill_snapshot
                    require(identity is not None and identity["round"] == self._round
                            and identity["observed_revision"] == self._revision,
                            "missing current private fill snapshot")
                    after_successful_response(
                        request, partial(mark_fill_page_served, identity["snapshot_id"], 0)
                    )
                    return Response(
                        self._pending, media_type="application/json",
                        headers={"Cache-Control": "no-store"},
                    )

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
                    after_successful_response(
                        request, partial(mark_fill_page_served, snapshot_id, index)
                    )
                    return JSONResponse(
                        {**identity, "page": index + 1, **self._fill_pages[index]},
                        headers={"Cache-Control": "no-store"},
                    )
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
                            and self._terminal_ack_required
                            and self.terminal_view is not None
                            and time.monotonic() <= self._terminal_deadline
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
                    after_successful_response(request, partial(mark_served, sha))
                    return JSONResponse(
                        {**self.terminal_view, "terminal_receipt_sha256": sha},
                        headers={"Cache-Control": "no-store"},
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
                    after_successful_response(
                        request, partial(confirm_receipt, completed_rounds, terminal_sha256)
                    )
                    return JSONResponse(
                        {"status": "acknowledged", "terminal_receipt_sha256": terminal_sha256},
                        headers={"Cache-Control": "no-store"},
                    )

        if self.private_fill_paging_v1 or self.terminal_receipt_v2:
            # Added last: outermost application middleware, outside BaseHTTPMiddleware.
            app.add_middleware(ConfirmFinalResponse)
        return app
