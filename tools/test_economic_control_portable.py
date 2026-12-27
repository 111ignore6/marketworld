"""Bounded loopback acceptance of the packaged typed economic control host.

Only acceptance.json is public evidence. Never upload the workspace, host log,
or the temporary entrant handoff. --source is a POSIX source smoke, not Windows.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

SESSION_NAME = "operator-session.private.json"
NETWORK_LEDGER = "world/private-network-ledger.jsonl"
NETWORK_MODEL = "economic-network-accounting-v2"
NETWORK_STATEMENT = "marketworld-network-financial-statement-v2"
TERMINAL = {"completed", "failed", "cancelled", "interrupted"}


class AcceptanceFailure(RuntimeError):
    """A deliberately sanitized assertion, safe for public CI logs."""


def require(condition, message):
    if not condition:
        raise AcceptanceFailure(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def request(port, path, token, data=None, *, timeout=5):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = Request(
        f"http://127.0.0.1:{port}{path}", headers=headers,
        data=json.dumps(data).encode() if data is not None else None,
    )
    try:
        with urlopen(req, timeout=timeout) as response:
            return response.status, response.headers, json.load(response)
    except HTTPError as exc:
        # Never propagate arbitrary server response bodies into CI output.
        exc.close()
        return exc.code, exc.headers, None


def poll(predicate, host, seconds, stage, entrant=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        require(host.poll() is None, f"control host exited during {stage}")
        if entrant is not None:
            require(entrant.poll() in (None, 0), "external entrant exited unsuccessfully")
        try:
            value = predicate()
            if value:
                return value
        except (URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(0.1)
    raise TimeoutError(f"bounded wait expired: {stage}")


def force_tree(process):
    if process.poll() is None:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/pid", str(process.pid), "/t", "/f"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
            )
        else:
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=15)


class WorkerWatch:
    """Hold an identity handle while the owned worker lives (no PID reuse)."""

    def __init__(self, pid):
        self.pid = pid
        self.handle = None
        self.pidfd = None
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            self.kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            self.kernel.OpenProcess.restype = wintypes.HANDLE
            self.kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            self.kernel.WaitForSingleObject.restype = wintypes.DWORD
            self.kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
            self.handle = self.kernel.OpenProcess(0x00100000, False, pid)
            require(bool(self.handle), "cannot acquire active worker process identity")
        elif hasattr(os, "pidfd_open"):
            self.pidfd = os.pidfd_open(pid)

    def alive(self):
        if self.handle is not None:
            result = self.kernel.WaitForSingleObject(self.handle, 0)
            require(result in (0, 258), "cannot check worker process exit")
            return result == 258
        if self.pidfd is not None:
            import select

            return not select.select([self.pidfd], [], [], 0)[0]
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            return False
        return True

    def close(self):
        if self.handle is not None:
            self.kernel.CloseHandle(self.handle)
        if self.pidfd is not None:
            os.close(self.pidfd)

    def kill_tree(self):
        if not self.alive():
            return
        # Windows process identity is retained by the held HANDLE until
        # cleanup completes. Linux pidfd protects the original identity.
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/pid", str(self.pid), "/t", "/f"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
            )
        else:
            try:
                os.killpg(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + 15
        while self.alive() and time.monotonic() < deadline:
            time.sleep(0.1)
        require(not self.alive(), "economic worker tree cleanup not verified")


def verify_result(report, score, before, after, statements, network=False):
    require(before == after == score["database_sha256"], "database changed during replay")
    require(report["status"] == "completed" and report["recovery_verified"] is True,
            "worker did not complete with recovery proof")
    require(report["companies"] == 12 and report["background_traders"] == 50,
            "wrong world size")
    require(report["decision_windows"] == 180 and report["trade_days"] == 30,
            "incomplete formal schedule")
    require(report["liquidity_profile"] == "notional-v1", "wrong liquidity policy")
    require(report["history_mode"] == "continuous-v1", "wrong history mode")
    require(report["formal_tick_offset"] == score["formal_tick_offset"] == 120,
            "prehistory leaked into formal scoring")
    require(report["traded_prehistory"]["continuous_with_formal_exchange"] is True,
            "history did not retain exchange")
    require(report["traded_prehistory"]["recovery_verified"] is True,
            "historical replay not verified")
    require(report["entrant_accepted"] > 0 and report["entrant_fills_on_actions"] > 0,
            "no actual accepted external entrant trades")
    require(score["evaluation_error"] is None, "independent score is invalid")
    for field in ("state_fingerprint", "independent_metrics", "terminal_liquidation"):
        require(score[field] == report[field], "worker score differs from independent replay")
    metrics = score["independent_metrics"]
    require(metrics["start_tick"] == 120 and metrics["end_tick"] == 301
            and metrics["observation_count"] == 182, "formal equity sample range differs")
    timing = score["worker_reported_timing"]
    require(timing["transport"] == "http" and timing["mode"] == "budgeted"
            and timing["decision_budget_seconds"] == 10, "wrong decision contract")
    information = report["public_information_http"]
    require(information["published_windows"] == 300 and information["published_records"] > 0,
            "public information lifecycle incomplete")
    if statements:
        require(information["published_financial_statements"] > 0
                and len(information["financial_statement_release_sha256"]) == 64,
                "financial disclosure release missing")
    if network:
        require(report.get("world_model") == score.get("world_model") == NETWORK_MODEL,
                "typed network world differs")
        accounting = score.get("network_accounting")
        require(accounting == report.get("network_accounting")
                and accounting["independent_recovery_verified"] is True,
                "typed network independent accounting differs")
        require(accounting["initial_money_minor"] == accounting["final_money_minor"]
                and accounting["intercompany_paid_minor"] > 0
                and accounting["final_paid_minor"] > 0 and accounting["service_paid_minor"] > 0,
                "typed network actual settlement missing")
        if statements:
            require(information.get("financial_statement_version") == NETWORK_STATEMENT
                    and information["published_financial_statements"] == 148 * 12,
                    "typed network statement version/coverage differs")
    else:
        require("world_model" not in score and "network_accounting" not in score,
                "v1 evaluation wire changed")
    return {
        **({"world_model": NETWORK_MODEL, "network_accounting": accounting,
            "state_fingerprint": score["state_fingerprint"]} if network else {}),
        "decision_windows": 180,
        "entrant_accepted": report["entrant_accepted"],
        "entrant_fills_on_actions": report["entrant_fills_on_actions"],
        "database_sha256": before,
        "formal_tick_offset": 120,
        "formal_observation_count": metrics["observation_count"],
        "total_return": metrics["total_return"],
        "worker_reported_wall_seconds": report["wall_seconds"],
        "worker_reported_storage": score["worker_reported_storage"],
        "published_financial_statements": information["published_financial_statements"],
        "independently_replayed": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--app", type=Path)
    mode.add_argument("--source", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--no-statements", action="store_true")
    parser.add_argument("--network-accounting", action="store_true")
    args = parser.parse_args()
    portable = args.app is not None
    app = (args.app or args.source).resolve(strict=True)
    require(not portable or os.name == "nt", "portable acceptance requires Windows")
    if portable:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        if not kernel32.GetConsoleCP() and not kernel32.AllocConsole():
            raise OSError(ctypes.get_last_error(), "cannot allocate smoke test console")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    root = out / "本地 数据" / "MarketWorld" / "Control"
    runtime = str(app / "runtime/python.exe") if portable else sys.executable
    entrant_script = app / ("entrants" if portable else "examples/entrants")
    entrant_script /= "economic_http_entrant.py"
    require(entrant_script.is_file(), "entrant script missing")
    env = dict(os.environ)
    env.pop("MARKETWORLD_CONTROL_TOKEN", None)
    env["LOCALAPPDATA"] = str(root.parents[1])
    if portable:
        system_root = os.environ["SystemRoot"]
        env["PATH"] = system_root + "\\System32;" + system_root
        env["PYTHONHOME"] = str(out / "missing-python-home")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    if portable:
        command = (
            f'cmd.exe /d /s /c ""{app / "ControlServer.cmd"}" --port {port} --max-parallel 1"'
        )
        flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        command = [
            runtime, "-m", "marketworld.control.cli", "--root", str(root),
            "serve", "--supervise", "--generate-token", "--port", str(port), "--max-parallel", "1",
        ]
        flags = {"start_new_session": True}
    log_path = out / "host.private.log"
    stage = "host startup"
    token = ""
    entrant_token = ""
    entrant = None
    host = None
    worker = None
    session = out / SESSION_NAME
    evidence = None
    with log_path.open("wb") as log:
        try:
            host = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, **flags)

            def capture():
                match = re.search(
                    rb"Local operator session token: ([A-Za-z0-9_-]{16,})\r?\n",
                    log_path.read_bytes(),
                )
                return match.group(1).decode("ascii") if match else None

            token = poll(capture, host, 30, stage)

            def api(path, data=None, auth=None, timeout=5):
                return request(port, path, token if auth is None else auth, data, timeout=timeout)

            poll(lambda: (api("/control/health")[2] or {}).get("scheduler") == "running",
                 host, 30, "scheduler startup")
            require(api("/control/health", auth="")[0] == 401, "unauthenticated health exposed")
            stage = "typed registration"
            payload = {"request_id": "economic-http-portable", "settings": {
                "seed": 42, "profile": "phase4", "scenario": "information_noise",
                "entrant": "http", "history_mode": "continuous-v1",
                "maker_policy": "inventory-v1", "liquidity_profile": "notional-v1",
                "range_codec": "zstd-9", "timing_mode": "budgeted",
                "decision_timeout_seconds": 10.0, "http_ready_timeout_seconds": 120.0,
                "public_information_http": True, "public_statements_http": not args.no_statements,
                "max_wall_seconds": 600, "max_rss_mib": 1024, "max_workspace_mib": 1024,
            }}
            require(api("/control/runs/economic", payload, auth="")[0] == 401,
                    "unauthenticated typed registration exposed")
            if args.network_accounting:
                payload["settings"]["world_model"] = NETWORK_MODEL
                payload["settings"]["scenario"] = "supply_crisis"
            code, _, run = api("/control/runs/economic", payload)
            require(code == 201, "typed registration rejected")
            rid = run["run_id"]
            route = "/control/runs/" + rid
            code, _, duplicate = api("/control/runs/economic", payload)
            require(code == 200 and duplicate["run_id"] == rid, "registration not idempotent")
            workspace = Path(run["workspace"]).resolve()
            require(workspace == (root / "runs" / rid).resolve(), "unexpected private workspace")
            stage = "active session"

            def active_session():
                state = api(route)[2]["state"]
                require(state not in TERMINAL, "worker terminated before active handoff")
                code, headers, body = api(route + "/economic-session")
                if code == 200:
                    require(headers.get("Cache-Control") == "no-store", "handoff cacheable")
                    return body
                require(code == 400, "unexpected handoff response")
                return None

            handoff = poll(active_session, host, 120, stage)
            worker_pid = api(route)[2]["owner_pid"]
            require(isinstance(worker_pid, int) and worker_pid > 0,
                    "active worker process not recorded")
            worker = WorkerWatch(worker_pid)
            entrant_token = handoff["entrant_token"]
            url = urlsplit(handoff["url"])
            require(url.scheme == "http" and url.hostname == "127.0.0.1" and url.port
                    and entrant_token != token, "invalid separate loopback participant handoff")
            require(api(route + "/economic-session", auth="")[0] == 401,
                    "handoff exposed without operator authorization")
            require(api(route + "/economic-session", auth=entrant_token)[0] == 401,
                    "entrant credential authorizes operator API")
            require(api(route + "/actions", {"action": "pause"})[0] == 409,
                    "pause accepted for deadline-sensitive economic worker")
            code, _, manifest = api(route + "/artifacts", {})
            require(code == 201, f"active artifact collection failed (HTTP {code})")
            require(all(item["path"] != SESSION_NAME for item in manifest["artifacts"]),
                    "active handoff enumerated")
            require(manifest.get("snapshot_scope") == "active-stable-files-only",
                    "active manifest must be explicitly diagnostic")
            require(
                all(not item["path"].startswith("world/market.sqlite3")
                    for item in manifest["artifacts"]), "live SQLite exposed as stable artifact",
            )
            require(api(route + "/artifacts/" + SESSION_NAME)[0] == 404,
                    "active handoff downloadable")
            if args.network_accounting:
                require(all(item["path"] != NETWORK_LEDGER for item in manifest["artifacts"]),
                        "private network truth enumerated")
                require(api(route + "/artifacts/" + NETWORK_LEDGER)[0] == 404,
                        "private network truth downloadable")
            session.write_text(json.dumps(handoff), encoding="utf-8")
            stage = "external HTTP entrant"
            entrant = subprocess.Popen(
                [runtime, "-I", "-S", str(entrant_script), "--session", str(session),
                 "--strategy", "equal-weight", "--check-information", "--idle-timeout", "120"],
                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, **flags,
            )

            def completed():
                state = api(route)[2]["state"]
                require(state not in TERMINAL - {"completed"}, "economic worker failed")
                return state == "completed"

            poll(completed, host, 660, stage, entrant)
            require(entrant.wait(timeout=15) == 0, "external HTTP entrant did not finish normally")
            require(api(route + "/economic-session")[0] == 400, "terminal handoff still served")
            require(not (workspace / SESSION_NAME).exists(), "worker retained handoff")
            stage = "independent formal evaluation"
            report_path = workspace / "world/report.json"
            database = workspace / "world/market.sqlite3"
            before = digest(database)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            code, _, score = api(route + "/economic-evaluation", timeout=180)
            require(code == 200, "formal replay endpoint failed")
            require(score["report_sha256"] == digest(report_path),
                    "independent report digest differs")
            require(api(route + "/evaluation")[0] == 409, "legacy evaluator accepted typed trial")
            evidence = verify_result(
                report, score, before, digest(database), not args.no_statements,
                args.network_accounting,
            )
            code, _, manifest = api(route + "/artifacts", {})
            require(code == 201, "terminal artifact collection failed")
            paths = {item["path"] for item in manifest["artifacts"]}
            require("world/report.json" in paths and "world/market.sqlite3" in paths
                    and SESSION_NAME not in paths, "terminal artifact contract differs")
            if args.network_accounting:
                require(NETWORK_LEDGER not in paths, "terminal private network ledger enumerated")
                require(api(route + "/artifacts/" + NETWORK_LEDGER)[0] == 404,
                        "terminal private network ledger downloadable")
                ledger = workspace / NETWORK_LEDGER
                expected_ledger = score["network_accounting"]["ledger_sha256"]
                require(digest(ledger) == expected_ledger,
                        "typed independent ledger digest differs")
                # The test owns this completed private fixture. A corrupt raw
                # ledger must fail through the actual typed evaluator, not
                # fall back to the worker's claimed result.
                original_size = ledger.stat().st_size
                try:
                    with ledger.open("ab") as stream:
                        stream.write(b"{}\n")
                    require(api(route + "/economic-evaluation", timeout=180)[0] == 400,
                            "typed evaluation accepted corrupted private ledger")
                finally:
                    with ledger.open("r+b") as stream:
                        stream.truncate(original_size)
                require(digest(ledger) == expected_ledger, "private ledger restore differs")
                evidence["private_ledger_tamper_rejected"] = True
            stage = "ordinary host shutdown"
            host.send_signal(signal.CTRL_BREAK_EVENT if portable else signal.SIGINT)
            host.wait(timeout=25)
            deadline = time.monotonic() + 15
            while (root / ".control-lock").exists() and time.monotonic() < deadline:
                time.sleep(0.1)
            require(not (root / ".control-lock").exists(), "root lock retained")
            raw = log_path.read_bytes()
            require(b"Application shutdown complete" in raw and b"Finished server process" in raw,
                    "normal ASGI shutdown evidence missing")
            require(host.returncode in (0, 130, 3221225786, -1073741510, -2),
                    "unexpected control host exit status")
            require(entrant.poll() == 0, "entrant process retained")
            require(not worker.alive(), "economic worker process retained")
            with socket.socket() as probe:
                probe.settimeout(1)
                require(probe.connect_ex(("127.0.0.1", port)) != 0,
                        "control listener retained after shutdown")
            evidence.update({
                "mode": "windows-portable-controlserver" if portable else "posix-source-cli",
                "status": "passed", "pause_rejected": True, "handoff_private": True,
                "ordinary_shutdown_verified": True,
            })
        except AcceptanceFailure as exc:
            raise RuntimeError(f"economic control acceptance failed: {stage}: {exc}") from None
        except Exception:
            # Avoid exception bodies with URLs, credentials, workspace paths or raw logs.
            raise RuntimeError(f"economic control portable acceptance failed: {stage}") from None
        finally:
            try:
                try:
                    if entrant is not None:
                        force_tree(entrant)
                finally:
                    if host is not None:
                        if host.poll() is None:
                            # A failed assertion must still give the supervisor time to
                            # terminate its separately owned worker before forced cleanup.
                            try:
                                host.send_signal(
                                    signal.CTRL_BREAK_EVENT if portable else signal.SIGINT,
                                )
                                host.wait(timeout=25)
                            except (OSError, subprocess.TimeoutExpired):
                                pass
                        force_tree(host)
                    if worker is not None:
                        worker.kill_tree()
            except Exception:
                raise RuntimeError("process tree cleanup failed") from None
            finally:
                if worker is not None:
                    worker.close()
                session.unlink(missing_ok=True)
                log.close()
                log_path.unlink(missing_ok=True)
    (out / "acceptance.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
