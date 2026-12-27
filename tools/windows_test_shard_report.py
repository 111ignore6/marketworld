"""Pytest plugin recording the actual outcome of each selected node."""
import json
import os
from pathlib import Path

_reports = {}


def pytest_runtest_logreport(report):
    stages = _reports.setdefault(report.nodeid, {})
    stages[report.when] = report.outcome


def pytest_sessionfinish(session, exitstatus):
    path = os.environ.get("MW_TEST_SHARD_REPORT")
    if path:
        Path(path).write_text(json.dumps(_reports, sort_keys=True), encoding="utf-8")
