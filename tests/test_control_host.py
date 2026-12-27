"""A complete trusted control host dispatches, reports health and stops owned workers."""
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import Request, urlopen

from control_batch_diagnostics import batch_diagnostics, diagnostic_worker_spec
from fastapi.testclient import TestClient
from test_control_batches import AUTH, TOKEN, make_plan

from marketworld.control.api import control_app
from marketworld.control.cli import _worker_spec, main
from marketworld.control.isolation import WorkspaceLock
from marketworld.control.registry import RunRegistry, RunState
from marketworld.control.worker import Supervisor


def test_host_dispatches_real_batch_without_manual_supervise(tmp_path: Path) -> None:
    plan = make_plan(tmp_path)
    config = json.loads(plan.read_text(encoding="utf-8"))
    config["schema_version"] = 2
    plan.write_text(json.dumps(config), encoding="utf-8")
    with RunRegistry(tmp_path / "registry") as registry:
        supervisor = Supervisor(registry, spec_for=diagnostic_worker_spec, max_parallel=2)
        with TestClient(control_app(registry, token=TOKEN, supervisor=supervisor)) as client:
            assert client.get("/control/health").status_code == 401
            assert client.get("/control/health", headers=AUTH).json()["scheduler"] == "running"
            response = client.post(
                "/control/runs/batches", headers=AUTH,
                json={"request_id": "host-batch", "plan_path": str(plan)},
            )
            assert response.status_code == 201
            run_id = response.json()["run_id"]
            started = monotonic()
            deadline = started + 30
            while not registry.get(run_id).terminal:
                assert monotonic() < deadline, batch_diagnostics(registry, run_id, started)
                sleep(0.1)
            assert registry.get(run_id).state is RunState.COMPLETED, batch_diagnostics(
                registry, run_id, started,
            )
            verified = client.get(f"/control/runs/{run_id}/batch-evaluation", headers=AUTH)
            assert verified.status_code == 200
            assert verified.json()["scored_trials"] == 4
        assert supervisor.active_run_ids == ()


def test_host_failure_is_reported_and_not_silently_healthy(tmp_path: Path, monkeypatch) -> None:
    with RunRegistry(tmp_path / "registry") as registry:
        supervisor = Supervisor(registry, spec_for=_worker_spec(None))
        def fail():
            raise RuntimeError("injected scheduler failure")
        monkeypatch.setattr(supervisor, "tick", fail)
        with TestClient(control_app(registry, token=TOKEN, supervisor=supervisor)) as client:
            deadline = monotonic() + 5
            while True:
                health = client.get("/control/health", headers=AUTH)
                if health.status_code == 503:
                    assert health.json()["scheduler"] == "failed"
                    break
                assert monotonic() < deadline
                sleep(0.05)


def test_manual_supervisor_cannot_take_a_host_owned_root(tmp_path: Path) -> None:
    root = tmp_path / "registry"
    with RunRegistry(root), WorkspaceLock(root):
        assert main(["--root", str(root), "supervise", "--until-idle"]) == 2


def test_control_cli_supervised_service_real_loopback(tmp_path: Path) -> None:
    plan = make_plan(tmp_path)
    config = json.loads(plan.read_text(encoding="utf-8"))
    config["schema_version"] = 2
    config["cases"] = config["cases"][:1]
    plan.write_text(json.dumps(config), encoding="utf-8")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    root = tmp_path / "host root"
    log = tmp_path / "host.log"
    def request(path, body=None):
        headers = {**AUTH, "Content-Type": "application/json"}
        target = Request(
            f"http://127.0.0.1:{port}{path}", headers=headers,
            data=json.dumps(body).encode("utf-8") if body is not None else None,
        )
        with urlopen(target, timeout=5) as response:
            return json.load(response)
    with log.open("wb") as stream:
        process = subprocess.Popen(
            [sys.executable, "-m", "marketworld.control.cli", "--root", str(root),
             "serve", "--supervise", "--port", str(port)],
            env={**os.environ, "MARKETWORLD_CONTROL_TOKEN": TOKEN},
            stdout=stream, stderr=subprocess.STDOUT,
        )
        try:
            deadline = monotonic() + 30
            while True:
                try:
                    assert request("/control/health")["scheduler"] == "running"
                    break
                except URLError:
                    assert process.poll() is None and monotonic() < deadline
                    sleep(0.1)
            created = request("/control/runs/batches", {
                "request_id": "real-cli", "plan_path": str(plan),
            })
            run_id = created["run_id"]
            deadline = monotonic() + 45
            while True:
                record = request(f"/control/runs/{run_id}")
                if record["state"] == "completed":
                    break
                assert record["state"] not in ("failed", "cancelled")
                assert monotonic() < deadline
                sleep(0.1)
            score = request(f"/control/runs/{run_id}/batch-evaluation")
            assert score["scored_trials"] == score["independently_replayed_trials"] == 2
        finally:
            # No live worker remains on the successful path. Lifespan shutdown
            # and failure handling are separately tested above.
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def test_host_replayed_break_unwinds_root_lock_and_restores_handler(
    tmp_path: Path, monkeypatch,
) -> None:
    """Reproduce Uvicorn's signal replay without needing an actual console."""
    import signal

    import pytest
    import uvicorn

    root = tmp_path / "replayed-break"
    # Use a harmless substitute on POSIX; Windows uses the real signal.
    replay = getattr(signal, "SIGBREAK", signal.SIGTERM)
    monkeypatch.setattr(signal, "SIGBREAK", replay, raising=False)
    monkeypatch.setenv("MARKETWORLD_CONTROL_TOKEN", TOKEN)
    original = signal.getsignal(replay)

    def simulate_uvicorn(app, **kwargs):
        assert (root / ".control-lock").is_file()
        # Uvicorn restores its original handler before replaying the signal.
        assert signal.getsignal(replay) is signal.default_int_handler
        signal.raise_signal(replay)
        pytest.fail("replayed break did not unwind Python frames")

    monkeypatch.setattr(uvicorn, "run", simulate_uvicorn)
    assert main(["--root", str(root), "serve", "--supervise"]) == 0
    assert not (root / ".control-lock").exists()
    assert signal.getsignal(replay) is original


def test_host_startup_failure_is_not_reported_as_clean_stop(tmp_path: Path, monkeypatch) -> None:
    import pytest
    import uvicorn

    root = tmp_path / "startup-failure"
    monkeypatch.setenv("MARKETWORLD_CONTROL_TOKEN", TOKEN)

    def fail(app, **kwargs):
        raise SystemExit(3)

    monkeypatch.setattr(uvicorn, "run", fail)
    with pytest.raises(SystemExit) as caught:
        main(["--root", str(root), "serve", "--supervise"])
    assert caught.value.code == 3
    assert not (root / ".control-lock").exists()
