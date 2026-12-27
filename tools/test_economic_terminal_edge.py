"""Actual packaged Edge terminal acceptance; private inputs never uploaded.

Source Chromium is a separate diagnostic, not Windows certification.
Browser drives every mutation; direct API reads independently verify results.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from test_economic_control_portable import (
    TERMINAL,
    AcceptanceFailure,
    WorkerWatch,
    digest,
    force_tree,
    poll,
    request,
    require,
)


def verify_score(report, score, before, after):
    require(before == after == score["database_sha256"], "database changed during replay")
    require(report["status"] == "completed" and report["recovery_verified"], "recovery missing")
    require(
        (
            report["companies"],
            report["background_traders"],
            report["decision_windows"],
            report["trade_days"],
        )
        == (12, 50, 180, 30),
        "wrong formal specification",
    )
    require(report["history_mode"] == "continuous-v1", "wrong history mode")
    require(
        report["formal_tick_offset"] == score["formal_tick_offset"] == 120,
        "history leaked into scoring",
    )
    require(
        report["traded_prehistory"]["continuous_with_formal_exchange"]
        and report["traded_prehistory"]["recovery_verified"],
        "continuous history not proven",
    )
    require(
        report["entrant_accepted"] > 0 and report["entrant_fills_on_actions"] > 0,
        "no real entrant fills",
    )
    require(score["evaluation_error"] is None, "independent replay failed")
    for field in ("state_fingerprint", "independent_metrics", "terminal_liquidation"):
        require(score[field] == report[field], "independent replay mismatch")
    m = score["independent_metrics"]
    require(
        (m["start_tick"], m["end_tick"], m["observation_count"]) == (120, 301, 182),
        "formal equity observation range invalid",
    )
    t = score["worker_reported_timing"]
    require(t["transport"] == "http" and t["mode"] == "fast-forward", "wrong timing")
    return {
        "independently_replayed": True,
        "database_sha256": before,
        "history_days": 120,
        "decision_windows": 180,
        "entrant_accepted": report["entrant_accepted"],
        "entrant_fills": report["entrant_fills_on_actions"],
        "total_return": m["total_return"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--app", type=Path)
    mode.add_argument("--source", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--chromium", type=Path, default=Path("/usr/bin/chromium"))
    args = parser.parse_args()
    portable = args.app is not None
    require(not portable or os.name == "nt", "portable acceptance requires Windows")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    app = (args.app or args.source).resolve(strict=True)
    root = out / "本地 数据" / "MarketWorld" / "Control"
    log_path = out / "host.private.log"
    runtime = str(app / "runtime/python.exe") if portable else sys.executable
    script = app / ("entrants" if portable else "examples/entrants") / "economic_http_entrant.py"
    require(script.is_file(), "entrant missing")
    env = dict(os.environ)
    env.pop("MARKETWORLD_CONTROL_TOKEN", None)
    env["LOCALAPPDATA"] = str(root.parents[1])
    if portable:
        import ctypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        require(kernel.GetConsoleCP() or kernel.AllocConsole(), "console allocation failed")
        system = os.environ["SystemRoot"]
        env["PATH"] = system + "\\System32;" + system
        env["PYTHONHOME"] = str(out / "missing-python-home")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    if portable:
        command = f'cmd.exe /d /s /c ""{app / "ControlServer.cmd"}" --port {port} --max-parallel 1"'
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
    token = ""
    secrets = []
    watchers = []
    host = entrant = None
    session = out / "entrant.private.json"
    stage = "startup"
    evidence = {
        "status": "failed",
        "mode": "windows-portable-edge" if portable else "source-chromium",
    }
    try:
        from playwright.sync_api import expect, sync_playwright

        with log_path.open("wb") as log:
            host = subprocess.Popen(
                command,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                **flags,
            )

            def capture_token():
                match = re.search(
                    rb"Local operator session token: ([A-Za-z0-9_-]{16,})\r?\n",
                    log_path.read_bytes(),
                )
                return match.group(1).decode("ascii") if match else None

            token = poll(capture_token, host, 30, stage)
            secrets.append(token)

            def api(path, auth=None, timeout=5):
                return request(port, path, token if auth is None else auth, timeout=timeout)

            poll(
                lambda: (api("/control/health")[2] or {}).get("scheduler") == "running",
                host,
                30,
                stage,
            )
            require(api("/control/health", auth="")[0] == 401, "unauthenticated health exposed")
            stage = "browser login"
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    **(
                        {"channel": "msedge"}
                        if portable
                        else {"executable_path": str(args.chromium), "args": ["--no-sandbox"]}
                    ),
                    headless=True,
                )
                context = browser.new_context(viewport={"width": 1440, "height": 950})
                page = context.new_page()
                page.set_default_timeout(15000)
                page.goto(origin + "/terminal")
                page.locator("#operator-token").fill(token)
                page.locator("#login-form button[type=submit]").click()
                expect(page.locator("#login-dialog")).not_to_be_visible()
                require(not page.locator("#operator-token").input_value(), "login token retained")
                evidence["browser_version"] = browser.version

                def private_check():
                    # Return only a boolean; assertion output must not contain tokens.
                    return page.evaluate(
                        """values => {
                        const stores = [localStorage, sessionStorage];
                        return !values.some(v => stores.some(s => Object.keys(s).some(
                            k => k.includes(v) || (s.getItem(k) || '').includes(v))));
                    }""",
                        secrets,
                    )

                def screenshot(name):
                    require(private_check(), "credentials persisted in browser storage")
                    visible = page.locator("body").inner_text()
                    require(
                        not any(v in visible for v in secrets + [str(root), str(out), str(app)]),
                        "screenshot could disclose private values",
                    )
                    for selector in ("#operator-token", "#session-url", "#session-token"):
                        require(
                            not page.locator(selector).input_value(), "credential field not cleared"
                        )
                    page.screenshot(
                        path=out / name,
                        animations="disabled",
                        mask=[
                            page.locator(s)
                            for s in ("#operator-token", "#session-url", "#session-token")
                        ],
                    )

                def create(label, history, entrant_kind="http", timing="fast-forward", wall="420"):
                    page.locator("#new-btn").click()
                    page.locator("#f-label").fill(label)
                    for selector, value in (
                        ("#f-profile", "phase4"),
                        ("#f-entrant", entrant_kind),
                        ("#f-timing", timing),
                        ("#f-history", history),
                    ):
                        page.locator(selector).select_option(value)
                    page.locator("#f-seed").fill("42")
                    if not page.locator("#create-form details").evaluate("(el) => el.open"):
                        page.locator("#create-form details summary").click()
                    page.locator("#f-wall").fill(wall)
                    page.locator("#f-ready").fill("120")
                    with page.expect_response(
                        lambda r: (
                            urlsplit(r.url).path == "/control/runs/economic"
                            and r.request.method == "POST"
                        )
                    ) as captured:
                        page.locator("#create-submit").click()
                    response = captured.value
                    require(response.status == 201, "browser registration failed")
                    run = response.json()
                    rid = run["run_id"]
                    require(
                        re.fullmatch(r"[A-Za-z0-9_-]+", rid) is not None, "invalid run identity"
                    )
                    item = page.locator(f'.run-item[data-run-id="{rid}"]')
                    expect(item).to_have_attribute("aria-pressed", "true")
                    route = "/control/runs/" + rid
                    workspace = Path(run["workspace"]).resolve()
                    require(workspace == (root / "runs" / rid).resolve(), "unexpected workspace")
                    return route, workspace

                def wait_state(route, ready, seconds, child=None):
                    def probe():
                        page.wait_for_timeout(100)
                        state = api(route)[2]["state"]
                        if state in TERMINAL:
                            require(state == ready, "unexpected terminal state")
                        return state == ready

                    poll(probe, host, seconds, stage, child)

                def watch(route):
                    pid = api(route)[2]["owner_pid"]
                    require(isinstance(pid, int) and pid > 0, "missing worker pid")
                    watchers.append(WorkerWatch(pid))

                stage = "browser registration and live progress"
                route, workspace = create("Edge acceptance", "continuous-v1")
                expect(page.locator("#handoff-btn")).to_be_enabled(timeout=120000)
                watch(route)

                def history_ready():
                    page.wait_for_timeout(100)
                    code, _, progress = api(route + "/economic-progress")
                    return (
                        progress
                        if code == 200
                        and progress["history_completed"] == 120
                        and progress["phase"] == "waiting_for_entrant"
                        else None
                    )

                progress = poll(history_ready, host, 120, stage)
                require(progress["market_completed"] == 0, "live progress invalid")
                expect(page.locator("#history-progress")).to_contain_text("120", timeout=10000)
                require(
                    page.locator("#progress-phase").inner_text().strip(), "live phase unavailable"
                )
                evidence["live_history_completed"] = progress["history_completed"]
                # No pause/start/complete control is available on economic worker UI.
                require(
                    page.locator("#pause-btn,#start-btn,#complete-btn").count() == 0,
                    "unsupported lifecycle control exposed",
                )
                stage = "explicit participant handoff"
                require(private_check(), "operator credential persisted")
                require(
                    not page.locator("#session-token").input_value(), "handoff revealed implicitly"
                )
                with page.expect_response(
                    lambda r: urlsplit(r.url).path == route + "/economic-session"
                ) as captured:
                    page.locator("#handoff-btn").click()
                response = captured.value
                require(
                    response.status == 200 and response.headers.get("cache-control") == "no-store",
                    "handoff is not private",
                )
                handoff = response.json()
                expect(page.locator("#handoff-detail")).to_be_visible()
                entrant_token = page.locator("#session-token").input_value()
                entrant_url = page.locator("#session-url").input_value()
                secrets.append(entrant_token)
                url = urlsplit(entrant_url)
                require(
                    entrant_token == handoff["entrant_token"]
                    and entrant_token != token
                    and entrant_url == handoff["url"]
                    and url.scheme == "http"
                    and url.hostname == "127.0.0.1",
                    "participant UI handoff differs",
                )
                require(
                    api(route + "/economic-session", auth=entrant_token)[0] == 401,
                    "participant token authorizes control",
                )
                page.locator("#hide-session").click()
                require(
                    not page.locator("#session-token").input_value()
                    and not page.locator("#session-url").input_value(),
                    "handoff not cleared",
                )
                require(private_check(), "participant credential persisted")
                fd = os.open(session, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    json.dump(
                        {
                            "protocol": handoff["protocol"],
                            "url": entrant_url,
                            "entrant_token": entrant_token,
                        },
                        stream,
                    )
                stage = "actual external entrant"
                entrant = subprocess.Popen(
                    [
                        runtime,
                        "-I",
                        "-S",
                        str(script),
                        "--session",
                        str(session),
                        "--strategy",
                        "equal-weight",
                        "--check-information",
                        "--idle-timeout",
                        "120",
                    ],
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    **flags,
                )
                wait_state(route, "completed", 440, entrant)
                require(entrant.wait(timeout=15) == 0, "external entrant failed")
                session.unlink()
                require(api(route + "/economic-session")[0] == 400, "terminal handoff remains")
                expect(page.locator("#evaluate-btn")).to_be_enabled(timeout=15000)
                stage = "browser independent evaluation"
                report_path = workspace / "world/report.json"
                db = workspace / "world/market.sqlite3"
                before = digest(db)
                report = json.loads(report_path.read_text(encoding="utf-8"))
                with page.expect_response(
                    lambda r: urlsplit(r.url).path == route + "/economic-evaluation", timeout=180000
                ) as captured:
                    page.locator("#evaluate-btn").click()
                response = captured.value
                require(response.status == 200, "browser independent evaluation failed")
                score = response.json()
                require(score["report_sha256"] == digest(report_path), "report digest differs")
                evidence.update(verify_score(report, score, before, digest(db)))
                expect(page.locator("#evaluation-result")).to_contain_text("独立回放通过")
                stage = "historical series view"
                page.locator("#basis-select").select_option("prehistory-traded")
                page.locator("#series-refresh").click()
                expect(page.locator("#series-verify")).to_have_text("报告摘要吻合", timeout=30000)
                require(page.locator("#series-body tr").count() > 0, "historical series empty")
                screenshot("terminal-completed.png")
                stage = "browser cancellation"
                cancel_route, cancel_workspace = create("Edge cancel acceptance", "reference")
                expect(page.locator("#handoff-btn")).to_be_enabled(timeout=120000)
                watch(cancel_route)
                page.locator("#cancel-btn").click()
                page.locator("#cancel-form button[type=submit]").click()
                wait_state(cancel_route, "cancelled", 60)
                require(
                    not (cancel_workspace / "world/report.json").exists(), "cancelled score report"
                )
                require(
                    api(cancel_route + "/economic-session")[0] == 400, "cancelled handoff served"
                )
                expect(page.locator("#cancel-btn")).to_be_disabled()
                screenshot("terminal-cancelled.png")
                evidence.update({"browser_cancelled": True, "handoff_private": True})

                stage = "actual intraday quote catch-up and timed cash"
                intraday_route, intraday_workspace = create(
                    "Edge intraday acceptance", "reference",
                    entrant_kind="cash", timing="paced-intraday", wall="4200",
                )
                wait_state(intraday_route, "running", 60)
                watch(intraday_route)
                # The real five-second feed is sampled while the timed cash
                # comparator runs externally using the packaged interpreter.
                page.locator("#basis-select").select_option("intraday-quotes")
                expect(page.locator("#quotes-body tr")).to_have_count(12, timeout=60000)
                page.wait_for_function(
                    """() => Number.parseInt(
                        document.querySelector('#series-count').textContent, 10
                    ) >= 2""",
                    timeout=60000,
                )
                status, _, series = api(
                    intraday_route + "/economic-series?symbol=F01&basis=intraday-quotes&limit=128",
                )
                require(
                    status == 200 and series["available_points"] >= 2
                    and series["verification"] == "unverified",
                    "live series missing or falsely certified",
                )
                require(
                    len(series["quotes"]) == series["available_points"]
                    and [q["market_window"] for q in series["quotes"]]
                    == list(range(1, len(series["quotes"]) + 1)),
                    "live quote catch-up gap",
                )
                expect(page.locator("#series-verify")).to_have_text("未独立认证")
                require(api(intraday_route + "/economic-session")[0] == 400,
                        "cash comparator exposed entrant handoff")
                screenshot("terminal-intraday.png")
                page.locator("#cancel-btn").click()
                page.locator("#cancel-form button[type=submit]").click()
                wait_state(intraday_route, "cancelled", 60)
                require(
                    not (intraday_workspace / "world/report.json").exists(),
                    "partial intraday run emitted a score",
                )
                evidence.update({
                    "actual_intraday_browser": True,
                    "intraday_quote_points": series["available_points"],
                    "timed_cash_cancelled": True,
                })
                stage = "actual browser matrix comparison"
                # Plan construction is an explicit local operator CLI operation;
                # the browser compares registered disjoint groups, never edits a
                # frozen plan or receives its private path.
                plan_path = out / "matrix-plan.private.json"
                baseline = app / (
                    "entrants" if portable else "examples/entrants"
                ) / "economic_baseline.py"
                planned = subprocess.run(
                    [
                        runtime, "-IB", "-X", "utf8", "-m",
                        "marketworld.scenarios.baseline_matrix",
                        "--world-seeds", "42", "--policy-seed-root", "123",
                        "--entrant-script", str(baseline), "--interpreter", runtime,
                        "--firms", "5", "--background-traders", "5",
                        "--maker-policy", "inventory-v1", "--liquidity-profile", "notional-v1",
                        "--history-mode", "continuous-v1", "--output", str(plan_path),
                    ],
                    env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=30,
                )
                require(planned.returncode == 0, "matrix plan CLI failed")
                plan = json.loads(plan_path.read_text(encoding="utf-8"))
                status, _, registration = request(
                    port, "/control/runs/economic-matrix", token,
                    {
                        "request_id": "edge-matrix-actual",
                        "label": "Edge paired matrix",
                        "plan_path": str(plan_path),
                        "expected_plan_sha256": plan["plan_sha256"],
                        "pair_ids": ["normal-pair-01"],
                        "strategies": ["cash", "equal-weight"],
                    },
                )
                require(status == 201, "matrix registration failed")
                matrix_route = "/control/runs/" + registration["run_id"]
                wait_state(matrix_route, "completed", 300)
                page.locator("#nav-matrix").click()
                box = page.locator("#matrix-groups input[type=checkbox]")
                expect(box).to_be_enabled(timeout=30000)
                page.locator("#matrix-groups button").click()
                expect(page.locator("#matrix-group-status")).to_contain_text("报告已评分")
                box.check()
                with page.expect_response(
                    lambda r: urlsplit(r.url).path == "/control/runs/economic-matrix/evaluate",
                    timeout=180000,
                ) as captured:
                    page.locator("#matrix-eval").click()
                response = captured.value
                require(response.status == 200, "matrix browser evaluation failed")
                matrix = response.json()
                require(
                    matrix["counts"] == {
                        "scored": 2, "unscored": 0, "failed": 0,
                        "missing": 33, "invalid_evidence": 0,
                    } and matrix["matrix_complete"] is False,
                    "matrix partial coverage misrepresented",
                )
                expect(page.locator("#matrix-report")).to_contain_text("跨场景稳健性")
                expect(page.locator("#matrix-report")).to_contain_text("配对对照")
                require(
                    page.locator("#matrix-report .matrix-dimension").count() == 6,
                    "five dimensions and contrasts not displayed",
                )
                screenshot("terminal-matrix.png")
                evidence.update({
                    "actual_matrix_browser": True,
                    "matrix_scored": 2,
                    "matrix_unselected_missing": 33,
                    "matrix_dimensions_visible": 5,
                })
                context.close()
                browser.close()

            stage = "ordinary host shutdown"
            host.send_signal(signal.CTRL_BREAK_EVENT if portable else signal.SIGINT)
            host.wait(timeout=25)
            end = time.monotonic() + 15
            while (root / ".control-lock").exists() and time.monotonic() < end:
                time.sleep(0.1)
            require(not (root / ".control-lock").exists(), "root lock retained")
            raw = log_path.read_bytes()
            require(
                b"Application shutdown complete" in raw and b"Finished server process" in raw,
                "normal ASGI shutdown missing",
            )
            require(host.returncode in (0, 130, 3221225786, -1073741510, -2), "host exit differs")
            require(all(not w.alive() for w in watchers), "worker retained after shutdown")
            with socket.socket() as probe:
                probe.settimeout(1)
                require(probe.connect_ex(("127.0.0.1", port)) != 0, "listener retained")
            evidence.update({"status": "passed", "ordinary_shutdown_verified": True})
    except Exception as exc:
        # Playwright error descriptions may include inputs, URLs, or DOM; never print them.
        evidence.update({"stage": stage, "error_type": type(exc).__name__})
        if isinstance(exc, AcceptanceFailure):
            evidence["reason"] = str(exc)
    finally:
        if session.exists():
            session.unlink()
        for child in (entrant, host):
            if child is not None and child.poll() is None:
                try:
                    force_tree(child)
                except Exception:
                    evidence.update({"status": "failed", "cleanup_failed": True})
        for watcher in watchers:
            try:
                if watcher.alive():
                    watcher.kill_tree()
                watcher.close()
            except Exception:
                evidence.update({"status": "failed", "cleanup_failed": True})
        (out / "acceptance.json").write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(evidence, ensure_ascii=True))
    return 0 if evidence["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
