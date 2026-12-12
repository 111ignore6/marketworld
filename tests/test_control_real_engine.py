"""The control plane drives the real benchmark engine, not just toy commands."""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from marketworld.control.artifacts import ArtifactManager
from marketworld.control.registry import RunRecord, RunRegistry, RunState
from marketworld.control.worker import Supervisor, WorkerSpec

PAIRS = "40"
PROFILE = (
    sys.executable, "-m", "marketworld.benchmarks.profile",
    "--pairs", PAIRS, "--database", "market.sqlite3", "--json-output", "report.json",
)


def _command(workload: str) -> list[str]:
    return [*PROFILE, "--workload", workload]


def _spec_for(record: RunRecord) -> WorkerSpec:
    command = record.config["command"]
    assert isinstance(command, list)
    return WorkerSpec(command=tuple(command), timeout_seconds=300.0)


@pytest.fixture()
def registry(tmp_path: Path) -> Iterator[RunRegistry]:
    instance = RunRegistry(tmp_path)
    try:
        yield instance
    finally:
        instance.close()


def _submit(registry: RunRegistry, request_id: str, workload: str) -> str:
    return registry.create(
        request_id=request_id, config={"command": _command(workload), "workload": workload},
    ).run_id


def _report(workspace: str) -> dict[str, Any]:
    payload = json.loads((Path(workspace) / "report.json").read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def test_two_real_profiles_run_in_separate_workspaces(registry: RunRegistry) -> None:
    matched = _submit(registry, "bench-matched", "matched")
    resting = _submit(registry, "bench-resting", "resting")
    supervisor = Supervisor(registry, spec_for=_spec_for, max_parallel=2, min_free_bytes=1)
    try:
        assert supervisor.run_until_idle(max_seconds=300)
    finally:
        supervisor.shutdown()

    matched_record = registry.get(matched)
    resting_record = registry.get(resting)
    assert matched_record.state is RunState.COMPLETED
    assert resting_record.state is RunState.COMPLETED
    assert matched_record.workspace != resting_record.workspace

    matched_report = _report(matched_record.workspace)
    resting_report = _report(resting_record.workspace)
    assert matched_report["workload"]["mode"] == "matched"
    assert resting_report["workload"]["mode"] == "resting"
    for report in (matched_report, resting_report):
        gateway = report["sqlite_gateway"]
        assert isinstance(gateway, dict)
        assert gateway["actions"] > 0
        assert gateway["hash_chain_verification"]["valid"] is True

    manager = ArtifactManager(registry)
    matched_manifest = manager.collect(matched)
    resting_manifest = manager.collect(resting)
    assert manager.verify(matched) == []
    assert manager.verify(resting) == []
    matched_paths = {entry["path"] for entry in matched_manifest["artifacts"]}
    resting_paths = {entry["path"] for entry in resting_manifest["artifacts"]}
    assert {"market.sqlite3", "report.json", "worker.stdout.log"} <= matched_paths
    assert {"market.sqlite3", "report.json", "worker.stdout.log"} <= resting_paths
    assert matched_manifest["workspace"] != resting_manifest["workspace"]


def test_a_broken_engine_run_does_not_stop_the_healthy_one(registry: RunRegistry) -> None:
    healthy = _submit(registry, "bench-healthy", "matched")
    broken_command = [*PROFILE, "--workload", "not-a-workload"]
    broken = registry.create(
        request_id="bench-broken", config={"command": broken_command},
    ).run_id
    supervisor = Supervisor(registry, spec_for=_spec_for, max_parallel=2, min_free_bytes=1)
    try:
        assert supervisor.run_until_idle(max_seconds=300)
    finally:
        supervisor.shutdown()

    assert registry.get(healthy).state is RunState.COMPLETED
    failed = registry.get(broken)
    assert failed.state is RunState.FAILED
    assert failed.failure_code == "worker_exit_2"


def test_profile_reports_are_reproducible_for_the_same_request(registry: RunRegistry) -> None:
    first = _submit(registry, "bench-repeat-a", "resting")
    second = _submit(registry, "bench-repeat-b", "resting")
    supervisor = Supervisor(registry, spec_for=_spec_for, max_parallel=2, min_free_bytes=1)
    try:
        assert supervisor.run_until_idle(max_seconds=300)
    finally:
        supervisor.shutdown()

    left = _report(registry.get(first).workspace)["workload"]
    right = _report(registry.get(second).workspace)["workload"]
    assert left["mode"] == right["mode"]
    assert left["actions"] == right["actions"]
    assert left["matched_pairs_or_orders"] == right["matched_pairs_or_orders"]
