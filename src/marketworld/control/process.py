"""Process-tree control: the interpreter we spawn is not always the worker.

On Windows a virtual-environment ``python.exe`` is a launcher that immediately
starts a child interpreter; on POSIX a wrapper script does the same. Supervising
only the direct child therefore measures the wrong process, suspends the wrong
process, and leaves the real worker running after a terminate.

This module treats the child plus all of its descendants as one worker:

- Windows: ``CreateToolhelp32Snapshot`` for descent, ``NtSuspendProcess`` /
  ``NtResumeProcess`` for pause, ``taskkill /T /F`` for termination.
- POSIX: ``/proc`` scan for descent and ``SIGSTOP`` / ``SIGCONT`` / ``SIGKILL``
  against the process group created by ``start_new_session=True``.
"""

from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
from typing import Any, Final

WINDOWS_PROCESS_SUSPEND_RESUME: Final = 0x0800
WINDOWS_TH32CS_SNAPPROCESS: Final = 0x00000002
WINDOWS_MAX_PATH: Final = 260
TERMINATE_GRACE_SECONDS: Final = 5.0


class ProcessControlError(RuntimeError):
    """The operating system refused to control the process tree."""


# -- Windows ------------------------------------------------------------------


def _windows_pairs_stub() -> list[tuple[int, int]]:
    raise ProcessControlError("Windows process enumeration is unavailable on this platform")


def _windows_call_stub(pid: int, name: str) -> None:
    raise ProcessControlError("Windows process control is unavailable on this platform")


_windows_pairs = _windows_pairs_stub
_windows_call = _windows_call_stub


if sys.platform == "win32":  # pragma: no branch - platform split
    class _ProcessEntry32(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_ulong),
            ("cntUsage", ctypes.c_ulong),
            ("th32ProcessID", ctypes.c_ulong),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", ctypes.c_ulong),
            ("cntThreads", ctypes.c_ulong),
            ("th32ParentProcessID", ctypes.c_ulong),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.c_ulong),
            ("szExeFile", ctypes.c_char * WINDOWS_MAX_PATH),
        ]

    def _kernel32() -> Any:
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        kernel32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
        kernel32.Process32First.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ProcessEntry32)]
        kernel32.Process32Next.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ProcessEntry32)]
        return kernel32

    def _windows_pairs() -> list[tuple[int, int]]:
        kernel32 = _kernel32()
        snapshot = kernel32.CreateToolhelp32Snapshot(WINDOWS_TH32CS_SNAPPROCESS, 0)
        if not snapshot or snapshot == ctypes.c_void_p(-1).value:
            return []
        pairs: list[tuple[int, int]] = []
        try:
            entry = _ProcessEntry32()
            entry.dwSize = ctypes.sizeof(_ProcessEntry32)
            if not kernel32.Process32First(snapshot, ctypes.byref(entry)):
                return []
            while True:
                pairs.append((int(entry.th32ProcessID), int(entry.th32ParentProcessID)))
                if not kernel32.Process32Next(snapshot, ctypes.byref(entry)):
                    break
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(snapshot))
        return pairs

    def _windows_call(pid: int, name: str) -> None:
        kernel32 = _kernel32()
        handle = kernel32.OpenProcess(WINDOWS_PROCESS_SUSPEND_RESUME, False, pid)
        if not handle:
            raise ProcessControlError(f"could not open process {pid}")
        try:
            function = getattr(ctypes.windll.ntdll, name)
            function.argtypes = [ctypes.c_void_p]
            function.restype = ctypes.c_long
            status = function(ctypes.c_void_p(handle))
            if status != 0:
                raise ProcessControlError(f"{name} on process {pid} returned status {status}")
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))


def _posix_pairs() -> list[tuple[int, int]]:
    pairs: list[tuple[int, int]] = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return pairs
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat", "rb") as handle:
                fields = handle.read().rsplit(b")", 1)[1].split()
            pairs.append((int(entry), int(fields[1])))
        except (OSError, IndexError, ValueError):
            continue
    return pairs


def process_tree(pid: int) -> list[int]:
    """Return ``pid`` and every live descendant, parents before children."""
    if not isinstance(pid, int) or pid <= 0:
        raise ValueError("pid must be a positive integer")
    pairs = _windows_pairs() if sys.platform == "win32" else _posix_pairs()
    children: dict[int, list[int]] = {}
    for child, parent in pairs:
        children.setdefault(parent, []).append(child)
    ordered: list[int] = []
    pending = [pid]
    seen: set[int] = set()
    while pending:
        current = pending.pop(0)
        if current in seen:
            continue
        seen.add(current)
        ordered.append(current)
        pending.extend(children.get(current, []))
    return ordered


WINDOWS_SYNCHRONIZE: Final = 0x00100000
WINDOWS_PROCESS_QUERY_LIMITED: Final = 0x1000
WINDOWS_WAIT_TIMEOUT: Final = 0x00000102


def process_alive(pid: int) -> bool:
    """Return whether ``pid`` still refers to a running process."""
    if not isinstance(pid, int) or pid <= 0:
        raise ValueError("pid must be a positive integer")
    if sys.platform == "win32":
        kernel32 = _kernel32()
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        kernel32.WaitForSingleObject.restype = ctypes.c_ulong
        handle = kernel32.OpenProcess(
            WINDOWS_SYNCHRONIZE | WINDOWS_PROCESS_QUERY_LIMITED, False, pid,
        )
        if not handle:
            return False
        try:
            return bool(kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 0)
                        == WINDOWS_WAIT_TIMEOUT)
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# -- public control ------------------------------------------------------------


def suspend_process(pid: int) -> None:
    """Stop the process tree rooted at ``pid``."""
    for target in process_tree(pid):
        if sys.platform == "win32":
            _windows_call(target, "NtSuspendProcess")
            continue
        try:
            os.kill(target, signal.SIGSTOP)
        except ProcessLookupError as exc:
            if target == pid:
                # A missing root is an error; a descendant that exited between the
                # snapshot and the signal is not.
                raise ProcessControlError(f"could not suspend process {pid}") from exc
        except PermissionError as exc:
            raise ProcessControlError(f"could not suspend process {target}") from exc


def resume_process(pid: int) -> None:
    """Resume the process tree rooted at ``pid``."""
    targets = process_tree(pid)
    for target in reversed(targets):
        if sys.platform == "win32":
            _windows_call(target, "NtResumeProcess")
            continue
        try:
            os.kill(target, signal.SIGCONT)
        except ProcessLookupError as exc:
            if target == pid:
                raise ProcessControlError(f"could not resume process {pid}") from exc
        except PermissionError as exc:
            raise ProcessControlError(f"could not resume process {target}") from exc


def terminate_tree(pid: int, *, grace_seconds: float = TERMINATE_GRACE_SECONDS) -> None:
    """Terminate ``pid`` and every descendant, escalating when needed."""
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(pid)],
                check=False, capture_output=True, timeout=grace_seconds,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ProcessControlError(f"could not terminate process tree {pid}") from exc
        return
    try:
        group = os.getpgid(pid)
    except ProcessLookupError:
        return
    if group != pid:
        # The child is not a group leader; signal the tree directly instead of
        # risking the supervisor's own process group.
        for target in reversed(process_tree(pid)):
            try:
                os.kill(target, signal.SIGKILL)
            except ProcessLookupError:
                continue
        return
    try:
        os.killpg(group, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = grace_seconds
    step = 0.05
    waited = 0.0
    while waited < deadline:
        try:
            os.killpg(group, 0)
        except ProcessLookupError:
            return
        import time

        time.sleep(step)
        waited += step
    try:
        os.killpg(group, signal.SIGKILL)
    except ProcessLookupError:
        pass
