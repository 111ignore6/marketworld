"""Actual two independent HTTP contestants, two held-out paired settings.

No strategy code is imported. Only aggregate public evidence is uploaded.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_economic_control_portable import (  # noqa: E402
    SESSION_NAME,
    TERMINAL,
    AcceptanceFailure,
    WorkerWatch,
    digest,
    force_tree,
    poll,
    request,
    require,
)

HASHES = {
    "one": "2c5b83b5079bd87654092dd831efc2aa0ff31f9302cde844095773b4345a9c98",
    "two": "c67744202b97026ce8e433623ab77fbf8ef0f7c28ad9343a605687c5667f1929",
}
# Root selected these settings only after both independent source hashes arrived.
PAIRS = (("normal", 1610043714), ("supply_crisis", 52525317))
MIB = 1024 * 1024


def validate(report, score, storage_before, storage_after, file_bytes, report_hash):
    require(storage_before == storage_after == score["database_sha256"], "database changed")
    require(report_hash == score["report_sha256"], "report digest mismatch")
    require(
        report["status"] == "completed" and report["recovery_verified"] is True,
        "worker proof missing",
    )
    require(report["http_terminal_acknowledged"] is True, "terminal receipt missing")
    require(
        (
            report["companies"],
            report["background_traders"],
            report["trade_days"],
            report["decision_windows"],
        )
        == (20, 100, 30, 180),
        "formal schedule mismatch",
    )
    require(
        report["history_mode"] == "continuous-v1"
        and report["formal_tick_offset"] == score["formal_tick_offset"] == 120,
        "prehistory included in formal score",
    )
    history = report["traded_prehistory"]
    require(
        history["continuous_with_formal_exchange"]
        and history["recovery_verified"]
        and history["history_days"] == 120,
        "continuous history unverified",
    )
    require(
        report["entrant_actions"] >= report["entrant_accepted"] > 0
        and report["entrant_fills_on_actions"] > 0,
        "no actual entrant trading activity",
    )
    require(score["evaluation_error"] is None, "independent score unavailable")
    for field in ("independent_metrics", "state_fingerprint", "terminal_liquidation"):
        require(score[field] == report[field], "independent result mismatch")
    metric = score["independent_metrics"]
    require(
        (metric["start_tick"], metric["end_tick"], metric["observation_count"]) == (120, 301, 182),
        "formal equity scope mismatch",
    )
    timing = score["worker_reported_timing"]
    require(
        timing["mode"] == "budgeted"
        and timing["transport"] == "http"
        and timing["decision_budget_seconds"] == 30,
        "decision contract mismatch",
    )
    info = report["public_information_http"]
    require(
        info["published_windows"] == 300 and info["published_financial_statements"] > 0,
        "public information not published",
    )
    storage = score["worker_reported_storage"]
    require(
        storage == report["storage_profile"] and storage["retained_database_bytes"] == file_bytes,
        "storage mismatch",
    )
    expected = (
        history["actions"]
        + report["background_submitted"]
        + report["background_cancelled"]
        + report["entrant_actions"]
    )
    require(storage["durable_submit_cancel_actions"] == expected, "durable count mismatch")
    require(
        0 < storage["sampled_peak_rss_bytes"] <= 1024 * MIB
        and 0 < storage["sampled_peak_workspace_bytes"] <= 1024 * MIB
        and 0 < report["wall_seconds"] <= 600,
        "resource guard exceeded",
    )
    return {
        "independent_score": metric,
        "terminal_liquidation": {
            key: value
            for key, value in score["terminal_liquidation"].items()
            if key not in {"positions", "participant_id"}
        },
        "independent_replay": True,
        "terminal_acknowledged": True,
        "database_sha256": storage_before,
        "report_sha256": report_hash,
        "state_fingerprint": score["state_fingerprint"],
        "public_projection_sha256": report["public_projection_sha256"],
        "entrant_actions": report["entrant_actions"],
        "entrant_accepted": report["entrant_accepted"],
        "entrant_fills": report["entrant_fills_on_actions"],
        "background_submitted": report["background_submitted"],
        "background_cancelled": report["background_cancelled"],
        "background_fills": report["background_fills_on_actions"],
        "history_actions": history["actions"],
        "traded_history_days": history["history_days"],
        "wall_seconds": report["wall_seconds"],
        "storage": storage,
    }


def publish(path, result):
    """Safe aggregate milestones, atomic on a hard-kill between arms."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--app", type=Path)
    mode.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    portable = args.app is not None
    require(not portable or os.name == "nt", "Windows portable acceptance requires Windows")
    app = (args.app or args.source).resolve(strict=True)
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    root = out / "本地 数据" / "MarketWorld" / "Control"
    entrant_dir = app / ("entrants" if portable else "examples/entrants")
    scripts = {name: entrant_dir / f"independent_agent_{name}.py" for name in HASHES}
    result = {
        "status": "failed",
        "mode": "windows-portable" if portable else "posix-source",
        "precommitted_source_sha256": HASHES,
        "arms": [],
    }
    host = entrant = None
    watches = []
    stage = "precommit validation"
    token = ""
    try:
        require(
            all(digest(path) == HASHES[name] for name, path in scripts.items()),
            "contestant precommit mismatch",
        )
        runtime = str(app / "runtime/python.exe") if portable else sys.executable
        env = dict(os.environ)
        env.pop("MARKETWORLD_CONTROL_TOKEN", None)
        env["LOCALAPPDATA"] = str(root.parents[1])
        if portable:
            import ctypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            require(kernel.GetConsoleCP() or kernel.AllocConsole(), "console allocation failed")
            system_root = os.environ["SystemRoot"]
            env["PATH"] = system_root + "\\System32;" + system_root
            env["PYTHONHOME"] = str(out / "missing-python-home")
        # Separate contestant process deliberately receives no operator credential,
        # provider keys, proxy settings, workspace environment, or source import paths.
        client_env = {
            k: v
            for k, v in env.items()
            if k.upper()
            in {
                "SYSTEMROOT",
                "SYSTEMDRIVE",
                "WINDIR",
                "COMSPEC",
                "PATH",
                "LANG",
                "LC_ALL",
            }
        }
        client_env["NO_PROXY"] = "127.0.0.1,localhost"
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
                "1",
            ]
            flags = {"start_new_session": True}
        log_path = out / "host.private.log"
        stage = "host startup"
        with log_path.open("wb") as log:
            host = subprocess.Popen(
                command,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                **flags,
            )

            def capture():
                match = re.search(
                    rb"Local operator session token: ([A-Za-z0-9_-]{16,})\r?\n",
                    log_path.read_bytes(),
                )
                return match.group(1).decode("ascii") if match else None

            token = poll(capture, host, 30, stage)

            def api(path, data=None, auth=None, timeout=5):
                return request(port, path, token if auth is None else auth, data, timeout=timeout)

            poll(
                lambda: (api("/control/health")[2] or {}).get("scheduler") == "running",
                host,
                30,
                stage,
            )
            require(api("/control/health", auth="")[0] == 401, "unauthenticated API exposed")
            # Rotate arm order across scenarios; preserve exact settings within each pair.
            for index, (scenario, seed) in enumerate(PAIRS):
                order = ("one", "two") if index == 0 else ("two", "one")
                for name in order:
                    arm = {
                        "contestant": name,
                        "scenario": scenario,
                        "seed": seed,
                        "source_sha256": HASHES[name],
                        "status": "failed",
                    }
                    result["arms"].append(arm)
                    result_path = out / "acceptance.json"
                    publish(result_path, result)
                    stage = "typed paired registration"
                    arm_root = out / f"private-{scenario}-{name}"
                    arm_root.mkdir()
                    entrant_copy = arm_root / "entrant.py"
                    shutil.copyfile(scripts[name], entrant_copy)
                    require(digest(entrant_copy) == HASHES[name], "contestant copy mismatch")
                    payload = {
                        "request_id": f"paired-{scenario}-{name}",
                        "settings": {
                            "seed": seed,
                            "profile": "standard",
                            "scenario": scenario,
                            "entrant": "http",
                            "world_model": "economic-world-v1",
                            "history_mode": "continuous-v1",
                            "background_group_traders": 64,
                            "maker_policy": "inventory-v1",
                            "maker_depth_multiplier": 1,
                            "liquidity_profile": "notional-v1",
                            "range_codec": "zstd-9",
                            "timing_mode": "budgeted",
                            "decision_timeout_seconds": 30.0,
                            "http_ready_timeout_seconds": 120.0,
                            "max_wall_seconds": 600,
                            "max_rss_mib": 1024,
                            "max_workspace_mib": 1024,
                            "public_information_http": True,
                            "public_statements_http": True,
                        },
                    }
                    code, _, run = api("/control/runs/economic", payload)
                    require(code == 201, "registration rejected")
                    rid = run["run_id"]
                    route = "/control/runs/" + rid
                    workspace = Path(run["workspace"]).resolve()
                    require(workspace == (root / "runs" / rid).resolve(), "unexpected workspace")
                    stage = "active participant handoff"

                    def active_session(route=route):
                        state = api(route)[2]["state"]
                        require(state not in TERMINAL, "terminated before handoff")
                        code, headers, body = api(route + "/economic-session")
                        if code == 200:
                            require(headers.get("Cache-Control") == "no-store", "handoff cacheable")
                            return body
                        require(code == 400, "handoff invalid")
                        return None

                    handoff = poll(active_session, host, 150, stage)
                    pid = api(route)[2]["owner_pid"]
                    require(isinstance(pid, int) and pid > 0, "no worker pid")
                    watches.append(WorkerWatch(pid))
                    participant_token = handoff["entrant_token"]
                    url = urlsplit(handoff["url"])
                    require(
                        url.scheme == "http"
                        and url.hostname == "127.0.0.1"
                        and url.port
                        and participant_token != token,
                        "not scoped loopback",
                    )
                    require(
                        api(route + "/economic-session", auth=participant_token)[0] == 401,
                        "participant credential accepted by operator API",
                    )
                    session = arm_root / "session.private.json"
                    fd = os.open(session, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as stream:
                        json.dump(
                            {k: handoff[k] for k in ("protocol", "url", "entrant_token")}, stream
                        )
                    stage = "actual contestant execution"
                    arm_started = time.perf_counter()
                    entrant = subprocess.Popen(
                        [
                            runtime,
                            "-I",
                            "-S",
                            str(entrant_copy),
                            "--session",
                            str(session),
                            "--idle-timeout",
                            "240",
                        ],
                        env=client_env,
                        cwd=arm_root,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        **flags,
                    )

                    def completed(route=route):
                        state = api(route)[2]["state"]
                        require(state not in TERMINAL - {"completed"}, "economic worker failed")
                        return state == "completed"

                    try:
                        poll(completed, host, 660, stage, entrant)
                        require(entrant.wait(timeout=15) == 0, "contestant exited unsuccessfully")
                    finally:
                        session.unlink(missing_ok=True)
                    require(
                        digest(entrant_copy) == digest(scripts[name]) == HASHES[name],
                        "contestant precommit changed",
                    )
                    require(api(route + "/economic-session")[0] == 400, "terminal session exposed")
                    require(not (workspace / SESSION_NAME).exists(), "worker handoff retained")
                    stage = "independent operator score"
                    report_path = workspace / "world/report.json"
                    database = workspace / "world/market.sqlite3"
                    report = json.loads(report_path.read_text(encoding="utf-8"))
                    before = digest(database)
                    report_before = digest(report_path)
                    code, _, score = api(route + "/economic-evaluation", timeout=180)
                    require(code == 200, "independent score unavailable")
                    require(report_before == digest(report_path), "report changed")
                    require(report["scenario"] == scenario, "scenario mismatch")
                    arm.update(
                        validate(
                            report,
                            score,
                            before,
                            digest(database),
                            database.stat().st_size,
                            report_before,
                        )
                    )
                    arm["operator_elapsed_seconds"] = time.perf_counter() - arm_started
                    arm["status"] = "passed"
                    # Milestone summaries survive a later arm failure, no private data.
                    publish(result_path, result)
                    print(f"{scenario} contestant {name}: passed", flush=True)
                    entrant = None
            stage = "paired comparison"
            pairs = []
            for scenario, seed in PAIRS:
                a, b = (
                    next(
                        row
                        for row in result["arms"]
                        if row["scenario"] == scenario and row["contestant"] == name
                    )
                    for name in ("one", "two")
                )
                require(
                    a["public_projection_sha256"] == b["public_projection_sha256"],
                    "paired exogenous world differs",
                )
                pairs.append(
                    {
                        "scenario": scenario,
                        "seed": seed,
                        "same_public_world_projection": True,
                        "one_minus_two": {
                            k: a["independent_score"][k] - b["independent_score"][k]
                            for k in (
                                "total_return",
                                "maximum_drawdown",
                                "period_volatility",
                                "downside_deviation",
                                "positive_period_ratio",
                            )
                        },
                    }
                )
            require(
                all(digest(path) == HASHES[name] for name, path in scripts.items()),
                "final precommits differ",
            )
            result["descriptive_paired_deltas"] = pairs
            stage = "ordinary host shutdown"
            host.send_signal(signal.CTRL_BREAK_EVENT if portable else signal.SIGINT)
            host.wait(timeout=25)
            deadline = time.monotonic() + 15
            while (root / ".control-lock").exists() and time.monotonic() < deadline:
                time.sleep(0.1)
            require(not (root / ".control-lock").exists(), "root lock retained")
            raw = log_path.read_bytes()
            require(
                b"Application shutdown complete" in raw and b"Finished server process" in raw,
                "ordinary shutdown missing",
            )
            require(host.returncode in (0, 130, 3221225786, -1073741510, -2), "host exit differs")
            require(all(not watch.alive() for watch in watches), "retained worker")
            with socket.socket() as probe:
                probe.settimeout(1)
                require(probe.connect_ex(("127.0.0.1", port)) != 0, "listener retained")
            result.update({"status": "passed", "ordinary_shutdown_verified": True})
    except Exception as exc:
        result.update({"stage": stage, "error_type": type(exc).__name__})
        if isinstance(exc, AcceptanceFailure):
            result["reason"] = str(exc)
    finally:
        for child in (entrant, host):
            if child is not None and child.poll() is None:
                try:
                    force_tree(child)
                except Exception:
                    result.update({"status": "failed", "cleanup_failed": True})
        for watch in watches:
            try:
                if watch.alive():
                    watch.kill_tree()
                watch.close()
            except Exception:
                result.update({"status": "failed", "cleanup_failed": True})
        for session in out.glob("private-*/session.private.json"):
            session.unlink(missing_ok=True)
        publish(out / "acceptance.json", result)
        print(json.dumps(result, ensure_ascii=True), flush=True)
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
