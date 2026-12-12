"""Supervised subprocess workers for the multi-run control plane."""

from __future__ import annotations

import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from marketworld.control.isolation import WorkspaceLock
from marketworld.control.registry import RunRecord, RunRegistry, RunState
from marketworld.control.worker import Supervisor, WorkerSpec, worker_environment


def _spec_for(record: RunRecord) -> WorkerSpec:
    script = record.config.get("script")
    if not isinstance(script, str):
        raise ValueError("test worker requires a script")
    timeout = record.config.get("timeout")
    return WorkerSpec(
        command=(sys.executable, "-c", script),
        timeout_seconds=float(timeout) if isinstance(timeout, (int, float)) else None,
    )


@pytest.fixture()
def registry(tmp_path: Path) -> Iterator[RunRegistry]:
    instance = RunRegistry(tmp_path)
    try:
        yield instance
    finally:
        instance.close()


def _register(registry: RunRegistry, request_id: str, script: str, **extra: object) -> str:
    config: dict[str, object] = {"script": script, **extra}
    return registry.create(request_id=request_id, config=config).run_id


def _drive(supervisor: Supervisor, registry: RunRegistry, *, seconds: float = 60.0) -> int:
    """Tick until no run is active. Returns the peak number of concurrent workers."""
    peak = 0
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        supervisor.tick()
        peak = max(peak, len(supervisor.active_run_ids))
        if not supervisor.active_run_ids and not registry.counts().get("queued"):
            return peak
        time.sleep(0.02)
    raise AssertionError("supervisor did not drain the queue in time")


def test_worker_environment_does_not_inherit_unlisted_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MARKETWORLD_SECRET_PROBE", "leak")
    environment = worker_environment({"MARKETWORLD_EXPERIMENT": "run-1"})

    assert environment["MARKETWORLD_EXPERIMENT"] == "run-1"
    assert "MARKETWORLD_SECRET_PROBE" not in environment
    assert "PATH" in environment


def test_successful_worker_completes_its_run_with_captured_output(registry: RunRegistry) -> None:
    run_id = _register(registry, "req-ok", "print('worker-ok')")
    supervisor = Supervisor(registry, spec_for=_spec_for)
    try:
        assert _drive(supervisor, registry) == 1
    finally:
        supervisor.shutdown()

    record = registry.get(run_id)
    assert record.state is RunState.COMPLETED
    assert record.finished_at is not None
    stdout = (Path(record.workspace) / "worker.stdout.log").read_text(encoding="utf-8")
    assert "worker-ok" in stdout


def test_failing_worker_marks_the_run_failed(registry: RunRegistry) -> None:
    run_id = _register(registry, "req-bad", "raise SystemExit(3)")
    supervisor = Supervisor(registry, spec_for=_spec_for)
    try:
        _drive(supervisor, registry)
    finally:
        supervisor.shutdown()

    record = registry.get(run_id)
    assert record.state is RunState.FAILED
    assert record.failure_code == "worker_exit_3"


def test_one_failing_run_does_not_disturb_another(registry: RunRegistry) -> None:
    failing = _register(registry, "req-bad", "raise SystemExit(2)")
    passing = _register(registry, "req-ok", "print('done')")
    supervisor = Supervisor(registry, spec_for=_spec_for, max_parallel=2)
    try:
        _drive(supervisor, registry)
    finally:
        supervisor.shutdown()

    assert registry.get(failing).state is RunState.FAILED
    assert registry.get(passing).state is RunState.COMPLETED


def test_parallel_limit_serializes_workers(registry: RunRegistry) -> None:
    _register(registry, "req-a", "import time; time.sleep(0.3)")
    _register(registry, "req-b", "import time; time.sleep(0.3)")
    supervisor = Supervisor(registry, spec_for=_spec_for, max_parallel=1)
    try:
        peak = _drive(supervisor, registry)
    finally:
        supervisor.shutdown()

    assert peak == 1
    assert registry.counts() == {"completed": 2}


def test_timeout_terminates_and_fails_the_run(registry: RunRegistry) -> None:
    run_id = _register(registry, "req-slow", "import time; time.sleep(30)", timeout=0.3)
    supervisor = Supervisor(registry, spec_for=_spec_for)
    try:
        _drive(supervisor, registry, seconds=30)
    finally:
        supervisor.shutdown()

    record = registry.get(run_id)
    assert record.state is RunState.FAILED
    assert record.failure_code == "worker_timeout"


def test_cancel_terminates_an_active_worker(registry: RunRegistry) -> None:
    run_id = _register(registry, "req-cancel", "import time; time.sleep(30)")
    supervisor = Supervisor(registry, spec_for=_spec_for)
    try:
        supervisor.tick()
        assert supervisor.active_run_ids == (run_id,)
        cancelled = supervisor.cancel(run_id)
    finally:
        supervisor.shutdown()

    assert cancelled.state is RunState.CANCELLED
    assert supervisor.active_run_ids == ()


def test_shutdown_stops_workers_and_marks_the_run_interrupted(
    registry: RunRegistry,
) -> None:
    run_id = _register(registry, "req-stop", "import time; time.sleep(30)")
    supervisor = Supervisor(registry, spec_for=_spec_for)
    supervisor.tick()
    supervisor.shutdown()

    record = registry.get(run_id)
    assert record.state is RunState.INTERRUPTED
    assert record.failure_code == "supervisor_shutdown"
    assert supervisor.active_run_ids == ()


def test_invalid_worker_spec_fails_only_that_run(registry: RunRegistry) -> None:
    broken = registry.create(request_id="req-broken", config={"unexpected": True}).run_id
    healthy = _register(registry, "req-healthy", "print('ok')")
    supervisor = Supervisor(registry, spec_for=_spec_for)
    try:
        _drive(supervisor, registry)
    finally:
        supervisor.shutdown()

    failed = registry.get(broken)
    assert failed.state is RunState.FAILED
    assert failed.failure_code == "worker_spec_invalid"
    assert registry.get(healthy).state is RunState.COMPLETED


def test_locked_workspace_fails_the_run_without_starting_it(registry: RunRegistry) -> None:
    run_id = _register(registry, "req-busy", "print('never runs')")
    workspace = Path(registry.get(run_id).workspace)
    holder = WorkspaceLock(workspace)
    holder.acquire()
    supervisor = Supervisor(registry, spec_for=_spec_for)
    try:
        _drive(supervisor, registry, seconds=30)
    finally:
        supervisor.shutdown()
        holder.release()

    record = registry.get(run_id)
    assert record.state is RunState.FAILED
    assert record.failure_code == "workspace_busy"


def test_completed_run_releases_its_workspace_lock(registry: RunRegistry) -> None:
    run_id = _register(registry, "req-lock", "print('ok')")
    supervisor = Supervisor(registry, spec_for=_spec_for)
    try:
        _drive(supervisor, registry)
    finally:
        supervisor.shutdown()

    workspace = Path(registry.get(run_id).workspace)
    assert not (workspace / ".control-lock").exists()


@pytest.mark.parametrize(
    ("options", "script", "failure"),
    [
        ({"limits": {"rss_bytes": 1}}, "import time; time.sleep(30)", "worker_rss_limit"),
        ({"limits": {"cpu_seconds": 0.01}}, "while True: pass", "worker_cpu_limit"),
        (
            {"limits": {"workspace_bytes": 100}},
            "from pathlib import Path; Path('data').write_bytes(bytes(1024))",
            "worker_workspace_limit",
        ),
        ({"timeout_seconds": 0.2}, "import time; time.sleep(30)", "worker_timeout"),
        ({"limits": {"cpu_seconds": True}}, "pass", "worker_spec_invalid"),
        ({"limits": {"disk": 1}}, "pass", "worker_spec_invalid"),
        ({"limits": {"workspace_bytes": -1}}, "pass", "worker_spec_invalid"),
    ],
)
def test_worker_limits_isolate_failures(
    registry: RunRegistry, options: dict[str, object], script: str, failure: str,
) -> None:
    from marketworld.control.cli import _worker_spec

    limited = registry.create(
        request_id="limited", config={"command": [sys.executable, "-c", script], **options},
    )
    healthy = registry.create(
        request_id="healthy", config={"command": [sys.executable, "-c", "print(42)"]},
    )
    supervisor = Supervisor(registry, spec_for=_worker_spec(None), max_parallel=2)
    try:
        assert supervisor.run_until_idle(max_seconds=12)
    finally:
        supervisor.shutdown()
    assert registry.get(limited.run_id).failure_code == failure
    assert registry.get(healthy.run_id).state is RunState.COMPLETED
    assert not (Path(limited.workspace) / ".control-lock").exists()
    if failure == "worker_workspace_limit":
        events = [e for e in registry.events(limited.run_id) if e.kind == "resources"]
        assert events[0].detail["peak_workspace_bytes"] >= 1024


def test_registry_cancel_stops_worker_and_drains_queue(registry: RunRegistry) -> None:
    target = _register(registry, "cancel-via-api", "import time; time.sleep(30)")
    supervisor = Supervisor(registry, spec_for=_spec_for)
    try:
        supervisor.tick()
        registry.transition(target, "cancel")
        healthy = _register(registry, "after-cancel", "print(42)")
        assert supervisor.run_until_idle(max_seconds=10)
    finally:
        supervisor.shutdown()
    assert registry.get(target).state is RunState.CANCELLED
    assert registry.get(healthy).state is RunState.COMPLETED


def test_spawn_failure_does_not_abort_queue(registry: RunRegistry) -> None:
    from marketworld.control.cli import _worker_spec

    bad = registry.create(request_id="broken", config={"command": ["missing-mw-worker-9821"]})
    good = registry.create(request_id="good", config={"command": [sys.executable, "-c", "pass"]})
    supervisor = Supervisor(registry, spec_for=_worker_spec(None))
    try:
        assert supervisor.run_until_idle(max_seconds=10)
    finally:
        supervisor.shutdown()
    assert registry.get(bad.run_id).failure_code == "worker_spawn_failed"
    assert registry.get(good.run_id).state is RunState.COMPLETED
