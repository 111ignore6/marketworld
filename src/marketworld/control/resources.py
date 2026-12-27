"""Per-run resource sampling for supervised workers.

The supervisor needs a cheap, dependency-free view of what a child is actually
costing. This module reads the child's resident set and CPU time directly from
the operating system: ``GetProcessMemoryInfo``/``GetProcessTimes`` on Windows and
``/proc/<pid>/stat`` on Linux. The tracker aggregates the live descendants visible at each sample.

A sample is advisory measurement, not a hard quota: nothing here throttles,
pauses or kills a worker.
"""

from __future__ import annotations

import ctypes
import math
import mmap
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from marketworld.control.isolation import LOCK_NAME
from marketworld.control.registry import InvalidRequest, RunRegistry, RunState

PROCESS_UNIT: Final = "single-process-working-set"
TREE_UNIT: Final = "process-tree-working-set"
WINDOWS_PROCESS_QUERY_LIMITED_INFORMATION: Final = 0x1000
WINDOWS_FILETIME_TO_SECONDS: Final = 1e-7


@dataclass(frozen=True, slots=True)
class ResourceSample:
    """One point-in-time measurement of a worker process."""

    pid: int
    rss_bytes: int
    cpu_seconds: float
    unit: str = PROCESS_UNIT

    def as_dict(self) -> dict[str, int | float | str]:
        return {
            "measurement_unit": self.unit,
            "pid": self.pid,
            "rss_bytes": self.rss_bytes,
            "cpu_seconds": round(self.cpu_seconds, 6),
        }


if sys.platform == "win32":  # pragma: no branch - platform split
    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    class _FileTime(ctypes.Structure):
        _fields_ = [("low", ctypes.c_ulong), ("high", ctypes.c_ulong)]

    def _filetime_seconds(value: _FileTime) -> float:
        ticks = (int(value.high) << 32) | int(value.low)
        return float(ticks) * WINDOWS_FILETIME_TO_SECONDS

    class _Win32Api:
        """Explicit prototypes; default ctypes restypes truncate 64-bit handles."""

        def __init__(self) -> None:
            handle = ctypes.c_void_p
            self.kernel32 = ctypes.windll.kernel32
            self.psapi = ctypes.windll.psapi
            self.kernel32.OpenProcess.restype = handle
            self.kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            self.kernel32.CloseHandle.restype = ctypes.c_int
            self.kernel32.CloseHandle.argtypes = [handle]
            self.kernel32.GetProcessTimes.restype = ctypes.c_int
            self.kernel32.GetProcessTimes.argtypes = [
                handle, ctypes.POINTER(_FileTime), ctypes.POINTER(_FileTime),
                ctypes.POINTER(_FileTime), ctypes.POINTER(_FileTime),
            ]
            self.psapi.GetProcessMemoryInfo.restype = ctypes.c_int
            self.psapi.GetProcessMemoryInfo.argtypes = [
                handle, ctypes.POINTER(_ProcessMemoryCounters), ctypes.c_ulong,
            ]

    _WIN32 = _Win32Api()

    def _sample_windows(pid: int) -> ResourceSample | None:
        kernel32 = _WIN32.kernel32
        psapi = _WIN32.psapi
        handle = kernel32.OpenProcess(
            WINDOWS_PROCESS_QUERY_LIMITED_INFORMATION | 0x0400, False, pid,
        )
        if not handle:
            return None
        try:
            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
            if not psapi.GetProcessMemoryInfo(
                handle, ctypes.byref(counters), counters.cb,
            ):
                return None
            created, exited, kernel, user = _FileTime(), _FileTime(), _FileTime(), _FileTime()
            if not kernel32.GetProcessTimes(
                handle, ctypes.byref(created), ctypes.byref(exited),
                ctypes.byref(kernel), ctypes.byref(user),
            ):
                return None
            cpu = _filetime_seconds(kernel) + _filetime_seconds(user)
            return ResourceSample(
                pid=pid, rss_bytes=int(counters.WorkingSetSize), cpu_seconds=cpu,
            )
        finally:
            kernel32.CloseHandle(handle)


def _sample_linux(pid: int) -> ResourceSample | None:
    """Read RSS and the sum of user and system CPU time across threads."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            # comm (field 2) can contain whitespace and closing parentheses.
            fields = handle.read().rsplit(b")", 1)[1].split()
        rss_bytes = int(fields[21]) * mmap.PAGESIZE
        if not hasattr(os, "sysconf"):
            return None
        cpu = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None
    return ResourceSample(
        pid=pid, rss_bytes=rss_bytes, cpu_seconds=cpu,
    )


def sample_tree(pid: int) -> ResourceSample | None:
    """Sum one sample over ``pid`` and every live descendant."""
    from marketworld.control.process import process_tree

    total_rss = 0
    total_cpu = 0.0
    measured = False
    for target in process_tree(pid):
        sample = sample_process(target)
        if sample is None:
            continue
        measured = True
        total_rss += sample.rss_bytes
        total_cpu += sample.cpu_seconds
    if not measured:
        return None
    return ResourceSample(
        pid=pid, rss_bytes=total_rss, cpu_seconds=total_cpu, unit=TREE_UNIT,
    )


def sample_process(pid: int) -> ResourceSample | None:
    """Return one sample for ``pid``, or ``None`` when it cannot be read."""
    if not isinstance(pid, int) or pid <= 0:
        raise ValueError("pid must be a positive integer")
    if sys.platform == "win32":
        try:
            return _sample_windows(pid)
        except (OSError, ValueError):
            return None
    if sys.platform.startswith("linux"):
        return _sample_linux(pid)
    return None


class ResourceTracker:
    """Accumulate peak resident set and latest CPU time for one worker."""

    def __init__(self, pid: int) -> None:
        self._pid = pid
        self._samples = 0
        self.peak_rss_bytes = 0
        self.last_cpu_seconds = 0.0

    def sample(self) -> ResourceSample | None:
        measured = sample_tree(self._pid)
        if measured is None:
            return None
        self._samples += 1
        self.peak_rss_bytes = max(self.peak_rss_bytes, measured.rss_bytes)
        self.last_cpu_seconds = max(self.last_cpu_seconds, measured.cpu_seconds)
        return measured

    @property
    def sample_count(self) -> int:
        return self._samples

    def as_dict(self) -> dict[str, int | float | str]:
        return {
            "measurement_unit": TREE_UNIT,
            "pid": self._pid,
            "samples": self._samples,
            "peak_rss_bytes": self.peak_rss_bytes,
            "cpu_seconds": round(self.last_cpu_seconds, 6),
        }


@dataclass(frozen=True, slots=True)
class ResourceLimits:
    """Optional sampled limits for one supervised workspace and process tree."""

    rss_bytes: int | None = None
    cpu_seconds: float | None = None
    workspace_bytes: int | None = None

    def __post_init__(self) -> None:
        for field in ("rss_bytes", "workspace_bytes"):
            value = getattr(self, field)
            if value is not None and (type(value) is not int or value <= 0):
                raise InvalidRequest(f"{field} must be a positive integer")
        cpu = self.cpu_seconds
        if cpu is not None and (
            type(cpu) not in (int, float) or not math.isfinite(cpu) or cpu <= 0
        ):
            raise InvalidRequest("cpu_seconds must be finite and positive")

    def exceeded(self, tracker: ResourceTracker, workspace_bytes: int) -> str | None:
        if self.rss_bytes is not None and tracker.peak_rss_bytes > self.rss_bytes:
            return "worker_rss_limit"
        if self.cpu_seconds is not None and tracker.last_cpu_seconds > self.cpu_seconds:
            return "worker_cpu_limit"
        if self.workspace_bytes is not None and workspace_bytes > self.workspace_bytes:
            return "worker_workspace_limit"
        return None


def workspace_size(root: Path) -> int:
    """Count logical file bytes, excluding the supervisor lock and linked paths."""
    total = 0
    pending = [root]
    while pending:
        directory = pending.pop()
        try:
            entries = os.scandir(directory)
        except FileNotFoundError:
            if directory == root:
                raise
            # A queued temporary directory can disappear after its parent scan.
            # This is an observed usage sample, not an atomic filesystem snapshot.
            continue
        with entries:
            for entry in entries:
                if directory == root and entry.name == LOCK_NAME:
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        path = Path(entry.path)
                        if not path.is_junction():
                            pending.append(path)
                    elif entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
                except FileNotFoundError:
                    continue  # transient SQLite journal or temporary output
    return total


@dataclass(frozen=True, slots=True)
class ResourceSummary:
    at: float
    peak_rss_bytes: int
    cpu_seconds: float
    samples: int
    peak_workspace_bytes: int | None


@dataclass(frozen=True, slots=True)
class RunResources:
    run_id: str
    state: RunState
    heartbeat_at: float | None
    current: ResourceSample | None
    workspace_bytes: int | None
    last_recorded: ResourceSummary | None


def read_resources(registry: RunRegistry, run_id: str) -> RunResources:
    """Read live usage and the latest persisted observation without heartbeating."""
    from marketworld.control.process import ProcessControlError

    record = registry.get(run_id)
    workspace = Path(record.workspace)
    size = None
    try:
        if (
            not workspace.is_symlink() and not workspace.is_junction()
            and workspace.resolve() == registry.runs_dir.resolve() / record.run_id
        ):
            size = workspace_size(workspace)
    except OSError:
        pass  # A pruned or inaccessible workspace is not an empty workspace.
    live = None
    if record.state in (RunState.RUNNING, RunState.PAUSED) and record.owner_pid:
        try:
            live = sample_tree(record.owner_pid)
        except (OSError, ProcessControlError):
            pass
        latest = registry.get(run_id)
        if latest.owner_pid != record.owner_pid or latest.state != record.state:
            live = None
        record = latest
    last = None
    observation = registry.latest_resources(run_id)
    if observation is not None:
        at, detail = observation
        last = ResourceSummary(
            at=at, peak_rss_bytes=detail["peak_rss_bytes"],
            cpu_seconds=detail["cpu_seconds"], samples=detail["samples"],
            peak_workspace_bytes=detail.get("peak_workspace_bytes"),
        )
    return RunResources(
        run_id=record.run_id, state=record.state, heartbeat_at=record.heartbeat_at,
        current=live, workspace_bytes=size, last_recorded=last,
    )
