"""Opt-in short V1 HTTP cadence proof, not a full-hour or competition mode."""

from __future__ import annotations

import json
import time
from dataclasses import fields
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import ValidationError

from marketworld.market.market import MarketSnapshot
from marketworld.scenarios.economic_world import Disclosure, PublicNews, PublicWindow
from marketworld.scenarios.http_decider import HTTPDecisionBridge
from marketworld.scenarios.process_decider import MAX_REPLY_BYTES
from marketworld.scenarios.product_research import (
    ProductBridge,
    bounded_object,
    canonical,
    digest,
    require,
)

if TYPE_CHECKING:
    from marketworld.scenarios.economic_trial import EconomicDecision

VERSION = "marketworld-http-paced-baseline-pilot-v1"
PERIOD_NS = 5_000_000_000
BUDGET_NS = 2_000_000_000
OFFSET = 120
WINDOWS = 12
DECISIONS = 3
MODE = "http-paced-baseline-pilot"


class PacedHTTPPilotBridge(ProductBridge):
    """Actual tick publisher plus existing typed synchronous decision transport.

    This short baseline intentionally applies accepted limits only at origin
    ticks; it is NOT the delayed-intent profile and does not allow interventions.
    """

    market_window_limit = WINDOWS
    decision_limit = DECISIONS
    endpoint_version = VERSION
    mode_label = MODE
    model_label = "economic-world-v1"
    feed_page_size = WINDOWS

    def __init__(self, root: Path) -> None:
        self.market_feed: list[dict[str, Any]] = []
        self.decision_evidence: list[dict[str, Any]] = []
        self.clock_anchor_ns: int | None = None
        self.admitted_ns: int | None = None
        super().__init__(root, "benchmark-rehearsal", 2.0)

    def _status(self) -> dict[str, Any]:
        result = super()._status()
        return {
            **result,
            "mode": self.mode_label,
            "total_decisions": self.decision_limit,
            "market_window": len(self.market_feed),
            "total_market_windows": self.market_window_limit,
        }

    def publish_market(
        self,
        number: int,
        tick: int,
        revision: int,
        public: dict[str, Any],
        quotes: list[dict[str, Any]],
    ) -> dict[str, Any]:
        with self._lock:
            require(self.clock_anchor_ns is not None, "actual pilot clock not started")
            assert self.clock_anchor_ns is not None
            require(
                number == len(self.market_feed) + 1
                and 1 <= number <= self.market_window_limit
                and tick == OFFSET + number
                and public["day"] == (number - 1) // 24
                and public["window"] == (number - 1) % 24
                and len(quotes) == 20,
                "market coordinate differs",
            )
            # Fail closed if an owner accidentally supplies private or extra
            # fields. Store detached JSON wire types, not mutable caller maps
            # or Python tuple/list distinctions that do not exist on HTTP.
            require(
                set(public) == {f.name for f in fields(PublicWindow)}
                and all(
                    set(d) == {f.name for f in fields(Disclosure)} for d in public["disclosures"]
                )
                and all(set(n) == {f.name for f in fields(PublicNews)} for n in public["news"])
                and all(set(q) == {f.name for f in fields(MarketSnapshot)} for q in quotes)
                and all(set(p) == {"symbol", "industry", "shares"} for p in self.company_profiles)
                and len(self.company_profiles) == 20
                and {q["instrument_id"] for q in quotes}
                == {p["symbol"] for p in self.company_profiles},
                "public feed field/symbol scope differs",
            )
            body = {
                "market_window": number,
                "logical_tick": tick,
                "market_revision": revision,
                "world": public,
                "issuers": self.company_profiles,
                "quotes": quotes,
            }
            row = {
                **body,
                "projection_sha256": digest(body),
                "published_elapsed_ns": time.perf_counter_ns() - self.clock_anchor_ns,
            }
            frozen = json.loads(canonical(row))
            self.market_feed.append(frozen)
            self.logical_tick = tick
            detached: dict[str, Any] = json.loads(canonical(frozen))
            return detached

    def decide_with_timeout(self, request: dict[str, Any], timeout_seconds: float) -> str:
        with self._lock:
            require(
                timeout_seconds == 2.0
                and self.clock_anchor_ns is not None
                and len(self.market_feed) == request["market_window"]
                and request["market_window"] == 1 + 4 * (request["round"] - 1)
                and request["tick"] == self.market_feed[-1]["logical_tick"]
                and request["observation"]["market_revision"]
                == self.market_feed[-1]["market_revision"],
                "decision origin does not match released actual market tick",
            )
            assert self.clock_anchor_ns is not None
            begin = time.perf_counter_ns() - self.clock_anchor_ns
            self.admitted_ns = None
        raw = HTTPDecisionBridge.decide_with_timeout(self, request, timeout_seconds)
        end = time.perf_counter_ns() - self.clock_anchor_ns
        with self._lock:
            receive = self.admitted_ns
            require(
                receive is not None and begin <= receive <= end and receive < begin + BUDGET_NS,
                "actual HTTP admission missed committed two-second budget",
            )
            self.decision_evidence.append(
                {
                    "round": request["round"],
                    "origin_market_window": request["market_window"],
                    "origin_tick": request["tick"],
                    "origin_revision": request["observation"]["market_revision"],
                    "public_projection_sha256": self.market_feed[-1]["projection_sha256"],
                    "frozen_request_sha256": digest(request),
                    "decision_sha256": digest(json.loads(raw)),
                    "exchange_begin_ns": begin,
                    "accepted_ns": receive,
                    "exchange_return_ns": end,
                    "apply_market_window": request["market_window"],
                    "budget_ns": BUDGET_NS,
                    "transport_ack_is_execution": False,
                }
            )
        return raw

    def _validate_new_submit_ids(self, decision: EconomicDecision) -> tuple[str, ...]:
        """Optional mode-specific admission rule; caller holds the transport lock."""
        return ()

    def _record_new_submit_ids(self, ids: tuple[str, ...]) -> None:
        """Record only an actually accepted new transport decision."""

    def _app(self) -> FastAPI:
        from secrets import compare_digest

        from marketworld.scenarios.economic_trial import EconomicDecision

        app = super()._app()
        # Preserve inherited bounded H11 transport, readiness capability,
        # terminal ACK, strict body handling and unrelated product versions.
        app.router.routes = [
            r
            for r in app.router.routes
            if getattr(r, "path", None) not in ("/contract", "/public", "/decision")
        ]

        @app.get("/contract")
        def contract() -> dict[str, Any]:
            return {
                "version": self.endpoint_version,
                "mode": self.mode_label,
                "research_only": True,
                "ranking_eligible": False,
                "score_eligible": False,
                "market_windows": self.market_window_limit,
                "decisions": self.decision_limit,
                "market_period_seconds": 5,
                "decision_period_seconds": 20,
                "decision_budget_seconds": 2,
                "model": self.model_label,
                "decision_schema": EconomicDecision.model_json_schema(),
                "feed": "GET /market-feed?after=<last observed market window>",
                "terminal": f"POST /terminal-ack?completed_rounds={self.decision_limit}",
                "note": (
                    "short actual 60s pilot, synchronous 2s origin execution; "
                    "not real-hour or genuine-LLM claim"
                ),
            }

        @app.get("/market-feed")
        def market_feed(after: int = 0) -> dict[str, Any]:
            with self._lock:
                if not 0 <= after <= len(self.market_feed):
                    raise HTTPException(409, "cursor outside already released market windows")
                return {
                    "after": after,
                    "latest_market_window": len(self.market_feed),
                    "windows": self.market_feed[after : after + self.feed_page_size],
                    "total_market_windows": self.market_window_limit,
                }

        @app.get("/public")
        def public_view() -> dict[str, Any]:
            with self._lock:
                return self.market_feed[-1] if self.market_feed else {"phase": "waiting"}

        @app.post("/decision", status_code=202)
        async def submit(request: Request) -> dict[str, str]:
            credential = request.headers.get("Authorization", "")
            if (
                not credential.isascii()
                or len(credential) > 136
                or not compare_digest(credential, "Bearer " + self.token)
            ):
                raise HTTPException(401, "entrant credential required")
            data = await bounded_object(request, MAX_REPLY_BYTES)
            try:
                decision = EconomicDecision.model_validate_json(canonical(data))
                reply = json.dumps(
                    decision.model_dump(mode="json"), separators=(",", ":"), allow_nan=False
                )
            except (ValidationError, ValueError):
                raise HTTPException(400, "typed decision invalid") from None
            with self._lock:
                key = (data["protocol"], data["round"], data["observed_revision"])
                if self._closed:
                    raise HTTPException(410, "session closed")
                if key == self._last_accepted_key:
                    if reply == self._last_accepted_reply:
                        return {"status": "already_received"}
                    raise HTTPException(409, "different retry")
                if not self._active() or key != (self._protocol, self._round, self._revision):
                    raise HTTPException(409, "stale, late or future decision")
                symbols = {p["symbol"] for p in self.company_profiles}
                if any(
                    a.kind == "submit" and a.instrument_id not in symbols for a in decision.actions
                ):
                    raise HTTPException(400, "unknown instrument")
                new_ids = self._validate_new_submit_ids(decision)
                assert self.clock_anchor_ns is not None
                received = time.perf_counter_ns() - self.clock_anchor_ns
                reply_time = time.monotonic()
                if reply_time >= self._deadline:
                    raise HTTPException(409, "deadline closed")
                self._record_new_submit_ids(new_ids)
                self.admitted_ns = received
                self._reply, self._reply_time = reply, reply_time
                self._last_accepted_key, self._last_accepted_reply = key, reply
                self._lock.notify_all()
                return {"status": "received"}

        return app
