"""Opt-in, content-free HTTP request timing records for local benchmarking."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import cast

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_LOGGER = logging.getLogger("marketworld.api.observations")
MAX_RECORD_BYTES = 1024
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_CONCURRENT_WRITES = 8
_WRITER_SLOTS = threading.BoundedSemaphore(MAX_CONCURRENT_WRITES)
_WRITER_EXECUTOR = ThreadPoolExecutor(
    max_workers=MAX_CONCURRENT_WRITES, thread_name_prefix="marketworld-observation"
)
_PATH_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[str, threading.RLock] = {}


def _shared_path_lock(path: Path) -> threading.RLock:
    normalized = os.path.normcase(str(path.resolve(strict=False)))
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(normalized)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[normalized] = lock
        return lock


class RequestObservationMiddleware:
    """Append one bounded JSONL record per completed HTTP request.

    Records contain route templates and response metadata only. A single encoded
    line is appended under a process-local lock; recording errors never affect
    the response and never include request data in logs.
    """

    def __init__(self, app: ASGIApp, path: Path) -> None:
        self.app = app
        self.path = path
        self._write_lock = threading.RLock()
        self._file_lock = _shared_path_lock(path)
        self._capacity_warning_emitted = False
        self._write_warning_emitted = False
        self._worker_capacity_warning_emitted = False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started_ns = time.perf_counter_ns()
        status_code: int | None = None
        response_completed = False

        async def observed_send(message: Message) -> None:
            nonlocal status_code, response_completed
            if message["type"] == "http.response.start":
                status_code = cast(int, message["status"])
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                response_completed = True

        outcome = "failed"
        try:
            await self.app(scope, receive, observed_send)
            outcome = (
                "success"
                if response_completed and status_code is not None and status_code < 400
                else "failed"
            )
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        except BaseException:
            outcome = "failed"
            raise
        finally:
            route = scope.get("route")
            route_template = getattr(route, "path", None)
            if not isinstance(route_template, str):
                route_template = "unknown"
            record = {
                "schema": "marketworld-http-request-v1",
                "timestamp_utc": datetime.now(UTC).isoformat(),
                "method": scope.get("method", "unknown"),
                "route": route_template,
                "status_code": status_code,
                "outcome": outcome,
                "response_completed": response_completed,
                "duration_ns": max(0, time.perf_counter_ns() - started_ns),
            }
            if not _WRITER_SLOTS.acquire(blocking=False):
                self._warn_once("worker_capacity")
            else:
                try:
                    writer = _WRITER_EXECUTOR.submit(self._append, record)
                    writer.add_done_callback(self._writer_finished)
                except Exception:
                    _WRITER_SLOTS.release()
                    self._warn_once("write")
                except BaseException:
                    _WRITER_SLOTS.release()
                    raise
                else:
                    try:
                        await asyncio.shield(asyncio.wrap_future(writer))
                    except Exception:
                        self._warn_once("write")

    def _append(self, record: dict[str, object]) -> None:
        try:
            encoded = (json.dumps(record, separators=(",", ":"), ensure_ascii=True) + "\n").encode()
            if len(encoded) > MAX_RECORD_BYTES:
                self._warn_once("record")
                return
            with self._file_lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with _cross_process_lock(self.path.with_suffix(self.path.suffix + ".lock")):
                    descriptor = os.open(self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
                    try:
                        original_size = os.fstat(descriptor).st_size
                        if original_size + len(encoded) > MAX_FILE_BYTES:
                            self._warn_once("capacity")
                            return
                        remaining = memoryview(encoded)
                        try:
                            while remaining:
                                written = os.write(descriptor, remaining)
                                if written <= 0:
                                    raise OSError("short observation append")
                                remaining = remaining[written:]
                        except OSError:
                            os.ftruncate(descriptor, original_size)
                            raise
                    finally:
                        os.close(descriptor)
        except OSError:
            self._warn_once("write")

    def _warn_once(self, category: str) -> None:
        with self._write_lock:
            if category == "capacity":
                if self._capacity_warning_emitted:
                    return
                self._capacity_warning_emitted = True
                message = "Request observation file reached its configured size limit"
            elif category == "worker_capacity":
                if self._worker_capacity_warning_emitted:
                    return
                self._worker_capacity_warning_emitted = True
                message = "Request observation writer is at capacity; sample was dropped"
            else:
                if self._write_warning_emitted:
                    return
                self._write_warning_emitted = True
                message = "Request observation append failed; HTTP response was unaffected"
            _LOGGER.warning(message)

    def _writer_finished(self, writer: Future[None]) -> None:
        _WRITER_SLOTS.release()
        try:
            writer.result()
        except Exception:
            self._warn_once("write")


@contextmanager
def _cross_process_lock(path: Path) -> Iterator[None]:
    """Lock a sidecar byte across processes on Windows and POSIX."""
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if os.fstat(descriptor).st_size == 0:
            os.lseek(descriptor, 0, os.SEEK_SET)
            os.write(descriptor, b"\0")
        if os.name == "nt":
            msvcrt = import_module("msvcrt")
            os.lseek(descriptor, 0, os.SEEK_SET)
            deadline = time.monotonic() + 10.0
            while True:
                try:
                    msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.01)
            try:
                yield
            finally:
                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
        else:
            fcntl = import_module("fcntl")

            fcntl.flock(descriptor, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)
