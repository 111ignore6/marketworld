"""Research adapter protocol conformance at the actual loopback entry point."""

import socket
import time
from pathlib import Path
from urllib.parse import urlsplit

from marketworld.scenarios.product_client import call
from marketworld.scenarios.product_research import ProductBridge


def sock(url):
    port = urlsplit(url).port
    return socket.create_connection(("127.0.0.1", port), timeout=2)


def test_product_contract_roles_and_framing(tmp_path: Path):
    with ProductBridge(tmp_path / "trial", "benchmark-rehearsal") as bridge:
        url = bridge.url
        code, contract = call(url, "/contract")
        assert code == 200 and contract["ranking_eligible"] is False
        assert "$defs" in contract["decision_schema"]
        assert call(url, "/window", bridge.operator_token)[0] == 401
        assert call(url, "/ready", bridge.token, post=True)[0] == 400
        assert call(url, "/ready", bridge.token, {"x": 1}, ready=True)[0] == 400
        assert call(url, "/ready", bridge.token, ready=True)[0] == 200
        assert call(url, "/terminal-ack?completed_rounds=1", bridge.token, {"x": 1})[0] == 400
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen

        nested = b'{"x":' + b"[" * 1300 + b"0" + b"]" * 1300 + b"}"
        try:
            urlopen(
                Request(
                    url + "/decision",
                    data=nested,
                    headers={
                        "Authorization": "Bearer " + bridge.token,
                        "Content-Type": "application/json",
                    },
                )
            )
        except HTTPError as error:
            assert error.code == 400
        else:
            raise AssertionError("deeply nested malformed request accepted")
        assert urlopen(url + "/participant").status == 200
        assert call(url, "/operator/state", bridge.token)[0] == 401
        assert call(url, "/operator/events", bridge.operator_token, {"bad": True})[0] == 403
        assert call(url, "/terminal", bridge.token)[0] == 409
        assert call(url, "/operator/events", bridge.operator_token, {"x": "a" * 5000})[0] == 413
        with sock(url) as s:
            s.sendall(
                (
                    "GET /status HTTP/1.1\r\nHost: localhost\r\n"
                    f"Authorization: Bearer {bridge.token}\r\n"
                    f"Authorization: Bearer {bridge.operator_token}\r\n\r\n"
                ).encode()
            )
            assert b" 400 " in s.recv(1024)
        assert call(url, "/status", bridge.token)[0] == 200


def test_product_preheader_deadline_and_recovery(tmp_path: Path):
    with ProductBridge(tmp_path / "trial", "simulator") as bridge:
        start = time.monotonic()
        with sock(bridge.url) as s:
            s.sendall(b"GET /contract HTTP/1.1\r\nHost: localhost\r\nX-Slow: ")
            closed = False
            while time.monotonic() - start < 7.5:
                time.sleep(0.4)
                try:
                    s.sendall(b"x")
                    s.settimeout(0.02)
                    if s.recv(1) == b"":
                        closed = True
                        break
                except TimeoutError:
                    continue
                except OSError:
                    closed = True
                    break
            assert closed and time.monotonic() - start >= 5.5
        assert call(bridge.url, "/contract")[0] == 200


def test_product_preheader_idle_and_connection_cap(tmp_path: Path):
    with ProductBridge(tmp_path / "trial", "simulator") as bridge:
        with sock(bridge.url) as s:
            s.sendall(b"GET /contract")
            s.settimeout(3)
            try:
                assert s.recv(1) == b""
            except OSError as exc:
                if getattr(exc, "winerror", None) not in (10053, 10054):
                    raise
        sockets = []
        try:
            for _ in range(24):
                s = sock(bridge.url)
                s.sendall(b"GET /contract")
                sockets.append(s)
            with sock(bridge.url) as extra:
                extra.settimeout(1.5)
                try:
                    extra.sendall(b"GET /contract HTTP/1.1\r\nHost: localhost\r\n\r\n")
                    response = extra.recv(1024)
                    assert response == b""
                except OSError as exc:
                    # Windows can report closed sockets as local abort/reset.
                    # Neither timeout nor received data is accepted as closure.
                    if not isinstance(exc, ConnectionResetError) and getattr(
                        exc, "winerror", None
                    ) not in (10053, 10054):
                        raise
        finally:
            for s in sockets:
                s.close()
        time.sleep(0.05)
        assert call(bridge.url, "/contract")[0] == 200
