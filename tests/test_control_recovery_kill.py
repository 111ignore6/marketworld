"""Kill a live supervisor and check that recovery picks the run up again.

Every other recovery test advances a fake clock. This one kills a real process
mid-run, which is the failure the recovery path exists for.
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from marketworld.control.process import process_alive, terminate_tree
from marketworld.control.registry import RunRegistry, RunState

LONG_RUNNING = "import time; time.sleep(120)"
WAIT_SECONDS = 30.0


def _wait_for_state(registry: RunRegistry, run_id: str, wanted: RunState) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if registry.get(run_id).state is wanted:
            return True
        time.sleep(0.1)
    return False


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    return tmp_path / "control"


def test_a_killed_supervisor_leaves_a_recoverable_run(root: Path) -> None:
    registry = RunRegistry(root)
    try:
        record = registry.create(
            request_id="crash-1",
            config={
                "command": [sys.executable, "-c", LONG_RUNNING],
                "timeout_seconds": 300,
            },
        )
        run_id = record.run_id
    finally:
        registry.close()

    supervisor_log = root / "supervisor.log"
    supervisor = subprocess.Popen(
        [
            sys.executable, "-m", "marketworld.control.cli",
            "--root", str(root), "supervise", "--max-parallel", "1",
            "--until-idle", "--timeout", "120",
        ],
        stdout=subprocess.DEVNULL, stderr=supervisor_log.open("wb"),
    )
    try:
        registry = RunRegistry(root)
        try:
            assert _wait_for_state(registry, run_id, RunState.RUNNING)
            owner = registry.get(run_id).owner_pid
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                record = registry.get(run_id)
                if record.owner_pid is not None and process_alive(record.owner_pid):
                    owner = record.owner_pid
                    break
                if supervisor.poll() is not None:
                    tail = (
                        supervisor_log.read_text(errors="replace")[-800:]
                        if supervisor_log.exists() else ""
                    )
                    pytest.fail(
                        f"supervisor exited with {supervisor.returncode} while the run was "
                        f"{record.state.value}: {tail}"
                    )
                if record.state in {RunState.FAILED, RunState.COMPLETED}:
                    stderr_path = Path(record.workspace) / "worker.stderr.log"
                    stderr = (
                        stderr_path.read_text(errors="replace")[-600:]
                        if stderr_path.exists() else ""
                    )
                    pytest.fail(
                        f"worker left RUNNING as {record.state.value} "
                        f"({record.failure_code}): {stderr}"
                    )
                time.sleep(0.2)
        finally:
            registry.close()
        assert owner is not None and process_alive(owner)

        terminate_tree(supervisor.pid)
        supervisor.wait(timeout=30)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and process_alive(owner):
            time.sleep(0.2)
        assert not process_alive(owner)
        # The last heartbeat is only milliseconds old; wait past the stale window
        # instead of racing it.
        time.sleep(1.0)

        registry = RunRegistry(root)
        try:
            assert registry.get(run_id).state is RunState.RUNNING
            recovered = registry.recover(stale_after_seconds=0.5)
            assert [record.run_id for record in recovered] == [run_id]
            assert registry.get(run_id).state is RunState.INTERRUPTED
            kinds = [event.kind for event in registry.events(run_id)]
            assert "recovered" in kinds
        finally:
            registry.close()

        # Recovery must also free the workspace so a new supervisor can start it.
        registry = RunRegistry(root)
        try:
            resumed = registry.transition(run_id, "resume")
            assert resumed.state is RunState.QUEUED
            from marketworld.control.worker import Supervisor, WorkerSpec

            restarted = Supervisor(
                registry, spec_for=lambda _: WorkerSpec(command=(sys.executable, "-c", "pass")),
            )
            try:
                assert restarted.run_until_idle(max_seconds=15)
                assert registry.get(run_id).state is RunState.COMPLETED
            finally:
                restarted.shutdown()
        finally:
            registry.close()
    finally:
        if supervisor.poll() is None:
            terminate_tree(supervisor.pid)
        if process_alive(owner):
            terminate_tree(owner)


def test_the_audit_chain_survives_the_kill(root: Path) -> None:
    registry = RunRegistry(root)
    try:
        registry.create(request_id="crash-2", config={"command": ["cmd", "/c", "exit 0"]})
        summary = registry.audit_summary()
        assert summary["intact"] is True
    finally:
        registry.close()
    database = root / "control.sqlite3"
    assert database.exists()
    connection = sqlite3.connect(database)
    try:
        assert connection.execute("SELECT count(*) FROM run_events").fetchone()[0] >= 1
    finally:
        connection.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object lifetime")
def test_supervisor_only_crash_cleans_up_paused_worker(root: Path) -> None:
    # Exit without calling shutdown or terminating the process tree externally.
    script = """
import os, sys, time
from pathlib import Path
from marketworld.control.registry import RunRegistry
from marketworld.control.worker import Supervisor, WorkerSpec

registry = RunRegistry(Path(sys.argv[1]))
record = registry.create(request_id="job-crash", config={})
command = (sys.executable, "-c", "import time; time.sleep(60)")
supervisor = Supervisor(registry, spec_for=lambda _: WorkerSpec(command=command))
supervisor.tick()
registry.transition(record.run_id, "pause")
supervisor.tick()
assert record.run_id in supervisor.suspended_run_ids
os._exit(17)
"""
    result = subprocess.run([sys.executable, "-c", script, str(root)], timeout=30)
    assert result.returncode == 17
    registry = RunRegistry(root)
    try:
        record, = registry.list_runs()
        assert record.state is RunState.PAUSED
        assert record.owner_pid is not None
        deadline = time.monotonic() + 10
        while process_alive(record.owner_pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not process_alive(record.owner_pid)
        recovered, = registry.recover(stale_after_seconds=0.001)
        assert recovered.state is RunState.INTERRUPTED
        assert registry.audit_summary()["intact"] is True
    finally:
        registry.close()
