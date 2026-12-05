"""Cross-process operator locks released automatically when a process exits.

Lock files live in a private, per-user temporary directory. They are stable
zero-byte coordination files and never become part of a MarketWorld database
file family. They are deliberately not unlinked: removing a locked file can
let another process lock a new inode while a waiter still holds the old one.
"""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Protocol, cast

from marketworld.storage.sqlite import StorageError

if os.name == "nt":
    import msvcrt
else:
    import fcntl


class _MsvcrtLockingApi(Protocol):
    """The small portion of ``msvcrt`` used by the Windows lock path."""

    LK_NBLCK: int
    LK_UNLCK: int

    def locking(self, file_descriptor: int, mode: int, byte_count: int) -> None: ...


class OperatorLockError(StorageError):
    """The target path is already owned or has a legacy lock marker."""


_LOCK_DIRECTORY = "marketworld-operator-locks-v1"
_LEGACY_MARKER_SUFFIX = ".writer-lock"


def _canonical_target(path: Path, *, strict: bool) -> str:
    resolved = path.resolve(strict=strict)
    return os.path.normcase(os.path.normpath(os.fspath(resolved)))


def _lock_path(
    path: Path, *, domain: str = "operator", strict: bool = True,
) -> Path:
    domains = {
        "operator": b"marketworld-operator-lock-v1\0",
        "local-preview": b"marketworld-local-preview-lock-v1\0",
    }
    try:
        namespace = domains[domain]
    except KeyError as exc:
        raise ValueError("unknown operator lock domain") from exc
    identity = _canonical_target(path, strict=strict).encode(
        "utf-8", errors="surrogatepass",
    )
    digest = hashlib.sha256(namespace + identity).hexdigest()
    directory = Path(tempfile.gettempdir()) / _LOCK_DIRECTORY
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if directory.is_symlink() or not directory.is_dir():
            raise OperatorLockError(
                "cross-process lock directory is not a regular directory",
            )
        if os.name != "nt":
            current_mode = stat.S_IMODE(directory.stat().st_mode)
            if current_mode & 0o077:
                directory.chmod(0o700)
    except OSError as exc:
        raise OperatorLockError("cannot prepare cross-process lock directory") from exc
    return directory / f"{digest}.lock"


@contextmanager
def _cross_process_lock(lock_path: Path, *, busy_detail: str) -> Iterator[None]:
    flags = os.O_RDWR | os.O_CREAT
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW

    try:
        descriptor = os.open(lock_path, flags, 0o600)
    except OSError as exc:
        raise OperatorLockError("cannot open cross-process lock file") from exc

    locked = False
    try:
        file_status = os.fstat(descriptor)
        if not stat.S_ISREG(file_status.st_mode):
            raise OperatorLockError("operator lock file is not a regular file")
        try:
            if os.name == "nt":
                msvcrt_api = cast(_MsvcrtLockingApi, msvcrt)
                os.lseek(descriptor, 0, os.SEEK_SET)
                try:
                    msvcrt_api.locking(descriptor, msvcrt_api.LK_NBLCK, 1)
                except OSError as exc:
                    raise OperatorLockError(busy_detail) from exc
            else:
                fcntl_api = cast(Any, fcntl)
                try:
                    fcntl_api.flock(
                        descriptor, fcntl_api.LOCK_EX | fcntl_api.LOCK_NB,
                    )
                except OSError as exc:
                    raise OperatorLockError(busy_detail) from exc
            locked = True
            yield
        finally:
            if locked:
                if os.name == "nt":
                    msvcrt_api = cast(_MsvcrtLockingApi, msvcrt)
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt_api.locking(descriptor, msvcrt_api.LK_UNLCK, 1)
                else:
                    fcntl_api = cast(Any, fcntl)
                    fcntl_api.flock(descriptor, fcntl_api.LOCK_UN)
    finally:
        os.close(descriptor)


@contextmanager
def operator_lock(path: Path) -> Iterator[None]:
    """Exclusively lock an existing database path across cooperating processes.

    POSIX uses ``flock`` on an open descriptor; Windows uses a one-byte
    ``msvcrt.locking`` region. Both kernels release ownership when all process
    handles close, including abrupt process termination.
    """
    path = path.resolve(strict=True)
    legacy_marker = path.with_name(path.name + _LEGACY_MARKER_SUFFIX)
    if legacy_marker.exists() or legacy_marker.is_symlink():
        raise OperatorLockError("hybrid candidate writer lock exists")

    with _cross_process_lock(
        _lock_path(path, domain="operator", strict=True),
        busy_detail="hybrid candidate writer lock exists",
    ):
        yield


@contextmanager
def local_preview_lock(path: Path) -> Iterator[None]:
    """Exclusively own a local preview service's target path.

    The target may not exist yet. ``resolve(strict=False)`` canonicalizes the
    path and its existing parents without creating the database or its parent.
    This domain is independent from the active V10/Hybrid writer lock so a
    preview service can hold both for their respective lifetimes.
    """
    with _cross_process_lock(
        _lock_path(path, domain="local-preview", strict=False),
        busy_detail="local preview service lock exists",
    ):
        yield
