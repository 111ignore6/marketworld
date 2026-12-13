"""Per-run resource sampling: live child measurement and supervisor recording."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from marketworld.control.registry import RunRecord, RunRegistry, RunState
from marketworld.control.resources import ResourceTracker, sample_process, sample_tree
from marketworld.control.worker import Supervisor, WorkerSpec

SLEEPING_CHILD = "import time; time.sleep(1.5)"


@pytest.fixture()
def sleeping_process() -> Iterator[subprocess.Popen[bytes]]:
    process = subprocess.Popen(
        [sys.executable, "-c", SLEEPING_CHILD],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(0.4)
        yield process
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)


def test_a_live_child_can_be_measured(sleeping_process: subprocess.Popen[bytes]) -> None:
    sample = sample_process(sleeping_process.pid)

    assert sample is not None
    assert sample.pid == sleeping_process.pid
    assert sample.rss_bytes > 0
    assert sample.cpu_seconds >= 0.0
    assert sample.as_dict()["measurement_unit"] == "single-process-working-set"


def test_tree_sampling_sums_the_descendants(
    sleeping_process: subprocess.Popen[bytes],
) -> None:
    single = sample_process(sleeping_process.pid)
    tree = sample_tree(sleeping_process.pid)

    assert single is not None and tree is not None
    assert tree.unit == "process-tree-working-set"
    assert tree.rss_bytes >= single.rss_bytes
    assert tree.cpu_seconds >= single.cpu_seconds


def test_an_unknown_process_returns_no_sample() -> None:
    assert sample_process(2_147_483_000) is None


def test_invalid_pid_is_rejected() -> None:
    with pytest.raises(ValueError):
        sample_process(0)


def test_tracker_keeps_the_peak_and_counts_samples(
    sleeping_process: subprocess.Popen[bytes],
) -> None:
    tracker = ResourceTracker(sleeping_process.pid)

    first = tracker.sample()
    second = tracker.sample()

    assert first is not None and second is not None
    assert tracker.sample_count == 2
    assert tracker.peak_rss_bytes >= second.rss_bytes
    assert tracker.last_cpu_seconds >= 0.0
    payload = tracker.as_dict()
    assert payload["samples"] == 2
    assert payload["peak_rss_bytes"] > 0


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


def test_the_supervisor_records_resources_for_a_completed_run(registry: RunRegistry) -> None:
    script = "import time; time.sleep(1.0)"
    record = registry.create(request_id="res-1", config={"script": script})
    supervisor = Supervisor(registry, spec_for=_spec_for)
    try:
        assert supervisor.run_until_idle(max_seconds=60)
    finally:
        supervisor.shutdown()

    assert registry.get(record.run_id).state is RunState.COMPLETED
    events = registry.events(record.run_id)
    resource_events = [event for event in events if event.kind == "resources"]
    assert len(resource_events) == 1
    detail = resource_events[0].detail
    assert detail["peak_rss_bytes"] > 0
    assert detail["samples"] >= 1
    assert detail["cpu_seconds"] >= 0
    assert [event.kind for event in events][-2:] == ["resources", "transition:complete"]
