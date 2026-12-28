"""Read-only diagnostic hook for one unchanged original HTTP test."""
import json
import os
from concurrent.futures import Future
from pathlib import Path

REPORT = {"schema": "original-http-deadline-repeat-v1"}


def pytest_exception_interact(node, call, report):
    REPORT["exception_type"] = call.excinfo.typename
    REPORT["client_future"] = "not_observable"
    for entry in call.excinfo.traceback:
        if entry.name != "test_unacknowledged_completed_http_market_has_no_completed_report":
            continue
        future = entry.frame.f_locals.get("client")
        if isinstance(future, Future):
            if not future.done():
                REPORT["client_future"] = "pending"
            elif future.cancelled():
                REPORT["client_future"] = "cancelled"
            else:
                exc = future.exception()
                REPORT["client_future"] = type(exc).__name__ if exc else "returned"
    tmp = node.funcargs.get("tmp_path")
    if tmp:
        path = Path(tmp) / "unacknowledged/failure.json"
        if path.is_file():
            value = json.loads(path.read_bytes())
            REPORT["completed_windows"] = value.get("completed_windows")
            timing = value.get("timing_failure", {})
            REPORT["timing_failure"] = {
                key: timing[key] for key in ("stage", "window", "decision_budget_seconds",
                    "observed_seconds_including_timeout_cleanup",
                    "remaining_wall_seconds", "required_wall_seconds") if key in timing
            }


def pytest_runtest_logreport(report):
    if report.when == "call":
        REPORT["outcome"] = report.outcome
        REPORT["duration_seconds"] = report.duration


def pytest_sessionfinish(session, exitstatus):
    # Even expected terminal-ack failure yields a retained failure.json; extract
    # safe fields on passed test too, not raw private ledger or credentials.
    root = Path(os.environ["MW_DIAG_BASETEMP"])
    paths = list(root.glob("*/unacknowledged/failure.json"))
    if paths and "completed_windows" not in REPORT:
        value = json.loads(paths[0].read_bytes())
        REPORT["completed_windows"] = value.get("completed_windows")
        timing = value.get("timing_failure", {})
        REPORT["timing_failure"] = {
            key: timing[key] for key in ("stage", "window", "decision_budget_seconds",
                "observed_seconds_including_timeout_cleanup") if key in timing
        }
    REPORT["exitstatus"] = int(exitstatus)
    Path(os.environ["MW_DIAG_OUTPUT"]).write_text(json.dumps(REPORT, indent=2), encoding="utf-8")
