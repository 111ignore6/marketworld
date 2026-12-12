"""Bounded subprocess supervision for registered runs.

The supervisor is the only component that owns operating-system processes. It
launches one child per run in that run's own workspace, keeps the registry
heartbeat current, and maps the child's exit status onto the lifecycle. Runs are
started in registration order up to a fixed parallelism limit, so one experiment
cannot starve or corrupt another.

Isolation here is deliberately modest and honest: a separate process, a separate
working directory, an explicit environment allowlist and no shell. That is enough
to keep experiments apart on one operator's machine. It is not an operating
system sandbox and must not be described as one.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock
from typing import IO, Final

from marketworld.control.isolation import (
    InsufficientSpace,
    IsolationError,
    WorkspaceLock,
    require_free_space,
)
from marketworld.control.process import (
    ProcessControlError,
    resume_process,
    suspend_process,
    terminate_tree,
)
from marketworld.control.registry import (
    ControlError,
    InvalidRequest,
    RunRecord,
    RunRegistry,
    RunState,
)
from marketworld.control.resources import ResourceTracker

BASE_ENVIRONMENT_KEYS: Final[tuple[str, ...]] = (
    "PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP",
    "HOME", "LANG", "LC_ALL", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
)
DEFAULT_HEARTBEAT_SECONDS: Final = 5.0
TERMINATE_GRACE_SECONDS: Final = 5.0


class WorkerError(RuntimeError):
    """A run could not be launched or supervised."""


@dataclass(frozen=True, slots=True)
class WorkerSpec:
    """How to launch one run's worker process."""

    command: tuple[str, ...]
    environment: Mapping[str, str] = field(default_factory=dict)
    timeout_seconds: float | None = None

    def __post_init__(self) -> None:
        if not self.command or not all(isinstance(part, str) and part for part in self.command):
            raise InvalidRequest("worker command must be a non-empty sequence of strings")
        if self.timeout_seconds is not None and self.timeout_seconds <= 0:
            raise InvalidRequest("worker timeout must be positive")


@dataclass(slots=True)
class _ActiveWorker:
    run_id: str
    spec: WorkerSpec
    process: subprocess.Popen[bytes]
    stdout: IO[bytes]
    stderr: IO[bytes]
    started_at: float
    lock: WorkspaceLock
    tracker: ResourceTracker
    suspended: bool = False


def worker_environment(extra: Mapping[str, str]) -> dict[str, str]:
    """Return a minimal inherited environment plus explicitly supplied values."""
    environment = {key: os.environ[key] for key in BASE_ENVIRONMENT_KEYS if key in os.environ}
    environment.update(extra)
    return environment


class Supervisor:
    """Start queued runs and drive their lifecycle from child exit status."""

    def __init__(
        self,
        registry: RunRegistry,
        *,
        spec_for: Callable[[RunRecord], WorkerSpec],
        max_parallel: int = 1,
        clock: Callable[[], float] = time.time,
        heartbeat_seconds: float = DEFAULT_HEARTBEAT_SECONDS,
        min_free_bytes: int = 256 * 1024 * 1024,
    ) -> None:
        if max_parallel < 1:
            raise InvalidRequest("max_parallel must be at least 1")
        if heartbeat_seconds <= 0:
            raise InvalidRequest("heartbeat_seconds must be positive")
        self._registry = registry
        self._spec_for = spec_for
        self._max_parallel = max_parallel
        self._clock = clock
        self._heartbeat_seconds = heartbeat_seconds
        self._min_free_bytes = min_free_bytes
        self._active: dict[str, _ActiveWorker] = {}
        self._lock = RLock()

    @property
    def active_run_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._active))

    @property
    def suspended_run_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(
                run_id for run_id, worker in self._active.items() if worker.suspended
            ))

    # -- operations --------------------------------------------------------

    def tick(self) -> None:
        """Advance every active worker once and start queued runs if there is room."""
        with self._lock:
            self._reap()
            self._heartbeat()
            self._reconcile_suspension()
            self._dispatch()

    def run_until_idle(self, *, poll_seconds: float = 0.05, max_seconds: float = 600.0) -> bool:
        """Process the queue until no run is active. Returns whether the queue drained."""
        deadline = self._clock() + max_seconds
        while True:
            self.tick()
            if not self.active_run_ids and not self._queued_ids():
                return True
            if self._clock() >= deadline:
                return False
            time.sleep(poll_seconds)

    def cancel(self, run_id: str) -> RunRecord:
        """Terminate an active worker and cancel its run."""
        with self._lock:
            active = self._active.pop(run_id, None)
            if active is not None:
                self._terminate(active)
                active.lock.release()
            return self._registry.transition(run_id, "cancel")

    def shutdown(self, *, grace_seconds: float = TERMINATE_GRACE_SECONDS) -> None:
        """Stop every active worker and mark its run interrupted.

        After the workers are gone, a run that still says running describes a
        process that no longer exists, so it is moved to interrupted here rather
        than waiting for the heartbeat to go stale.
        """
        with self._lock:
            active = list(self._active.values())
            self._active.clear()
            for worker in active:
                self._terminate(worker, grace_seconds=grace_seconds)
                worker.lock.release()
                try:
                    self._registry.mark_interrupted(
                        worker.run_id, failure_code="supervisor_shutdown",
                    )
                except ControlError:
                    # A run cancelled concurrently is already terminal.
                    pass

    # -- internals ---------------------------------------------------------

    def _queued_ids(self) -> list[str]:
        records = self._registry.list_runs(states=frozenset({RunState.QUEUED}), limit=1000)
        return [record.run_id for record in reversed(records)]

    def _dispatch(self) -> None:
        while len(self._active) < self._max_parallel:
            queued = [run_id for run_id in self._queued_ids() if run_id not in self._active]
            if not queued:
                return
            run_id = queued[0]
            record = self._registry.get(run_id)
            try:
                spec = self._spec_for(record)
            except Exception:  # noqa: BLE001 - one bad run must not stop the queue
                self._registry.transition(run_id, "fail", failure_code="worker_spec_invalid")
                continue
            self._launch(record, spec)

    def _launch(self, record: RunRecord, spec: WorkerSpec) -> None:
        workspace = Path(record.workspace)
        if not workspace.is_dir():
            self._registry.transition(record.run_id, "fail", failure_code="workspace_missing")
            return
        lock = WorkspaceLock(workspace)
        try:
            lock.acquire()
            require_free_space(workspace, minimum_bytes=self._min_free_bytes)
        except InsufficientSpace:
            lock.release()
            self._registry.transition(
                record.run_id, "fail", failure_code="insufficient_space",
            )
            return
        except IsolationError:
            self._registry.transition(record.run_id, "fail", failure_code="workspace_busy")
            return
        stdout = (workspace / "worker.stdout.log").open("wb")
        stderr = (workspace / "worker.stderr.log").open("wb")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        try:
            process = subprocess.Popen(
                list(spec.command),
                cwd=workspace,
                env=worker_environment(spec.environment),
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                shell=False,
                creationflags=creationflags,
            )
        except OSError as exc:
            stdout.close()
            stderr.close()
            lock.release()
            self._registry.transition(
                record.run_id, "fail", failure_code="worker_spawn_failed",
            )
            raise WorkerError(f"could not start worker for {record.run_id}") from exc
        self._registry.transition(record.run_id, "start", owner_pid=process.pid)
        self._active[record.run_id] = _ActiveWorker(
            run_id=record.run_id,
            spec=spec,
            process=process,
            stdout=stdout,
            stderr=stderr,
            started_at=self._clock(),
            lock=lock,
            tracker=ResourceTracker(process.pid),
        )

    def _reconcile_suspension(self) -> None:
        """Make the process match the persisted state: paused means stopped."""
        for run_id, worker in list(self._active.items()):
            if worker.process.poll() is not None:
                continue
            state = self._registry.get(run_id).state
            if state is RunState.PAUSED and not worker.suspended:
                try:
                    suspend_process(worker.process.pid)
                except ProcessControlError:
                    self._registry.transition(run_id, "fail", failure_code="suspend_failed")
                    continue
                worker.suspended = True
            elif state is RunState.RUNNING and worker.suspended:
                try:
                    resume_process(worker.process.pid)
                except ProcessControlError:
                    self._registry.transition(run_id, "fail", failure_code="resume_failed")
                    continue
                worker.suspended = False

    def _heartbeat(self) -> None:
        for worker in self._active.values():
            self._registry.heartbeat(worker.run_id, owner_pid=worker.process.pid)
            worker.tracker.sample()

    def _reap(self) -> None:
        for run_id, worker in list(self._active.items()):
            code = worker.process.poll()
            if code is None:
                if self._timed_out(worker):
                    self._terminate(worker)
                    self._finish(run_id, worker, failure_code="worker_timeout")
                continue
            failure_code = None if code == 0 else f"worker_exit_{code}"
            self._finish(run_id, worker, failure_code=failure_code)

    def _finish(self, run_id: str, worker: _ActiveWorker, *, failure_code: str | None) -> None:
        self._active.pop(run_id, None)
        worker.stdout.close()
        worker.stderr.close()
        worker.lock.release()
        worker.tracker.sample()
        if worker.tracker.peak_rss_bytes or worker.tracker.sample_count:
            self._registry.record_resources(
                run_id,
                peak_rss_bytes=worker.tracker.peak_rss_bytes,
                cpu_seconds=worker.tracker.last_cpu_seconds,
                samples=worker.tracker.sample_count,
            )
        current = self._registry.get(run_id).state
        if current is RunState.CANCELLED:
            return
        if failure_code is None:
            self._registry.transition(run_id, "complete")
        else:
            self._registry.transition(run_id, "fail", failure_code=failure_code)

    def _timed_out(self, worker: _ActiveWorker) -> bool:
        timeout = worker.spec.timeout_seconds
        return timeout is not None and (self._clock() - worker.started_at) > timeout

    @staticmethod
    def _terminate(
        worker: _ActiveWorker, *, grace_seconds: float = TERMINATE_GRACE_SECONDS
    ) -> None:
        process = worker.process
        if process.poll() is not None:
            return
        if worker.suspended:
            try:
                resume_process(process.pid)
            except ProcessControlError:
                pass
            worker.suspended = False
        try:
            terminate_tree(process.pid, grace_seconds=grace_seconds)
        except ProcessControlError:
            process.kill()
        try:
            process.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=grace_seconds)
