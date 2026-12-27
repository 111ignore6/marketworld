"""Live participant terminal browser acceptance (Windows packaged Edge / source Chromium).

A browser drives all entrant decisions; captured public transport responses are
observations, not a second client. Only sanitized evidence is exported.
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
from test_economic_terminal_edge import verify_score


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
            sys.executable,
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
    stage = "startup"
    host = worker = None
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

            operator_token = poll(capture_token, host, 30, stage)

            def api(path, data=None, auth=None, timeout=5):
                return request(
                    port, path, operator_token if auth is None else auth, data, timeout=timeout
                )

            poll(
                lambda: (api("/control/health")[2] or {}).get("scheduler") == "running",
                host,
                30,
                stage,
            )
            require(api("/control/health", auth="")[0] == 401, "unauthed health exposed")
            stage = "actual HTTP run registration"
            payload = {
                "request_id": "participant-terminal-e2e",
                "label": "Participant terminal acceptance",
                "settings": {
                    "seed": 42,
                    "profile": "phase4",
                    "scenario": "information_noise",
                    "entrant": "http",
                    "history_mode": "continuous-v1",
                    "maker_policy": "inventory-v1",
                    "liquidity_profile": "notional-v1",
                    "timing_mode": "fast-forward",
                    "http_ready_timeout_seconds": 120.0,
                    "public_information_http": True,
                    "public_statements_http": True,
                    "max_wall_seconds": 600,
                    "max_rss_mib": 1024,
                    "max_workspace_mib": 1024,
                },
            }
            status, _, run = api("/control/runs/economic", payload)
            require(status == 201, "typed registration failed")
            rid = run["run_id"]
            route = "/control/runs/" + rid
            workspace = Path(run["workspace"]).resolve()
            require(workspace == (root / "runs" / rid).resolve(), "unexpected private workspace")

            def history_ready():
                state = api(route)[2]["state"]
                require(state not in TERMINAL, "worker ended before participant handoff")
                code, _, progress = api(route + "/economic-progress")
                return (
                    progress
                    if code == 200
                    and progress["history_completed"] == 120
                    and (progress["phase"] == "waiting_for_entrant")
                    else None
                )

            progress = poll(history_ready, host, 120, stage)
            require(progress["market_completed"] == 0, "preformal progress invalid")
            worker = WorkerWatch(api(route)[2]["owner_pid"])
            stage = "real operator handoff"
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    **(
                        {"channel": "msedge"}
                        if portable
                        else {
                            "executable_path": str(args.chromium),
                            "args": ["--no-sandbox"],
                        }
                    ),
                    headless=True,
                )
                evidence["browser_version"] = browser.version
                operator_context = browser.new_context(viewport={"width": 1440, "height": 950})
                operator = operator_context.new_page()
                operator.set_default_timeout(15000)
                operator.goto(origin + "/terminal")
                operator.locator("#operator-token").fill(operator_token)
                operator.locator("#login-form button[type=submit]").click()
                expect(operator.locator("#login-dialog")).not_to_be_visible()
                operator.locator(f'.run-item[data-run-id="{rid}"]').click()
                expect(operator.locator("#handoff-btn")).to_be_enabled()
                require(
                    not operator.locator("#session-token").input_value(),
                    "handoff revealed implicitly",
                )
                with operator.expect_response(
                    lambda r: urlsplit(r.url).path == route + "/economic-session"
                ) as captured:
                    operator.locator("#handoff-btn").click()
                response = captured.value
                require(
                    response.status == 200 and response.headers.get("cache-control") == "no-store",
                    "handoff not private",
                )
                handoff = response.json()
                entrant_token = operator.locator("#session-token").input_value()
                require(
                    entrant_token == handoff["entrant_token"] and entrant_token != operator_token,
                    "participant credential mismatch",
                )
                url = urlsplit(handoff["url"])
                require(
                    url.scheme == "http" and url.hostname == "127.0.0.1" and url.port,
                    "invalid participant loopback origin",
                )
                entrant_origin = f"http://127.0.0.1:{url.port}"
                link = operator.locator("#open-participant")
                href = link.get_attribute("href")
                require(href == entrant_origin + "/participant", "unsafe participant handoff URL")
                require(
                    api(route + "/economic-session", auth=entrant_token)[0] == 401,
                    "entrant token authorizes operator API",
                )
                # Follow the real disclosed link in a credential-isolated context. No operator
                # cookies/local storage, opener, auth header, referrer or token URL is transferred.
                entrant_context = browser.new_context(viewport={"width": 1440, "height": 950})
                page = entrant_context.new_page()
                page.set_default_timeout(15000)
                secrets = [operator_token, entrant_token, str(root), str(out), str(app)]
                forbidden_requests = []
                js_errors = []
                unauthorized = []
                transport = []
                acks = []
                observations = {}

                def observe_request(req):
                    parsed = urlsplit(req.url)
                    if f"{parsed.scheme}://{parsed.netloc}" != entrant_origin:
                        forbidden_requests.append(True)
                    if any(s in req.url for s in secrets):
                        forbidden_requests.append(True)
                    if req.headers.get("authorization") == "Bearer " + operator_token:
                        unauthorized.append(True)

                def observe_response(resp):
                    path = urlsplit(resp.url).path
                    if path == "/window" and resp.status == 200:
                        body = resp.json()
                        if "round" in body:
                            observations[body["round"]] = body
                    elif path == "/decision":
                        transport.append((resp.status, resp.request.post_data_json, resp.json()))
                    elif path == "/terminal-ack":
                        acks.append((resp.status, resp.json()))

                entrant_context.on("request", observe_request)
                page.on("response", observe_response)
                page.on("pageerror", lambda _error: js_errors.append(True))
                operator.locator("#hide-session").click()
                require(
                    not operator.locator("#session-token").input_value(),
                    "operator handoff token retained after hide",
                )
                stage = "participant page and security headers"
                response = page.goto(href)
                require(response is not None and response.status == 200, "participant page missing")
                headers = response.headers
                csp = headers.get("content-security-policy", "")
                for directive in (
                    "default-src 'none'",
                    "script-src 'self'",
                    "style-src 'self'",
                    "connect-src 'self'",
                    "frame-ancestors 'none'",
                ):
                    require(directive in csp, "participant CSP insufficient")
                require(
                    "unsafe-inline" not in csp and "unsafe-eval" not in csp,
                    "participant CSP unsafe",
                )
                require(
                    headers.get("cache-control") == "no-store"
                    and headers.get("referrer-policy") == "no-referrer"
                    and headers.get("x-content-type-options") == "nosniff",
                    "participant privacy headers missing",
                )
                require(request(url.port, "/window", "")[0] == 401, "unauthed observation exposed")
                require(
                    request(url.port, "/window", operator_token)[0] == 401,
                    "participant API accepts operator credential",
                )

                def privacy():
                    require(
                        not forbidden_requests and not unauthorized,
                        "participant sent external request or operator credential",
                    )
                    require(not js_errors, "participant Javascript error")
                    require(not any(s in page.url for s in secrets), "private value in URL")
                    require(
                        page.evaluate(
                            """values => {
                      const stores=[localStorage,sessionStorage];
                      return !values.some(v=>stores.some(s=>Object.keys(s).some(
                        k=>k.includes(v)||(s.getItem(k)||'').includes(v))));
                    }""",
                            secrets,
                        ),
                        "private value stored in browser",
                    )
                    require(
                        not any(s in page.locator("body").inner_text() for s in secrets),
                        "private value visible on participant page",
                    )
                    require(
                        not any(
                            entrant_token in c["value"] or operator_token in c["value"]
                            for c in entrant_context.cookies()
                        ),
                        "credential in cookie",
                    )

                def screenshot(name):
                    privacy()
                    require(
                        not page.locator("#token").input_value(), "credential field not cleared"
                    )
                    page.evaluate("window.scrollTo(0,0)")
                    page.screenshot(
                        path=out / name,
                        animations="disabled",
                        mask=[page.locator("#token")],
                        full_page=name == "participant-live.png",
                    )

                screenshot("participant-connect.png")
                stage = "participant authorization"
                page.locator("#token").fill(entrant_token)
                with page.expect_response(lambda r: urlsplit(r.url).path == "/ready") as captured:
                    page.locator("#connect-button").click()
                ready = captured.value
                require(
                    ready.status == 200
                    and ready.json()
                    == {
                        "status": "ready",
                        "terminal_ack": "v1",
                    },
                    "terminal ACK not negotiated",
                )
                require(
                    ready.request.headers.get("x-marketworld-terminal-ack") == "v1",
                    "participant did not explicitly negotiate terminal ACK",
                )

                def observation(n):
                    page.wait_for_function(
                        """n => {
                      const el=document.getElementById('round');
                      return el && Number.parseInt(el.textContent,10)===n &&
                      !document.getElementById('hold').disabled;
                    }""",
                        arg=n,
                        timeout=30000,
                    )
                    # The browser can render while Playwright's response body callback
                    # is still resolving. Pump the event loop, bounded, before asserting.
                    end = time.monotonic() + 2
                    while n not in observations and time.monotonic() < end:
                        page.wait_for_timeout(25)
                    require(n in observations, "displayed round lacked actual HTTP observation")
                    data = observations[n]
                    allowed = {
                        "protocol",
                        "round",
                        "tick",
                        "max_actions",
                        "observation",
                        "world",
                        "previous_receipts",
                        "public_sentiment_bps",
                        "execution_updates",
                        "trading_rules",
                        "public_information_http",
                        "formal_tick_offset",
                        "public_reference_history",
                        "public_traded_history",
                        "public_traded_history_basis",
                        "public_company_profiles",
                        "timing",
                    }
                    require(set(data) <= allowed, "participant exposed unexpected root fields")
                    require(
                        set(data["observation"])
                        == {
                            "run_id",
                            "run_status",
                            "current_tick",
                            "market_revision",
                            "instruments",
                            "account",
                        },
                        "participant observation exposed unexpected fields",
                    )
                    private_fields = {
                        "seed",
                        "operator_token",
                        "entrant_token",
                        "participant_tokens",
                        "workspace",
                        "private_state",
                        "economic_truth",
                        "hidden_state",
                    }

                    def forbidden(node):
                        if isinstance(node, dict):
                            return bool(set(node) & private_fields) or any(
                                forbidden(v) for v in node.values()
                            )
                        if isinstance(node, list):
                            return any(forbidden(v) for v in node)
                        return isinstance(node, str) and any(v in node for v in secrets)

                    require(not forbidden(data), "participant response disclosed private values")
                    return data

                def decision(n, actions):
                    # The clicks are the only entrant mutation; validate the emitted protocol.
                    with page.expect_response(
                        lambda r: urlsplit(r.url).path == "/decision",
                        timeout=30000,
                    ) as cap:
                        page.locator("#submit-decision" if actions else "#hold").click()
                    resp = cap.value
                    msg = resp.request.post_data_json
                    require(
                        resp.status == 202 and resp.json()["status"] == "received",
                        "decision transport not accepted",
                    )
                    require(
                        msg["round"] == n
                        and msg["observed_revision"]
                        == observations[n]["observation"]["market_revision"]
                        and msg["protocol"] == observations[n]["protocol"],
                        "decision revision/round mismatch",
                    )
                    require(len(msg["actions"]) == actions, "unexpected decision action count")
                    return msg["actions"]

                def trade(n, symbol, side, price, quantity):
                    page.locator("#symbol").select_option(symbol)
                    page.locator(f'input[name=side][value="{side}"]').check()
                    page.locator("#price").fill(str(price))
                    page.locator("#qty").fill(str(quantity))
                    page.locator("#order-form button[type=submit]").click()
                    expect(page.locator("#queue-count")).to_contain_text("1")
                    sent = decision(n, 1)[0]
                    require(
                        (
                            sent["kind"],
                            sent["instrument_id"],
                            sent["side"],
                            sent["price_ticks"],
                            sent["quantity"],
                        )
                        == ("submit", symbol, side, price, quantity),
                        "ticket differs from decision",
                    )

                stage = "actual marketable order"
                d1 = observation(1)
                require(
                    len(d1["observation"]["instruments"]) == 12,
                    "participant did not receive formal universe",
                )
                quote = next(
                    (
                        q
                        for q in d1["observation"]["instruments"]
                        if q["best_ask"] and q["best_bid"] and not q["trading_halted"]
                    ),
                    None,
                )
                require(quote is not None, "no executable instrument")
                symbol = quote["instrument_id"]
                expect(page.locator("#quotes-body tr")).to_have_count(12)
                page.locator("#symbol").select_option(symbol)

                def displayed_level(selector):
                    value = page.locator(selector).inner_text().replace(",", "")
                    return [int(x.strip()) for x in value.split("/")]

                require(
                    displayed_level("#bid-price") == quote["best_bid"]
                    and displayed_level("#ask-price") == quote["best_ask"],
                    "order ticket price/depth differs from actual quotes",
                )
                require(
                    page.locator("#disclosure-body tr").count() > 0,
                    "public financial disclosure UI missing",
                )
                quantity = min(10, quote["best_ask"][1])
                require(quantity > 0, "invalid quote quantity")
                trade(1, symbol, "buy", quote["best_ask"][0], quantity)
                d2 = observation(2)
                stage = "actual receipt and fill"
                receipts = d2["previous_receipts"]
                require(
                    len(receipts) == 1
                    and receipts[0]["accepted"]
                    and sum(t["quantity"] for t in receipts[0]["trades"]) == quantity,
                    "transport acknowledgement was not matched fill",
                )
                # Check receipt and execution are displayed as separate client surfaces.
                expect(page.locator("body")).to_contain_text("HTTP 202 仅表示收到指令，不表示成交")
                require(
                    page.locator("#receipts-body tr").count() > 0
                    and page.locator("#fills-body tr").count() > 0,
                    "missing actual receipt or fill UI",
                )
                expect(page.locator("#fills-body")).to_contain_text(symbol)
                expect(page.locator("#holdings-body")).to_contain_text(symbol)
                require(
                    any(
                        p["instrument_id"] == symbol and p["quantity"] == quantity
                        for p in d2["observation"]["account"]["positions"]
                    ),
                    "actual position missing after fill",
                )
                privacy()
                page.set_viewport_size({"width": 390, "height": 844})
                require(
                    page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"),
                    "mobile layout overflows page",
                )
                screenshot("participant-mobile.png")
                page.set_viewport_size({"width": 1440, "height": 950})
                screenshot("participant-live.png")

                stage = "sale and manual hold decisions"
                sold = False
                for n in range(2, 181):
                    d = d2 if n == 2 else observation(n)
                    pos = next(
                        p
                        for p in d["observation"]["account"]["positions"]
                        if p["instrument_id"] == symbol
                    )
                    q = next(
                        q for q in d["observation"]["instruments"] if q["instrument_id"] == symbol
                    )
                    if (
                        not sold
                        and pos["available_quantity"] >= quantity
                        and q["best_bid"]
                        and (q["best_bid"][1] >= quantity and not q["trading_halted"])
                    ):
                        trade(n, symbol, "sell", q["best_bid"][0], quantity)
                        sold = True
                        sale_round = n
                    else:
                        decision(n, 0)
                    if sold and n == sale_round + 1:
                        require(
                            pos["quantity"] == 0
                            and d["previous_receipts"][0]["accepted"]
                            and sum(t["quantity"] for t in d["previous_receipts"][0]["trades"])
                            == quantity,
                            "sale not reflected in actual receipt and account",
                        )
                require(sold, "no genuine sale exercised")
                stage = "authenticated terminal acknowledgement"
                expect(page.locator("#connection-status")).to_have_attribute(
                    "data-state", "complete", timeout=60000
                )
                expect(page.locator("#message")).to_contain_text("180")
                require(
                    acks == [(200, {"status": "acknowledged"})], "terminal ACK missing or repeated"
                )
                require(
                    len(transport) == 180 and len(observations) == 180,
                    "browser did not supply all actual decisions",
                )
                require(
                    not page.locator("#hold").is_enabled()
                    and not page.locator("#submit-decision").is_enabled(),
                    "terminal retained active trading controls",
                )
                screenshot("participant-completed.png")
                stage = "actual independent replay"

                def done():
                    state = api(route)[2]["state"]
                    if state in TERMINAL:
                        require(state == "completed", "actual worker did not complete")
                        return True
                    return False

                poll(done, host, 60, stage)
                db = workspace / "world/market.sqlite3"
                report_path = workspace / "world/report.json"
                before = digest(db)
                report = json.loads(report_path.read_text(encoding="utf-8"))
                report_before = digest(report_path)
                code, _, score = api(route + "/economic-evaluation", timeout=180)
                require(
                    code == 200 and score["report_sha256"] == report_before == digest(report_path),
                    "report digest differs",
                )
                evidence.update(verify_score(report, score, before, digest(db)))
                require(
                    report["entrant_accepted"] == 2 and report["entrant_fills_on_actions"] >= 2,
                    "report does not reconcile actual buy/sell",
                )
                require(api(route + "/economic-session")[0] == 400, "completed handoff retained")
                privacy()
                evidence.update(
                    {
                        "actual_browser_decisions": 180,
                        "manual_hold_rounds": 178,
                        "terminal_acknowledged": True,
                        "csp_verified": True,
                        "no_external_requests": True,
                        "no_js_errors": True,
                        "participant_credential_private": True,
                        "mobile_viewport_verified": True,
                        "actual_buy_sell": True,
                        "transport_distinct_from_execution": True,
                        "report_sha256": report_before,
                    }
                )
                entrant_context.close()
                operator_context.close()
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
            require(not worker.alive(), "worker retained after shutdown")
            with socket.socket() as probe:
                probe.settimeout(1)
                require(probe.connect_ex(("127.0.0.1", port)) != 0, "listener retained")
            evidence.update({"status": "passed", "ordinary_shutdown_verified": True})
    except Exception as exc:
        # Never print arbitrary Playwright/HTTP exceptions with credentials or private fields.
        evidence.update({"stage": stage, "error_type": type(exc).__name__})
        if isinstance(exc, AcceptanceFailure):
            evidence["reason"] = str(exc)
    finally:
        if host is not None and host.poll() is None:
            try:
                force_tree(host)
            except Exception:
                evidence.update({"status": "failed", "cleanup_failed": True})
        if worker is not None:
            try:
                if worker.alive():
                    worker.kill_tree()
                worker.close()
            except Exception:
                evidence.update({"status": "failed", "cleanup_failed": True})
        (out / "acceptance.json").write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(json.dumps(evidence, ensure_ascii=True))
    return 0 if evidence["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
