"""Per-run resource sampling for supervised workers.

The supervisor needs a cheap, dependency-free view of what a child is actually
costing. This module reads the child's resident set and CPU time directly from
the operating system: ``GetProcessMemoryInfo``/``GetProcessTimes`` on Windows and
``/proc/<pid>/stat`` on Linux. It samples one process, not the whole tree, and it
says so instead of inflating the number with children it did not measure.

A sample is advisory measurement, not a hard quota: nothing here throttles,
pauses or kills a worker.
"""

from __future__ import annotations

import ctypes
import os
import sys
from dataclasses import dataclass
from typing import Final

MEASUREMENT_UNIT: Final = "single-process-working-set"
WINDOWS_PROCESS_QUERY_LIMITED_INFORMATION: Final = 0x1000
WINDOWS_FILETIME_TO_SECONDS: Final = 1e-7


@dataclass(frozen=True, slots=True)
class ResourceSample:
    """One point-in-time measurement of a worker process."""

    pid: int
    rss_bytes: int
    cpu_seconds: float

    def as_dict(self) -> dict[str, int | float | str]:
        return {
            "measurement_unit": MEASUREMENT_UNIT,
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

    def _sample_windows(pid: int) -> ResourceSample | None:
        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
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
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            fields = handle.read().split()
        if len(fields) < 24:
            return None
        user = float(fields[13])
        kernel = float(fields[14])
        ticks = os.sysconf("SC_CLK_TCK")  # type: ignore[attr-defined]
        page_size = os.sysconf("SC_PAGE_SIZE")  # type: ignore[attr-defined]
        rss_pages = int(fields[23])
        return ResourceSample(
            pid=pid,
            rss_bytes=rss_pages * page_size,
            cpu_seconds=(user + kernel) / ticks,
        )
    except (OSError, ValueError, IndexError):
        return None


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
        measured = sample_process(self._pid)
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
            "measurement_unit": MEASUREMENT_UNIT,
            "pid": self._pid,
            "samples": self._samples,
            "peak_rss_bytes": self.peak_rss_bytes,
            "cpu_seconds": round(self.last_cpu_seconds, 6),
        }
