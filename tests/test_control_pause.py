"""Pausing a run must stop the worker, not only change its state."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from marketworld.control.process import (
    ProcessControlError,
    process_alive,
    process_tree,
    resume_process,
    suspend_process,
)
from marketworld.control.registry import RunRecord, RunRegistry, RunState
from marketworld.control.resources import sample_tree
from marketworld.control.worker import Supervisor, WorkerSpec

BEAT_SCRIPT = """
import pathlib, time
beat = pathlib.Path('beat.txt')
for _ in range(400):
    with beat.open('a') as handle:
        handle.write('x')
    time.sleep(0.02)
"""
BUSY_SCRIPT = "import time\nend = time.time() + 10\nwhile time.time() < end: pass\n"


def _spec_for(record: RunRecord) -> WorkerSpec:
    script = record.config["script"]
    assert isinstance(script, str)
    return WorkerSpec(command=(sys.executable, "-c", script))


@pytest.fixture()
def registry(tmp_path: Path) -> Iterator[RunRegistry]:
    instance = RunRegistry(tmp_path)
    try:
        yield instance
    finally:
        instance.close()


def _wait_for_beat(path: Path, *, at_least: int, seconds: float = 10.0) -> int:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.exists() and path.stat().st_size >= at_least:
            return path.stat().st_size
        time.sleep(0.02)
    raise AssertionError("worker never wrote its heartbeat file")


def test_a_suspended_process_stops_consuming_cpu() -> None:
    process = subprocess.Popen(
        [sys.executable, "-c", BUSY_SCRIPT],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(0.4)
        suspend_process(process.pid)
        try:
            first = sample_tree(process.pid)
            time.sleep(0.6)
            second = sample_tree(process.pid)
        finally:
            resume_process(process.pid)
        assert first is not None and second is not None
        assert second.cpu_seconds <= first.cpu_seconds + 1e-6

        time.sleep(0.3)
        third = sample_tree(process.pid)
        assert third is not None
        assert third.cpu_seconds > second.cpu_seconds
    finally:
        process.kill()
        process.wait(timeout=10)


def test_suspending_a_missing_process_is_reported() -> None:
    with pytest.raises(ProcessControlError):
        suspend_process(2_147_483_000)


def test_pause_stops_the_worker_and_resume_continues_it(registry: RunRegistry) -> None:
    created = registry.create(request_id="pause-1", config={"script": BEAT_SCRIPT})
    supervisor = Supervisor(registry, spec_for=_spec_for)
    try:
        supervisor.tick()
        beat = Path(created.workspace) / "beat.txt"
        _wait_for_beat(beat, at_least=6)

        registry.transition(created.run_id, "pause")
        supervisor.tick()
        assert supervisor.suspended_run_ids == (created.run_id,)

        time.sleep(0.1)
        frozen = beat.stat().st_size
        time.sleep(0.5)
        assert beat.stat().st_size == frozen

        registry.transition(created.run_id, "resume")
        supervisor.tick()
        assert supervisor.suspended_run_ids == ()
        time.sleep(0.5)
        assert beat.stat().st_size > frozen
    finally:
        supervisor.shutdown()

    # A clean shutdown terminates the worker, so the run must not claim to run.
    record = registry.get(created.run_id)
    assert record.state is RunState.INTERRUPTED
    assert record.failure_code == "supervisor_shutdown"


def test_cancel_terminates_the_whole_worker_tree(registry: RunRegistry) -> None:
    created = registry.create(
        request_id="tree-1", config={"script": "import time; time.sleep(30)"},
    )
    supervisor = Supervisor(registry, spec_for=_spec_for)
    try:
        supervisor.tick()
        owner = registry.get(created.run_id).owner_pid
        assert owner is not None
        tree = process_tree(owner)
        assert owner in tree

        cancelled = supervisor.cancel(created.run_id)
        assert cancelled.state is RunState.CANCELLED

        deadline = time.monotonic() + 10
        remaining: list[int] = []
        while time.monotonic() < deadline:
            remaining = [pid for pid in tree if process_alive(pid)]
            if not remaining:
                break
            time.sleep(0.1)
        assert remaining == []
    finally:
        supervisor.shutdown()
