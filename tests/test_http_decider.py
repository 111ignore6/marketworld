"""Actual loopback HTTP transport, independent of matching engine ownership."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.economic_trial import run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.http_decider import HTTPDecisionBridge
from marketworld.scenarios.pacing import TrialTiming
from marketworld.scenarios.process_decider import DecisionTimeout

PROTOCOL = "marketworld-economic-window-v1"


def _window(round_number):
    return {"protocol": PROTOCOL, "round": round_number,
            "observation": {"market_revision": round_number + 10}}


def _decision(round_number):
    return {"protocol": PROTOCOL, "round": round_number,
            "observed_revision": round_number + 10, "actions": []}


def _get_current(url, headers):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        with urlopen(Request(url + "/window", headers=headers), timeout=1) as response:
            if response.status == 200:
                return json.load(response)
        time.sleep(0.01)
    pytest.fail("no observed window")


def _post(url, headers, payload):
    return urlopen(Request(
        url + "/decision", data=json.dumps(payload).encode(), headers=headers,
        method="POST",
    ), timeout=2)


def _ready(url, headers):
    with urlopen(Request(url + "/ready", headers=headers, method="POST"), timeout=2) as response:
        assert json.load(response) == {"status": "ready"}


def test_actual_http_entrant_only_receives_and_submits_current_window():
    with HTTPDecisionBridge(2.0) as bridge, ThreadPoolExecutor(max_workers=1) as worker:
        url = bridge.url
        assert url is not None
        headers = {"Authorization": "Bearer " + bridge.token, "Content-Type": "application/json"}
        with pytest.raises(HTTPError) as unauthorized:
            urlopen(url + "/window", timeout=1)
        assert unauthorized.value.code == 401
        _ready(url, headers)
        bridge.wait_ready()
        for number in (1, 2):
            future = worker.submit(bridge, _window(number))
            assert _get_current(url, headers) == _window(number)
            with pytest.raises(HTTPError) as wrong:
                _post(url, headers, _decision(number + 1))
            assert wrong.value.code == 409
            with _post(url, headers, _decision(number)) as response:
                assert response.status == 202
            assert json.loads(future.result(timeout=3)) == _decision(number)
    assert bridge.url is None


def test_http_entrant_timeout_is_not_an_empty_successful_decision():
    with HTTPDecisionBridge(0.1) as bridge:
        assert bridge.url is not None
        _ready(bridge.url, {"Authorization": "Bearer " + bridge.token})
        bridge.wait_ready()
        start = time.monotonic()
        with pytest.raises(DecisionTimeout):
            bridge(_window(1))
        assert time.monotonic() - start >= 0.09
        with pytest.raises(HTTPError) as late:
            _post(bridge.url, {"Authorization": "Bearer " + bridge.token}, _decision(1))
        assert late.value.code == 410


@pytest.mark.integration
def test_actual_separate_http_entrant_continuous_market_and_information(tmp_path):
    entry = Path(__file__).resolve().parents[1] / "examples/entrants/economic_http_entrant.py"
    session = tmp_path / "session.private.json"
    agent = tmp_path / "agent"
    agent.mkdir()
    bridge = HTTPDecisionBridge(10)
    process = None
    try:
        with bridge:
            session.write_text(json.dumps({
                "url": bridge.url, "entrant_token": bridge.token,
            }), encoding="utf-8")
            process = subprocess.Popen([
                sys.executable, "-I", "-S", str(entry), "--session", str(session),
                "--strategy", "equal-weight", "--check-information", "--idle-timeout", "30",
            ], cwd=agent, env=_agent_environment(agent, {}), stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)
            report = run_economic_trial(
                WorldConfig(42, "information_noise", firms=5, background_traders=10),
                tmp_path / "world", bridge, history_mode="continuous-v1",
                maker_policy="inventory-v1", liquidity_profile="notional-v1",
                range_codec="zstd-9", timing=TrialTiming("budgeted", 10),
                public_information_http=True,
                public_statements_http=True,
            )
        assert process.wait(timeout=5) == 0
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(timeout=5)
    assert report["recovery_verified"] and report["decision_windows"] == 180
    assert report["entrant_accepted"] > 0
    assert report["traded_prehistory"]["continuous_with_formal_exchange"]
    assert report["traded_prehistory"]["recovery_verified"]
    assert report["traded_prehistory"]["trade_count"] > 0
    assert report["formal_tick_offset"] == 120
    assert report["independent_metrics"]["observation_count"] == 182
    assert report["independent_metrics"]["start_tick"] == 120
    assert report["storage_profile"]["durable_submit_cancel_actions"] == (
        report["background_submitted"] + report["background_cancelled"]
        + report["entrant_actions"] + report["traded_prehistory"]["actions"]
    )
    assert report["timing"]["transport"] == "http"
    assert report["timing"]["external_decision_enforced"]
    assert report["public_information_http"]["published_windows"] == 300
    assert report["public_information_http"]["published_financial_statements"] > 0
    assert not (tmp_path / "world/prehistory.sqlite3").exists()
    retained = (tmp_path / "world/report.json").read_text()
    assert bridge.token not in retained and "http://127.0.0.1:" not in retained
