"""Low-load loopback HTTP benchmark for request-observation middleware.

This deliberately uses a real Uvicorn subprocess and HTTP/1.1 loopback sockets.
It is not a substitute for a remote-network, multi-client, or production-load test.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import importlib.metadata
import json
import logging
import os
import platform
import random
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request

SCHEMA = "marketworld-http-observation-benchmark-v2"
SCHEMA_THREE_ARM = "marketworld-http-observation-benchmark-v3"
DEFAULT_REQUESTS = 500
DEFAULT_PAIRS = 3
DEFAULT_WARMUP = 20
MAX_REQUESTS = 10_000
MAX_PAIRS = 10
MAX_TOTAL_REQUESTS = 100_000
OBSERVATION_FILE_LIMIT_BYTES = 64 * 1024 * 1024
OBSERVATION_MAX_RECORD_BYTES = 1024
PATH = "/api/v1/protocol"
CONTROL_PATH = "/__benchmark/request-observations/{operation}"
OBSERVATION_BARRIER_TIMEOUT_SECONDS = 5.0


def percentile(samples: Sequence[int], percent: float) -> int:
    """Nearest-rank percentile, matching MarketWorld's existing benchmark convention."""
    if not samples:
        raise ValueError("percentile requires at least one sample")
    if not 0 <= percent <= 100:
        raise ValueError("percentile must be in [0, 100]")
    ordered = sorted(samples)
    rank = max(1, int((percent * len(ordered) + 99.999999) // 100))
    return ordered[min(rank - 1, len(ordered) - 1)]


def balanced_orders(pairs: int, seed: int) -> list[tuple[str, str]]:
    """Return reproducibly shuffled, as-balanced-as-possible AB/BA pair orders."""
    if pairs < 1:
        raise ValueError("pairs must be positive")
    orders = [("off", "on")] * (pairs // 2) + [("on", "off")] * (pairs // 2)
    if pairs % 2:
        orders.append(random.Random(seed).choice([("off", "on"), ("on", "off")]))
    random.Random(seed).shuffle(orders)
    return orders


def balanced_three_arm_orders(pairs: int, seed: int) -> list[tuple[str, str, str]]:
    """Cyclically rotate a seeded order so every arm occupies each slot equally."""
    if pairs < 1:
        raise ValueError("pairs must be positive")
    base = list(("off", "synchronous", "batched"))
    random.Random(seed).shuffle(base)
    return [
        (base[index % 3], base[(index + 1) % 3], base[(index + 2) % 3])
        for index in range(pairs)
    ]


def _drop_reason(expected: int, written: int, jsonl_bytes: int) -> str | None:
    dropped = max(0, expected - written)
    if dropped == 0:
        return None
    if jsonl_bytes >= OBSERVATION_FILE_LIMIT_BYTES - OBSERVATION_MAX_RECORD_BYTES:
        return "probable_file_size_limit"
    return "unclassified_append_or_capacity_failure"


def _arm_drop_reason(
    enabled: bool, expected: int, written: int, jsonl_bytes: int,
) -> str | None:
    if not enabled:
        return None
    return _drop_reason(expected, written, jsonl_bytes)


def _flush_counts_complete(stats: dict[str, int], expected: int) -> bool:
    return (
        stats.get("barrier_expected") == expected
        and stats.get("barrier_complete") == 1
        and stats.get("accepted") == expected
        and stats.get("written") == expected
        and stats.get("dropped") == 0
        and stats.get("shutdown_inflight_unknown", 0) == 0
    )


def _writer_shutdown_counts_complete(
    stats: dict[str, int] | None, expected: int,
) -> bool:
    return (
        stats is not None
        and stats.get("accepted") == expected
        and stats.get("written") == expected
        and stats.get("dropped") == 0
        and stats.get("shutdown_inflight_unknown") == 0
    )


def _writer_shutdown_summary(log_text: str) -> dict[str, int] | None:
    marker = "Request observation writer summary: "
    for line in reversed(log_text.splitlines()):
        if marker not in line:
            continue
        try:
            parsed = json.loads(line.split(marker, 1)[1])
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict) and all(
            isinstance(value, int) and not isinstance(value, bool)
            for value in parsed.values()
        ):
            return parsed
    return None


def _cpu_percent_for_window(cpu_ns: int | None, wall_ns: int) -> float | None:
    if cpu_ns is None or wall_ns <= 0:
        return None
    return 100 * cpu_ns / wall_ns


def _count_jsonl_records(path: Path) -> tuple[int, int]:
    """Count nonempty newline-terminated rows and bytes in a partial final row."""
    complete_records = 0
    partial_tail_bytes = 0
    try:
        with path.open("rb") as stream:
            for line in stream:
                if line.endswith(b"\n"):
                    if line.strip():
                        complete_records += 1
                else:
                    partial_tail_bytes += len(line)
    except FileNotFoundError:
        pass
    return complete_records, partial_tail_bytes


def _stop_worker_preserving_error(
    process: subprocess.Popen[bytes], original_error: BaseException,
) -> None:
    try:
        _stop_worker(process)
    except Exception:
        original_error.add_note(
            "Uvicorn worker cleanup failed after terminate/kill escalation; "
            "inspect the preserved server log and process state."
        )


def _wait_for_observation_lines(path: Path, expected: int, timeout: float = 5.0) -> bool:
    """Boundedly wait for complete JSONL appends, which may follow the HTTP response."""
    if expected <= 0:
        return True
    deadline = time.monotonic() + timeout
    while True:
        complete_lines = 0
        try:
            with path.open("rb") as stream:
                for line in stream:
                    if line.endswith(b"\n") and line.strip():
                        complete_lines += 1
                        if complete_lines >= expected:
                            return True
        except FileNotFoundError:
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.01)


def _compare_pair(off: dict[str, Any], on: dict[str, Any]) -> tuple[str, str]:
    if off.get("status") != "completed" or on.get("status") != "completed":
        return "incomplete", "one or both arms did not complete"
    try:
        off_input, on_input = off["input"], on["input"]
        off_obs, on_obs = off["observations"], on["observations"]
        same = (
            off_input["sha256"] == on_input["sha256"]
            and off_obs["http_status_sequence"] == on_obs["http_status_sequence"]
            and off_obs["response_body_sha256"] == on_obs["response_body_sha256"]
            and off_obs["response_body_bytes"] == on_obs["response_body_bytes"]
        )
    except (KeyError, TypeError):
        return "incomplete", "paired response evidence is missing"
    return ("valid", "responses matched") if same else (
        "invalid", "paired input/status/body mismatch"
    )


def _compare_arm_group(arms: dict[str, dict[str, Any]]) -> tuple[str, str]:
    expected = {"off", "synchronous", "batched"}
    if set(arms) != expected:
        return "incomplete", "one or more arms are missing"
    anchor = arms["off"]
    for arm in arms.values():
        status, reason = _compare_pair(anchor, arm)
        if status != "valid":
            return status, reason
    return "valid", "responses matched across all arms"


def _git_identity() -> dict[str, Any]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True,
            check=True, timeout=2,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"], capture_output=True, text=True,
            check=True, timeout=2,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return {"commit_sha": None, "branch": None, "worktree_clean": None}
    branch_result = subprocess.run(
        ["git", "branch", "--show-current"], capture_output=True,
        text=True, check=False, timeout=2,
    )
    return {
        "commit_sha": commit,
        "branch": branch_result.stdout.strip() if branch_result.returncode == 0 else None,
        "worktree_clean": not status.strip(),
    }


def _dependency_fingerprint() -> dict[str, Any]:
    packages = sorted(
        (distribution.metadata.get("Name", "").lower(), distribution.version)
        for distribution in importlib.metadata.distributions()
        if distribution.metadata.get("Name")
    )
    serialized = "\n".join(f"{name}=={version}" for name, version in packages)
    return {
        "packages": [{"name": name, "version": version} for name, version in packages],
        "sha256": hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
    }


def _require_formal_identity() -> dict[str, Any]:
    identity = _git_identity()
    if identity.get("commit_sha") is None or identity.get("worktree_clean") is not True:
        raise ValueError("formal measurements require a clean Git worktree at a commit")
    identity["python_executable"] = sys.executable
    identity["python_version"] = platform.python_version()
    identity["dependency_fingerprint"] = _dependency_fingerprint()
    return identity


def _memory_bytes() -> tuple[int | None, int | None]:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MemoryStatus()
        status.dwLength = ctypes.sizeof(status)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_status = kernel32.GlobalMemoryStatusEx
        get_status.argtypes = [ctypes.POINTER(MemoryStatus)]
        get_status.restype = wintypes.BOOL
        if get_status(ctypes.byref(status)):
            return int(status.ullTotalPhys), int(status.ullAvailPhys)
    return None, None


def _process_stats(pid: int) -> tuple[int | None, int | None]:
    """Read server CPU nanoseconds and current RSS without a third-party sampler."""
    if sys.platform.startswith("linux"):
        try:
            stat = Path(f"/proc/{pid}/stat").read_text(encoding="ascii")
            tail = stat[stat.rfind(")") + 2 :].split()
            cpu_ticks = int(tail[11]) + int(tail[12])
            cpu_ns = cpu_ticks * 1_000_000_000 // os.sysconf("SC_CLK_TCK")
            resident_pages = int(tail[21])
            rss = resident_pages * os.sysconf("SC_PAGE_SIZE")
            return cpu_ns, rss
        except (OSError, ValueError, IndexError):
            return None, None
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class FileTime(ctypes.Structure):
            _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetProcessTimes.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(FileTime), ctypes.POINTER(FileTime),
            ctypes.POINTER(FileTime), ctypes.POINTER(FileTime),
        ]
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x1000 | 0x0010, False, pid)
        if not handle:
            return None, None
        try:
            created, exited, kernel, user = FileTime(), FileTime(), FileTime(), FileTime()
            cpu: int | None = None
            if kernel32.GetProcessTimes(
                handle, ctypes.byref(created), ctypes.byref(exited),
                ctypes.byref(kernel), ctypes.byref(user),
            ):
                ticks = (kernel.high << 32) + kernel.low + (user.high << 32) + user.low
                cpu = ticks * 100
            counters = ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            rss: int | None = None
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                rss = int(counters.WorkingSetSize)
            return cpu, rss
        finally:
            kernel32.CloseHandle(handle)
    return None, None


class _RSSSampler:
    def __init__(self, pid: int, interval: float) -> None:
        self.pid = pid
        self.interval = interval
        self.samples: list[int] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._sample, daemon=True)

    def _sample(self) -> None:
        while not self._stop.is_set():
            _, rss = _process_stats(self.pid)
            if rss is not None:
                self.samples.append(rss)
            self._stop.wait(self.interval)

    def __enter__(self) -> _RSSSampler:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join(timeout=max(1.0, self.interval * 2))


def _stop_worker(
    process: subprocess.Popen[bytes], port: int | None = None,
) -> dict[str, Any]:
    shutdown_http_status: int | None = None
    shutdown_payload: dict[str, Any] | None = None
    if process.poll() is not None:
        return {
            "requested": False, "http_status": None, "payload": None,
            "process_exited": True, "exit_code": process.returncode,
            "graceful": False,
        }
    if port is not None:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            connection.request("POST", "/__benchmark/shutdown")
            response = connection.getresponse()
            body = response.read()
            shutdown_http_status = response.status
            try:
                decoded = json.loads(body)
                shutdown_payload = decoded if isinstance(decoded, dict) else None
            except (json.JSONDecodeError, UnicodeDecodeError):
                shutdown_payload = None
        except OSError:
            pass
        finally:
            connection.close()
        try:
            process.wait(timeout=5)
            return {
                "requested": True, "http_status": shutdown_http_status,
                "payload": shutdown_payload, "process_exited": True,
                "exit_code": getattr(process, "returncode", None)
                if getattr(process, "returncode", None) is not None else process.poll(),
                "graceful": shutdown_http_status == 200 and process.poll() == 0,
            }
        except subprocess.TimeoutExpired:
            pass
    try:
        process.terminate()
    except OSError:
        pass
    try:
        process.wait(timeout=5)
        return {
            "requested": port is not None, "http_status": shutdown_http_status,
            "payload": shutdown_payload, "process_exited": True,
            "exit_code": getattr(process, "returncode", None)
            if getattr(process, "returncode", None) is not None else process.poll(),
            "graceful": False,
        }
    except subprocess.TimeoutExpired:
        pass
    try:
        process.kill()
    except OSError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Uvicorn worker did not exit after terminate and kill") from exc
    return {
        "requested": port is not None, "http_status": shutdown_http_status,
        "payload": shutdown_payload, "process_exited": True,
        "exit_code": getattr(process, "returncode", None)
        if getattr(process, "returncode", None) is not None else process.poll(),
        "graceful": False,
    }


def _wait_for_server(process: subprocess.Popen[bytes], host: str, port: int) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"server exited before ready (exit {process.returncode})")
        try:
            # A TCP connect avoids generating an HTTP request that would enter
            # the observation stream before the measured warm-up boundary.
            with socket.create_connection((host, port), timeout=0.5):
                return
        except OSError:
            pass
        time.sleep(0.05)
    raise TimeoutError("loopback server did not become ready in 15 seconds")


def _free_loopback_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _worker(port: int, observation_file: Path | None, observation_mode: str) -> None:
    import asyncio

    import uvicorn

    from marketworld.api.app import create_app
    from marketworld.participants.service import RunManager

    observation_logger = logging.getLogger("marketworld.api.observations")
    observation_logger.setLevel(logging.INFO)
    observation_logger.addHandler(logging.StreamHandler(sys.stdout))
    observation_logger.propagate = False

    app = create_app(
        RunManager(), request_observations_path=observation_file,
        request_observations_mode=observation_mode,
    )
    if observation_file is not None:
        @app.post(CONTROL_PATH, include_in_schema=False)
        async def observation_control(
            operation: str, request: Request, expected: int = 0,
        ) -> dict[str, int]:
            request.scope["marketworld_observation_exclude"] = True
            if operation not in {"reset", "flush"} or expected < 0:
                raise HTTPException(status_code=404)
            deadline = time.monotonic() + OBSERVATION_BARRIER_TIMEOUT_SECONDS
            if observation_mode == "batched":
                writer = app.state.request_observation_writer
                stats: dict[str, int] = {}
                while True:
                    stats = await asyncio.to_thread(writer.snapshot)
                    accounted = stats["accepted"] + stats["dropped"]
                    if accounted >= expected:
                        break
                    if time.monotonic() >= deadline:
                        break
                    await asyncio.sleep(0.005)
                barrier_complete = int(stats["accepted"] + stats["dropped"] == expected)
                if operation == "reset" and not barrier_complete:
                    raise HTTPException(status_code=503, detail="warmup observation barrier failed")
                try:
                    if operation == "reset":
                        stats = await asyncio.to_thread(writer.reset)
                    else:
                        stats = await asyncio.to_thread(writer.flush)
                    stats["barrier_expected"] = expected
                    stats["barrier_complete"] = barrier_complete
                    return stats
                except (RuntimeError, TimeoutError) as exc:
                    raise HTTPException(
                        status_code=503, detail="observation writer unavailable",
                    ) from exc
            written, _ = _count_jsonl_records(observation_file)
            while written < expected and time.monotonic() < deadline:
                await asyncio.sleep(0.005)
                written, _ = _count_jsonl_records(observation_file)
            barrier_complete = int(written == expected)
            if operation == "reset":
                if not barrier_complete:
                    raise HTTPException(status_code=503, detail="warmup observation barrier failed")
                observation_file.write_bytes(b"")
                return {"accepted": 0, "written": 0, "dropped": 0,
                        "barrier_expected": expected, "barrier_complete": 1}
            return {
                "accepted": expected,
                "written": written,
                "dropped": max(0, expected - written),
                "barrier_expected": expected,
                "barrier_complete": barrier_complete,
            }

    server: Any = None

    @app.post("/__benchmark/shutdown", include_in_schema=False)
    async def benchmark_shutdown(request: Request) -> dict[str, str]:
        request.scope["marketworld_observation_exclude"] = True
        server.should_exit = True
        return {"status": "shutting_down"}

    server = uvicorn.Server(uvicorn.Config(
        app,
        host="127.0.0.1", port=port, log_level="info", access_log=False,
        lifespan="on",
    ))

    async def serve() -> None:
        await server.serve()

    asyncio.run(serve())


def _start_worker(
    enabled: bool, output_dir: Path, observation_mode: str = "synchronous",
) -> tuple[subprocess.Popen[bytes], int, Path | None, Path]:
    port = _free_loopback_port()
    observations = output_dir / "requests.jsonl" if enabled else None
    command = [sys.executable, "-m", "marketworld.benchmarks.request_observations", "worker",
               "--port", str(port), "--observation-mode", observation_mode]
    if observations is not None:
        command.extend(["--observations-file", str(observations)])
    log_path = output_dir / "server.log"
    with log_path.open("wb") as log_file:
        process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=log_file,
            stderr=subprocess.STDOUT,
        )
    try:
        _wait_for_server(process, "127.0.0.1", port)
    except BaseException as original_error:
        _stop_worker_preserving_error(process, original_error)
        raise
    return process, port, observations, log_path


def _observation_control(
    connection: http.client.HTTPConnection, operation: str, expected: int = 0,
) -> dict[str, int]:
    connection.request(
        "POST", f"/__benchmark/request-observations/{operation}?expected={expected}",
    )
    response = connection.getresponse()
    body = response.read()
    if response.status != 200:
        raise RuntimeError(
            f"observation {operation} control failed with HTTP {response.status}: "
            f"{body.decode('utf-8', errors='replace')[:500]}"
        )
    value = json.loads(body)
    if not isinstance(value, dict) or any(
        isinstance(item, bool) or not isinstance(item, int) for item in value.values()
    ):
        raise RuntimeError("observation control returned invalid counters")
    return value


def _request(connection: http.client.HTTPConnection) -> tuple[int, bytes, int]:
    started = time.perf_counter_ns()
    connection.request("GET", PATH)
    response = connection.getresponse()
    body = response.read()
    elapsed = time.perf_counter_ns() - started
    return response.status, body, elapsed


def _execute_arm(
    *, arm: str, run_id: str, run_dir: Path, block_id: str, order: int,
    requests: int, warmup: int, output_root: Path, sample_interval: float,
    identity: dict[str, Any], observation_mode: str = "synchronous",
    schema_version: str = SCHEMA,
) -> dict[str, Any]:
    if arm not in {"off", "on", "synchronous", "batched"}:
        raise ValueError(f"unsupported benchmark arm: {arm}")
    enabled = arm != "off"
    writer_mode = observation_mode if arm == "on" else arm
    if arm in {"synchronous", "batched"}:
        observation_mode = arm
    run_started_utc = datetime.now(UTC).isoformat()
    ram_total, ram_available = _memory_bytes()
    disk_free = shutil.disk_usage(output_root).free
    process, port, observation_file, server_log = _start_worker(
        enabled, run_dir, observation_mode,
    )
    latencies: list[int] = []
    status_counts: dict[str, int] = {}
    status_sequence: list[int] = []
    warmup_response_bytes = 0
    response_bytes = 0
    response_hash = hashlib.sha256()
    invalid_responses = 0
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    shutdown_evidence: dict[str, Any] = {}
    try:
        for _ in range(warmup):
            status, body, _ = _request(connection)
            if status != 200:
                raise RuntimeError(f"warmup request returned HTTP {status}")
            warmup_response_bytes += len(body)
        # Warm-up is excluded from observed output and measurement.
        if observation_file is not None:
            _observation_control(connection, "reset", expected=warmup)
        cpu_before, rss_before = _process_stats(process.pid)
        started = time.perf_counter_ns()
        with _RSSSampler(process.pid, sample_interval) as sampler:
            for _ in range(requests):
                status, body, elapsed = _request(connection)
                latencies.append(elapsed)
                status_counts[str(status)] = status_counts.get(str(status), 0) + 1
                status_sequence.append(status)
                response_bytes += len(body)
                response_hash.update(body)
                if status != 200 or not body:
                    invalid_responses += 1
            elapsed_ns = time.perf_counter_ns() - started
            cpu_after, rss_after = _process_stats(process.pid)
            cpu_window_wall_ns = time.perf_counter_ns() - started
        sample_rss = list(sampler.samples)
        if rss_before is not None:
            sample_rss.append(rss_before)
        if rss_after is not None:
            sample_rss.append(rss_after)
        flush_started = time.perf_counter_ns()
        observation_stats = (
            _observation_control(connection, "flush", expected=requests)
            if observation_file is not None else {}
        )
        observation_flush_tail_ns = time.perf_counter_ns() - flush_started
        observation_flush_complete = (
            observation_file is None or _flush_counts_complete(observation_stats, requests)
        )
    except BaseException as original_error:
        connection.close()
        _stop_worker_preserving_error(process, original_error)
        raise
    else:
        connection.close()
        shutdown_evidence = _stop_worker(process, port=port)

    server_log_text = server_log.read_text(encoding="utf-8", errors="replace")
    application_shutdown_complete = "Application shutdown complete." in server_log_text
    writer_shutdown_stats = _writer_shutdown_summary(server_log_text)
    three_arm_schema = schema_version == SCHEMA_THREE_ARM

    record_bytes = (
        observation_file.stat().st_size
        if observation_file and observation_file.exists() else 0
    )
    lock_file = (
        observation_file.with_suffix(observation_file.suffix + ".lock")
        if observation_file else None
    )
    lock_bytes = lock_file.stat().st_size if lock_file and lock_file.exists() else 0
    observed_records, partial_tail_bytes = (
        _count_jsonl_records(observation_file) if observation_file is not None else (0, 0)
    )
    samples_dropped = max(0, requests - observed_records) if enabled else 0
    worker_shutdown_complete = (
        shutdown_evidence.get("graceful") is True and application_shutdown_complete
    )
    observation_shutdown_complete = observation_file is None or worker_shutdown_complete
    if observation_file is not None and observation_mode == "batched":
        observation_shutdown_complete = (
            observation_shutdown_complete
            and _writer_shutdown_counts_complete(writer_shutdown_stats, requests)
        )
    if observation_file is not None:
        observation_flush_complete = (
            _flush_counts_complete(observation_stats, requests)
            and observed_records == requests
            and partial_tail_bytes == 0
            and observation_shutdown_complete
        )
    observation_file_limit_bytes = OBSERVATION_FILE_LIMIT_BYTES
    drop_reason = _arm_drop_reason(
        enabled, requests, observed_records, record_bytes
    )
    cpu_delta = (
        max(0, cpu_after - cpu_before)
        if cpu_before is not None and cpu_after is not None else None
    )
    record = {
        "schema_version": schema_version,
        "run_id": run_id,
        "pair_block_id": block_id,
        "arm": arm,
        "arm_order": order,
        "started_at_utc": run_started_utc,
        **({
            "shutdown": {
                **shutdown_evidence,
                "application_shutdown_complete_log": application_shutdown_complete,
                "writer_stats": writer_shutdown_stats,
                "worker_shutdown_complete": worker_shutdown_complete,
                "observation_shutdown_complete": observation_shutdown_complete,
            },
        } if three_arm_schema else {}),
        "identity": identity,
        "platform": {
            "os": platform.platform(), "cpu": platform.processor() or None,
            "logical_cpus": os.cpu_count(),
            "ram_total_bytes": ram_total,
            "ram_available_before_bytes": ram_available,
            "disk_free_before_bytes": disk_free,
        },
        "runtime": {
            "python": platform.python_version(),
            "fastapi": importlib.metadata.version("fastapi"),
            "starlette": importlib.metadata.version("starlette"),
            "uvicorn": importlib.metadata.version("uvicorn"),
        },
        "input": {
            "method": "GET", "path": PATH, "warmup_requests": warmup,
            "measured_requests": requests,
            "durability": "none; read-only protocol endpoint and no database",
            "sha256": hashlib.sha256(
                f"GET {PATH} warmup={warmup} requests={requests}".encode()
            ).hexdigest(),
        },
        "instrumentation": {
            "observations_enabled": enabled, "cpu_profiler": False,
            "tracemalloc": False, "rss_sampler_interval_ms": sample_interval * 1000,
            "observation_writer_mode": writer_mode if enabled else "disabled",
        },
        "observations": {
            "latency_ns": latencies,
            "throughput_requests_per_second": requests / (elapsed_ns / 1e9),
            "elapsed_seconds": elapsed_ns / 1e9,
            "p50_ns": percentile(latencies, 50),
            "p95_ns": percentile(latencies, 95),
            "p99_ns": percentile(latencies, 99),
            "percentile_method": "nearest_rank",
            "n_observations": len(latencies),
            "n_runs": 1,
            "tail_status": "insufficient_tail_samples" if len(latencies) < 10_000 else "measured",
            "http_status_counts": status_counts,
            "http_status_sequence": status_sequence,
            "invalid_responses": invalid_responses,
            "response_body_bytes": response_bytes,
            "warmup_response_body_bytes": warmup_response_bytes,
            "response_body_sha256": response_hash.hexdigest(),
        },
        "resources": {
            "server_cpu_seconds": cpu_delta / 1e9 if cpu_delta is not None else None,
            "server_cpu_percent_of_cpu_window_wall": _cpu_percent_for_window(
                cpu_delta, cpu_window_wall_ns
            ),
            "cpu_window_wall_seconds": cpu_window_wall_ns / 1e9,
            "cpu_window": (
                "request loop through immediate post-response CPU sample; excludes flush tail"
            ),
            "peak_rss_sampled_bytes": max(sample_rss) if sample_rss else None,
            "rss_sample_count": len(sample_rss),
            "rss_sampling_window": "request loop through immediate post-response RSS sample",
            "observation_jsonl_bytes": record_bytes,
            "observation_lock_bytes": lock_bytes,
            "observation_output_bytes": record_bytes + lock_bytes,
            "observation_samples_expected": requests if enabled else 0,
            "observation_samples_written": observed_records,
            "observation_samples_dropped": samples_dropped,
            "observation_drop_counts": {
                key: value for key, value in observation_stats.items()
                if key not in {"accepted", "written", "barrier_expected", "barrier_complete"}
                and value
            },
            "observation_partial_tail_bytes": partial_tail_bytes,
            "observation_file_limit_bytes": observation_file_limit_bytes,
            "observation_drop_reason": drop_reason,
            "observation_flush_complete": observation_flush_complete,
            "observation_flush_tail_seconds": observation_flush_tail_ns / 1e9,
            **({
                "observation_samples_accepted": (
                    observation_stats.get("accepted", requests) if enabled else 0
                ),
                "observation_shutdown_complete": observation_shutdown_complete,
            } if three_arm_schema else {}),
        },
        "status": (
            "failed" if invalid_responses else (
                "incomplete"
                if (
                    samples_dropped or partial_tail_bytes or not observation_flush_complete
                    or not worker_shutdown_complete
                )
                else "completed"
            )
        ),
        "exit_code": (
            1 if (
                invalid_responses or samples_dropped or partial_tail_bytes
                or not observation_flush_complete or not worker_shutdown_complete
            ) else 0
        ),
        "failure_reason": (
            "non-200 or empty response" if invalid_responses
            else "observation samples did not flush completely"
            if samples_dropped or partial_tail_bytes or not observation_flush_complete else
            "worker shutdown did not complete gracefully"
            if not worker_shutdown_complete else None
        ),
    }
    record["server_log"] = str(server_log)
    (run_dir / "run.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def run_benchmark(
    output_dir: Path, *, requests: int = DEFAULT_REQUESTS, pairs: int = DEFAULT_PAIRS,
    warmup: int = DEFAULT_WARMUP, seed: int = 20261206,
    sample_interval_ms: int = 250, observation_mode: str = "batched",
    arms: Sequence[str] | None = None,
) -> dict[str, Any]:
    if not 1 <= requests <= MAX_REQUESTS:
        raise ValueError(f"requests must be in [1, {MAX_REQUESTS}]")
    if not 1 <= pairs <= MAX_PAIRS:
        raise ValueError(f"pairs must be in [1, {MAX_PAIRS}]")
    if warmup < 0 or warmup > 1_000:
        raise ValueError("warmup must be in [0, 1000]")
    configured_arms = tuple(arms) if arms is not None else ("off", "on")
    three_arm = arms is not None
    if three_arm and (len(configured_arms) != 3 or set(configured_arms) != {
        "off", "synchronous", "batched",
    }):
        raise ValueError("three-arm mode requires exactly off, synchronous, and batched")
    total = (requests + warmup) * pairs * len(configured_arms)
    if total > MAX_TOTAL_REQUESTS:
        raise ValueError(f"total requests including warmup exceed safety cap {MAX_TOTAL_REQUESTS}")
    if not 50 <= sample_interval_ms <= 5_000:
        raise ValueError("RSS sample interval must be in [50, 5000] ms")
    if observation_mode not in {"synchronous", "batched"}:
        raise ValueError("observation_mode must be 'synchronous' or 'batched'")
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError("output directory must be new or empty; existing data is preserved")
    identity = _require_formal_identity()
    output_dir.mkdir(parents=True, exist_ok=True)

    orders = balanced_three_arm_orders(pairs, seed) if three_arm else balanced_orders(pairs, seed)
    runs: list[dict[str, Any]] = []
    for block_index, order in enumerate(orders, start=1):
        block_id = f"pair-{block_index:02d}"
        for arm_order, arm in enumerate(order, start=1):
            run_id = f"{block_id}-{arm}-{uuid.uuid4().hex[:8]}"
            run_dir = output_dir / run_id
            run_dir.mkdir()
            try:
                run = _execute_arm(
                    arm=arm, run_id=run_id, run_dir=run_dir,
                    block_id=block_id, order=arm_order, requests=requests,
                    warmup=warmup, output_root=output_dir,
                    sample_interval=sample_interval_ms / 1000, identity=identity,
                    observation_mode=observation_mode,
                    schema_version=SCHEMA_THREE_ARM if three_arm else SCHEMA,
                )
            except Exception as exc:
                run = {
                    "schema_version": SCHEMA_THREE_ARM if three_arm else SCHEMA, "run_id": run_id,
                    "pair_block_id": block_id, "arm": arm,
                    "arm_order": arm_order, "identity": identity,
                    "input": {
                        "method": "GET", "path": PATH,
                        "warmup_requests": warmup, "measured_requests": requests,
                        "durability": "none; read-only protocol endpoint and no database",
                    },
                    "status": "failed", "exit_code": 1,
                    "failure_reason": "\n".join([
                        f"{type(exc).__name__}: {exc}",
                        *(getattr(exc, "__notes__", [])),
                    ]),
                    "server_log": str(run_dir / "server.log"),
                }
                (run_dir / "run.json").write_text(
                    json.dumps(run, indent=2) + "\n", encoding="utf-8"
                )
            runs.append(run)
    pair_validation: list[dict[str, Any]] = []
    for block_index in range(1, pairs + 1):
        block_id = f"pair-{block_index:02d}"
        block_runs = [run for run in runs if run.get("pair_block_id") == block_id]
        arm_records = {str(run.get("arm")): run for run in block_runs}
        all_arms_completed = (
            len(block_runs) == len(configured_arms)
            and all(run.get("status") == "completed" for run in block_runs)
        )
        pair_status, reason = (
            ("incomplete", "one or more arms did not complete")
            if not all_arms_completed
            else _compare_arm_group(arm_records)
            if three_arm and set(arm_records) == set(configured_arms)
            else _compare_pair(arm_records["off"], arm_records["on"])
            if not three_arm and set(arm_records) == {"on", "off"}
            else ("incomplete", "one or more arms are missing")
        )
        if pair_status == "invalid":
            for run in arm_records.values():
                run["status"] = "invalid_pair"
                run["exit_code"] = 1
                run["failure_reason"] = reason
                (output_dir / str(run["run_id"]) / "run.json").write_text(
                    json.dumps(run, indent=2) + "\n", encoding="utf-8"
                )
        pair_validation.append({
            "pair_block_id": block_id, "status": pair_status, "reason": reason,
        })
    incomplete_blocks = [
        item["pair_block_id"] for item in pair_validation if item["status"] != "valid"
    ]
    result = {
        "schema_version": SCHEMA_THREE_ARM if three_arm else SCHEMA,
        "experiment": {
            "design": (
                "same loopback endpoint, fresh worker per arm, cyclic position-balanced "
                "off/synchronous/batched blocks"
                if three_arm else
                "same loopback endpoint, paired new server process, "
                "balanced randomized AB/BA"
            ),
            "request_path": PATH, "pairs": pairs, "requests_per_arm_per_pair": requests,
            "warmup_requests_per_arm": warmup, "randomization_seed": seed,
            "observation_writer_mode": (
                "per-arm: off, synchronous, batched" if three_arm else observation_mode
            ),
            **({"arms": list(configured_arms)} if three_arm else {}),
            "pair_orders": [list(order) for order in orders],
            "limitations": [
                "loopback HTTP/1.1 sequential keep-alive; no remote network or concurrency",
                "lightweight read-only protocol route; no participant auth/observation work",
                "request percentiles are within one run; blocks are the independent paired units",
                "RSS is interval sampled and may miss peaks; unsupported platforms report null",
            ],
        },
        "identity": identity,
        "runs": runs,
        "pair_validation": pair_validation,
        "incomplete_pair_blocks": incomplete_blocks,
        "status": "completed" if not incomplete_blocks else "incomplete",
    }
    report_path = output_dir / "report.json"
    report_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    run = subparsers.add_parser("run", help="run paired or three-arm loopback HTTP measurements")
    run.add_argument("--output-dir", type=Path, required=True)
    run.add_argument("--requests", type=int, default=DEFAULT_REQUESTS)
    run.add_argument("--pairs", type=int, default=DEFAULT_PAIRS)
    run.add_argument("--warmup", type=int, default=DEFAULT_WARMUP)
    run.add_argument("--seed", type=int, default=20261206)
    run.add_argument("--rss-sample-interval-ms", type=int, default=250)
    run.add_argument(
        "--observation-mode", choices=("synchronous", "batched"),
        default="batched",
        help="writer used by the enabled arm; select synchronous to reproduce the old baseline",
    )
    run.add_argument(
        "--arms", nargs=3, choices=("off", "synchronous", "batched"),
        help="run one same-commit three-arm comparison; requires all three arms",
    )
    worker = subparsers.add_parser("worker", help=argparse.SUPPRESS)
    worker.add_argument("--port", type=int, required=True)
    worker.add_argument("--observations-file", type=Path)
    worker.add_argument("--observation-mode", choices=("synchronous", "batched"),
                        default="synchronous")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.command == "worker":
        _worker(args.port, args.observations_file, args.observation_mode)
        return 0
    try:
        result = run_benchmark(
            args.output_dir, requests=args.requests, pairs=args.pairs,
            warmup=args.warmup, seed=args.seed,
            sample_interval_ms=args.rss_sample_interval_ms,
            observation_mode=args.observation_mode,
            arms=args.arms,
        )
    except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
        print(f"marketworld-request-observations: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"status": result["status"], "runs": len(result["runs"]),
                      "report": str(args.output_dir / "report.json")}))
    return 0 if result["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
