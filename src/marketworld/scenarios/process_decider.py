"""Bounded synchronous JSONL subprocess transport with per-window deadline.

Commands are explicitly operator supplied, never derived from participant input.
This is process lifecycle control, not a security sandbox or process-tree quota.
"""

from __future__ import annotations

import json
import math
import os
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from marketworld.scenarios.windows import MAX_REPLY_CHARS

# UTF-8 can use up to four bytes per character.
MAX_REPLY_BYTES = MAX_REPLY_CHARS * 4 + 1
MAX_REQUEST_BYTES = 4 * 1024 * 1024


class DecisionProcessError(RuntimeError):
    """External decision process failed or violated the transport contract."""


class DecisionTimeout(DecisionProcessError):
    """The deadline includes sending the request and receiving its whole reply."""


class ProcessDecider:
    """One persistent agent process per experiment; no shell invocation."""

    def __init__(
        self,
        command: Sequence[str],
        cwd: Path,
        timeout_seconds: float,
        *,
        env: Mapping[str, str] | None = None,
    ) -> None:
        if (
            not command or any(not isinstance(arg, str) or not arg for arg in command)
            or isinstance(timeout_seconds, bool) or not math.isfinite(timeout_seconds)
            or not 0 < timeout_seconds <= 3600
        ):
            raise ValueError("invalid decision process configuration")
        self.timeout_seconds = timeout_seconds
        self._closed = False
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        # Windows can resolve bare python to the base interpreter before PATH.
        argv = list(command)
        if argv[0] == "python":
            argv[0] = sys.executable
        spawn_started = time.monotonic()
        self._process = subprocess.Popen(
            argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, bufsize=0, shell=False,
            env=dict(env) if env is not None else None,
        )
        # Popen/admission only, not a claim the agent has completed startup.
        self.spawn_seconds = time.monotonic() - spawn_started

    def __enter__(self) -> ProcessDecider:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _exchange(self, request: bytes) -> str:
        stdin = self._process.stdin
        stdout = self._process.stdout
        if stdin is None or stdout is None:
            raise DecisionProcessError("missing subprocess pipes")
        offset = 0
        while offset < len(request):
            written = os.write(stdin.fileno(), request[offset:])
            if written <= 0:
                raise DecisionProcessError("agent pipe stopped accepting data")
            offset += written
        data = bytearray()
        while len(data) <= MAX_REPLY_BYTES:
            chunk = os.read(stdout.fileno(), min(4096, MAX_REPLY_BYTES + 1 - len(data)))
            if not chunk:
                raise DecisionProcessError("agent exited or closed its response pipe")
            data.extend(chunk)
            newline = data.find(b"\n")
            if newline >= 0:
                if newline != len(data) - 1:
                    raise DecisionProcessError("unsolicited extra output after decision")
                reply = bytes(data[:newline]).decode("utf-8")
                if len(reply) > MAX_REPLY_CHARS:
                    raise DecisionProcessError("agent reply exceeds character limit")
                return reply
        raise DecisionProcessError("agent reply exceeds byte limit")

    def __call__(self, request: dict[str, Any]) -> str:
        return self.decide_with_timeout(request, self.timeout_seconds)

    def decide_with_timeout(self, request: dict[str, Any], timeout_seconds: float) -> str:
        """Bound the whole exchange, including encoding, scheduling and reply."""
        if (
            type(timeout_seconds) not in (float, int) or not math.isfinite(timeout_seconds)
            or not 0 < timeout_seconds <= 3600
        ):
            raise ValueError("invalid per-decision timeout")
        deadline = time.monotonic() + timeout_seconds
        if not self._lock.acquire(timeout=timeout_seconds):
            # Do not terminate another concurrently owned exchange.
            raise DecisionTimeout("decision transport was busy at its deadline")
        try:
            if self._closed:
                raise DecisionProcessError("agent process is closed")
            if time.monotonic() >= deadline:
                self._terminate()
                raise DecisionTimeout("decision admission exceeded its wall-clock deadline")
            encoded = (
                json.dumps(request, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                + "\n"
            ).encode("utf-8")
            if len(encoded) > MAX_REQUEST_BYTES:
                raise DecisionProcessError("decision request exceeds transport budget")
            if time.monotonic() >= deadline:
                self._terminate()
                raise DecisionTimeout("decision encoding exceeded its wall-clock deadline")
            result: queue.Queue[str | Exception] = queue.Queue(maxsize=1)

            def exchange() -> None:
                try:
                    result.put_nowait(self._exchange(encoded))
                except Exception as exc:
                    result.put_nowait(exc)

            self._worker = threading.Thread(target=exchange, daemon=True)
            self._worker.start()
            try:
                value = result.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                self._terminate()
                raise DecisionTimeout("decision window exceeded its wall-clock deadline") from None
            # The exchange thread posts exactly one result and returns. Never
            # wait past the admitted deadline just to join it.
            self._worker.join(timeout=max(0.0, min(0.2, deadline - time.monotonic())))
            if time.monotonic() > deadline:
                self._terminate()
                raise DecisionTimeout("decision window exceeded its wall-clock deadline")
            if isinstance(value, Exception):
                self._terminate()
                if isinstance(value, DecisionProcessError):
                    raise value
                raise DecisionProcessError("agent pipe or UTF-8 failure") from value
            return value
        finally:
            self._lock.release()

    def _terminate(self) -> None:
        # Never use an unbounded wait, including when a descendant retains a pipe.
        self._closed = True
        if self._process.poll() is None:
            try:
                self._process.kill()
            except ProcessLookupError:
                pass
        try:
            self._process.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass
        if self._worker is not None:
            self._worker.join(timeout=0.2)
        # Closing buffered streams from another blocked thread can hang. Raw
        # descriptors are only closed after this worker has actually finished.
        if self._worker is None or not self._worker.is_alive():
            for pipe in (self._process.stdin, self._process.stdout):
                if pipe is not None and not pipe.closed:
                    pipe.close()

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                stdin = self._process.stdin
                if stdin is not None and (self._worker is None or not self._worker.is_alive()):
                    stdin.close()
                try:
                    self._process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    pass
            self._terminate()
