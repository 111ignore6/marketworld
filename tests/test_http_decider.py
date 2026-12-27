"""Actual loopback HTTP transport, independent of matching engine ownership."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from marketworld.scenarios.http_decider import HTTPDecisionBridge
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
