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
