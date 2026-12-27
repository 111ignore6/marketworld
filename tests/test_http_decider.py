"""Actual loopback HTTP transport, independent of matching engine ownership."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.economic_trial import (
    TerminalAckBudgetInsufficient,
    run_economic_trial,
)
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.http_decider import HTTPDecisionBridge, HTTPTerminalAckTimeout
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
        # Legacy clients have no negotiated wait; never require a reservation.
        assert bridge.finish(2, check_ack_budget=lambda _: pytest.fail(
            "legacy client must not reserve acknowledgement budget",
        )) is False
    assert bridge.url is None


def test_participant_terminal_serves_only_static_assets_and_preserves_authentication():
    with HTTPDecisionBridge(2.0) as bridge:
        url = bridge.url
        assert url is not None
        for path, mime in (
            ("/participant", "text/html"),
            ("/participant/", "text/html"),
            ("/participant/participant.css", "text/css"),
            ("/participant/participant.js", "text/javascript"),
        ):
            with urlopen(url + path, timeout=2) as response:
                data = response.read()
                assert response.status == 200 and data
                assert response.headers["content-type"].startswith(mime)
                assert response.headers["Cache-Control"] == "no-store"
                assert response.headers["Referrer-Policy"] == "no-referrer"
                assert response.headers["X-Content-Type-Options"] == "nosniff"
                csp = response.headers["Content-Security-Policy"]
                assert "frame-ancestors 'none'" in csp and "connect-src 'self'" in csp
                assert "'unsafe-inline'" not in csp and bridge.token.encode() not in data
        for path in ("/participant/market.sqlite3", "/participant/%2E%2E%2Fhttp_decider.py"):
            with pytest.raises(HTTPError) as missing:
                urlopen(url + path, timeout=2)
            assert missing.value.code == 404
        for path, method in (("/window", "GET"), ("/ready", "POST"), ("/decision", "POST")):
            with pytest.raises(HTTPError) as unavailable:
                urlopen(Request(url + path, method=method), timeout=2)
            assert unavailable.value.code == 401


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


def _safe_child_diagnostic(process):
    if process.stderr is None:
        return {"stderr": "unavailable"}
    raw = process.stderr.read(4097)
    try:
        data = json.loads(raw)
        expected = {"phase", "error_type", "reason_type", "errno", "winerror", "http_status"}
        if set(data) != expected:
            raise ValueError
        for key in ("phase", "error_type", "reason_type"):
            value = data[key]
            if value is not None and (
                not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value)
            ):
                raise ValueError
        if any(data[k] is not None and type(data[k]) is not int
               for k in ("errno", "winerror", "http_status")):
            raise ValueError
        return data
    except (TypeError, ValueError):
        # Never dump unclassified child stderr, which could contain private data.
        return {"unclassified_stderr_bytes": len(raw)}


def test_negotiated_terminal_handshake_and_exact_last_receipt_replay():
    with HTTPDecisionBridge(2) as bridge, ThreadPoolExecutor(max_workers=1) as worker:
        url = bridge.url
        assert url is not None
        headers = {"Authorization": "Bearer " + bridge.token,
                   "X-MarketWorld-Terminal-Ack": "v1"}
        with urlopen(Request(url + "/ready", headers=headers, method="POST"), timeout=2) as r:
            assert json.load(r) == {"status": "ready", "terminal_ack": "v1"}
        first = worker.submit(bridge, _window(1))
        assert _get_current(url, headers) == _window(1)
        with _post(url, headers, _decision(1)) as response:
            assert json.load(response) == {"status": "received"}
        assert json.loads(first.result(timeout=3)) == _decision(1)
        # The first reply may have been lost on the wire after acceptance.
        with _post(url, headers, _decision(1)) as response:
            assert json.load(response) == {"status": "already_received"}
        second = worker.submit(bridge, _window(2))
        assert _get_current(url, headers) == _window(2)
        with _post(url, headers, _decision(1)) as response:
            assert json.load(response) == {"status": "already_received"}
        assert not second.done()
        conflict = {**_decision(1), "actions": [{"changed": True}]}
        with pytest.raises(HTTPError) as conflicting:
            _post(url, headers, conflict)
        assert conflicting.value.code == 409
        with _post(url, headers, _decision(2)):
            pass
        assert json.loads(second.result(timeout=3)) == _decision(2)
        with pytest.raises(HTTPError) as prior:
            _post(url, headers, _decision(1))
        assert prior.value.code == 409
        finished = worker.submit(bridge.finish, 2)
        assert _get_current(url, headers) == {"terminal": "completed", "completed_rounds": 2}
        assert not finished.done()
        with pytest.raises(HTTPError) as wrong:
            urlopen(Request(url + "/terminal-ack?completed_rounds=1",
                            headers=headers, method="POST"), timeout=2)
        assert wrong.value.code == 409
        with pytest.raises(HTTPError) as unauth:
            urlopen(Request(url + "/terminal-ack?completed_rounds=2", method="POST"), timeout=2)
        assert unauth.value.code == 401
        with urlopen(Request(url + "/terminal-ack?completed_rounds=2",
                             headers=headers, method="POST"), timeout=2) as r:
            assert json.load(r) == {"status": "acknowledged"}
        assert finished.result(timeout=3) is True


def test_negotiated_terminal_ack_timeout_fails_not_success(monkeypatch):
    monkeypatch.setattr("marketworld.scenarios.http_decider.TERMINAL_ACK_TIMEOUT_SECONDS", 0.1)
    with HTTPDecisionBridge(2) as bridge, ThreadPoolExecutor(max_workers=1) as worker:
        url = bridge.url
        assert url is not None
        headers = {"Authorization": "Bearer " + bridge.token,
                   "X-MarketWorld-Terminal-Ack": "v1"}
        with urlopen(Request(url + "/ready", headers=headers, method="POST"), timeout=2):
            pass
        future = worker.submit(bridge, _window(1))
        assert _get_current(url, headers) == _window(1)
        with _post(url, headers, _decision(1)):
            pass
        future.result(timeout=3)
        with pytest.raises(HTTPTerminalAckTimeout):
            bridge.finish(1)


@pytest.mark.integration
def test_actual_sample_entrant_does_not_treat_abrupt_partial_close_as_success(tmp_path):
    entry = Path(__file__).resolve().parents[1] / "examples/entrants/economic_http_entrant.py"
    session = tmp_path / "session.private.json"
    process = None
    bridge = HTTPDecisionBridge(10)
    try:
        with bridge:
            session.write_text(json.dumps({
                "url": bridge.url, "entrant_token": bridge.token,
            }), encoding="utf-8")
            process = subprocess.Popen([
                sys.executable, "-I", "-S", str(entry), "--session", str(session),
                "--strategy", "cash", "--idle-timeout", "3",
            ], cwd=tmp_path, env=_agent_environment(tmp_path, {}), stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE)
            bridge.wait_ready()
            request = _window(1)
            request["max_actions"] = 16
            request["observation"].update({
                "account": {"available_cash_minor": 1000, "cash_minor": 1000,
                            "reserved_cash_minor": 0, "positions": []},
                "instruments": [{"instrument_id": "F1", "best_bid": None,
                                 "best_ask": None, "trading_halted": False}],
            })
            request["world"] = {"day": 0, "reference_ticks": [["F1", 100]], "disclosures": []}
            assert json.loads(bridge(request)) == _decision(1)
            # Explicitly do not publish successful terminal state. The old
            # sample interpreted this disconnect after round 1 as exit zero.
        code = process.wait(timeout=5)
        assert code != 0, "partial run must not report successful participant completion"
        diagnostic = _safe_child_diagnostic(process)
        assert diagnostic.get("phase") == "poll", diagnostic
        if bridge.token in json.dumps(diagnostic):
            pytest.fail("credential exposed in child diagnostic")
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(timeout=5)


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
                stderr=subprocess.PIPE)
            report = run_economic_trial(
                WorldConfig(42, "information_noise", firms=5, background_traders=10),
                tmp_path / "world", bridge, history_mode="continuous-v1",
                maker_policy="inventory-v1", liquidity_profile="notional-v1",
                range_codec="zstd-9", timing=TrialTiming("budgeted", 10),
                public_information_http=True,
                public_statements_http=True,
            )
        code = process.wait(timeout=5)
        diagnostic = _safe_child_diagnostic(process)
        assert code == 0, diagnostic
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(timeout=5)
    assert report["recovery_verified"] and report["decision_windows"] == 180
    assert report["http_terminal_acknowledged"] is True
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
    if bridge.token in retained or "http://127.0.0.1:" in retained:
        pytest.fail("private transport credential or address persisted")


def test_sample_poll_retries_windows_like_reset_without_treating_it_as_completion(monkeypatch):
    import runpy
    from http.client import RemoteDisconnected

    entry = Path(__file__).resolve().parents[1] / "examples/entrants/economic_http_entrant.py"
    exchange = runpy.run_path(str(entry))["_exchange"]
    calls = []

    class Reply:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self):
            return b'{"terminal":"completed","completed_rounds":1}'

    def disrupted(*_, **__):
        calls.append(1)
        if len(calls) == 1:
            raise ConnectionResetError(10054, "private endpoint")
        if len(calls) == 2:
            raise RemoteDisconnected("private endpoint")
        return Reply()

    monkeypatch.setitem(exchange.__globals__, "urlopen", disrupted)
    status, payload = exchange(Request("http://127.0.0.1:1/window"), time.monotonic() + 1)
    assert len(calls) == 3 and status == 200
    assert json.loads(payload) == {"terminal": "completed", "completed_rounds": 1}


@pytest.mark.integration
@pytest.mark.parametrize("insufficient_budget", [False, True])
def test_unacknowledged_completed_http_market_has_no_completed_report(
    tmp_path, monkeypatch, insufficient_budget,
):
    wait = 1000.0 if insufficient_budget else 0.1
    monkeypatch.setattr("marketworld.scenarios.http_decider.TERMINAL_ACK_TIMEOUT_SECONDS", wait)
    root = tmp_path / "unacknowledged"
    bridge = HTTPDecisionBridge(10)
    with bridge, ThreadPoolExecutor(max_workers=1) as executor:
        assert bridge.url is not None
        url = bridge.url
        headers = {"Authorization": "Bearer " + bridge.token,
                   "Content-Type": "application/json", "X-MarketWorld-Terminal-Ack": "v1"}

        def accepts_decisions_but_never_acks_terminal():
            with urlopen(Request(url + "/ready", headers=headers, method="POST"), timeout=2):
                pass
            for number in range(1, 181):
                request = _get_current(url, headers)
                assert request["round"] == number
                reply = {
                    "protocol": request["protocol"], "round": request["round"],
                    "observed_revision": request["observation"]["market_revision"], "actions": [],
                }
                with _post(url, headers, reply) as response:
                    assert response.status == 202
            # Deliberately return without terminal acknowledgement.

        client = executor.submit(accepts_decisions_but_never_acks_terminal)
        expected = TerminalAckBudgetInsufficient if insufficient_budget else HTTPTerminalAckTimeout
        with pytest.raises(expected):
            run_economic_trial(
                WorldConfig(42, firms=5, background_traders=5), root, bridge, range_codec="zstd-9",
            )
        client.result(timeout=2)
        if insufficient_budget:
            # The failed preflight never made a verified market terminal visible.
            with urlopen(Request(url + "/window", headers=headers), timeout=2) as response:
                assert response.status == 204
            with pytest.raises(HTTPError) as no_terminal:
                urlopen(Request(url + "/terminal-ack?completed_rounds=180",
                                headers=headers, method="POST"), timeout=2)
            assert no_terminal.value.code == 409
    assert not (root / "report.json").exists()
    failure = json.loads((root / "failure.json").read_text(encoding="utf-8"))
    assert failure["completed_windows"] == 180
    detail = failure["timing_failure"]
    if insufficient_budget:
        assert detail["stage"] == "http_terminal_ack_budget_insufficient"
        assert 0 < detail["remaining_wall_seconds"] < detail["required_wall_seconds"] == wait
    else:
        assert detail["stage"] == "http_terminal_ack_timeout"
