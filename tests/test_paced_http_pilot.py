"""Focused scope/immutable feed checks; actual timed pilot runs separately."""

import time
from dataclasses import asdict
from pathlib import Path

import pytest

from marketworld.market.market import MarketSnapshot
from marketworld.scenarios.economic_world import WorldConfig, generate_world
from marketworld.scenarios.paced_http_research import PacedHTTPPilotBridge
from marketworld.scenarios.product_client import call
from marketworld.scenarios.product_research import canonical


def test_detached_scope_and_no_future_cursor(tmp_path: Path) -> None:
    world = generate_world(WorldConfig(314159265, windows_per_day=24))
    with PacedHTTPPilotBridge(tmp_path) as bridge:
        assert bridge.url is not None
        bridge.company_profiles = [
            {"symbol": f.symbol, "industry": f.industry, "shares": f.shares} for f in world.firms
        ]
        bridge.clock_anchor_ns = time.perf_counter_ns()
        public = asdict(world.trading[0])
        quotes = [
            asdict(
                MarketSnapshot(f.symbol, f.symbol, 1, (10, 2), (12, 1), 11, 11, 11, 11, 1, 11, 121)
            )
            for f in world.firms
        ]
        assert call(bridge.url, "/market-feed?after=0")[1]["windows"] == []
        assert call(bridge.url, "/market-feed?after=1")[0] == 409
        row = bridge.publish_market(1, 121, 1, public, quotes)
        public["private_fact"] = "unexpected"
        quotes[0]["account"] = "unexpected"
        row["world"]["mutated_return"] = True
        status, observed = call(bridge.url, "/market-feed?after=0")
        assert status == 200 and observed["latest_market_window"] == 1
        assert canonical(observed["windows"]) == canonical(bridge.market_feed)
        assert "private_fact" not in observed["windows"][0]["world"]
        assert "mutated_return" not in observed["windows"][0]["world"]
        assert "account" not in observed["windows"][0]["quotes"][0]
        with pytest.raises(ValueError):
            bridge.publish_market(2, 122, 2, asdict(world.trading[1]), quotes)
        assert call(bridge.url, "/market-feed?after=2")[0] == 409
        assert call(bridge.url, "/market-feed?after=1")[1]["windows"] == []
        assert call(bridge.url, "/window")[0] == 401
        assert call(bridge.url, "/ready", bridge.token, post=True)[0] == 400
        assert call(bridge.url, "/operator/events", bridge.operator_token, {})[0] == 403
