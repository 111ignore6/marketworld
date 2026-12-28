"""Versioned accelerated 24-window HTTP full-session verification, not wall-clock."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI

from marketworld.scenarios.paced_http_research import PacedHTTPPilotBridge

VERSION = "marketworld-http-paced-accelerated-research-v1"
WINDOWS = 720
DECISIONS = 180
MODE = "http-paced-accelerated-research"


class AcceleratedHTTPBridge(PacedHTTPPilotBridge):
    market_window_limit = WINDOWS
    decision_limit = DECISIONS
    endpoint_version = VERSION
    mode_label = MODE
    feed_page_size = 32

    def __init__(self, root: Path, model: str, plan_commitment: str) -> None:
        if model not in ("economic-world-v1", "economic-network-accounting-v2"):
            raise ValueError("unknown full accelerated research model")
        self.model_label = model
        self.plan_commitment = plan_commitment
        super().__init__(root)

    def _app(self) -> FastAPI:
        from marketworld.scenarios.economic_trial import EconomicDecision

        app = super()._app()
        app.router.routes = [
            r for r in app.router.routes if getattr(r, "path", None) != "/contract"
        ]

        @app.get("/contract")
        def contract() -> dict[str, Any]:
            return {
                "version": VERSION,
                "mode": MODE,
                "research_only": True,
                "ranking_eligible": False,
                "score_eligible": False,
                "market_windows": WINDOWS,
                "decisions": DECISIONS,
                "nominal_market_period_seconds": 5,
                "nominal_decision_period_seconds": 20,
                "actual_decision_budget_seconds": 2,
                "clock_mode": "accelerated-no-real-window-wait",
                "model": self.model_label,
                "plan_commitment": self.plan_commitment,
                "decision_schema": EconomicDecision.model_json_schema(),
                "feed": "GET /market-feed?after=<cursor>; pages of 32 released ticks",
                "terminal": "POST /terminal-ack?completed_rounds=180",
                "note": "full logical 720/180 verification, not actual one-hour or delayed intent",
            }

        return app
