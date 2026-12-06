"""Opt-in per-stage wall, CPU, RSS, and workspace sampling for benchmarks."""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any

_ACTIVE_PROFILER: ContextVar[StageProfiler | None] = ContextVar(
    "marketworld_stage_profiler", default=None,
)
_SQL_TRANSACTION_BYTES: ContextVar[int | None] = ContextVar(
    "marketworld_sql_transaction_bytes", default=None,
)


@dataclass(slots=True)
class StageSample:
    input_bytes: int = 0
    output_bytes: int = 0


@dataclass(slots=True)
class _StageMetrics:
    calls: int = 0
    wall_seconds: float = 0.0
    cpu_seconds: float = 0.0
    input_bytes: int = 0
    output_bytes: int = 0
    sampled_peak_rss_bytes: int | None = None
    sampled_peak_workspace_bytes: int = 0
    sampled_peak_sqlite_sidecar_bytes: int = 0
    resource_samples: int = 0


class StageProfiler:
    """Collect interval-sampled stage resources during explicit benchmarks.

    Callers that need an exact process-lifetime RSS peak should also capture the
    platform's high-water mark; this profiler avoids a synchronous OS query on
    every short nested stage call.
    """

    def __init__(self, root: Path, *, sample_interval_seconds: float = 0.1) -> None:
        if (
            not isinstance(root, Path)
            or type(sample_interval_seconds) not in (int, float)
            or not 0.01 <= sample_interval_seconds <= 60
        ):
            raise ValueError("invalid stage profiler settings")
        self.root = root.resolve()
        self.sample_interval_seconds = float(sample_interval_seconds)
        self._metrics: dict[str, _StageMetrics] = {}
        self._active_names: list[str] = []
        self._lock = Lock()
        self._sample_lock = Lock()
        self._stop = Event()
        self._thread: Thread | None = None
        self._token: Token[StageProfiler | None] | None = None

    def __enter__(self) -> StageProfiler:
        if self._token is not None:
            raise RuntimeError("stage profiler is already active")
        self._token = _ACTIVE_PROFILER.set(self)
        self._stop.clear()
        self._thread = Thread(target=self._sample_loop, name="mw-stage-profile", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
            self._thread = None
        token = self._token
        self._token = None
        if token is not None:
            _ACTIVE_PROFILER.reset(token)

    @contextmanager
    def measure(self, name: str) -> Iterator[StageSample]:
        if not name or not isinstance(name, str):
            raise ValueError("stage name must be non-empty")
        sample = StageSample()
        with self._lock:
            metrics = self._metrics.setdefault(name, _StageMetrics())
            first_sample = metrics.calls == 0 and metrics.resource_samples == 0
            self._active_names.append(name)
        # Tiny transaction stages are covered by the sampler thread. A
        # synchronous RSS query here would scale with the number of commits.
        if first_sample:
            self._sample_resources()
        wall_started = time.perf_counter()
        cpu_started = time.thread_time()
        try:
            yield sample
        finally:
            wall_seconds = time.perf_counter() - wall_started
            cpu_seconds = time.thread_time() - cpu_started
            if wall_seconds >= self.sample_interval_seconds:
                self._sample_resources()
            with self._lock:
                metrics = self._metrics[name]
                metrics.calls += 1
                metrics.wall_seconds += wall_seconds
                metrics.cpu_seconds += cpu_seconds
                metrics.input_bytes += sample.input_bytes
                metrics.output_bytes += sample.output_bytes
                if not self._active_names or self._active_names[-1] != name:
                    raise RuntimeError("stage profiler contexts exited out of order")
                self._active_names.pop()

    def report(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {
                name: {
                    "calls": metrics.calls,
                    "wall_seconds": metrics.wall_seconds,
                    "cpu_seconds": metrics.cpu_seconds,
                    "input_bytes": metrics.input_bytes,
                    "output_bytes": metrics.output_bytes,
                    "sampled_peak_rss_bytes": metrics.sampled_peak_rss_bytes,
                    "sampled_peak_workspace_bytes": metrics.sampled_peak_workspace_bytes,
                    "sampled_peak_sqlite_sidecar_bytes": (
                        metrics.sampled_peak_sqlite_sidecar_bytes
                    ),
                    "resource_samples": metrics.resource_samples,
                }
                for name, metrics in sorted(self._metrics.items())
            }

    def reset(self) -> None:
        """Clear accumulated metrics at an idle benchmark phase boundary."""
        with self._sample_lock:
            with self._lock:
                if self._active_names:
                    raise RuntimeError("cannot reset stage profile while a stage is active")
                self._metrics.clear()

    def _sample_loop(self) -> None:
        while not self._stop.wait(self.sample_interval_seconds):
            self._sample_resources()

    def _sample_resources(self) -> None:
        with self._sample_lock:
            self._sample_resources_locked()

    def _sample_resources_locked(self) -> None:
        with self._lock:
            names = tuple(self._active_names)
        if not names:
            return
        rss = _current_rss_bytes()
        workspace, sidecars = _directory_sizes(self.root)
        with self._lock:
            for name in names:
                metrics = self._metrics[name]
                if rss is not None:
                    metrics.sampled_peak_rss_bytes = max(
                        rss,
                        metrics.sampled_peak_rss_bytes or 0,
                    )
                metrics.sampled_peak_workspace_bytes = max(
                    workspace, metrics.sampled_peak_workspace_bytes,
                )
                metrics.sampled_peak_sqlite_sidecar_bytes = max(
                    sidecars, metrics.sampled_peak_sqlite_sidecar_bytes,
                )
                metrics.resource_samples += 1


@contextmanager
def profile_stage(name: str) -> Iterator[StageSample | None]:
    """Record one stage when a benchmark collector is active; otherwise no-op."""
    profiler = _ACTIVE_PROFILER.get()
    if profiler is None:
        yield None
        return
    with profiler.measure(name) as sample:
        yield sample


def stage_profile_active() -> bool:
    """Avoid extra filesystem work when the opt-in collector is disabled."""
    return _ACTIVE_PROFILER.get() is not None


@contextmanager
def sql_transaction_profile() -> Iterator[None]:
    """Track logical payload bytes supplied by one SQLite transaction."""
    token = _SQL_TRANSACTION_BYTES.set(0)
    try:
        yield
    finally:
        _SQL_TRANSACTION_BYTES.reset(token)


def add_sql_transaction_bytes(value: int) -> None:
    if type(value) is not int or value < 0:
        raise ValueError("SQL transaction byte count must be non-negative")
    current = _SQL_TRANSACTION_BYTES.get()
    if current is not None:
        _SQL_TRANSACTION_BYTES.set(current + value)


def sql_transaction_bytes() -> int:
    return _SQL_TRANSACTION_BYTES.get() or 0


def _directory_sizes(root: Path) -> tuple[int, int]:
    workspace = 0
    sidecars = 0
    temporary_suffixes = ("-journal", "-wal", "-shm", ".tmp", ".part", ".staging")
    for directory, _, filenames in os.walk(root):
        for filename in filenames:
            path = Path(directory) / filename
            try:
                size = path.stat().st_size
            except FileNotFoundError:
                continue
            workspace += size
            if filename.lower().endswith(temporary_suffixes):
                sidecars += size
    return workspace, sidecars


def _current_rss_bytes() -> int | None:
    if sys.platform == "win32":
        return _windows_rss_reader()()
    statm = Path("/proc/self/statm")
    try:
        resident_pages = int(statm.read_text(encoding="ascii").split()[1])
        return resident_pages * int(os.sysconf("SC_PAGE_SIZE"))
    except (FileNotFoundError, IndexError, OSError, ValueError):
        return None


@lru_cache(maxsize=1)
def _windows_rss_reader() -> Callable[[], int | None]:
    """Load Windows RSS APIs once; callers sample them on a bounded cadence."""
    import ctypes
    from ctypes import wintypes

    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    win_dll = getattr(ctypes, "WinDLL", None)
    if win_dll is None:
        raise OSError("Windows DLL loading is unavailable on this platform")
    kernel32 = win_dll("kernel32", use_last_error=True)
    psapi = win_dll("psapi", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    get_info = psapi.GetProcessMemoryInfo
    get_info.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_ProcessMemoryCounters),
        wintypes.DWORD,
    ]
    get_info.restype = wintypes.BOOL

    def read_working_set() -> int | None:
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if not get_info(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return None
        return int(counters.WorkingSetSize)

    return read_working_set
