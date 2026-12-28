"""Bounded loopback tests and real participant entrypoint; synthetic data only."""

from __future__ import annotations

import argparse
import json
import os
import select
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pilot import Director, canonical, digest, host, read_journal

from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.http_decider import HTTPDecisionBridge


def call(url, path, token=None, payload=None):
    headers = {"Authorization": "Bearer " + token} if token else {}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    try:
        with urlopen(Request(url + path, payload, headers), timeout=4) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        return exc.code, json.load(exc)


def packed(body):
    return json.dumps(body).encode()


def bounded(root):
    d = Director(root / "sentinel-journal.jsonl", {})
    server = host(d)
    url = f"http://127.0.0.1:{server.server_port}"
    sockets = []
    before = threading.active_count()
    try:
        for _ in range(8):
            sock = socket.create_connection(("127.0.0.1", server.server_port), timeout=2)
            sock.sendall(b"GET /public HTTP/1.1\r\n")
            sockets.append(sock)
        time.sleep(0.2)
        peak = threading.active_count() - before
        # One additional complete benign request; capacity is saturated.
        try:
            call(url, "/public")
            capped = False
        except (OSError, TimeoutError):
            capped = True
        time.sleep(2.3)
        status, _ = call(url, "/public")
        assert capped and peak <= 8 and status == 200

        def header_status(request):
            with socket.create_connection(("127.0.0.1", server.server_port), timeout=3) as sock:
                sock.sendall(request)
                return int(sock.recv(1024).split(b" ", 2)[1])

        auth = ("Authorization: Bearer " + d.operator + "\r\n").encode()
        duplicate_auth = header_status(
            b"GET /operator/state HTTP/1.1\r\nHost: localhost\r\n" + auth + auth + b"\r\n"
        )
        duplicate_length = header_status(
            b"POST /operator/events HTTP/1.1\r\nHost: localhost\r\n"
            + auth
            + b"Content-Length: 2\r\nContent-Length: 2\r\n\r\n{}"
        )
        assert duplicate_auth == 403 and duplicate_length == 409
        # Single peer sends a few header bytes spaced below the idle timeout.
        # It must still be closed at the absolute deadline.
        with socket.create_connection(("127.0.0.1", server.server_port), timeout=2) as drip:
            drip.sendall(b"GET /public HTTP/1.1\r\nX-Sentinel: ")
            started = time.monotonic()
            drip_closed = False
            while time.monotonic() - started < 8:
                try:
                    ready, _, _ = select.select([drip], [], [], 0.4)
                    if ready and not drip.recv(4096):
                        drip_closed = True
                        break
                    drip.sendall(b"x")
                except OSError:
                    drip_closed = True
                    break
            drip_elapsed = time.monotonic() - started
        assert drip_closed and 5.5 <= drip_elapsed < 8
        assert call(url, "/public")[0] == 200
        return {
            "absolute_deadline_closed_slow_header": drip_closed,
            "slow_header_elapsed_seconds": round(drip_elapsed, 3),
            "duplicate_auth_status": duplicate_auth,
            "duplicate_length_status": duplicate_length,
            "active_handler_delta": peak,
            "excess_connection_closed": capped,
            "recovered_after_header_timeout": status == 200,
        }
    finally:
        for sock in sockets:
            sock.close()
        server.shutdown()
        server.server_close()


def cross_session():
    # Two real stable HTTP bridge listeners; no shared participant credentials.
    with HTTPDecisionBridge(3) as a, HTTPDecisionBridge(3) as b:
        assert a.url and b.url
        assert call(a.url, "/window", b.token)[0] == 401
        assert call(b.url, "/window", a.token)[0] == 401
        assert call(a.url, "/ready", a.token, b"")[0] == 200
        assert call(b.url, "/ready", b.token, b"")[0] == 200
    return {"cross_session_bearer_denied": True, "legitimate_ready_both": True}


def exercise(root):
    here = Path(__file__).resolve().parent
    calls = []
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    with subprocess.Popen(
        [
            sys.executable,
            str(here / "participant_pilot.py"),
            str(root / "market"),
            "--seconds",
            "8",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    ) as proc:
        login = json.loads(proc.stdout.readline())
        url, op, entrant = login["url"], login["operator_token"], login["entrant_token"]

        def check(label, path, token=None, payload=None, expected=200):
            status, body = call(url, path, token, payload)
            encoded = json.dumps(body)
            assert op not in encoded and entrant not in encoded
            assert status == expected, (label, status, body)
            if label != "state":
                calls.append({"case": label, "status": status})
            return body

        def until(n):
            end = time.monotonic() + 30
            while time.monotonic() < end:
                s = check("state", "/participant/state", entrant)
                if s["tick"] == n and s["accepting"]:
                    return s
                assert s["tick"] <= n
                time.sleep(0.05)
            raise RuntimeError("missed boundary")

        s = until(1)
        for path in ("/participant/state", "/entrant", "/operator/state"):
            check("missing bearer", path, expected=403)
        check("entrant denied operator", "/operator/state", entrant, expected=403)
        check("operator denied entrant", "/participant/state", op, expected=403)
        check("wrong bearer", "/participant/state", "synthetic-wrong", expected=403)
        check("artifact traversal", "/public/../dummy-sentinel.json", entrant, expected=404)
        check("other participant", "/participant/other", entrant, expected=404)
        event = {
            "event_id": "director-test",
            "kind": "rumor",
            "audience": "entrant:entrant",
            "industry": "materials",
            "release_tick": 2,
            "expected_tick": s["tick"],
            "expected_revision": s["revision"],
            "headline": "Synthetic sentinel rumor",
            "signal_bps": 100,
        }
        check("entrant denied event", "/operator/events", entrant, packed(event), 403)
        check("operator event", "/operator/events", op, packed(event), 201)
        check("duplicate event", "/operator/events", op, packed(event), 409)
        for label, body in (
            ("oversize body", b"x" * 4097),
            ("invalid JSON", b"{"),
            ("duplicate JSON", b'{"action_id":"a","action_id":"b"}'),
        ):
            check(label, "/participant/actions", entrant, body, 409)
        bad = {
            "action_id": "future",
            "kind": "hold",
            "expected_tick": 2,
            "expected_revision": s["revision"],
        }
        check("future action", "/participant/actions", entrant, packed(bad), 409)
        check("operator denied entrant action", "/participant/actions", op, packed(bad), 403)
        assert "Synthetic sentinel rumor" not in json.dumps(check("public before", "/public"))
        assert "Synthetic sentinel rumor" not in json.dumps(
            check("private before", "/entrant", entrant)
        )
        s = until(2)
        assert "Synthetic sentinel rumor" in json.dumps(s["news"])
        pub = check("public after", "/public")
        assert "Synthetic sentinel rumor" not in json.dumps(pub)
        assert not {"observation", "own_orders", "own_fill_feed", "recent_receipts"} & pub.keys()
        q = next(q for q in s["observation"]["instruments"] if q["best_ask"])
        order = {
            "action_id": "buy1",
            "kind": "submit",
            "expected_tick": 2,
            "expected_revision": s["revision"],
            "order_id": "own1",
            "symbol": q["instrument_id"],
            "side": "buy",
            "quantity": 1,
            "limit_ticks": q["best_ask"][0],
        }
        real = check("actual one-share order", "/participant/actions", entrant, packed(order))
        duplicate = check("exact retry", "/participant/actions", entrant, packed(order))
        assert real == duplicate and real["receipt"]["accepted"]
        check(
            "altered retry", "/participant/actions", entrant, packed({**order, "quantity": 2}), 409
        )
        check(
            "stale new action",
            "/participant/actions",
            entrant,
            packed({**order, "action_id": "new"}),
            409,
        )
        check(
            "other order cancel",
            "/participant/actions",
            entrant,
            packed(
                {
                    "action_id": "alien",
                    "kind": "cancel",
                    "expected_tick": 2,
                    "expected_revision": check("refresh", "/participant/state", entrant)[
                        "revision"
                    ],
                    "order_id": "not-owned",
                }
            ),
            409,
        )
        proc.communicate(timeout=110)
        assert proc.returncode == 0, "actual market failed"
    result = json.loads((root / "market/evidence.json").read_bytes())
    assert result["recovered_read_only"] and len(result["actor_actions"]) == 1
    # Mutate copies only; compare an independently held original chain head.
    private_journal = root / "market/private-director.jsonl"
    rows, original_head = read_journal(private_journal)
    assert original_head == result["journal_head"]
    changed = json.loads(private_journal.read_bytes().splitlines()[0])
    changed["data"]["revision"] = -1
    edited = root / "modified-journal-copy.jsonl"
    edited.write_bytes(
        canonical(changed)
        + b"\n"
        + b"\n".join(private_journal.read_bytes().splitlines()[1:])
        + b"\n"
    )
    try:
        read_journal(edited)
        raise AssertionError("tamper unexpectedly passed")
    except ValueError:
        pass
    # Recomputed whole journal is internally valid but differs from external
    # commitment. Never claim internal hash-chain alone stops a same-user writer.
    rewritten = root / "rehashed-journal-copy.jsonl"
    rows[0]["data"]["revision"] = -1
    head = "0" * 64
    output = []
    for row in rows:
        row["prev"] = head
        head = digest(row)
        output.append(canonical({**row, "sha256": head}))
    rewritten.write_bytes(b"\n".join(output) + b"\n")
    assert read_journal(rewritten)[1] != original_head
    # Test same-user process boundary ONLY with a fabricated sentinel.
    sentinel = root / "operator-synthetic.txt"
    sentinel.write_text("sentinel-not-secret")
    env = _agent_environment(root / "child", {})
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "from pathlib import Path; import sys; p=Path(sys.argv[1]); "
            "assert p.read_text()=='sentinel-not-secret'; p.write_text('sentinel-modified')",
            str(sentinel),
        ],
        env=env,
        cwd=root / "child",
        check=True,
    )
    assert probe.returncode == 0 and sentinel.read_text() == "sentinel-modified"
    return {
        "calls": calls,
        "actual_actions": len(result["actor_actions"]),
        "recovered_read_only": True,
        "same_user_sentinel_read_write": True,
        "ordinary_journal_tamper_rejected": True,
        "rehashed_copy_differs_from_external_head": True,
        "database_sha256": result["database_sha256"],
        "fingerprint": result["fingerprint"],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root.resolve()
    root.mkdir()
    result = {
        "schema": "director-security-acceptance-v1",
        "source": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "bounded": bounded(root),
        "cross_session": cross_session(),
        "actual": exercise(root),
    }
    (root / "security-result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
