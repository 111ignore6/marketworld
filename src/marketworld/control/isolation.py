"""Workspace isolation primitives for the control plane.

Two supervisors must never write the same run at the same time, and a worker
must not start into a directory that has no room for its output. Both rules are
enforced here with the smallest mechanism that actually holds on Windows and
Linux: an exclusive-create lock file and a free-space check on the volume that
owns the workspace.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import Final

from marketworld.control.process import process_alive

LOCK_NAME: Final = ".control-lock"
DATABASE_NAME: Final = "market.sqlite3"
DEFAULT_STALE_SECONDS: Final = 3600.0


class IsolationError(RuntimeError):
    """A workspace cannot be used for this run right now."""


class WorkspaceBusy(IsolationError):
    """Another supervisor holds the workspace lock."""


class InsufficientSpace(IsolationError):
    """The workspace volume cannot hold the requested budget."""


def run_database_path(workspace: str | Path) -> Path:
    """Return the authoritative database path for one run workspace."""
    return Path(workspace) / DATABASE_NAME


def free_bytes(path: str | Path) -> int:
    """Return free bytes on the volume that holds ``path``."""
    resolved = Path(path)
    while not resolved.exists() and resolved != resolved.parent:
        resolved = resolved.parent
    return int(shutil.disk_usage(resolved).free)


def require_free_space(path: str | Path, *, minimum_bytes: int) -> int:
    """Raise unless the volume holding ``path`` has at least ``minimum_bytes`` free."""
    if minimum_bytes < 0:
        raise ValueError("minimum_bytes must not be negative")
    available = free_bytes(path)
    if available < minimum_bytes:
        raise InsufficientSpace(
            f"workspace volume has {available} bytes free, {minimum_bytes} required"
        )
    return available


class WorkspaceLock:
    """Exclusive, crash-tolerant lock for one run workspace."""

    def __init__(
        self,
        workspace: str | Path,
        *,
        stale_seconds: float = DEFAULT_STALE_SECONDS,
        clock: Callable[[], float] = time.time,
        owner_pid: int | None = None,
        reclaim_dead_owner: bool = False,
    ) -> None:
        if stale_seconds <= 0:
            raise ValueError("stale_seconds must be positive")
        self._workspace = Path(workspace)
        self._path = self._workspace / LOCK_NAME
        self._stale_seconds = stale_seconds
        self._clock = clock
        self._owner_pid = os.getpid() if owner_pid is None else owner_pid
        self._reclaim_dead_owner = reclaim_dead_owner
        self._held = False
        self._payload = ""

    @property
    def path(self) -> Path:
        return self._path

    def acquire(self) -> None:
        self._workspace.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"pid": self._owner_pid, "at": self._clock()})
        for _ in range(2):
            try:
                descriptor = os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if not self._replace_if_stale():
                    raise WorkspaceBusy(
                        f"workspace is locked by another supervisor: {self._path}"
                    ) from None
                continue
            try:
                os.write(descriptor, payload.encode("utf-8"))
            finally:
                os.close(descriptor)
            self._payload = payload
            self._held = True
            return
        raise WorkspaceBusy(f"workspace lock could not be acquired: {self._path}")

    def release(self) -> None:
        if not self._held:
            return
        self._held = False
        try:
            if self._path.read_text(encoding="utf-8") == self._payload:
                self._path.unlink()
        except FileNotFoundError:
            pass

    def __enter__(self) -> WorkspaceLock:
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.release()

    def _replace_if_stale(self) -> bool:
        dead_owner = False
        try:
            recorded = json.loads(self._path.read_text(encoding="utf-8"))
            stamp = float(recorded["at"])
            owner = recorded.get("pid")
            if type(owner) is int and owner > 0:
                if process_alive(owner):
                    return False
                dead_owner = True
        except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            stamp = self._path.stat().st_mtime if self._path.exists() else self._clock()
        if not (dead_owner and self._reclaim_dead_owner) and (
            self._clock() - stamp <= self._stale_seconds
        ):
            return False
        try:
            self._path.unlink()
        except FileNotFoundError:
            return True
        except OSError:
            return False
        return True
