"""Bounded acceptance of the real control host. Standard-library only.
Windows: --app points at extracted MarketWorld portable ZIP.
POSIX: --source points at checked candidate checkout, with package installed.
A source run does not verify the Windows .cmd wrapper or packaged interpreter.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args, env=None, timeout=60):
    p = subprocess.run(
        args, capture_output=True, text=True, encoding="utf-8", env=env, timeout=timeout
    )
    if p.returncode:
        raise AssertionError(f"command exit {p.returncode}: {p.stderr[-1000:]}")
    return json.loads(p.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--source", type=Path)
    group.add_argument("--app", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    portable = args.app is not None
    app = (args.app or args.source).resolve(strict=True)
    if portable and os.name != "nt":
        raise SystemExit("portable acceptance requires Windows")
    if portable:
        # A hosted runner may be a service with no attached console. Allocate
        # one if needed so a targeted CTRL_BREAK_EVENT has a delivery surface.
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        if not kernel32.GetConsoleCP() and not kernel32.AllocConsole():
            raise OSError(ctypes.get_last_error(), "cannot allocate a test console")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    runtime = str(app / "runtime/python.exe") if portable else sys.executable
    root = out / "本地 数据" / "MarketWorld" / "Control"
    env = dict(os.environ)
    env.pop("MARKETWORLD_CONTROL_TOKEN", None)
    env["LOCALAPPDATA"] = str(root.parents[1])
    env["PYTHONUNBUFFERED"] = "1"
    if portable:
        env["PATH"] = os.environ["SystemRoot"] + "\\System32;" + os.environ["SystemRoot"]
        env["PYTHONHOME"] = str(out / "missing")
    plan = out / "private plan.json"
    entries = []
    for name, flags in (("a", ["--agent"]), ("b", [])):
        script = app / ("entrants" if portable else "examples/entrants") / f"entrant_{name}.py"
        entries.append(
            {
                "entrant_id": f"entrant-{name}",
                "command": [runtime, "-I", "-S", str(script), *flags],
                "timeout_seconds": 10,
                "artifacts": [{"path": str(script), "sha256": digest(script)}],
            }
        )
    manifest = app / "scenarios/reference-liquidity-halt-v1.json"
    plan.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "cases": [
                    {"case_id": "v1", "manifest": str(manifest), "seeds": [123]},
                    {
                        "case_id": "v2",
                        "manifest": str(manifest),
                        "seeds": [456],
                        "information": str(app / "scenarios/information-shock-v1.json"),
                    },
                ],
                "entrants": entries,
            }
        ),
        encoding="utf-8",
    )
    token = secrets.token_urlsafe(32)
    host = None
    log = None
    checks = []

    def start(generate=False):
        nonlocal host, log, port, token
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        log_path = out / f"host-{len(checks)}.log"
        log = log_path.open("wb")
        if portable:
            command = (
                f'cmd.exe /d /s /c ""{app / "ControlServer.cmd"}" --port {port} --max-parallel 2"'
            )
            flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        else:
            command = [
                runtime,
                "-m",
                "marketworld.control.cli",
                "--root",
                str(root),
                "serve",
                "--supervise",
                "--generate-token",
                "--port",
                str(port),
                "--max-parallel",
                "2",
            ]
            flags = {"start_new_session": True}
        launch_env = dict(env)
        if not generate:
            launch_env["MARKETWORLD_CONTROL_TOKEN"] = token
        host = subprocess.Popen(
            command,
            env=launch_env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            **flags,
        )
        if generate:

            def capture_token():
                nonlocal token
                for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.startswith("Local operator session token: "):
                        token = line.split(": ", 1)[1].strip()
                        return len(token) >= 16
                return False

            wait_for(capture_token, 30)
        wait_for(lambda: request("/control/health")[1].get("scheduler") == "running", 30)

    def stop():
        nonlocal host, log
        if host is None:
            return
        try:
            if host.poll() is None:
                host.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
                host.wait(timeout=20)
            # CMD may exit before its Python child completes lifespan cleanup.
            # Root ownership must be released normally, not reclaimed on restart.
            deadline = time.monotonic() + 15
            while (root / ".control-lock").exists() and time.monotonic() < deadline:
                time.sleep(0.1)
            assert not (root / ".control-lock").exists(), "host root lock not released"
            captured = Path(log.name).read_bytes()
            assert b"Application shutdown complete" in captured, "ASGI shutdown not completed"
            assert b"Finished server process" in captured, "Uvicorn process shutdown not completed"
            assert host.returncode in (0, 130, 3221225786, -1073741510, -2), host.returncode
        finally:
            try:
                if host.poll() is None:
                    if os.name == "nt":
                        subprocess.run(
                            ["taskkill", "/pid", str(host.pid), "/t", "/f"],
                            capture_output=True,
                            timeout=10,
                        )
                    else:
                        os.killpg(host.pid, signal.SIGKILL)
                    host.wait(timeout=10)
            finally:
                log_path = Path(log.name)
                log.close()
                host = None
                # Redact even when a failure prevents extracting the banner.
                raw = log_path.read_bytes().replace(token.encode("ascii"), b"[redacted]")
                log_path.write_bytes(
                    re.sub(
                        rb"Local operator session token: [^\r\n]+",
                        b"Local operator session token: [redacted]",
                        raw,
                    )
                )

    def request(path, obj=None, auth=None):
        if auth is None:
            auth = token
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + auth
        try:
            with urlopen(
                Request(
                    f"http://127.0.0.1:{port}{path}",
                    headers=headers,
                    data=json.dumps(obj).encode() if obj is not None else None,
                ),
                timeout=5,
            ) as r:
                return r.status, json.load(r)
        except HTTPError as e:
            return e.code, json.load(e)

    def wait_for(predicate, seconds=120):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if host is not None and host.poll() is not None:
                raise RuntimeError(f"host exited {host.returncode}")
            try:
                if predicate():
                    return
            except (URLError, TimeoutError, ConnectionError):
                pass
            time.sleep(0.1)
        raise TimeoutError("bounded host acceptance wait expired")

    port = 0
    try:
        start()
        assert request("/control/health", auth="")[0] == 401
        assert request("/control/health", auth="incorrect")[0] == 401
        payload = {"request_id": "host-schema2", "plan_path": str(plan)}
        assert request("/control/runs/batches", payload, auth="")[0] == 401
        code, record = request("/control/runs/batches", payload)
        assert code == 201, (code, record)
        rid = record["run_id"]
        code, duplicate = request("/control/runs/batches", payload)
        assert code == 200 and duplicate["run_id"] == rid
        checks.append("authenticated_schema2_registration_idempotent")
        route = f"/control/runs/{rid}"
        wait_for(lambda: request(route)[1]["state"] == "completed")
        progress = request(route + "/batch-status")[1]
        assert progress["counts"]["scored"] == progress["terminal_trials"] == 4
        assert all("seed" not in row for row in progress["trials"])
        databases = sorted(Path(record["workspace"]).glob("batch/trial-*/world/market.sqlite3"))
        assert len(databases) == 4
        initial = [digest(p) for p in databases]
        score = request(route + "/batch-evaluation")[1]
        assert score["scored_trials"] == score["independently_replayed_trials"] == 4
        assert initial == [digest(p) for p in databases]
        checks.append("auto_dispatch_four_external_trials_replay_unchanged")
        code, slow = request(
            "/control/runs",
            {
                "request_id": "stop-live",
                "config": {"command": [runtime, "-c", "import time; time.sleep(90)"]},
            },
        )
        assert code == 201, (code, slow)
        slowroute = "/control/runs/" + slow["run_id"]
        wait_for(lambda: request(slowroute)[1]["state"] == "running", 15)
        stop()
        assert not (root / ".control-lock").exists()
        checks.append("normal_stop_active_worker_root_lock_released")
        old_token = token
        start(generate=True)
        assert token != old_token and request("/control/health", auth=old_token)[0] == 401
        interrupted = request(slowroute)[1]
        assert (
            interrupted["state"] == "interrupted"
            and interrupted["failure_code"] == "supervisor_shutdown"
        ), interrupted
        assert request(route)[1]["state"] == "completed"
        assert request(route + "/batch-evaluation")[1]["scored_trials"] == 4
        assert initial == [digest(p) for p in databases]
        code, fresh = request(
            "/control/runs",
            {"request_id": "restart-new", "config": {"command": [runtime, "-c", "print(42)"]}},
        )
        assert code == 201
        wait_for(lambda: request("/control/runs/" + fresh["run_id"])[1]["state"] == "completed", 15)
        checks.append("restart_interrupted_record_retained_and_new_dispatch")
        stop()
        command = (
            [runtime, "-IB", "-X", "utf8", "-m", "marketworld.cli"]
            if portable
            else [runtime, "-m", "marketworld.cli"]
        )
        for db in databases:
            fmt = run(command + ["inspect", "--database", str(db)], env=env)
            assert fmt["version"] == 14 and fmt["hot_events"] == 0, fmt
        checks.append("all_four_v14_sealed")
        source = databases[0].parent
        backup = out / "备份"
        restored = out / "恢复"
        result = run(
            command + ["backup", "--source", str(source), "--output", str(backup)], env=env
        )
        run(
            command
            + [
                "restore",
                "--source",
                str(backup),
                "--output",
                str(restored),
                "--index-sha256",
                result["index_sha256"],
            ],
            env=env,
        )
        verified = run(
            command + ["verify", "--database", str(restored / "market.sqlite3")], env=env
        )
        assert verified["recovery"]["verified"] is True
        assert digest(restored / "market.sqlite3") == initial[0]
        checks.append("offline_backup_restore_digest_recovery")
        evidence = {
            "mode": "windows-portable-controlserver" if portable else "posix-source-cli",
            "checks": checks,
            "scored_trials": 4,
            "unchanged_db_sha256": initial,
            "storage_engine": "v14-lab (schema 14, 0 hot events)",
            "status": "passed",
        }
        (out / "acceptance.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        print(json.dumps(evidence, indent=2))
    finally:
        stop()


if __name__ == "__main__":
    main()
