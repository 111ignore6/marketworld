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

import math
import os
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from contextlib import ExitStack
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
    bind_windows_job,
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
    UnknownTransition,
)
from marketworld.control.resources import ResourceLimits, ResourceTracker, workspace_size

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
    limits: ResourceLimits = field(default_factory=ResourceLimits)

    def __post_init__(self) -> None:
        if not self.command or not all(isinstance(part, str) and part for part in self.command):
            raise InvalidRequest("worker command must be a non-empty sequence of strings")
        if self.timeout_seconds is not None and (
            type(self.timeout_seconds) not in (float, int)
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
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
    workspace: Path
    next_heartbeat: float
    close_job: Callable[[], None] | None = None
    peak_workspace: int = 0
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
            self._reconcile_suspension()
            self._heartbeat()
            self._dispatch()

    def run_until_idle(self, *, poll_seconds: float = 0.05, max_seconds: float = 600.0) -> bool:
        """Process the queue until no run is active. Returns whether the queue drained."""
        deadline = self._clock() + max_seconds
        while True:
            self.tick()
            if not self.active_run_ids and self._registry.next_queued() is None:
                return True
            if self._clock() >= deadline:
                return False
            time.sleep(poll_seconds)

    def cancel(self, run_id: str) -> RunRecord:
        """Terminate an active worker and cancel its run."""
        with self._lock:
            active = self._active.get(run_id)
            result = self._registry.transition(run_id, "cancel")
            if active is not None:
                self._terminate(active)
                self._finish(run_id, active, failure_code=None)
            return result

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
                if worker.close_job:
                    worker.close_job()
                worker.stdout.close()
                worker.stderr.close()
                worker.lock.release()
                try:
                    self._registry.mark_interrupted(
                        worker.run_id, failure_code="supervisor_shutdown",
                    )
                except ControlError:
                    # A run cancelled concurrently is already terminal.
                    pass

    # -- internals ---------------------------------------------------------

    def _dispatch(self) -> None:
        while len(self._active) < self._max_parallel:
            record = self._registry.next_queued()
            if record is None or record.run_id in self._active:
                return
            run_id = record.run_id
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
        lock = WorkspaceLock(workspace, reclaim_dead_owner=record.started_at is not None)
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
        with ExitStack() as cleanup:
            cleanup.callback(lock.release)
            try:
                self._registry.transition(record.run_id, "start")
            except UnknownTransition:
                # The queued selection became stale before the workspace claim.
                return
            try:
                stdout = cleanup.enter_context((workspace / "worker.stdout.log").open("wb"))
                stderr = cleanup.enter_context((workspace / "worker.stderr.log").open("wb"))
                flags = 0
                if sys.platform == "win32":
                    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x00000004  # SUSPENDED
                process = subprocess.Popen(
                    list(spec.command), cwd=workspace, env=worker_environment(spec.environment),
                    stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, shell=False,
                    creationflags=flags,
                )
                close_job = None
                if sys.platform == "win32":
                    try:
                        close_job = bind_windows_job(process.pid)
                    except (ProcessControlError, OSError):
                        process.kill()
                        process.wait()
                        raise
                    cleanup.callback(close_job)
            except (OSError, ValueError, ProcessControlError):
                if not self._registry.get(record.run_id).terminal:
                    self._registry.transition(
                        record.run_id, "fail", failure_code="worker_spawn_failed",
                    )
                return
            worker = _ActiveWorker(
                run_id=record.run_id, spec=spec, process=process, stdout=stdout, stderr=stderr,
                close_job=close_job, started_at=self._clock(), lock=lock,
                tracker=ResourceTracker(process.pid),
                workspace=workspace, next_heartbeat=self._clock() + self._heartbeat_seconds,
            )
            cleanup.callback(self._terminate, worker)
            try:
                self._registry.heartbeat(record.run_id, owner_pid=process.pid)
            except UnknownTransition:
                return
            self._active[record.run_id] = worker
            cleanup.pop_all()

    def _reconcile_suspension(self) -> None:
        """Make the process match the persisted state: paused means stopped."""
        for run_id, worker in list(self._active.items()):
            if worker.process.poll() is not None:
                continue
            state = self._registry.get(run_id).state
            if state not in (RunState.RUNNING, RunState.PAUSED):
                self._terminate(worker)
                self._finish(run_id, worker, failure_code=None)
                continue
            if state is RunState.PAUSED and not worker.suspended:
                try:
                    suspend_process(worker.process.pid)
                except ProcessControlError:
                    self._terminate(worker)
                    self._finish(run_id, worker, failure_code="suspend_failed")
                    continue
                worker.suspended = True
            elif state is RunState.RUNNING and worker.suspended:
                try:
                    resume_process(worker.process.pid)
                except ProcessControlError:
                    self._terminate(worker)
                    self._finish(run_id, worker, failure_code="resume_failed")
                    continue
                worker.suspended = False

    def _heartbeat(self) -> None:
        now = self._clock()
        for run_id, worker in list(self._active.items()):
            if now >= worker.next_heartbeat:
                try:
                    self._registry.heartbeat(run_id, owner_pid=worker.process.pid)
                except UnknownTransition:
                    # A concurrent operator ended this run after reconciliation.
                    self._terminate(worker)
                    self._finish(run_id, worker, failure_code=None)
                    continue
                worker.next_heartbeat = now + self._heartbeat_seconds
            sample = worker.tracker.sample()
            limits = worker.spec.limits
            if sample is None and (
                limits.rss_bytes is not None or limits.cpu_seconds is not None
            ) and worker.process.poll() is None:
                self._terminate(worker)
                self._finish(run_id, worker, failure_code="worker_sample_unavailable")
                continue
            failure = self._limit_failure(worker)
            if failure:
                self._terminate(worker)
                self._finish(run_id, worker, failure_code=failure)

    @staticmethod
    def _limit_failure(worker: _ActiveWorker) -> str | None:
        limits = worker.spec.limits
        if limits.workspace_bytes is not None:
            try:
                worker.peak_workspace = max(worker.peak_workspace, workspace_size(worker.workspace))
            except OSError:
                return "worker_workspace_unreadable"
        return limits.exceeded(worker.tracker, worker.peak_workspace)

    def _reap(self) -> None:
        for run_id, worker in list(self._active.items()):
            code = worker.process.poll()
            if code is None:
                if self._timed_out(worker):
                    self._terminate(worker)
                    self._finish(run_id, worker, failure_code="worker_timeout")
                continue
            failure_code = self._limit_failure(worker) if code == 0 else f"worker_exit_{code}"
            self._finish(run_id, worker, failure_code=failure_code)

    def _finish(self, run_id: str, worker: _ActiveWorker, *, failure_code: str | None) -> None:
        self._active.pop(run_id, None)
        if worker.close_job:
            worker.close_job()
        worker.stdout.close()
        worker.stderr.close()
        worker.lock.release()
        if worker.tracker.sample_count or worker.spec.limits.workspace_bytes is not None:
            self._registry.record_resources(
                run_id,
                peak_rss_bytes=worker.tracker.peak_rss_bytes,
                cpu_seconds=worker.tracker.last_cpu_seconds,
                samples=worker.tracker.sample_count,
                peak_workspace_bytes=(
                    worker.peak_workspace
                    if worker.spec.limits.workspace_bytes is not None else None
                ),
            )
        current = self._registry.get(run_id).state
        if current not in (RunState.RUNNING, RunState.PAUSED):
            return
        if current is RunState.PAUSED and failure_code is None:
            failure_code = "worker_exited_while_paused"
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
