"""Independent standard-library HTTP entrant for the local economic protocol."""

from __future__ import annotations

import argparse
import json
import runpy
import sys
import time
from http.client import IncompleteRead, RemoteDisconnected
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

_TRANSIENT = (URLError, ConnectionError, TimeoutError, RemoteDisconnected, IncompleteRead)
_PHASE = "startup"


def _exchange(request: Request, deadline: float) -> tuple[int, bytes]:
    """Retry transport interruptions only; never interpret them as completion."""
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        try:
            with urlopen(request, timeout=min(5.0, max(0.01, remaining))) as response:
                return response.status, response.read()
        except HTTPError:
            raise
        except _TRANSIENT:
            time.sleep(0.025)
    raise TimeoutError("HTTP operation did not receive a response")


def _acknowledge_terminal(base_url: str, headers: dict[str, str], rounds: int) -> None:
    # Receipt of a validated terminal message is the only success basis.
    # The operator independently requires our authenticated ACK. If its reply
    # is lost during graceful close, a bounded resend is safe and idempotent.
    request = Request(
        base_url + f"/terminal-ack?completed_rounds={rounds}", headers=headers, method="POST",
    )
    try:
        status, data = _exchange(request, time.monotonic() + 2.0)
        if status != 200 or json.loads(data) != {"status": "acknowledged"}:
            raise RuntimeError("invalid terminal acknowledgement response")
    except HTTPError as exc:
        if exc.code != 410:
            raise
    except TimeoutError:
        # Only after explicit verified terminal completion: if ACK was never
        # received the operator fails its bounded handshake, not the trial.
        pass


def _diagnostic(exc: Exception) -> dict[str, str | int | None]:
    reason = exc.reason if isinstance(exc, URLError) else None
    def numeric(obj, name):
        value = getattr(obj, name, None)
        return value if type(value) is int else None
    return {
        "phase": _PHASE, "error_type": type(exc).__name__,
        "reason_type": type(reason).__name__ if isinstance(reason, BaseException) else None,
        "errno": numeric(exc, "errno") or numeric(reason, "errno"),
        "winerror": numeric(exc, "winerror") or numeric(reason, "winerror"),
        "http_status": numeric(exc, "code") if isinstance(exc, HTTPError) else None,
    }


def main() -> None:
    global _PHASE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=Path, required=True)
    parser.add_argument("--strategy", default="equal-weight")
    parser.add_argument("--policy-seed", type=int, default=123)
    parser.add_argument("--check-information", action="store_true")
    parser.add_argument("--check-intraday", action="store_true",
                        help="verify intervening actual market quote cohorts")
    parser.add_argument("--idle-timeout", type=float, default=120.0)
    args = parser.parse_args()
    baseline_class = runpy.run_path(
        str(Path(__file__).with_name("economic_baseline.py")),
    )["Baseline"]
    baseline = baseline_class(args.strategy, args.policy_seed)
    verify_information = runpy.run_path(
        str(Path(__file__).with_name("economic_information_probe.py")),
    )["verify_information"]
    quote_probe = None
    if args.check_intraday:
        quote_probe = runpy.run_path(
            str(Path(__file__).with_name("economic_intraday_probe.py")),
        )["verify_quote_cohorts"]
    previous_cursor = 0
    previous_tick = None
    session = json.loads(args.session.read_text(encoding="utf-8"))
    base_url = session["url"]
    base = urlsplit(base_url)
    if base.scheme != "http" or base.hostname != "127.0.0.1" or not base.port:
        raise ValueError("sample entrant accepts only the local loopback protocol")
    headers = {
        "Authorization": "Bearer " + session["entrant_token"],
        "Content-Type": "application/json",
        "X-MarketWorld-Terminal-Ack": "v1",
    }
    _PHASE = "ready"
    status, data = _exchange(
        Request(base_url + "/ready", headers=headers, method="POST"),
        time.monotonic() + 5.0,
    )
    if status != 200 or json.loads(data) != {"status": "ready", "terminal_ack": "v1"}:
        raise RuntimeError("operator did not negotiate terminal acknowledgement")
    completed = 0
    last_progress = time.monotonic()
    while time.monotonic() - last_progress < args.idle_timeout:
        _PHASE = "poll"
        status, raw = _exchange(
            Request(base_url + "/window", headers=headers), last_progress + args.idle_timeout,
        )
        if status == 204:
            time.sleep(0.025)
            continue
        request = json.loads(raw)
        if "terminal" in request:
            if request != {"terminal": "completed", "completed_rounds": completed} or not completed:
                raise RuntimeError("terminal completion does not match completed decisions")
            _PHASE = "terminal-ack"
            _acknowledge_terminal(base_url, headers, completed)
            return
        if request["round"] != completed + 1:
            raise RuntimeError("nonsequential HTTP decision request")
        if args.check_information or args.check_intraday:
            _PHASE = "information"
            verify_information(request)
        if quote_probe is not None:
            _PHASE = "intraday"
            previous_cursor, previous_tick = quote_probe(request, previous_cursor, previous_tick)
        decision = baseline.decide(request)
        payload = json.dumps(decision, allow_nan=False).encode()
        _PHASE = "decision"
        # Exact retries of the last accepted decision are transport
        # idempotent, even if the operator has already advanced.
        status, reply = _exchange(
            Request(base_url + "/decision", headers=headers, method="POST", data=payload),
            min(time.monotonic() + 5.0, last_progress + args.idle_timeout),
        )
        if status != 202 or json.loads(reply) not in (
            {"status": "received"}, {"status": "already_received"},
        ):
            raise RuntimeError("entrant decision was not accepted by transport")
        completed += 1
        last_progress = time.monotonic()
    raise TimeoutError("no further HTTP decision window")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Structured bounded diagnostic: no raw exception message, URLs,
        # credentials, paths, private information or decision payloads.
        print(json.dumps(_diagnostic(exc), separators=(",", ":")), file=sys.stderr)
        raise SystemExit(1) from None
