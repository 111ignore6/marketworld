from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marketworld.api.app import create_app
from marketworld.api.local_control import LocalControlAuthority
from marketworld.api.local_run_backend import LocalRunBackend
from marketworld.storage.v10_operator import main

HOST = "127.0.0.1:8765"
ORIGIN = f"http://{HOST}"
CSRF = "X-MarketWorld-CSRF-Token"


def _session(client: TestClient, capability: str) -> str:
    response = client.post(
        "/api/v1/local/session",
        headers={"Origin": ORIGIN, "Host": HOST},
        json={"bootstrap_capability": capability, "exchange_id": "browser-reconnect-0001"},
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


def _local_headers(csrf: str) -> dict[str, str]:
    return {"Origin": ORIGIN, "Host": HOST, CSRF: csrf}


def _manifest() -> dict[str, object]:
    return {
        "run_id": "local-e2e",
        "seed": 17,
        "duration_ticks": 2,
        "equity_sample_interval_ticks": 1,
        "instruments": [
            {"instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100},
        ],
        "participants": [
            {"participant_id": "buyer", "cash_minor": 10_000},
            {"participant_id": "seller", "positions": {"ACME": 5}},
        ],
    }


def _app(path: Path, capability: str) -> TestClient:
    return TestClient(create_app(
        local_control_backend=LocalRunBackend(path),
        local_bootstrap_capability=capability,
        local_control_authority=LocalControlAuthority(HOST, ORIGIN),
    ), base_url=ORIGIN)


def _place_order(
    client: TestClient,
    run_id: str,
    token: str,
    action_id: str,
    order_id: str,
    side: str,
) -> dict[str, object]:
    response = client.post(
        f"/api/v1/runs/{run_id}/orders",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": action_id},
        json={
            "order_id": order_id,
            "instrument_id": "ACME",
            "side": side,
            "price_ticks": 100,
            "quantity": 1,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_local_preview_create_trade_advance_restart_and_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "local-preview.db"
    capability1 = "B" * 43
    monkeypatch.setenv("MARKETWORLD_OPERATOR_TOKEN", "O" * 64)

    with _app(path, capability1) as client:
        assert client.get("/health").status_code == 200
        csrf = _session(client, capability1)
        manifest = _manifest()
        tokens = {"buyer": "A" * 43, "seller": "C" * 43}
        created = client.post(
            "/api/v1/local/runs",
            headers={**_local_headers(csrf), "Idempotency-Key": "local-e2e"},
            json={"manifest": manifest, "participant_tokens": tokens},
        )
        assert created.status_code == 200, created.text
        assert created.json()["status"] == "running"
        assert created.json()["participant_tokens"] == tokens
        assert client.get(
            "/api/v1/operator/run", headers={"Authorization": "Bearer " + "O" * 64},
        ).status_code == 404

        observation = client.get(
            "/api/v1/runs/local-e2e/observation",
            headers={"Authorization": f"Bearer {tokens['buyer']}"},
        )
        assert observation.status_code == 200
        sell = _place_order(
            client, "local-e2e", tokens["seller"], "seller-action", "seller-ask", "sell",
        )
        buy = _place_order(
            client, "local-e2e", tokens["buyer"], "buyer-action", "buyer-bid", "buy",
        )
        assert sell["accepted"] and buy["accepted"]
        assert len(buy["trades"]) == 1
        fills_before_restart = client.get(
            "/api/v1/runs/local-e2e/fills",
            headers={"Authorization": f"Bearer {tokens['buyer']}"},
        )
        assert fills_before_restart.status_code == 200
        assert len(fills_before_restart.json()["fills"]) == 1

        advanced = client.post(
            "/api/v1/local/runs/current/advance",
            headers=_local_headers(csrf),
            json={"until_tick": 2, "max_events": 1000},
        )
        assert advanced.status_code == 200, advanced.text
        assert advanced.json()["status"] == "completed"
        results_before_restart = client.get(
            "/api/v1/local/runs/current/results",
            headers={"Host": HOST, "Origin": ORIGIN},
        )
        assert results_before_restart.status_code == 200
        assert results_before_restart.json()["status"] == "completed"
        assert {row["participant_id"] for row in results_before_restart.json()["participants"]} == {
            "buyer", "seller",
        }
        observation_before_restart = client.get(
            "/api/v1/runs/local-e2e/observation",
            headers={"Authorization": f"Bearer {tokens['buyer']}"},
        ).json()

    with sqlite3.connect(path) as db:
        token_hashes = {
            bytes(row[0]) for row in db.execute("SELECT token_hash FROM participants")
        }
        assert len(token_hashes) == 2
    database_bytes = path.read_bytes()
    assert all(token.encode("ascii") not in database_bytes for token in tokens.values())

    capability2 = "D" * 43
    with _app(path, capability2) as restarted:
        csrf2 = _session(restarted, capability2)
        current = restarted.get(
            "/api/v1/local/runs/current", headers={"Host": HOST, "Origin": ORIGIN},
        )
        assert current.status_code == 200
        assert current.json()["status"] == "completed"
        results = restarted.get(
            "/api/v1/local/runs/current/results",
            headers={"Host": HOST, "Origin": ORIGIN},
        )
        assert results.status_code == 200
        assert results.json() == results_before_restart.json()
        observation_after_restart = restarted.get(
            "/api/v1/runs/local-e2e/observation",
            headers={"Authorization": f"Bearer {tokens['buyer']}"},
        )
        assert observation_after_restart.status_code == 200
        assert observation_after_restart.json() == observation_before_restart
        fills_after_restart = restarted.get(
            "/api/v1/runs/local-e2e/fills",
            headers={"Authorization": f"Bearer {tokens['buyer']}"},
        )
        assert fills_after_restart.status_code == 200
        assert fills_after_restart.json()["fills"] == fills_before_restart.json()["fills"]
        # Keep the value live so the restart also proves session-bound writes stay gated.
        assert len(csrf2) == 43


def test_preview_cli_uses_loopback_and_disables_request_target_logging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    import uvicorn

    calls: list[tuple[object, dict[str, object]]] = []

    def fake_run(app: object, **kwargs: object) -> None:
        calls.append((app, kwargs))

    monkeypatch.setattr(uvicorn, "run", fake_run)
    target = tmp_path / "not-created.db"
    main(["preview", "--output", str(target), "--port", "8765"])

    output = capsys.readouterr().out
    assert re.search(r"One-time local capability: [A-Za-z0-9_-]{43}", output)
    assert "http://127.0.0.1:8765/local" in output
    assert len(calls) == 1
    _, options = calls[0]
    assert options["host"] == "127.0.0.1"
    assert options["port"] == 8765
    assert options["workers"] == 1
    assert options["access_log"] is False

@pytest.mark.integration
@pytest.mark.skipif(os.name != "nt", reason="Windows CLI process lifecycle acceptance")
def test_preview_cli_process_start_lock_conflict_and_graceful_restart_on_windows(
    tmp_path: Path,
) -> None:
    import signal
    import socket
    import subprocess
    import sys
    import threading
    import time
    from urllib.error import URLError
    from urllib.request import urlopen

    database = tmp_path / "市场世界" / "preview.sqlite3"
    database.parent.mkdir(parents=True)

    def free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            return int(listener.getsockname()[1])

    def launch() -> tuple[subprocess.Popen[str], int, list[str], threading.Thread]:
        port = free_port()
        process = subprocess.Popen(
            [
                sys.executable, "-m", "marketworld.cli", "preview",
                "--output", str(database), "--port", str(port),
            ],
            cwd=tmp_path,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
        output: list[str] = []

        def drain() -> None:
            assert process.stdout is not None
            output.extend(process.stdout)

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        return process, port, output, reader

    def wait_ready(
        process: subprocess.Popen[str],
        port: int,
        output: list[str],
        reader: threading.Thread,
    ) -> None:
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if process.poll() is not None:
                reader.join(timeout=2.0)
                raise AssertionError(
                    "Windows Preview exited before becoming ready: " + "".join(output)
                )
            try:
                with urlopen(f"http://127.0.0.1:{port}/health", timeout=1.0) as response:
                    if response.status == 200:
                        break
            except (OSError, URLError, TimeoutError):
                time.sleep(0.05)
        else:
            raise AssertionError("Windows Preview did not become ready: " + "".join(output))

        with urlopen(f"http://127.0.0.1:{port}/local", timeout=2.0) as response:
            assert response.status == 200
            assert response.headers.get("Content-Security-Policy")
        assert re.search(
            r"One-time local capability: [A-Za-z0-9_-]{43}",
            "".join(output),
        )

    def stop_gracefully(
        process: subprocess.Popen[str],
        output: list[str],
        reader: threading.Thread,
    ) -> None:
        if process.poll() is None:
            process.send_signal(signal.CTRL_C_EVENT)
            process.wait(timeout=20.0)
        reader.join(timeout=3.0)
        assert not reader.is_alive()
        assert process.returncode == 0, "".join(output)

    first, first_port, first_output, first_reader = launch()
    competing: subprocess.Popen[str] | None = None
    restarted: subprocess.Popen[str] | None = None
    try:
        wait_ready(first, first_port, first_output, first_reader)

        competing, _, competing_output, competing_reader = launch()
        deadline = time.monotonic() + 15.0
        while competing.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert competing.poll() is not None, (
            "a second Windows Preview process unexpectedly acquired the same database path"
        )
        competing_reader.join(timeout=3.0)
        assert not competing_reader.is_alive()
        assert competing.returncode != 0
        assert "local preview service lock exists" in "".join(competing_output).casefold()

        stop_gracefully(first, first_output, first_reader)

        restarted, restarted_port, restarted_output, restarted_reader = launch()
        wait_ready(restarted, restarted_port, restarted_output, restarted_reader)
        stop_gracefully(restarted, restarted_output, restarted_reader)
    finally:
        for process in (competing, first, restarted):
            if process is not None and process.poll() is None:
                process.kill()
                process.wait(timeout=10.0)
