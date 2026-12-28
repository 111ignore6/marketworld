"""Installed paced product scope and complete historical data lifecycle."""

from pathlib import Path

import pytest

from marketworld.scenarios.paced_http_full_runtime import KNOWN_PLANS, source_attestation
from marketworld.scenarios.paced_http_product import VERSION, ProductPacedSessionBridge
from marketworld.scenarios.product_client import call
from marketworld.scenarios.product_research import digest


def test_history_before_ready_and_immutable_public_scope(tmp_path: Path) -> None:
    with ProductPacedSessionBridge(tmp_path, "economic-world-v1", KNOWN_PLANS["v1"]) as b:
        assert b.url is not None
        c, contract = call(b.url, "/contract")
        assert c == 200 and contract["version"] == VERSION
        assert call(b.url, "/history")[0] == 409
        assert call(b.url, "/ready", b.token, ready=True)[0] == 409
        assert call(b.url, "/ready", ready=True)[0] == 401
        b.company_profiles = [
            {"symbol": f"F{i:02d}", "industry": "fixture", "shares": 100} for i in range(1, 21)
        ]
        reference = [
            {
                "day": d,
                "reference_ticks": [(f"F{i:02d}", i) for i in range(1, 21)],
                "index_levels": [],
            }
            for d in range(-120, 0)
        ]
        traded = [
            {
                "symbol": f"F{i:02d}",
                "day": d,
                "open_ticks": None,
                "high_ticks": None,
                "low_ticks": None,
                "close_ticks": None,
                "trade_count": 0,
                "volume": 0,
            }
            for d in range(-120, 0)
            for i in range(1, 21)
        ]
        bad = [dict(x) for x in traded]
        bad[0]["private_account"] = "forbidden"
        with pytest.raises(ValueError):
            b.publish_history(reference, bad)
        b.publish_history(reference, traded)
        traded[0]["private_account"] = "not exposed"
        reference[0]["hidden"] = "not exposed"
        c, h = call(b.url, "/history")
        assert c == 200 and h["history_sessions"] == 120
        assert len(h["reference_history"]) == 120 and len(h["traded_history"]) == 2400
        assert h["history_sha256"] == digest({k: v for k, v in h.items() if k != "history_sha256"})
        assert (
            h["traded_history"][0]["open_ticks"] is None
            and "private_account" not in h["traded_history"][0]
        )
        assert "hidden" not in h["reference_history"][0]
        assert call(b.url, "/ready", b.token, ready=True)[0] == 200
        with pytest.raises(ValueError):
            b.publish_history(reference, traded)
        assert call(b.url, "/operator/events", b.operator_token, {})[0] == 403


def test_source_attestation_bundled_fixture() -> None:
    a = source_attestation()
    assert a["commitment"] == digest(a["module_sha256"])
    assert (
        a["module_sha256"]["fixtures/exam_stimulus_known_demo.json"]
        == "2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
    )


def test_duplicate_new_submit_ids_rejected_before_reply_and_corrected_round_can_continue(
    tmp_path: Path,
) -> None:
    import json
    import time
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import asdict

    from marketworld.market.market import MarketSnapshot
    from marketworld.scenarios.economic_world import WorldConfig, generate_world

    world = generate_world(WorldConfig(314159265, windows_per_day=24))
    with ProductPacedSessionBridge(tmp_path, "economic-world-v1", KNOWN_PLANS["v1"]) as b:
        assert b.url is not None
        b.company_profiles = [
            {"symbol": f.symbol, "industry": f.industry, "shares": f.shares} for f in world.firms
        ]
        reference = [
            {"day": v.day, "reference_ticks": v.reference_ticks, "index_levels": v.index_levels}
            for v in world.history
        ]
        traded = [
            {
                "symbol": p["symbol"],
                "day": d,
                "open_ticks": None,
                "high_ticks": None,
                "low_ticks": None,
                "close_ticks": None,
                "trade_count": 0,
                "volume": 0,
            }
            for d in range(-120, 0)
            for p in b.company_profiles
        ]
        b.publish_history(reference, traded)
        assert call(b.url, "/ready", b.token, ready=True)[0] == 200
        b.clock_anchor_ns = time.perf_counter_ns()
        quotes = [
            asdict(
                MarketSnapshot(f.symbol, f.symbol, 1, (10, 2), (12, 1), 11, 11, 11, 11, 1, 11, 121)
            )
            for f in world.firms
        ]

        def publish(w):
            b.publish_market(w, 120 + w, w, asdict(world.trading[w - 1]), quotes)

        def request(n, w):
            return {
                "protocol": "marketworld-economic-window-v1",
                "round": n,
                "market_window": w,
                "tick": 120 + w,
                "observation": {"market_revision": w},
            }

        def action(oid):
            return {
                "kind": "submit",
                "order_id": oid,
                "instrument_id": world.firms[0].symbol,
                "side": "buy",
                "price_ticks": 12,
                "quantity": 1,
            }

        def respond(n, w, acts):
            return {
                "protocol": "marketworld-economic-window-v1",
                "round": n,
                "observed_revision": w,
                "actions": acts,
            }

        def wait_window():
            for _ in range(100):
                c, obs = call(b.url, "/window", b.token)
                if c == 200:
                    return obs
                time.sleep(0.01)
            raise AssertionError("active window not published")

        with ThreadPoolExecutor(max_workers=1) as thread:
            publish(1)
            future = thread.submit(b.decide_with_timeout, request(1, 1), 2.0)
            wait_window()
            bad = respond(1, 1, [action("new-a"), action("new-a")])
            assert call(b.url, "/decision", b.token, bad) == (
                409,
                {"detail": "duplicate new submit order_id; use unique IDs"},
            )
            assert b._accepted_submit_ids == set() and not future.done()
            good = respond(1, 1, [action("new-a")])
            assert call(b.url, "/decision", b.token, good) == (202, {"status": "received"})
            assert json.loads(future.result(timeout=2)) == good
            assert call(b.url, "/decision", b.token, good) == (202, {"status": "already_received"})
            assert b._accepted_submit_ids == {"new-a"}
            for w in range(2, 6):
                publish(w)
            future = thread.submit(b.decide_with_timeout, request(2, 5), 2.0)
            wait_window()
            assert call(b.url, "/decision", b.token, respond(2, 5, [action("new-a")]))[0] == 409
            assert not future.done() and b._accepted_submit_ids == {"new-a"}
            good = respond(2, 5, [action("new-b")])
            assert call(b.url, "/decision", b.token, good)[0] == 202
            assert json.loads(future.result(timeout=2)) == good
            assert b._accepted_submit_ids == {"new-a", "new-b"}
