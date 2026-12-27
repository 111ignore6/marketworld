"""Opt-in, content-free HTTP request timing records for local benchmarking."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import queue
import threading
import time
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import cast

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_LOGGER = logging.getLogger("marketworld.api.observations")
MAX_RECORD_BYTES = 1024
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_QUEUE_RECORDS = 256
MAX_BATCH_RECORDS = 32
MAX_BATCH_BYTES = 32 * 1024
BATCH_DELAY_SECONDS = 0.001
SHUTDOWN_TIMEOUT_SECONDS = 5.0
_PATH_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[str, threading.RLock] = {}
_STOP = object()
MAX_CONCURRENT_WRITES = 8
_BINARY_FLAG = getattr(os, "O_BINARY", 0)
_WRITER_SLOTS = threading.BoundedSemaphore(MAX_CONCURRENT_WRITES)
_WRITER_EXECUTOR = ThreadPoolExecutor(
    max_workers=MAX_CONCURRENT_WRITES, thread_name_prefix="marketworld-observation",
)


@dataclass
class _Control:
    operation: str
    completed: threading.Event = field(default_factory=threading.Event)
    result: dict[str, int] | None = None


def _shared_path_lock(path: Path) -> threading.RLock:
    normalized = os.path.normcase(str(path.resolve(strict=False)))
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(normalized)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[normalized] = lock
        return lock


class BoundedObservationWriter:
    """Bounded, best-effort JSONL writer with cross-process batch appends."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._file_lock = _shared_path_lock(path)
        self._queue: queue.Queue[dict[str, object] | _Control | object] = queue.Queue(
            MAX_QUEUE_RECORDS
        )
        self._guard = threading.Lock()
        self._command_lock = threading.Lock()
        self._counts: Counter[str] = Counter()
        self._accepting = True
        self._thread: threading.Thread | None = None
        self._stopped = threading.Event()
        self._abort = threading.Event()
        self._write_error_warned = False
        self._queue_full_warned = False
        self._capacity_warned = False
        self._post_close_warned = False
        self._inflight_records = 0

    def enqueue(self, record: dict[str, object]) -> None:
        if not _bounded_record_shape(record):
            self._count_drop("record_shape_rejected")
            self._warn_write_error()
            return
        thread_start_failed = False
        should_warn_start = False
        should_warn_closed = False
        with self._guard:
            if not self._accepting:
                self._counts["post_close_rejected"] += 1
                self._counts["dropped"] += 1
                if not self._post_close_warned:
                    self._post_close_warned = True
                    should_warn_closed = True
            else:
                if self._thread is None:
                    started, should_warn_start = self._ensure_started_locked(
                        sample_drop=True,
                    )
                    thread_start_failed = not started
                if not thread_start_failed:
                    try:
                        self._queue.put_nowait(record)
                    except queue.Full:
                        self._counts["queue_full"] += 1
                        self._counts["dropped"] += 1
                        if not self._queue_full_warned:
                            self._queue_full_warned = True
                            _LOGGER.warning(
                                "Request observation queue is full; samples are being dropped"
                            )
                    else:
                        self._counts["accepted"] += 1
        if should_warn_closed:
            _LOGGER.warning("Request observation arrived after writer shutdown; sample was dropped")
        if thread_start_failed:
            if should_warn_start:
                _LOGGER.warning(
                    "Request observation writer could not start; sample was dropped"
                )
            return

    def _ensure_started_locked(self, *, sample_drop: bool) -> tuple[bool, bool]:
        if self._thread is not None:
            return True, False
        writer_thread = threading.Thread(
            target=self._run, name="marketworld-observation-writer", daemon=True,
        )
        try:
            writer_thread.start()
        except Exception:
            self._counts["writer_start_error"] += 1
            if sample_drop:
                self._counts["dropped"] += 1
            should_warn = not self._write_error_warned
            self._write_error_warned = True
            return False, should_warn
        self._thread = writer_thread
        return True, False

    def reset(self, timeout: float = SHUTDOWN_TIMEOUT_SECONDS) -> dict[str, int]:
        """Drain prior records, truncate the output, and reset run counters."""
        return self._control("reset", timeout)

    def flush(self, timeout: float = SHUTDOWN_TIMEOUT_SECONDS) -> dict[str, int]:
        """Wait until all earlier queued records have been written."""
        return self._control("flush", timeout)

    def _control(self, operation: str, timeout: float) -> dict[str, int]:
        control = _Control(operation)
        with self._command_lock:
            start_failed = False
            should_warn_start = False
            with self._guard:
                if not self._accepting:
                    raise RuntimeError("observation writer is closed")
                if self._thread is None:
                    started, should_warn_start = self._ensure_started_locked(
                        sample_drop=False,
                    )
                    start_failed = not started
            if start_failed:
                if should_warn_start:
                    _LOGGER.warning(
                        "Request observation writer could not start; control failed"
                    )
                raise RuntimeError("observation writer could not start")
            try:
                self._queue.put_nowait(control)
            except queue.Full as exc:
                raise TimeoutError("observation writer control queue is full") from exc
        if not control.completed.wait(timeout):
            raise TimeoutError("observation writer did not complete control operation")
        if control.result is None:
            raise RuntimeError("observation writer control operation failed")
        return control.result

    def close(self, timeout: float = SHUTDOWN_TIMEOUT_SECONDS) -> dict[str, int]:
        deadline = time.monotonic() + timeout
        with self._command_lock:
            with self._guard:
                already_closed = not self._accepting
                if not already_closed:
                    self._accepting = False
                thread = self._thread
        if already_closed:
            return self.snapshot()
        if thread is None:
            self._stopped.set()
            return self.snapshot()
        try:
            with self._command_lock:
                self._queue.put(_STOP, timeout=max(0.0, deadline - time.monotonic()))
        except queue.Full:
            self._abort.set()
            self._mark_queued_as_shutdown_drops()
        if not self._stopped.wait(max(0.0, deadline - time.monotonic())):
            self._abort.set()
            self._mark_queued_as_shutdown_drops()
            with self._guard:
                resolved = (
                    self._counts["written"] + self._counts["file_limit"]
                    + self._counts["write_error"] + self._counts["record_too_large"]
                    + self._counts["encode_error"] + self._counts["shutdown_timeout"]
                )
                self._counts["shutdown_inflight_unknown"] = max(
                    0, self._counts["accepted"] - resolved,
                )
        thread.join(timeout=0)
        result = self.snapshot()
        if result.get("dropped", 0) or result.get("shutdown_inflight_unknown", 0):
            _LOGGER.warning(
                "Request observation writer summary: %s",
                json.dumps(result, sort_keys=True),
            )
        else:
            _LOGGER.info(
                "Request observation writer summary: %s",
                json.dumps(result, sort_keys=True),
            )
        return result

    def snapshot(self) -> dict[str, int]:
        with self._guard:
            names = (
                "accepted", "written", "dropped", "queue_full", "record_too_large",
                "record_shape_rejected", "encode_error", "file_limit", "write_error",
                "shutdown_timeout",
                "shutdown_inflight_unknown", "writer_start_error",
                "post_close_rejected",
            )
            return {name: self._counts[name] for name in names}

    def _count_drop(self, reason: str) -> None:
        with self._guard:
            self._counts[reason] += 1
            self._counts["dropped"] += 1

    def _warn_write_error(self, exc: Exception | None = None) -> None:
        with self._guard:
            if self._write_error_warned:
                return
            self._write_error_warned = True
        _warn_append_failure(exc)

    def _mark_queued_as_shutdown_drops(self) -> None:
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if isinstance(item, dict):
                self._count_drop("shutdown_timeout")
            elif isinstance(item, _Control):
                item.completed.set()
        try:
            self._queue.put_nowait(_STOP)
        except queue.Full:
            pass

    def _run(self) -> None:
        stop_after_batch = False
        pending: dict[str, object] | _Control | object | None = None
        try:
            while not stop_after_batch:
                if pending is None:
                    try:
                        pending = self._queue.get(timeout=BATCH_DELAY_SECONDS)
                    except queue.Empty:
                        continue
                if pending is _STOP:
                    break
                batch: list[bytes] = []
                batch_bytes = 0
                control: _Control | None = None
                deadline = time.monotonic() + BATCH_DELAY_SECONDS
                while pending is not None:
                    item = pending
                    pending = None
                    if isinstance(item, dict):
                        encoded = self._encode_record(item)
                        if encoded is None:
                            continue
                        if batch and (
                            len(batch) >= MAX_BATCH_RECORDS
                            or batch_bytes + len(encoded) > MAX_BATCH_BYTES
                        ):
                            pending = item
                            break
                        batch.append(encoded)
                        batch_bytes += len(encoded)
                        if len(batch) >= MAX_BATCH_RECORDS or batch_bytes >= MAX_BATCH_BYTES:
                            break
                    elif isinstance(item, _Control):
                        control = item
                        break
                    elif item is _STOP:
                        stop_after_batch = True
                        break
                    try:
                        pending = self._queue.get(
                            timeout=max(0.0, deadline - time.monotonic())
                        )
                    except queue.Empty:
                        break
                if batch:
                    with self._guard:
                        self._inflight_records = len(batch)
                    self._append_batch(batch)
                    with self._guard:
                        self._inflight_records = 0
                if control is not None:
                    try:
                        if control.operation == "reset":
                            self._truncate_output()
                            with self._guard:
                                self._counts.clear()
                        control.result = self.snapshot()
                    except Exception:
                        control.result = None
                    finally:
                        control.completed.set()
                if pending is _STOP:
                    stop_after_batch = True
            self._stopped.set()
        finally:
            self._stopped.set()

    def _encode_record(self, record: dict[str, object]) -> bytes | None:
        try:
            encoded = (
                json.dumps(record, separators=(",", ":"), ensure_ascii=True) + "\n"
            ).encode()
        except Exception:
            self._count_drop("encode_error")
            self._warn_write_error()
            return None
        if len(encoded) > MAX_RECORD_BYTES:
            self._count_drop("record_too_large")
            self._warn_write_error()
            return None
        return encoded

    def _append_batch(self, batch: list[bytes]) -> None:
        if self._abort.is_set():
            for _ in batch:
                self._count_drop("shutdown_timeout")
            return
        payload = b"".join(batch)
        try:
            with self._file_lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with _cross_process_lock(self.path.with_suffix(self.path.suffix + ".lock")):
                    descriptor = os.open(
                        self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY | _BINARY_FLAG, 0o600,
                    )
                    try:
                        original_size = os.fstat(descriptor).st_size
                        if original_size + len(payload) > MAX_FILE_BYTES:
                            with self._guard:
                                self._counts["file_limit"] += len(batch)
                                self._counts["dropped"] += len(batch)
                            if not self._capacity_warned:
                                self._capacity_warned = True
                                _LOGGER.warning(
                                    "Request observation file reached its configured size limit"
                                )
                            return
                        if self._abort.is_set():
                            for _ in batch:
                                self._count_drop("shutdown_timeout")
                            return
                        remaining = memoryview(payload)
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
            with self._guard:
                self._counts["written"] += len(batch)
        except Exception as exc:
            with self._guard:
                self._counts["write_error"] += len(batch)
                self._counts["dropped"] += len(batch)
            self._warn_write_error(exc)

    def _truncate_output(self) -> None:
        with self._file_lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            lock_path = self.path.with_suffix(self.path.suffix + ".lock")
            with _cross_process_lock(lock_path):
                descriptor = os.open(
                    self.path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC | _BINARY_FLAG, 0o600,
                )
                os.close(descriptor)


class SynchronousRequestObservationMiddleware:
    """Historical per-request thread-pool implementation for paired comparison."""

    def __init__(self, app: ASGIApp, path: Path) -> None:
        self.app = app
        self.path = path
        self._file_lock = _shared_path_lock(path)
        self._write_lock = threading.RLock()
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
            if not scope.get("marketworld_observation_exclude"):
                record = _request_record(
                    scope, status_code, outcome, response_completed, started_ns,
                )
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
            self._append_sync(record)
        except OSError as exc:
            self._warn_once("write", exc)

    def _append_sync(self, record: dict[str, object]) -> None:
        encoded = (json.dumps(record, separators=(",", ":"), ensure_ascii=True) + "\n").encode()
        if len(encoded) > MAX_RECORD_BYTES:
            self._warn_once("record")
            return
        with self._file_lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with _cross_process_lock(self.path.with_suffix(self.path.suffix + ".lock")):
                descriptor = os.open(
                    self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY | _BINARY_FLAG, 0o600,
                )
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

    def _warn_once(self, category: str, exc: Exception | None = None) -> None:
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
                _warn_append_failure(exc)
                return
            _LOGGER.warning(message)

    def _writer_finished(self, writer: Future[None]) -> None:
        _WRITER_SLOTS.release()
        try:
            writer.result()
        except Exception as exc:
            self._warn_once("write", exc)


class RequestObservationMiddleware:
    """Append content-free request records asynchronously to a bounded writer."""

    def __init__(
        self, app: ASGIApp, path: Path, writer: BoundedObservationWriter | None = None,
    ) -> None:
        self.app = app
        self.writer = writer or BoundedObservationWriter(path)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            async def lifespan_send(message: Message) -> None:
                if message["type"] == "lifespan.shutdown.complete":
                    await asyncio.to_thread(self.writer.close)
                await send(message)

            try:
                await self.app(scope, receive, lifespan_send)
            finally:
                await asyncio.to_thread(self.writer.close)
            return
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
            if not scope.get("marketworld_observation_exclude"):
                self.writer.enqueue(_request_record(
                    scope, status_code, outcome, response_completed, started_ns,
                ))


def _request_record(
    scope: Scope, status_code: int | None, outcome: str, response_completed: bool,
    started_ns: int,
) -> dict[str, object]:
    route = scope.get("route")
    route_template = getattr(route, "path", None)
    if not isinstance(route_template, str):
        route_template = "unknown"
    return {
        "schema": "marketworld-http-request-v1",
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "method": scope.get("method", "unknown"),
        "route": route_template,
        "status_code": status_code,
        "outcome": outcome,
        "response_completed": response_completed,
        "duration_ns": max(0, time.perf_counter_ns() - started_ns),
    }


def _bounded_record_shape(record: dict[str, object]) -> bool:
    """Bound queued Python objects before JSON encoding happens off the request path."""
    if len(record) > 16:
        return False
    for key, value in record.items():
        if not isinstance(key, str) or len(key) > 64:
            return False
        if isinstance(value, str):
            if len(value) > 128:
                return False
        elif value is not None and not isinstance(value, (bool, int, float)):
            return False
    return True


def _warn_append_failure(exc: Exception | None) -> None:
    # No exception messages, tracebacks, paths, request metadata or contents.
    message = "Request observation append failed; HTTP response was unaffected"
    if exc is None:
        _LOGGER.warning(message)
    else:
        errno = exc.errno if isinstance(exc, OSError) and type(exc.errno) is int else None
        winerror = getattr(exc, "winerror", None)
        _LOGGER.warning(
            "%s (error_type=%s errno=%s winerror=%s)", message, type(exc).__name__, errno,
            winerror if type(winerror) is int else None,
        )


@contextmanager
def _cross_process_lock(path: Path) -> Iterator[None]:
    """Lock a sidecar byte across processes on Windows and POSIX."""
    # Windows CRT byte-range locks may extend beyond EOF. Do not initialize
    # the sidecar byte: a stale empty-file stat followed by a pre-lock write
    # races the other process's mandatory byte-range lock.
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | _BINARY_FLAG, 0o600)
    try:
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
