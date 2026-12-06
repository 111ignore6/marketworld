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
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Sequence
from contextvars import copy_context
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request

from marketworld.benchmarks.resource_probe import linux_memory_bytes

SCHEMA = "marketworld-http-observation-benchmark-v2"
SCHEMA_THREE_ARM = "marketworld-http-observation-benchmark-v3"
SCHEMA_TRADING_THREE_ARM = "marketworld-http-trading-observation-benchmark-v1"
SCHEMA_SQLITE_TRANSACTION_PROFILE = "marketworld-sqlite-transaction-profile-v1"
DEFAULT_REQUESTS = 500
DEFAULT_PAIRS = 3
DEFAULT_WARMUP = 20
DEFAULT_TRADING_CYCLES = 100
DEFAULT_TRADING_WARMUP_CYCLES = 7
MAX_REQUESTS = 10_000
MAX_PAIRS = 10
MAX_TOTAL_REQUESTS = 100_000
OBSERVATION_FILE_LIMIT_BYTES = 64 * 1024 * 1024
OBSERVATION_MAX_RECORD_BYTES = 1024
PATH = "/api/v1/protocol"
TRADING_RUN_ID = "http-observation-trading"
TRADING_CYCLE_REQUESTS = 3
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


def _update_response_trace(
    digest: Any, *, ordinal: int, request_type: str, status: int, body: bytes,
) -> None:
    """Hash each response with unambiguous framing and its request position."""
    request_type_bytes = request_type.encode("utf-8")
    digest.update(ordinal.to_bytes(8, "big", signed=False))
    digest.update(len(request_type_bytes).to_bytes(2, "big", signed=False))
    digest.update(request_type_bytes)
    digest.update(status.to_bytes(4, "big", signed=False))
    digest.update(len(body).to_bytes(8, "big", signed=False))
    digest.update(body)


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
            and off_input.get("initial_database_sha256")
            == on_input.get("initial_database_sha256")
            and off_obs["http_status_sequence"] == on_obs["http_status_sequence"]
            and off_obs["response_body_sha256"] == on_obs["response_body_sha256"]
            and off_obs["response_body_bytes"] == on_obs["response_body_bytes"]
            and off_obs["response_trace_sha256"] == on_obs["response_trace_sha256"]
        )
        if "warmup" in off_obs or "warmup" in on_obs:
            same = same and off_obs.get("warmup") == on_obs.get("warmup")
        if "validation" in off or "validation" in on:
            left, right = off["validation"], on["validation"]
            if not isinstance(left, dict) or not isinstance(right, dict):
                return "incomplete", "recovery validation summary is missing"
            same = same and left == right
            same = same and off_input.get("durability") == on_input.get("durability")
    except (KeyError, TypeError):
        return "incomplete", "paired response or recovery evidence is missing"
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


def _transaction_profile_identity() -> dict[str, Any]:
    identity = _require_formal_identity()
    fingerprint = identity["dependency_fingerprint"]
    return {
        "commit_sha": identity["commit_sha"],
        "branch": identity["branch"],
        "worktree_clean": identity["worktree_clean"],
        "python_version": identity["python_version"],
        "dependency_fingerprint_sha256": fingerprint["sha256"],
    }


def _memory_bytes() -> tuple[int | None, int | None]:
    if sys.platform.startswith("linux"):
        return linux_memory_bytes()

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


class _WorkspaceSampler:
    """Sample byte totals under benchmark-owned directories only."""

    def __init__(self, roots: Sequence[Path], interval: float) -> None:
        self.roots = tuple(root.resolve() for root in roots)
        self.interval = interval
        self.samples: list[int] = []
        self.errors = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._sample, daemon=True)

    def _measure(self) -> None:
        total = 0
        try:
            for root in self.roots:
                if not root.exists():
                    continue
                if root.is_file():
                    total += root.stat().st_size
                    continue
                for directory, subdirectories, filenames in os.walk(
                    root, followlinks=False,
                ):
                    subdirectories[:] = [
                        name for name in subdirectories
                        if not (Path(directory) / name).is_symlink()
                    ]
                    for filename in filenames:
                        path = Path(directory) / filename
                        if not path.is_symlink():
                            try:
                                total += path.stat().st_size
                            except FileNotFoundError:
                                continue
            self.samples.append(total)
        except OSError:
            self.errors += 1

    def _sample(self) -> None:
        while not self._stop.is_set():
            self._measure()
            self._stop.wait(self.interval)

    def __enter__(self) -> _WorkspaceSampler:
        self._measure()
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join(timeout=max(1.0, self.interval * 2))
        self._measure()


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


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _trading_request_plan(
    phase: str, index: int,
) -> list[tuple[str, str, str, bytes | None, dict[str, str]]]:
    order_id = f"mw-{phase}-{index:06d}"
    run_path = f"/api/v1/runs/{TRADING_RUN_ID}"
    submit_body = json.dumps({
        "order_id": order_id, "instrument_id": "ACME", "side": "buy",
        "price_ticks": 99, "quantity": 1,
    }, separators=(",", ":"), sort_keys=True).encode()
    return [
        ("observation", "GET", f"{run_path}/observation", None, {}),
        (
            "submit_order", "POST", f"{run_path}/orders", submit_body,
            {"Idempotency-Key": f"submit-{phase}-{index:06d}",
             "Content-Type": "application/json"},
        ),
        (
            "cancel_order", "POST", f"{run_path}/orders/{order_id}/cancel", b"{}",
            {"Idempotency-Key": f"cancel-{phase}-{index:06d}",
             "Content-Type": "application/json"},
        ),
    ]


def _trading_input_sha256(cycles: int, warmup_cycles: int) -> str:
    """Hash the exact noncredential fields used by the synthetic request plan."""
    digest = hashlib.sha256(b"marketworld-http-trading-trace-v1\0")
    digest.update(f"warmup={warmup_cycles};cycles={cycles};".encode("ascii"))
    for phase, count in (("warmup", warmup_cycles), ("measure", cycles)):
        for index in range(count):
            for _, method, path, body, headers in _trading_request_plan(phase, index):
                descriptor = json.dumps(
                    [method, path, body.hex() if body is not None else None,
                     sorted(headers.items())],
                    ensure_ascii=True, separators=(",", ":"),
                ).encode()
                digest.update(len(descriptor).to_bytes(4, "big"))
                digest.update(descriptor)
    return digest.hexdigest()


def _initialize_trading_fixture(path: Path) -> dict[str, Any]:
    """Create one sealed V10 run; return credentials only to the runner's memory."""
    from marketworld.storage.v10_init import InitManifest, initialize_v10

    tokens = {"buyer": secrets.token_urlsafe(32)}
    manifest = InitManifest.model_validate({
        "run_id": TRADING_RUN_ID,
        "seed": 20261206,
        "duration_ticks": 10,
        "instruments": [{
            "instrument_id": "ACME", "name": "Synthetic benchmark instrument",
            "initial_price_ticks": 100,
        }],
        "participants": [
            {
                "participant_id": "buyer", "cash_minor": 100_000_000,
                "scopes": ["observation:read", "market:trade"],
            },
        ],
    })
    initialized = initialize_v10(path, manifest, codec="deflate", participant_tokens=tokens)
    if initialized.get("verified") is not True or initialized.get("version") != 10:
        raise RuntimeError("synthetic V10 fixture failed genesis verification")
    base_head_sequence = initialized.get("head_sequence")
    if type(base_head_sequence) is not int:
        raise RuntimeError("synthetic V10 fixture omitted its genesis timeline head")
    return {
        "tokens": tokens,
        "base_head_sequence": base_head_sequence,
        "initial_database_sha256": _file_sha256(path),
        "initial_database_bytes": path.stat().st_size,
        "run_id": TRADING_RUN_ID,
        "buyer_cash_minor": 100_000_000,
    }


def _worker(
    port: int, observation_file: Path | None, observation_mode: str,
    database_path: Path | None = None, stage_profile_output: Path | None = None,
) -> None:
    if stage_profile_output is None:
        _worker_server(port, observation_file, observation_mode, database_path, None, None)
        return

    from marketworld.storage.stage_profile import StageProfiler

    profiler = StageProfiler(stage_profile_output.parent)
    collection_status = "worker_failed"
    try:
        with profiler:
            # The action writer is a dedicated thread. Capture explicitly in
            # the worker subprocess and give its one thread its own Context.
            admission_context = copy_context()
            _worker_server(
                port, observation_file, observation_mode, database_path,
                admission_context, profiler,
            )
        collection_status = "complete"
    finally:
        payload = _safe_transaction_profile_payload(profiler.report())
        payload["collection_status"] = collection_status
        stage_profile_output.write_text(
            json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )


def _safe_transaction_profile_payload(
    report: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Return only fixed stage names and non-sensitive numeric aggregates."""
    allowed = {
        "sqlite_store_lock_wait", "sqlite_begin_immediate",
        "sqlite_transaction_body", "sqlite_commit_sync",
    }
    fields = ("calls", "wall_seconds", "cpu_seconds", "input_bytes", "output_bytes")
    return {
        "schema_version": SCHEMA_SQLITE_TRANSACTION_PROFILE,
        "byte_semantics": (
            "sqlite_commit_sync input/output bytes are logical payload counters, "
            "not physical SQLite, WAL, or device writes"
        ),
        "stages": {
            name: {field: values[field] for field in fields}
            for name, values in report.items() if name in allowed
        },
    }


def _worker_server(
    port: int, observation_file: Path | None, observation_mode: str,
    database_path: Path | None,
    admission_context: Any | None,
    stage_profiler: Any | None,
) -> None:
    import asyncio

    import uvicorn

    from marketworld.api.app import create_app
    observation_logger = logging.getLogger("marketworld.api.observations")
    observation_logger.setLevel(logging.INFO)
    observation_logger.addHandler(logging.StreamHandler(sys.stdout))
    observation_logger.propagate = False

    if database_path is None:
        from marketworld.participants.service import RunManager

        app = create_app(
            RunManager(), request_observations_path=observation_file,
            request_observations_mode=observation_mode,
        )
    else:
        app = create_app(
            v10_path=database_path, action_group_size=1, action_wait_seconds=0,
            request_observations_path=observation_file,
            request_observations_mode=observation_mode,
            admission_context=admission_context,
        )
    @app.get("/__benchmark/metadata", include_in_schema=False)
    async def benchmark_metadata(request: Request) -> dict[str, object]:
        request.scope["marketworld_observation_exclude"] = True
        store = getattr(app.state.run_manager, "_store", None)
        if store is None:
            raise HTTPException(status_code=404)
        db = store._connection
        return {
            "journal_mode": str(db.execute("PRAGMA journal_mode").fetchone()[0]),
            "synchronous": int(db.execute("PRAGMA synchronous").fetchone()[0]),
        }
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

    if stage_profiler is not None:
        @app.post("/__benchmark/transaction-profile/reset", include_in_schema=False)
        async def reset_transaction_profile(request: Request) -> dict[str, int]:
            request.scope["marketworld_observation_exclude"] = True
            try:
                stage_profiler.reset()
            except RuntimeError as exc:
                raise HTTPException(status_code=409, detail="profile stage is active") from exc
            return {"reset": 1}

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
    database_path: Path | None = None,
    stage_profile_output: Path | None = None,
) -> tuple[subprocess.Popen[bytes], int, Path | None, Path]:
    port = _free_loopback_port()
    observations = output_dir / "requests.jsonl" if enabled else None
    command = [sys.executable, "-m", "marketworld.benchmarks.request_observations", "worker",
               "--port", str(port), "--observation-mode", observation_mode]
    if database_path is not None:
        command.extend(["--database", str(database_path)])
    if observations is not None:
        command.extend(["--observations-file", str(observations)])
    if stage_profile_output is not None:
        command.extend(["--stage-profile-output", str(stage_profile_output)])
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


def _reset_transaction_profile(connection: http.client.HTTPConnection) -> None:
    connection.request("POST", "/__benchmark/transaction-profile/reset")
    response = connection.getresponse()
    body = response.read()
    if response.status != 200 or json.loads(body) != {"reset": 1}:
        raise RuntimeError("transaction profile did not reset at warmup boundary")


def _request(connection: http.client.HTTPConnection) -> tuple[int, bytes, int]:
    started = time.perf_counter_ns()
    connection.request("GET", PATH)
    response = connection.getresponse()
    body = response.read()
    elapsed = time.perf_counter_ns() - started
    return response.status, body, elapsed


def _http_request(
    connection: http.client.HTTPConnection, method: str, path: str,
    *, body: bytes | None = None, headers: dict[str, str] | None = None,
) -> tuple[int, bytes, int]:
    started = time.perf_counter_ns()
    connection.request(method, path, body=body, headers=headers or {})
    response = connection.getresponse()
    response_body = response.read()
    elapsed = time.perf_counter_ns() - started
    return response.status, response_body, elapsed


def _trading_cycle(
    connection: http.client.HTTPConnection, tokens: dict[str, str],
    phase: str, index: int,
) -> list[tuple[str, int, bytes, int]]:
    results: list[tuple[str, int, bytes, int]] = []
    order_id = f"mw-{phase}-{index:06d}"
    for request_type, method, path, body_request, headers in _trading_request_plan(
        phase, index,
    ):
        status, body, elapsed = _http_request(
            connection, method, path, body=body_request,
            headers={**headers, "Authorization": f"Bearer {tokens['buyer']}"},
        )
        if status == 200 and request_type == "submit_order":
            receipt = json.loads(body)
            if receipt.get("accepted") is not True or receipt.get("trades") != []:
                raise RuntimeError("synthetic submit response violated expected outcome")
        if status == 200 and request_type == "cancel_order":
            receipt = json.loads(body)
            if (
                receipt.get("accepted") is not True
                or receipt.get("cancelled_order_id") != order_id
            ):
                raise RuntimeError("synthetic cancel response violated expected outcome")
        results.append((request_type, status, body, elapsed))
    return results


def _verify_trading_database(
    database_path: Path, *, cycles: int, warmup_cycles: int,
    fixture: dict[str, Any],
) -> dict[str, Any]:
    """Recover in a fresh manager and publish only aggregate state digests."""
    from marketworld.api.v10_gateway import open_v10_gateway
    from marketworld.benchmarks.checkpoints import _state_fingerprint
    from marketworld.storage.hybrid_recovery import recover_hybrid

    run_id = str(fixture["run_id"])
    recovery = recover_hybrid(database_path)
    recovered = recovery.get("runs", {}).get(run_id)
    if recovery.get("verified") is not True or not isinstance(recovered, dict):
        raise RuntimeError("independent V10 recovery failed")

    action_count = 2 * (cycles + warmup_cycles)
    expected_head = int(fixture["base_head_sequence"]) + action_count
    if (
        recovered.get("head_sequence") != expected_head
        or recovered.get("market_revision") != action_count
        or recovered.get("status") != "running"
    ):
        raise RuntimeError("recovered V10 state differs from expected action trace")

    ledger_state: dict[str, object]
    active_orders = 0
    with open_v10_gateway(database_path, group_size=1, wait_seconds=0) as gateway:
        run = gateway._manager.get_run(run_id)
        store = gateway._store
        if not store.verify_hash_chain(run_id):
            raise RuntimeError("reopened V10 hash chain failed verification")
        durability = {
            "journal_mode": str(
                store._connection.execute("PRAGMA journal_mode").fetchone()[0]
            ),
            "synchronous": int(
                store._connection.execute("PRAGMA synchronous").fetchone()[0]
            ),
        }
        if durability != {"journal_mode": "delete", "synchronous": 2}:
            raise RuntimeError("V10 service durability differs from DELETE/FULL")
        if _state_fingerprint(run.export_state(include_journal=False)) != (
            recovered.get("state_fingerprint")
        ):
            raise RuntimeError("independent state fingerprints differ")
        ledger_state = run.export_state(include_journal=True)
        account = run.account("buyer")
        if (
            account.cash_minor != int(fixture["buyer_cash_minor"])
            or account.reserved_cash_minor != 0
            or any(account.positions.values())
            or any(account.reserved_positions.values())
        ):
            raise RuntimeError("recovered participant ledger invariant failed")
        active_orders = sum(
            run.own_order("buyer", f"mw-{phase}-{index:06d}") is not None
            for phase, count in (("warmup", warmup_cycles), ("measure", cycles))
            for index in range(count)
        )
        if active_orders:
            raise RuntimeError("recovered V10 state contains active benchmark orders")
        head_hash = bytes(store._connection.execute(
            "SELECT head_hash FROM runs WHERE run_id=?", (run_id,),
        ).fetchone()[0])

    trade_count = _count_v10_trades_read_only(database_path, run_id)
    if trade_count:
        raise RuntimeError("non-crossing synthetic workload unexpectedly produced trades")
    return {
        "independent_recovery": True,
        "hash_chain_verified": True,
        "state_fingerprint": str(recovered["state_fingerprint"]),
        "ledger_fingerprint": _state_fingerprint(ledger_state),
        "head_sequence": int(recovered["head_sequence"]),
        "market_revision": int(recovered["market_revision"]),
        "evidence_head_sha256": hashlib.sha256(head_hash).hexdigest(),
        "durability": durability,
        "trade_count": trade_count,
        "active_benchmark_orders": active_orders,
        "buyer_cash_minor_matches_fixture": True,
        "buyer_reservations_zero": True,
        "buyer_positions_zero": True,
    }


def _file_family_bytes(database_path: Path) -> int:
    return sum(
        path.stat().st_size
        for path in (
            database_path,
            *(database_path.with_name(database_path.name + suffix)
              for suffix in ("-wal", "-shm", "-journal", ".writer-lock")),
        )
        if path.exists() and path.is_file()
    )


def _count_v10_trades_read_only(database_path: Path, run_id: str) -> int:
    database_uri = database_path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(database_uri, uri=True)
    try:
        return int(connection.execute(
            "SELECT count(*) FROM action_trades WHERE run_id=?", (run_id,),
        ).fetchone()[0])
    finally:
        connection.close()


def _worker_durability(connection: http.client.HTTPConnection) -> dict[str, Any]:
    connection.request("GET", "/__benchmark/metadata")
    response = connection.getresponse()
    body = response.read()
    if response.status != 200:
        raise RuntimeError("benchmark could not read live V10 durability settings")
    value = json.loads(body)
    if (
        not isinstance(value, dict) or value.get("journal_mode") != "delete"
        or value.get("synchronous") != 2
    ):
        raise RuntimeError("live V10 durability is not DELETE/FULL")
    return {"journal_mode": "delete", "synchronous": 2}


def _execute_trading_arm(
    *, arm: str, run_id: str, run_dir: Path, block_id: str, order: int,
    cycles: int, warmup_cycles: int, database_path: Path,
    fixture: dict[str, Any], output_root: Path, sample_interval: float,
    identity: dict[str, Any], transaction_profile_enabled: bool | None = None,
) -> dict[str, Any]:
    if arm not in {"off", "synchronous", "batched"}:
        raise ValueError("trading workload requires one of the three fixed arms")
    enabled = arm != "off"
    run_started_utc = datetime.now(UTC).isoformat()
    ram_total, ram_available = _memory_bytes()
    disk_free = shutil.disk_usage(output_root).free
    initial_family_bytes = _file_family_bytes(database_path)
    transaction_profile_path = (
        run_dir / "transaction-profile.json" if transaction_profile_enabled else None
    )
    process, port, observation_file, server_log = _start_worker(
        enabled, run_dir, arm if enabled else "batched", database_path,
        transaction_profile_path,
    )
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    measured_requests = cycles * TRADING_CYCLE_REQUESTS
    warmup_requests = warmup_cycles * TRADING_CYCLE_REQUESTS
    latency_by_type: dict[str, list[int]] = {
        "observation": [], "submit_order": [], "cancel_order": [],
    }
    status_counts: dict[str, int] = {}
    status_sequence: list[int] = []
    response_hash = hashlib.sha256()
    response_trace_hash = hashlib.sha256()
    warmup_status_sequence: list[int] = []
    warmup_response_hash = hashlib.sha256()
    warmup_trace_hash = hashlib.sha256()
    response_bytes = 0
    warmup_response_bytes = 0
    invalid_responses = 0
    cpu_before: int | None = None
    cpu_after: int | None = None
    cpu_window_wall_ns = 0
    elapsed_ns = 0
    sample_rss: list[int] = []
    observation_stats: dict[str, int] = {}
    flush_tail_ns = 0
    shutdown_evidence: dict[str, Any] = {}
    try:
        for index in range(warmup_cycles):
            for request_type, status, body, _ in _trading_cycle(
                connection, fixture["tokens"], "warmup", index,
            ):
                if status != 200 or not body:
                    raise RuntimeError("synthetic trading warmup request failed")
                warmup_response_bytes += len(body)
                warmup_status_sequence.append(status)
                warmup_response_hash.update(body)
                _update_response_trace(
                    warmup_trace_hash, ordinal=len(warmup_status_sequence) - 1,
                    request_type=request_type, status=status, body=body,
                )
        if transaction_profile_enabled:
            _reset_transaction_profile(connection)
        if observation_file is not None:
            _observation_control(connection, "reset", expected=warmup_requests)
        durability = _worker_durability(connection)
        cpu_before, rss_before = _process_stats(process.pid)
        started = time.perf_counter_ns()
        with _RSSSampler(process.pid, sample_interval) as sampler:
            for index in range(cycles):
                for request_type, status, body, elapsed in _trading_cycle(
                    connection, fixture["tokens"], "measure", index,
                ):
                    latency_by_type[request_type].append(elapsed)
                    status_counts[str(status)] = status_counts.get(str(status), 0) + 1
                    status_sequence.append(status)
                    response_bytes += len(body)
                    response_hash.update(body)
                    _update_response_trace(
                        response_trace_hash, ordinal=len(status_sequence) - 1,
                        request_type=request_type, status=status, body=body,
                    )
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
            _observation_control(connection, "flush", expected=measured_requests)
            if observation_file is not None else {}
        )
        flush_tail_ns = time.perf_counter_ns() - flush_started
    except BaseException as original_error:
        connection.close()
        _stop_worker_preserving_error(process, original_error)
        raise
    else:
        connection.close()
        shutdown_evidence = _stop_worker(process, port=port)

    transaction_profile: dict[str, Any] | None = None
    if transaction_profile_enabled:
        if transaction_profile_path is None or not transaction_profile_path.is_file():
            raise RuntimeError("profiled worker did not write its transaction profile")
        transaction_profile = json.loads(
            transaction_profile_path.read_text(encoding="utf-8")
        )
        if (
            not isinstance(transaction_profile, dict)
            or transaction_profile.get("schema_version") != SCHEMA_SQLITE_TRANSACTION_PROFILE
            or transaction_profile.get("collection_status") != "complete"
        ):
            raise RuntimeError("profiled worker report is missing or incomplete")

    server_log_text = server_log.read_text(encoding="utf-8", errors="replace")
    application_shutdown_complete = "Application shutdown complete." in server_log_text
    writer_shutdown_stats = _writer_shutdown_summary(server_log_text)
    worker_shutdown_complete = (
        shutdown_evidence.get("graceful") is True and application_shutdown_complete
    )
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
    samples_dropped = max(0, measured_requests - observed_records) if enabled else 0
    observation_shutdown_complete = observation_file is None or worker_shutdown_complete
    if observation_file is not None and arm == "batched":
        observation_shutdown_complete = (
            observation_shutdown_complete
            and _writer_shutdown_counts_complete(writer_shutdown_stats, measured_requests)
        )
    flush_complete = observation_file is None or (
        _flush_counts_complete(observation_stats, measured_requests)
        and observed_records == measured_requests
        and partial_tail_bytes == 0
        and observation_shutdown_complete
    )
    drop_reason = _arm_drop_reason(enabled, measured_requests, observed_records, record_bytes)
    validation = _verify_trading_database(
        database_path, cycles=cycles, warmup_cycles=warmup_cycles, fixture=fixture,
    )
    cpu_delta = (
        max(0, cpu_after - cpu_before)
        if cpu_before is not None and cpu_after is not None else None
    )
    latency_summaries = {
        request_type: {
            "n_observations": len(samples),
            "latency_ns": samples,
            "p50_ns": percentile(samples, 50),
            "p95_ns": percentile(samples, 95),
            "p99_ns": percentile(samples, 99),
            "tail_status": "insufficient_tail_samples"
            if len(samples) < 10_000 else "measured",
        }
        for request_type, samples in latency_by_type.items()
    }
    database_after_bytes = _file_family_bytes(database_path)
    complete = (
        invalid_responses == 0 and not samples_dropped and partial_tail_bytes == 0
        and flush_complete and worker_shutdown_complete
    )
    record = {
        "schema_version": (
            SCHEMA_SQLITE_TRANSACTION_PROFILE
            if transaction_profile_enabled is not None else SCHEMA_TRADING_THREE_ARM
        ),
        "run_id": run_id,
        "pair_block_id": block_id,
        "arm": (
            "profile-on" if transaction_profile_enabled else "profile-off"
        ) if transaction_profile_enabled is not None else arm,
        "arm_order": order,
        "started_at_utc": run_started_utc,
        "identity": identity,
        "platform": {
            "os": platform.platform(), "cpu": platform.processor() or None,
            "logical_cpus": os.cpu_count(), "ram_total_bytes": ram_total,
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
            "workload": "authenticated V10 observation/order/cancel loopback trace",
            "warmup_cycles": warmup_cycles,
            "measured_cycles": cycles,
            "warmup_requests": warmup_requests,
            "measured_requests": measured_requests,
            "durability": durability,
            "initial_database_sha256": fixture["initial_database_sha256"],
            "initial_database_bytes": fixture["initial_database_bytes"],
            "sha256": _trading_input_sha256(cycles, warmup_cycles),
        },
        "instrumentation": {
            "observations_enabled": enabled,
            "observation_writer_mode": arm if enabled else "disabled",
            "cpu_profiler": False, "tracemalloc": False,
            "rss_sampler_interval_ms": sample_interval * 1000,
            **({
                "sqlite_transaction_stage_profile": {
                    "enabled": bool(transaction_profile_enabled),
                    "metrics_reset_after_warmup": bool(transaction_profile_enabled),
                    "stage_rss_workspace_reported": False,
                    "stages": (
                        transaction_profile.get("stages", {})
                        if transaction_profile is not None else None
                    ),
                },
            } if transaction_profile_enabled is not None else {}),
        },
        "observations": {
            "latency_ns_by_type": latency_summaries,
            "throughput_requests_per_second": measured_requests / (elapsed_ns / 1e9),
            "elapsed_seconds": elapsed_ns / 1e9,
            "percentile_method": "nearest_rank",
            "n_observations": measured_requests,
            "n_runs": 1,
            "http_status_counts": status_counts,
            "http_status_sequence": status_sequence,
            "invalid_responses": invalid_responses,
            "response_body_bytes": response_bytes,
            "warmup_response_body_bytes": warmup_response_bytes,
            "warmup": {
                "n_observations": len(warmup_status_sequence),
                "http_status_sequence": warmup_status_sequence,
                "response_body_bytes": warmup_response_bytes,
                "response_body_sha256": warmup_response_hash.hexdigest(),
                "response_trace_sha256": warmup_trace_hash.hexdigest(),
            },
            "response_body_sha256": response_hash.hexdigest(),
            "response_trace_sha256": response_trace_hash.hexdigest(),
        },
        "validation": validation,
        "shutdown": {
            **shutdown_evidence,
            "application_shutdown_complete_log": application_shutdown_complete,
            "writer_stats": writer_shutdown_stats,
            "worker_shutdown_complete": worker_shutdown_complete,
            "observation_shutdown_complete": observation_shutdown_complete,
        },
        "resources": {
            "server_cpu_seconds": cpu_delta / 1e9 if cpu_delta is not None else None,
            "server_cpu_percent_of_cpu_window_wall": _cpu_percent_for_window(
                cpu_delta, cpu_window_wall_ns,
            ),
            "cpu_window_wall_seconds": cpu_window_wall_ns / 1e9,
            "peak_rss_sampled_bytes": max(sample_rss) if sample_rss else None,
            "rss_sample_count": len(sample_rss),
            "observation_jsonl_bytes": record_bytes,
            "observation_lock_bytes": lock_bytes,
            "observation_output_bytes": record_bytes + lock_bytes,
            "observation_samples_expected": measured_requests if enabled else 0,
            "observation_samples_written": observed_records,
            "observation_samples_dropped": samples_dropped,
            "observation_drop_counts": {
                key: value for key, value in observation_stats.items()
                if key not in {"accepted", "written", "barrier_expected", "barrier_complete"}
                and value
            },
            "observation_partial_tail_bytes": partial_tail_bytes,
            "observation_file_limit_bytes": OBSERVATION_FILE_LIMIT_BYTES,
            "observation_drop_reason": drop_reason,
            "observation_flush_complete": flush_complete,
            "observation_flush_tail_seconds": flush_tail_ns / 1e9,
            "observation_samples_accepted": observation_stats.get(
                "accepted", measured_requests if enabled else 0,
            ),
            "database_file_family_before_bytes": initial_family_bytes,
            "database_file_family_after_bytes": database_after_bytes,
        },
        "status": "completed" if complete else "incomplete",
        "exit_code": 0 if complete else 1,
        "failure_reason": None if complete else (
            "measurement, observation, shutdown, or recovery gate failed"
        ),
    }
    record["server_log"] = (
        None if transaction_profile_enabled is not None else str(server_log)
    )
    (run_dir / "run.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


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
    warmup_status_sequence: list[int] = []
    warmup_response_hash = hashlib.sha256()
    warmup_trace_hash = hashlib.sha256()
    response_bytes = 0
    response_hash = hashlib.sha256()
    response_trace_hash = hashlib.sha256()
    invalid_responses = 0
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    shutdown_evidence: dict[str, Any] = {}
    try:
        for index in range(warmup):
            status, body, _ = _request(connection)
            if status != 200:
                raise RuntimeError(f"warmup request returned HTTP {status}")
            warmup_response_bytes += len(body)
            warmup_status_sequence.append(status)
            warmup_response_hash.update(body)
            _update_response_trace(
                warmup_trace_hash, ordinal=index, request_type=PATH,
                status=status, body=body,
            )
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
                _update_response_trace(
                    response_trace_hash, ordinal=len(status_sequence) - 1,
                    request_type=PATH, status=status, body=body,
                )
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
            "warmup": {
                "n_observations": len(warmup_status_sequence),
                "http_status_sequence": warmup_status_sequence,
                "response_body_bytes": warmup_response_bytes,
                "response_body_sha256": warmup_response_hash.hexdigest(),
                "response_trace_sha256": warmup_trace_hash.hexdigest(),
            },
            "response_body_sha256": response_hash.hexdigest(),
            "response_trace_sha256": response_trace_hash.hexdigest(),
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
    arms: Sequence[str] | None = None, workload: str = "protocol",
    trading_cycles: int = DEFAULT_TRADING_CYCLES,
    trading_warmup_cycles: int = DEFAULT_TRADING_WARMUP_CYCLES,
) -> dict[str, Any]:
    if workload not in {"protocol", "trading"}:
        raise ValueError("workload must be protocol or trading")
    if not 1 <= pairs <= MAX_PAIRS:
        raise ValueError(f"pairs must be in [1, {MAX_PAIRS}]")
    configured_arms = tuple(arms) if arms is not None else ("off", "on")
    three_arm = arms is not None
    if three_arm and (len(configured_arms) != 3 or set(configured_arms) != {
        "off", "synchronous", "batched",
    }):
        raise ValueError("three-arm mode requires exactly off, synchronous, and batched")
    if workload == "trading":
        if not three_arm:
            raise ValueError("trading workload requires off, synchronous, and batched arms")
        if requests != DEFAULT_REQUESTS or warmup != DEFAULT_WARMUP:
            raise ValueError("use trading_cycles and trading_warmup_cycles for trading workload")
        if not 1 <= trading_cycles <= MAX_REQUESTS // TRADING_CYCLE_REQUESTS:
            raise ValueError("trading_cycles exceeds the per-arm HTTP request limit")
        if not 0 <= trading_warmup_cycles <= 1_000:
            raise ValueError("trading_warmup_cycles must be in [0, 1000]")
        measured_per_arm = trading_cycles * TRADING_CYCLE_REQUESTS
        warmup_per_arm = trading_warmup_cycles * TRADING_CYCLE_REQUESTS
    else:
        if not 1 <= requests <= MAX_REQUESTS:
            raise ValueError(f"requests must be in [1, {MAX_REQUESTS}]")
        if not 0 <= warmup <= 1_000:
            raise ValueError("warmup must be in [0, 1000]")
        measured_per_arm, warmup_per_arm = requests, warmup
    total = (measured_per_arm + warmup_per_arm) * pairs * len(configured_arms)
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
    workspace_sampler: _WorkspaceSampler
    fixture: dict[str, Any] | None = None
    with tempfile.TemporaryDirectory(prefix="marketworld-http-observations-") as scratch_name:
        scratch = Path(scratch_name)
        workspace_sampler = _WorkspaceSampler(
            (output_dir, scratch), sample_interval_ms / 1000,
        )
        with workspace_sampler:
            if workload == "trading":
                fixture = _initialize_trading_fixture(scratch / "initial-v10.sqlite3")
            for block_index, arm_order_tuple in enumerate(orders, start=1):
                block_id = f"pair-{block_index:02d}"
                for arm_order, arm in enumerate(arm_order_tuple, start=1):
                    run_id = f"{block_id}-{arm}-{uuid.uuid4().hex[:8]}"
                    run_dir = output_dir / run_id
                    run_dir.mkdir()
                    database_path: Path | None = None
                    try:
                        if workload == "trading":
                            assert fixture is not None
                            database_path = scratch / f"{run_id}.sqlite3"
                            shutil.copyfile(scratch / "initial-v10.sqlite3", database_path)
                            if _file_sha256(database_path) != fixture["initial_database_sha256"]:
                                raise RuntimeError("copied V10 fixtures differ")
                            run = _execute_trading_arm(
                                arm=arm, run_id=run_id, run_dir=run_dir,
                                block_id=block_id, order=arm_order,
                                cycles=trading_cycles,
                                warmup_cycles=trading_warmup_cycles,
                                database_path=database_path, fixture=fixture,
                                output_root=output_dir,
                                sample_interval=sample_interval_ms / 1000,
                                identity=identity,
                            )
                        else:
                            run = _execute_arm(
                                arm=arm, run_id=run_id, run_dir=run_dir,
                                block_id=block_id, order=arm_order, requests=requests,
                                warmup=warmup, output_root=output_dir,
                                sample_interval=sample_interval_ms / 1000, identity=identity,
                                observation_mode=observation_mode,
                                schema_version=SCHEMA_THREE_ARM if three_arm else SCHEMA,
                            )
                    except Exception as exc:
                        schema_version = (
                            SCHEMA_TRADING_THREE_ARM if workload == "trading"
                            else SCHEMA_THREE_ARM if three_arm else SCHEMA
                        )
                        run = {
                            "schema_version": schema_version, "run_id": run_id,
                            "pair_block_id": block_id, "arm": arm,
                            "arm_order": arm_order, "identity": identity,
                            "input": {
                                "workload": workload,
                                "measured_requests": measured_per_arm,
                                "warmup_requests": warmup_per_arm,
                                "sha256": _trading_input_sha256(
                                    trading_cycles, trading_warmup_cycles,
                                ) if workload == "trading" else hashlib.sha256(
                                    f"GET {PATH} warmup={warmup} requests={requests}".encode()
                                ).hexdigest(),
                            },
                            "status": "failed", "exit_code": 1,
                            "failure_reason": f"benchmark arm failed ({type(exc).__name__})",
                            "server_log": str(run_dir / "server.log"),
                        }
                        (run_dir / "run.json").write_text(
                            json.dumps(run, indent=2) + "\n", encoding="utf-8"
                        )
                    finally:
                        if database_path is not None:
                            for path in (
                                database_path,
                                *(database_path.with_name(database_path.name + suffix)
                                  for suffix in ("-wal", "-shm", "-journal", ".writer-lock")),
                            ):
                                path.unlink(missing_ok=True)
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
    workspace_peak = max(workspace_sampler.samples, default=None)
    workspace_limit = 1_000_000_000
    rss_limit = 1_000_000_000
    workspace_pass = (
        workspace_peak is not None and workspace_peak <= workspace_limit
        and workspace_sampler.errors == 0
    )
    observation_capacity_pass = all(
        run.get("status") == "completed"
        and int(run.get("resources", {}).get("observation_output_bytes", 0))
        <= OBSERVATION_FILE_LIMIT_BYTES
        for run in runs
    )
    observation_drop_pass = all(
        run.get("status") == "completed"
        and (
            int(run.get("resources", {}).get("observation_samples_dropped", 0)) == 0
            and int(run.get("resources", {}).get("observation_partial_tail_bytes", 0)) == 0
            and run.get("resources", {}).get("observation_flush_complete", True) is True
        )
        for run in runs
    )
    recovery_pass = workload != "trading" or all(
        run.get("status") == "completed"
        and (
            run.get("validation", {}).get("independent_recovery") is True
            and run.get("validation", {}).get("hash_chain_verified") is True
        )
        for run in runs
    )
    shutdown_pass = all(
        run.get("status") == "completed"
        and run.get("shutdown", {}).get("worker_shutdown_complete", True) is True
        for run in runs
    )
    rss_values = [
        run.get("resources", {}).get("peak_rss_sampled_bytes") for run in runs
    ]
    rss_pass = bool(rss_values) and all(
        isinstance(value, int) and value <= rss_limit for value in rss_values
    )
    database_family_values = [
        run.get("resources", {}).get("database_file_family_after_bytes")
        for run in runs if workload == "trading"
    ]
    database_family_limit = 1_000_000_000
    database_family_pass = workload != "trading" or (
        bool(database_family_values) and all(
            isinstance(value, int) and value <= database_family_limit
            for value in database_family_values
        )
    )
    resource_gates = {
        "workspace": {
            "peak_sampled_bytes": workspace_peak,
            "sample_count": len(workspace_sampler.samples),
            "sample_interval_ms": sample_interval_ms,
            "scope": "benchmark output and private fixture directories only",
            "limit_bytes": workspace_limit,
            "sampling_errors": workspace_sampler.errors,
            "status": "pass" if workspace_pass else "fail_closed",
        },
        "observation_file_capacity": {
            "per_file_limit_bytes": OBSERVATION_FILE_LIMIT_BYTES,
            "status": "pass" if observation_capacity_pass else "fail",
        },
        "observation_flush_and_drop": {
            "status": "pass" if observation_drop_pass else "fail",
        },
        "independent_recovery": {
            "status": "pass" if recovery_pass else "fail",
        },
        "graceful_shutdown": {
            "status": "pass" if shutdown_pass else "fail",
        },
        "sampled_server_rss": {
            "limit_bytes": rss_limit,
            "observations": rss_values,
            "status": "pass" if rss_pass else "fail_closed",
        },
        "database_file_family": {
            "limit_bytes": database_family_limit,
            "observations": database_family_values,
            "status": "pass" if database_family_pass else "fail_closed",
        },
    }
    benchmark_complete = (
        not incomplete_blocks and workspace_pass and observation_capacity_pass
        and observation_drop_pass and recovery_pass and shutdown_pass and rss_pass
        and database_family_pass
    )
    result_schema = (
        SCHEMA_TRADING_THREE_ARM if workload == "trading"
        else SCHEMA_THREE_ARM if three_arm else SCHEMA
    )
    result = {
        "schema_version": result_schema,
        "experiment": {
            "workload": workload,
            "design": "same initial sealed V10 SQLite file and authenticated request trace; "
            "fresh Uvicorn worker per arm; cyclic position-balanced three-arm blocks"
            if workload == "trading" else (
                "same loopback endpoint, fresh worker per arm, cyclic position-balanced "
                "off/synchronous/batched blocks"
                if three_arm else
                "same loopback endpoint, paired new server process, "
                "balanced randomized AB/BA"
            ),
            "request_path": PATH if workload == "protocol" else None,
            "request_types": (
                ["authenticated observation", "authenticated submit order", "authenticated cancel"]
                if workload == "trading" else [PATH]
            ),
            "pairs": pairs,
            "requests_per_arm_per_pair": measured_per_arm,
            "warmup_requests_per_arm": warmup_per_arm,
            "cycles_per_arm_per_pair": trading_cycles if workload == "trading" else None,
            "warmup_cycles_per_arm": (
                trading_warmup_cycles if workload == "trading" else None
            ),
            "randomization_seed": seed,
            "observation_writer_mode": (
                "per-arm: off, synchronous, batched" if three_arm else observation_mode
            ),
            **({"arms": list(configured_arms)} if three_arm else {}),
            "pair_orders": [list(order) for order in orders],
            "limitations": [
                "loopback HTTP/1.1 sequential keep-alive; no remote network or concurrency",
                "transaction workload measures one participant and non-crossing order/cancel pairs"
                if workload == "trading" else
                "lightweight read-only protocol route; no participant auth/observation work",
                "request percentiles are within one run; blocks are the independent paired units",
                "RSS is interval sampled and may miss peaks; unsupported platforms report null",
            ],
        },
        "identity": identity,
        "runs": runs,
        "pair_validation": pair_validation,
        "incomplete_pair_blocks": incomplete_blocks,
        "resource_gates": resource_gates,
        "status": "completed" if benchmark_complete else "incomplete",
    }
    report_path = output_dir / "report.json"
    report_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def balanced_transaction_profile_orders(
    pairs: int, seed: int,
) -> list[tuple[str, str]]:
    """Position-balance profile-off/profile-on without changing legacy arms."""
    orders: list[tuple[str, str]] = []
    for order in balanced_orders(pairs, seed):
        orders.append((
            "profile-off" if order[0] == "off" else "profile-on",
            "profile-off" if order[1] == "off" else "profile-on",
        ))
    return orders


def run_transaction_profile_benchmark(
    output_dir: Path, *, cycles: int = DEFAULT_TRADING_CYCLES,
    warmup_cycles: int = DEFAULT_TRADING_WARMUP_CYCLES,
    pairs: int = DEFAULT_PAIRS, seed: int = 20261206,
    sample_interval_ms: int = 250,
) -> dict[str, Any]:
    """Run an isolated profile instrumentation-tax and stage-attribution study."""
    if not 1 <= pairs <= MAX_PAIRS:
        raise ValueError(f"pairs must be in [1, {MAX_PAIRS}]")
    if not 1 <= cycles <= MAX_REQUESTS // TRADING_CYCLE_REQUESTS:
        raise ValueError("cycles exceed the per-arm HTTP request limit")
    if not 0 <= warmup_cycles <= 1_000:
        raise ValueError("warmup_cycles must be in [0, 1000]")
    total_requests = (cycles + warmup_cycles) * pairs * 2 * TRADING_CYCLE_REQUESTS
    if total_requests > MAX_TOTAL_REQUESTS:
        raise ValueError(f"total requests including warmup exceed safety cap {MAX_TOTAL_REQUESTS}")
    if not 50 <= sample_interval_ms <= 5_000:
        raise ValueError("RSS sample interval must be in [50, 5000] ms")
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError("output directory must be new or empty; existing data is preserved")
    if not output_dir.parent.is_dir():
        raise ValueError("output directory parent must already exist")
    total_memory, available_memory = _memory_bytes()
    try:
        output_free_disk: int | None = shutil.disk_usage(output_dir.parent).free
    except OSError:
        output_free_disk = None
    scratch_root = Path(tempfile.gettempdir())
    try:
        scratch_free_disk: int | None = shutil.disk_usage(scratch_root).free
    except OSError:
        scratch_free_disk = None
    preflight_pass = (
        available_memory is not None and available_memory >= 4 * 1024**3
        and output_free_disk is not None and output_free_disk >= 5 * 1024**3
        and scratch_free_disk is not None and scratch_free_disk >= 5 * 1024**3
    )
    preflight_gate = {
        "total_memory_bytes": total_memory,
        "available_memory_bytes": available_memory,
        "required_available_memory_bytes": 4 * 1024**3,
        "output_filesystem_free_bytes": output_free_disk,
        "scratch_filesystem_free_bytes": scratch_free_disk,
        "required_free_bytes_per_filesystem": 5 * 1024**3,
        "status": "pass" if preflight_pass else "fail_closed",
    }
    if not preflight_pass:
        output_dir.mkdir(parents=True, exist_ok=True)
        preflight_result: dict[str, Any] = {
            "schema_version": SCHEMA_SQLITE_TRANSACTION_PROFILE,
            "experiment": {
                "arms": ["profile-off", "profile-on"],
                "cycles_per_arm_per_pair": cycles,
                "warmup_cycles_per_arm": warmup_cycles,
                "randomization_seed": seed,
                "interpretation": "instrumentation-overhead diagnostic only",
                "limitations": [
                    "preflight failed; no run-level or stage-level RSS/workspace samples exist",
                ],
            },
            "identity": {
                **_git_identity(), "python_version": platform.python_version(),
            },
            "runs": [],
            "pair_validation": [],
            "resource_gates": {
                "preflight": preflight_gate,
                "workspace": {"status": "not_run"},
                "sampled_server_rss": {"status": "not_run"},
                "database_file_family": {"status": "not_run"},
                "independent_recovery": {"status": "not_run"},
                "graceful_shutdown": {"status": "not_run"},
                "paired_semantic_equivalence": {"status": "not_run"},
            },
            "status": "incomplete",
            "failure_reason": "resource preflight failed closed",
        }
        (output_dir / "transaction-profile-report.json").write_text(
            json.dumps(preflight_result, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        return preflight_result
    identity = _transaction_profile_identity()
    output_dir.mkdir(parents=True, exist_ok=True)
    orders = balanced_transaction_profile_orders(pairs, seed)
    runs: list[dict[str, Any]] = []
    workspace_peak: int | None = None
    workspace_samples = 0
    workspace_errors = 0
    with tempfile.TemporaryDirectory(prefix="marketworld-sqlite-stage-profile-") as scratch_name:
        scratch = Path(scratch_name)
        with _WorkspaceSampler((output_dir, scratch), sample_interval_ms / 1000) as sampler:
            fixture = _initialize_trading_fixture(scratch / "initial-v10.sqlite3")
            for block_index, arm_order in enumerate(orders, start=1):
                block_id = f"pair-{block_index:02d}"
                for order_index, profile_arm in enumerate(arm_order, start=1):
                    run_id = f"{block_id}-{profile_arm}-{uuid.uuid4().hex[:8]}"
                    run_dir = output_dir / run_id
                    run_dir.mkdir()
                    database_path = scratch / f"{run_id}.sqlite3"
                    try:
                        shutil.copyfile(scratch / "initial-v10.sqlite3", database_path)
                        if _file_sha256(database_path) != fixture["initial_database_sha256"]:
                            raise RuntimeError("copied V10 fixtures differ")
                        run = _execute_trading_arm(
                            arm="off", run_id=run_id, run_dir=run_dir,
                            block_id=block_id, order=order_index,
                            cycles=cycles, warmup_cycles=warmup_cycles,
                            database_path=database_path, fixture=fixture,
                            output_root=output_dir, sample_interval=sample_interval_ms / 1000,
                            identity=identity,
                            transaction_profile_enabled=profile_arm == "profile-on",
                        )
                        if profile_arm == "profile-on":
                            stages = run["instrumentation"][
                                "sqlite_transaction_stage_profile"
                            ]["stages"]
                            required = {
                                "sqlite_store_lock_wait", "sqlite_begin_immediate",
                                "sqlite_transaction_body", "sqlite_commit_sync",
                            }
                            if not required.issubset(stages) or any(
                                stages[name]["calls"] < 1 for name in required
                            ):
                                raise RuntimeError(
                                    "profile report omitted SQLite transaction stages"
                                )
                    except Exception as exc:
                        run = {
                            "schema_version": SCHEMA_SQLITE_TRANSACTION_PROFILE,
                            "run_id": run_id,
                            "pair_block_id": block_id,
                            "arm": profile_arm,
                            "arm_order": order_index,
                            "identity": identity,
                            "input": {
                                "sha256": _trading_input_sha256(cycles, warmup_cycles),
                                "initial_database_sha256": fixture[
                                    "initial_database_sha256"
                                ],
                                "durability": {"journal_mode": "delete", "synchronous": 2},
                            },
                            "instrumentation": {
                                "observations_enabled": False,
                                "sqlite_transaction_stage_profile_enabled": (
                                    profile_arm == "profile-on"
                                ),
                            },
                            "status": "failed",
                            "exit_code": 1,
                            "failure_reason": f"profile arm failed ({type(exc).__name__})",
                        }
                        (run_dir / "run.json").write_text(
                            json.dumps(run, indent=2) + "\n", encoding="utf-8",
                        )
                    finally:
                        for path in (
                            database_path,
                            *(database_path.with_name(database_path.name + suffix)
                              for suffix in ("-wal", "-shm", "-journal", ".writer-lock")),
                        ):
                            path.unlink(missing_ok=True)
                    runs.append(run)
            workspace_peak = max(sampler.samples, default=None)
            workspace_samples = len(sampler.samples)
            workspace_errors = sampler.errors

    pair_validation = []
    for block_index in range(1, pairs + 1):
        block_id = f"pair-{block_index:02d}"
        block_runs = [run for run in runs if run.get("pair_block_id") == block_id]
        arms_by_name = {str(run.get("arm")): run for run in block_runs}
        if set(arms_by_name) == {"profile-off", "profile-on"}:
            pair_status, reason = _compare_pair(
                arms_by_name["profile-off"], arms_by_name["profile-on"],
            )
        else:
            pair_status, reason = "incomplete", "one or both profile arms are missing"
        if pair_status == "invalid":
            for run in block_runs:
                run["status"] = "invalid_pair"
                run["exit_code"] = 1
                run["failure_reason"] = reason
                (output_dir / str(run["run_id"]) / "run.json").write_text(
                    json.dumps(run, indent=2) + "\n", encoding="utf-8",
                )
        pair_validation.append({
            "pair_block_id": block_id, "status": pair_status, "reason": reason,
        })

    workspace_pass = (
        workspace_peak is not None and workspace_peak <= 1_000_000_000
        and workspace_errors == 0
    )
    rss_values = [run.get("resources", {}).get("peak_rss_sampled_bytes") for run in runs]
    rss_pass = bool(rss_values) and all(
        isinstance(value, int) and value <= 1_000_000_000 for value in rss_values
    )
    file_family_values = [
        run.get("resources", {}).get("database_file_family_after_bytes") for run in runs
    ]
    file_family_pass = bool(file_family_values) and all(
        isinstance(value, int) and value <= 1_000_000_000 for value in file_family_values
    )
    recovery_pass = bool(runs) and all(
        run.get("validation", {}).get("independent_recovery") is True
        and run.get("validation", {}).get("hash_chain_verified") is True
        for run in runs
    )
    shutdown_pass = bool(runs) and all(
        run.get("shutdown", {}).get("worker_shutdown_complete") is True
        for run in runs
    )
    pair_pass = all(item["status"] == "valid" for item in pair_validation)
    resource_gates = {
        "preflight": preflight_gate,
        "workspace": {
            "peak_sampled_bytes": workspace_peak,
            "sample_count": workspace_samples,
            "sampling_errors": workspace_errors,
            "limit_bytes": 1_000_000_000,
            "status": "pass" if workspace_pass else "fail_closed",
        },
        "sampled_server_rss": {
            "observations": rss_values,
            "limit_bytes": 1_000_000_000,
            "status": "pass" if rss_pass else "fail_closed",
        },
        "database_file_family": {
            "observations": file_family_values,
            "limit_bytes": 1_000_000_000,
            "status": "pass" if file_family_pass else "fail_closed",
        },
        "independent_recovery": {"status": "pass" if recovery_pass else "fail"},
        "graceful_shutdown": {"status": "pass" if shutdown_pass else "fail"},
        "paired_semantic_equivalence": {"status": "pass" if pair_pass else "fail"},
    }
    complete = all((workspace_pass, rss_pass, file_family_pass, recovery_pass,
                    shutdown_pass, pair_pass))
    result: dict[str, Any] = {
        "schema_version": SCHEMA_SQLITE_TRANSACTION_PROFILE,
        "experiment": {
            "workload": "authenticated V10 observation/order/cancel loopback trace",
            "arms": ["profile-off", "profile-on"],
            "pair_orders": [list(order) for order in orders],
            "cycles_per_arm_per_pair": cycles,
            "warmup_cycles_per_arm": warmup_cycles,
            "randomization_seed": seed,
            "observation_writer": "disabled for both arms",
            "durability": {"journal_mode": "delete", "synchronous": 2},
            "profile_scope": "stage metrics reset after warmup; measured transactions only",
            "interpretation": (
                "instrumentation-overhead diagnostic; profile-on latencies are not baseline data"
            ),
            "byte_semantics": (
                "stage input/output bytes are logical payload counters, not physical writes"
            ),
            "limitations": [
                "stage-level RSS and workspace are not reported; RSS is sampled per worker, "
                "and workspace is sampled for the full output and fixture directories",
                "the profiler's first sample per stage adds synchronous RSS/workspace sampling "
                "outside that stage's timer but inside request latency",
            ],
        },
        "identity": identity,
        "runs": runs,
        "pair_validation": pair_validation,
        "resource_gates": resource_gates,
        "status": "completed" if complete else "incomplete",
    }
    (output_dir / "transaction-profile-report.json").write_text(
        json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return result


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    run = subparsers.add_parser("run", help="run paired or three-arm loopback HTTP measurements")
    run.add_argument("--output-dir", type=Path, required=True)
    run.add_argument("--workload", choices=("protocol", "trading"), default="protocol")
    run.add_argument("--requests", type=int, default=DEFAULT_REQUESTS)
    run.add_argument("--pairs", type=int, default=DEFAULT_PAIRS)
    run.add_argument("--warmup", type=int, default=DEFAULT_WARMUP)
    run.add_argument("--trading-cycles", type=int, default=DEFAULT_TRADING_CYCLES)
    run.add_argument(
        "--trading-warmup-cycles", type=int, default=DEFAULT_TRADING_WARMUP_CYCLES,
    )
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
    worker.add_argument("--database", type=Path)
    worker.add_argument("--stage-profile-output", type=Path)
    transaction_profile = subparsers.add_parser(
        "profile-trading",
        help="run an isolated alternating SQLite transaction profile tax diagnostic",
    )
    transaction_profile.add_argument("--output-dir", type=Path, required=True)
    transaction_profile.add_argument("--cycles", type=int, default=DEFAULT_TRADING_CYCLES)
    transaction_profile.add_argument(
        "--warmup-cycles", type=int, default=DEFAULT_TRADING_WARMUP_CYCLES,
    )
    transaction_profile.add_argument("--pairs", type=int, default=DEFAULT_PAIRS)
    transaction_profile.add_argument("--seed", type=int, default=20261206)
    transaction_profile.add_argument("--rss-sample-interval-ms", type=int, default=250)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.command == "worker":
        _worker(
            args.port, args.observations_file, args.observation_mode, args.database,
            args.stage_profile_output,
        )
        return 0
    if args.command == "profile-trading":
        try:
            result = run_transaction_profile_benchmark(
                args.output_dir, cycles=args.cycles, warmup_cycles=args.warmup_cycles,
                pairs=args.pairs, seed=args.seed,
                sample_interval_ms=args.rss_sample_interval_ms,
            )
        except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
            print(f"marketworld-request-observations profile-trading: {exc}", file=sys.stderr)
            return 2
        print(json.dumps({
            "status": result["status"],
            "runs": len(result["runs"]),
            "report": str(args.output_dir / "transaction-profile-report.json"),
        }))
        return 0 if result["status"] == "completed" else 1
    try:
        result = run_benchmark(
            args.output_dir, requests=args.requests, pairs=args.pairs,
            warmup=args.warmup, seed=args.seed,
            sample_interval_ms=args.rss_sample_interval_ms,
            observation_mode=args.observation_mode,
            arms=args.arms,
            workload=args.workload,
            trading_cycles=args.trading_cycles,
            trading_warmup_cycles=args.trading_warmup_cycles,
        )
    except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
        print(f"marketworld-request-observations: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"status": result["status"], "runs": len(result["runs"]),
                      "report": str(args.output_dir / "report.json")}))
    return 0 if result["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
