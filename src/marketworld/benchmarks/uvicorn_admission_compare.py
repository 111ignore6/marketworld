"""Real loopback Uvicorn comparison for V10 action admission policies.

This benchmark is opt-in. It never changes production defaults or SQLite
durability, and it rejects nonempty output directories.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import platform
import shutil
import socket
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from contextvars import copy_context
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from starlette.types import Receive, Scope, Send

from marketworld.api.app import create_app
from marketworld.storage.hybrid_recovery import _HybridReadStore, recover_hybrid
from marketworld.storage.stage_profile import StageProfiler
from marketworld.storage.v10_init import InitManifest, initialize_v10

RUN = "uvicorn-admission-profile"
OPERATOR = "benchmark-operator-" + "x" * 32
ARMS = ("single", "greedy", "grouped")
ARM_SETTINGS = {
    "single": (1, 0.0),
    "greedy": (32, 0.0),
    "grouped": (32, 0.001),
}
MAX_PAIRS = 10000
MICRO_SMOKE_MIN_MEMORY_BYTES = 4 * 1024 * 1024 * 1024
MICRO_SMOKE_MIN_DISK_BYTES = 5 * 1024 * 1024 * 1024
RECEIPT_FIELDS = frozenset({
    "action_id", "run_id", "participant_id", "action_type", "accepted",
    "accepted_tick", "market_revision", "trades", "cancelled_order_id",
    "remaining_quantity", "released_cash_minor", "error_code", "error_message",
})
PERSISTED_RECEIPT_FIELDS = frozenset({
    "market_revision", "cancelled_order_id", "remaining_quantity",
    "released_cash_minor", "error_code", "error_message",
})
_WORKER_STAGE = "startup"
_WORKER_STAGES = {"startup", "application_setup", "uvicorn_run", "profile_write"}
_SAFE_EXCEPTION_TYPES = {
    "AssertionError", "AttributeError", "ConnectionError", "ImportError",
    "OperationalError", "OSError", "PermissionError", "RuntimeError",
    "SQLiteError", "TimeoutError", "TypeError", "ValueError",
}
_SAFE_PROFILE_SUBREASONS = {
    "unspecified", "stage_schema", "metric_fields", "metric_type",
    "report_generation", "json_encoding", "file_write",
}


class _ProfileWriteFailure(RuntimeError):
    """Profile output failure carrying one fixed, non-sensitive reason code."""

    def __init__(self, subreason: str) -> None:
        self.subreason = (
            subreason if subreason in _SAFE_PROFILE_SUBREASONS
            else "unspecified"
        )
        super().__init__("profile output validation failed")


def _arm_order(repeat: int) -> tuple[str, str, str]:
    """Rotate a fixed arm list so every arm starts once in each three repeats."""
    offset = repeat % len(ARMS)
    return (ARMS[offset], ARMS[(offset + 1) % 3], ARMS[(offset + 2) % 3])


def _digest(value: object) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _free_loopback_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _source_identity() -> dict[str, object]:
    repository = Path(__file__).resolve().parents[3]
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repository,
            check=True, capture_output=True, text=True, timeout=5,
        ).stdout.strip()
        branch = subprocess.run(
            ["git", "branch", "--show-current"], cwd=repository,
            check=True, capture_output=True, text=True, timeout=5,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=repository,
            check=True, capture_output=True, text=True, timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return {"commit": None, "branch": None, "worktree_clean": None}
    return {"commit": commit, "branch": branch, "worktree_clean": not bool(status)}


def _micro_smoke_resource_failure(
    available_memory: int | None, free_disk: int | None,
) -> str | None:
    if available_memory is None:
        return "available RAM could not be verified"
    if available_memory < MICRO_SMOKE_MIN_MEMORY_BYTES:
        return (
            f"available RAM {available_memory} is below the "
            f"{MICRO_SMOKE_MIN_MEMORY_BYTES}-byte minimum"
        )
    if free_disk is None:
        return "free disk space could not be verified"
    if free_disk < MICRO_SMOKE_MIN_DISK_BYTES:
        return (
            f"free disk space {free_disk} is below the "
            f"{MICRO_SMOKE_MIN_DISK_BYTES}-byte minimum"
        )
    return None


def _micro_smoke_gate_result(
    available_memory: int | None, free_disk: int | None, *, required: bool,
) -> str | None:
    failure = _micro_smoke_resource_failure(available_memory, free_disk)
    if failure is not None and required:
        raise RuntimeError(failure)
    return failure


def _request(
    port: int, method: str, path: str, *, token: str,
    body: dict[str, object] | None = None, idempotency_key: str | None = None,
    connection: http.client.HTTPConnection | None = None,
) -> tuple[int, dict[str, Any]]:
    headers = {"Authorization": f"Bearer {token}"}
    encoded: bytes | None = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        encoded = json.dumps(body, separators=(",", ":")).encode("utf-8")
    if idempotency_key is not None:
        headers["Idempotency-Key"] = idempotency_key
    owns_connection = connection is None
    if connection is None:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        connection.request(method, path, body=encoded, headers=headers)
        response = connection.getresponse()
        raw = response.read()
        if response.status == 204:
            if not raw:
                return response.status, {}
            raise RuntimeError("benchmark endpoint returned a body for HTTP 204")
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("benchmark endpoint returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise RuntimeError("benchmark endpoint returned a non-object JSON value")
        return response.status, payload
    finally:
        if owns_connection:
            connection.close()


def _start_server(
    db_path: Path, profile_path: Path | None, *, arm: str, port: int,
    workdir: Path, failure_marker: Path,
) -> subprocess.Popen[str]:
    if arm not in ARM_SETTINGS:
        raise ValueError("unknown admission arm")
    log_path = workdir / "server.log"
    if os.name == "nt":
        environment_names: tuple[str, ...] = (
            "SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "COMSPEC", "PATHEXT",
        )
    else:
        environment_names = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL")
    environment = {
        name: os.environ[name] for name in environment_names if name in os.environ
    }
    source_root = Path(__file__).resolve().parents[2]
    environment["PYTHONPATH"] = str(source_root)
    environment["MARKETWORLD_OPERATOR_TOKEN"] = OPERATOR
    command = [
        sys.executable, "-m", "marketworld.benchmarks.uvicorn_admission_compare",
        "--worker", "--database", str(db_path),
        "--arm", arm, "--port", str(port), "--failure-marker", str(failure_marker),
    ]
    if profile_path is not None:
        command.extend(("--profile", str(profile_path)))
    with log_path.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            command, cwd=Path(__file__).resolve().parents[3], env=environment,
            stdin=subprocess.PIPE,
            stdout=output, stderr=subprocess.STDOUT, text=True,
        )
    return process


def _wait_ready(process: subprocess.Popen[str], port: int, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    last_error: OSError | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Uvicorn worker exited before readiness")
        try:
            status, _ = _request(
                port, "GET", "/api/v1/operator/run", token=OPERATOR,
            )
            if status == 200:
                return
        except OSError as exc:
            last_error = exc
        time.sleep(0.05)
    if last_error is not None:
        raise TimeoutError("Uvicorn worker did not become ready") from last_error
    raise TimeoutError("Uvicorn worker did not become ready")


def _stop_server(
    process: subprocess.Popen[str], failure_marker: Path | None = None,
) -> None:
    if process.poll() is None and process.stdin is not None:
        try:
            process.stdin.write("stop\n")
            process.stdin.flush()
        except (BrokenPipeError, OSError):
            # The child may already have exited. Always reap it below.
            pass
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        try:
            process.terminate()
        except OSError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                raise RuntimeError(
                    "Uvicorn worker could not be reaped after terminate/kill "
                    "(TimeoutExpired)"
                ) from None
    if process.returncode != 0:
        detail = _read_safe_worker_failure(failure_marker) if failure_marker else None
        if detail is None:
            raise RuntimeError("Uvicorn worker exited unsuccessfully")
        raise RuntimeError(
            "Uvicorn worker exited unsuccessfully "
            f"(stage={detail['stage']}, exception_type={detail['exception_type']}, "
            f"subreason={detail['subreason']})"
        )


def _safe_worker_failure(marker: Path | None, stage: str, exc: BaseException) -> None:
    """Persist only allowlisted diagnostic enums; never serialize exception text."""
    if marker is None:
        return
    safe_stage = stage if stage in _WORKER_STAGES else "startup"
    safe_type = type(exc).__name__
    if safe_type not in _SAFE_EXCEPTION_TYPES:
        safe_type = "RuntimeError" if isinstance(exc, RuntimeError) else "OtherError"
    subreason = (
        exc.subreason if isinstance(exc, _ProfileWriteFailure) else "unspecified"
    )
    try:
        marker.write_text(json.dumps({
            "schema": "marketworld-uvicorn-worker-failure-v2",
            "stage": safe_stage,
            "exception_type": safe_type,
            "subreason": subreason,
        }, sort_keys=True) + "\n", encoding="ascii")
    except OSError:
        pass


def _read_safe_worker_failure(marker: Path) -> dict[str, str] | None:
    try:
        value = json.loads(marker.read_text(encoding="ascii"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if (not isinstance(value, dict)
            or value.get("schema") != "marketworld-uvicorn-worker-failure-v2"
            or not isinstance(value.get("stage"), str)
            or value["stage"] not in _WORKER_STAGES
            or not isinstance(value.get("exception_type"), str)
            or value["exception_type"] not in _SAFE_EXCEPTION_TYPES | {"OtherError"}
            or not isinstance(value.get("subreason"), str)
            or value["subreason"] not in _SAFE_PROFILE_SUBREASONS):
        return None
    return {
        "stage": value["stage"],
        "exception_type": value["exception_type"],
        "subreason": value["subreason"],
    }


def _worker(args: argparse.Namespace) -> int:
    global _WORKER_STAGE
    port = int(args.port)
    database = Path(args.database)
    profile_path = Path(args.profile) if args.profile else None
    profiler = (
        StageProfiler(database.parent, sample_interval_seconds=0.25)
        if profile_path is not None else None
    )
    profile_scope = profiler if profiler is not None else nullcontext()
    _WORKER_STAGE = "application_setup"
    with profile_scope:
        application = create_app(
            v10_path=database, action_group_size=ARM_SETTINGS[args.arm][0],
            action_wait_seconds=ARM_SETTINGS[args.arm][1],
            admission_context=copy_context(),
        )

        async def controlled_app(scope: Scope, receive: Receive, send: Send) -> None:
            path = scope.get("path")
            if scope.get("type") == "http" and path in {
                "/__benchmark__/reset", "/__benchmark__/durability",
            }:
                headers = {
                    key.decode("latin1").lower(): value.decode("latin1")
                    for key, value in scope.get("headers", [])
                }
                if headers.get("authorization") != f"Bearer {OPERATOR}":
                    await send({"type": "http.response.start", "status": 403, "headers": []})
                    await send({"type": "http.response.body", "body": b""})
                    return
                if path == "/__benchmark__/durability":
                    gateway = getattr(application.state, "run_manager", None)
                    store = getattr(gateway, "_store", None)
                    connection = getattr(store, "_connection", None)
                    if connection is None:
                        await send({"type": "http.response.start", "status": 503, "headers": []})
                        await send({"type": "http.response.body", "body": b""})
                        return
                    journal_mode = str(
                        connection.execute("PRAGMA journal_mode").fetchone()[0]
                    )
                    synchronous = int(
                        connection.execute("PRAGMA synchronous").fetchone()[0]
                    )
                    body = json.dumps({
                        "journal_mode": journal_mode,
                        "synchronous": synchronous,
                    }, separators=(",", ":")).encode("ascii")
                    await send({
                        "type": "http.response.start", "status": 200,
                        "headers": [(b"content-type", b"application/json")],
                    })
                    await send({"type": "http.response.body", "body": body})
                    return
                if profiler is not None:
                    profiler.reset()
                await send({"type": "http.response.start", "status": 204, "headers": []})
                await send({"type": "http.response.body", "body": b""})
                return
            await application(scope, receive, send)

        import uvicorn

        server = uvicorn.Server(uvicorn.Config(
            controlled_app, host="127.0.0.1", port=port,
            log_level="error", access_log=False, workers=1,
        ))

        def shutdown_reader() -> None:
            try:
                if sys.stdin.readline().strip() == "stop":
                    server.should_exit = True
            except OSError:
                server.should_exit = True

        threading.Thread(target=shutdown_reader, name="benchmark-shutdown", daemon=True).start()
        _WORKER_STAGE = "uvicorn_run"
        server.run()
    if profiler is not None and profile_path is not None:
        _WORKER_STAGE = "profile_write"
        _write_profile_report(profile_path, profiler)
    return 0


def _safe_profile_report(value: object) -> dict[str, dict[str, int | float | None]]:
    allowed_stages = {
        "sqlite_store_lock_wait", "sqlite_begin_immediate",
        "sqlite_transaction_body", "sqlite_commit_sync", "sqlite_write",
    }
    allowed_fields = {
        "calls", "wall_seconds", "cpu_seconds", "input_bytes", "output_bytes",
        "sampled_peak_rss_bytes", "sampled_peak_workspace_bytes",
        "sampled_peak_sqlite_sidecar_bytes", "resource_samples",
    }
    if not isinstance(value, dict) or set(value) - allowed_stages:
        raise _ProfileWriteFailure("stage_schema")
    result: dict[str, dict[str, int | float | None]] = {}
    for stage, raw_metrics in value.items():
        if not isinstance(raw_metrics, dict) or set(raw_metrics) != allowed_fields:
            raise _ProfileWriteFailure("metric_fields")
        metrics: dict[str, int | float | None] = {}
        for name, metric in raw_metrics.items():
            if metric is not None and (
                isinstance(metric, bool) or not isinstance(metric, (int, float))
            ):
                raise _ProfileWriteFailure("metric_type")
            metrics[str(name)] = metric
        result[str(stage)] = metrics
    return result


def _write_profile_report(path: Path, profiler: StageProfiler) -> None:
    try:
        raw_report = profiler.report()
    except RuntimeError:
        raise _ProfileWriteFailure("report_generation") from None
    report = _safe_profile_report(raw_report)
    try:
        encoded = json.dumps(report, sort_keys=True, allow_nan=False) + "\n"
    except (TypeError, ValueError, OverflowError):
        raise _ProfileWriteFailure("json_encoding") from None
    try:
        path.write_text(encoded, encoding="utf-8")
    except OSError:
        raise _ProfileWriteFailure("file_write") from None


def _cleanup_arm_files(workspace: Path, *, keep_profile: bool) -> None:
    """Remove only files created by this arm, never recurse or follow directories."""
    for path in tuple(workspace.iterdir()):
        if not path.is_file():
            continue
        created_by_arm = path.name == "server.log" or path.name.startswith("candidate.sqlite3")
        if path.name == "stage-profile.json" and not keep_profile:
            created_by_arm = True
        if created_by_arm:
            resolved = path.resolve()
            if resolved.parent == workspace.resolve():
                path.unlink(missing_ok=True)


def _exercise_pair(port: int, token: str, index: int) -> tuple[dict[str, Any], int, int]:
    order_id = f"mw-uvicorn-order-{index:06d}"
    submit_id = f"mw-uvicorn-submit-{index:06d}"
    cancel_id = f"mw-uvicorn-cancel-{index:06d}"
    prefix = f"/api/v1/runs/{RUN}"
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        started = time.perf_counter_ns()
        status, submit = _request(
            port, "POST", prefix + "/orders", token=token,
            idempotency_key=submit_id,
            body={
                "order_id": order_id, "instrument_id": "ACME", "side": "buy",
                "price_ticks": 100, "quantity": 1,
            },
            connection=connection,
        )
        submitted = time.perf_counter_ns()
        if status != 200 or submit.get("action_id") != submit_id or not submit.get("accepted"):
            raise RuntimeError("synthetic order did not produce an accepted receipt")
        if submit.get("trades"):
            raise RuntimeError("synthetic noncrossing workload unexpectedly traded")
        status, cancel = _request(
            port, "POST", prefix + f"/orders/{order_id}/cancel", token=token,
            idempotency_key=cancel_id, body={}, connection=connection,
        )
        cancelled = time.perf_counter_ns()
        if status != 200 or cancel.get("action_id") != cancel_id or not cancel.get("accepted"):
            raise RuntimeError("synthetic cancellation did not produce an accepted receipt")
        if cancel.get("cancelled_order_id") != order_id:
            raise RuntimeError("cancellation receipt does not match its order")
        return ({submit_id: submit, cancel_id: cancel}, submitted - started,
                cancelled - submitted)
    finally:
        connection.close()


def _status(port: int) -> dict[str, Any]:
    code, body = _request(port, "GET", "/api/v1/operator/run", token=OPERATOR)
    if code != 200:
        raise RuntimeError("operator status request failed")
    return body


def _validate_group_counters(admission: dict[str, Any], expected_actions: int) -> None:
    histogram = admission.get("groups_by_size")
    if not isinstance(histogram, dict):
        raise RuntimeError("operator status omitted group-size histogram")
    histogram_count = sum(int(value) for value in histogram.values())
    histogram_actions = sum(int(size) * int(count) for size, count in histogram.items())
    if (
        admission.get("group_attempts") != admission.get("group_commits")
        or admission.get("group_commits") != histogram_count
        or admission.get("group_commits") != admission.get("groups")
        or admission.get("actions") != expected_actions
        or histogram_actions != expected_actions
        or admission.get("queue_depth") != 0
        or admission.get("queue_rejections") != 0
    ):
        raise RuntimeError("admission group and action counters are inconsistent")


def _timeline_evidence(
    path: Path, http_receipts: dict[str, dict[str, Any]],
) -> tuple[int, str]:
    import sqlite3

    expected_ids = set(http_receipts)
    timeline_store = _HybridReadStore(path)
    try:
        by_id: dict[str, dict[str, object]] = {}
        for record in timeline_store.iter_timeline(RUN):
            action_id = record["action_id"]
            if action_id is None:
                continue
            key = str(action_id)
            by_id[key] = record
        if set(by_id) != expected_ids:
            raise RuntimeError("durable timeline action IDs do not match HTTP receipts")
    finally:
        timeline_store.close()

    connection = sqlite3.connect(path)
    try:
        trades_by_sequence = dict(connection.execute(
            "SELECT sequence, COUNT(*) FROM action_trades WHERE run_id=? GROUP BY sequence",
            (RUN,),
        ).fetchall())
    finally:
        connection.close()
    trace = []
    for action_id in sorted(expected_ids):
        record = by_id[action_id]
        sequence_value = record["sequence"]
        tick_value = record["tick"]
        if type(sequence_value) is not int or type(tick_value) is not int:
            raise RuntimeError("timeline action identity fields are malformed")
        sequence = sequence_value
        if record["response"] is None:
            raise RuntimeError("durable action receipt is missing")
        stored = record["response"]
        if not isinstance(stored, dict) or set(stored) - PERSISTED_RECEIPT_FIELDS:
            raise RuntimeError("durable receipt has unexpected persisted fields")
        trade_count = trades_by_sequence.get(int(sequence), 0)
        if int(trade_count) != 0:
            raise RuntimeError("noncrossing workload unexpectedly persisted a trade")
        durable_receipt: dict[str, Any] = {
            "action_id": str(action_id),
            "run_id": RUN,
            "participant_id": str(record["participant_id"]),
            "action_type": str(record["event_type"]),
            "accepted": bool(record["accepted"]),
            "accepted_tick": tick_value,
            "market_revision": stored.get("market_revision"),
            "trades": [],
            "cancelled_order_id": stored.get("cancelled_order_id"),
            "remaining_quantity": stored.get("remaining_quantity"),
            "released_cash_minor": stored.get("released_cash_minor"),
            "error_code": stored.get("error_code"),
            "error_message": stored.get("error_message"),
        }
        http_receipt = http_receipts[action_id]
        if set(http_receipt) != RECEIPT_FIELDS:
            raise RuntimeError("HTTP receipt does not match the benchmark receipt schema")
        normalized_http = {field: http_receipt[field] for field in sorted(RECEIPT_FIELDS)}
        normalized_durable = {
            field: durable_receipt[field] for field in sorted(RECEIPT_FIELDS)
        }
        if normalized_durable != normalized_http:
            raise RuntimeError("durable receipt differs from its per-key HTTP receipt")
        previous_hash = record["previous_hash"]
        event_hash = record["event_hash"]
        if previous_hash is not None and not isinstance(previous_hash, (bytes, bytearray)):
            raise RuntimeError("timeline predecessor hash is malformed")
        if not isinstance(event_hash, (bytes, bytearray)):
            raise RuntimeError("timeline hash evidence is malformed")
        trace.append((action_id, sequence, normalized_durable,
                      None if previous_hash is None else previous_hash.hex(),
                      bytes(event_hash).hex()))
    return len(by_id), _digest(trace)


def _run_arm(
    root: Path, source: Path, token: str, arm: str, pairs: int, workers: int,
    *, profile_enabled: bool = False,
) -> dict[str, Any]:
    workspace = root / arm
    workspace.mkdir()
    database = workspace / "candidate.sqlite3"
    profile_path = workspace / "stage-profile.json" if profile_enabled else None
    failure_marker = workspace / "worker-failure.json"
    process: subprocess.Popen[str] | None = None
    stage = "prepare_fixture"
    try:
        shutil.copyfile(source, database)
        initial_hash = hashlib.sha256(database.read_bytes()).hexdigest()
        port = _free_loopback_port()
        process = _start_server(
            database, profile_path, arm=arm, port=port, workdir=workspace,
            failure_marker=failure_marker,
        )
        stage = "warmup"
        _wait_ready(process, port)
        code, durability = _request(
            port, "GET", "/__benchmark__/durability", token=OPERATOR,
        )
        if code != 200 or durability != {"journal_mode": "delete", "synchronous": 2}:
            raise RuntimeError("writer durability differs from DELETE/FULL")
        for _ in range(2):
            if _request(port, "GET", "/health", token=OPERATOR)[0] != 200:
                raise RuntimeError("HTTP health warmup failed")
            _status(port)
        status, _ = _request(
            port, "POST", "/__benchmark__/reset", token=OPERATOR,
        )
        if status != 204:
            raise RuntimeError("could not reset stage counters at measurement boundary")
        responses: dict[str, dict[str, Any]] = {}
        latencies: list[int] = []
        stage = "concurrent_http_measurement"
        pool = ThreadPoolExecutor(max_workers=workers)
        try:
            # Start every executor thread before the timer so pool startup is excluded.
            ready = threading.Barrier(workers + 1)
            ready_futures = [pool.submit(ready.wait) for _ in range(workers)]
            ready.wait(timeout=10)
            for future in ready_futures:
                future.result(timeout=10)
            started = time.perf_counter_ns()
            for row, submit_ns, cancel_ns in pool.map(
                lambda index: _exercise_pair(port, token, index), range(pairs),
            ):
                if responses.keys() & row.keys():
                    raise RuntimeError("duplicate synthetic idempotency key")
                responses.update(row)
                latencies.extend((submit_ns, cancel_ns))
            elapsed = (time.perf_counter_ns() - started) / 1e9
        finally:
            pool.shutdown(wait=True)
        status_report = _status(port)
        admission = status_report.get("admission")
        if not isinstance(admission, dict):
            raise RuntimeError("operator status omitted admission counters")
        expected_actions = pairs * 2
        _validate_group_counters(admission, expected_actions)
        try:
            _stop_server(process, failure_marker)
        finally:
            # Keep the handle if escalation still left a live child so the
            # exception path can make another bounded reap attempt.
            if process.poll() is not None:
                process = None
        stage = "profile_validation"
        profile = (
            json.loads(profile_path.read_text(encoding="utf-8"))
            if profile_path is not None else None
        )
        commits = (
            profile.get("sqlite_commit_sync", {}).get("calls")
            if isinstance(profile, dict) else None
        )
        if profile_enabled and commits != admission.get("group_commits"):
            raise RuntimeError("SQLite commit count differs from successful admission groups")
        stage = "independent_recovery"
        recovered = recover_hybrid(database)
        if not recovered.get("verified"):
            raise RuntimeError("independent V10 recovery or timeline verification failed")
        state = recovered["runs"][RUN]
        timeline_count, timeline_digest = _timeline_evidence(database, responses)
        if timeline_count != pairs * 2 or state["head_sequence"] < timeline_count:
            raise RuntimeError("durable action sequence evidence is incomplete")
        ordered_receipts = [(key, responses[key]) for key in sorted(responses)]
        ordered_latencies = sorted(latencies)

        def percentile(q: int) -> int:
            return ordered_latencies[(q * len(ordered_latencies) + 99) // 100 - 1]

        database_files = sorted(
            path for path in workspace.iterdir()
            if path.is_file() and path.name.startswith(database.name)
        )
        file_family_bytes = sum(path.stat().st_size for path in database_files)
        profile_stages = profile if isinstance(profile, dict) else {}
        result = {
            "arm": arm,
            "initial_database_sha256": initial_hash,
            "actions": expected_actions,
            "wall_seconds": elapsed,
            "actions_per_second": expected_actions / elapsed,
            "latency_ns": {
                "samples": len(ordered_latencies),
                "p50": int(statistics.median(ordered_latencies)),
                "p95": percentile(95),
                "p99": percentile(99) if len(ordered_latencies) >= 1000 else None,
                "p99_status": "measured" if len(ordered_latencies) >= 1000
                else "insufficient_samples",
            },
            "admission": admission,
            "durability": durability,
            "profile_sqlite_commit_calls": commits,
            "response_receipt_sha256": _digest(ordered_receipts),
            "sequence_evidence_sha256": timeline_digest,
            "timeline_action_count": timeline_count,
            "recovery": {
                "verified": recovered["verified"],
                "hash_chain_verified": recovered["verified"],
                "head_sequence": state["head_sequence"],
                "state_fingerprint": state["state_fingerprint"],
            },
            "file_family_bytes": file_family_bytes,
            "profile_enabled": profile_enabled,
            "peak_sampled_rss_bytes": max(
                (int(metric.get("sampled_peak_rss_bytes") or 0)
                 for metric in profile_stages.values()), default=0,
            ) or None,
            "peak_sampled_workspace_bytes": (
                max((int(metric.get("sampled_peak_workspace_bytes") or 0)
                     for metric in profile_stages.values()), default=0)
                if profile_enabled else None
            ),
            "notes": [
                "RSS/workspace are sampled lower bounds in profile-only diagnostics.",
                "Per-key sequence evidence preserves timeline differences between arms.",
                "Unprofiled throughput samples exclude profiler instrumentation.",
                "HTTP health/status and executor threads warm before the timed action loop.",
            ],
        }
        (workspace / "arm-result.json").write_text(
            json.dumps(result, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        _cleanup_arm_files(workspace, keep_profile=profile_enabled)
        return result
    except BaseException as exc:
        if process is not None and process.poll() is None:
            try:
                _stop_server(process, failure_marker)
            except BaseException as cleanup_error:
                exc.add_note(
                    "Uvicorn cleanup failed to reap worker ("
                    + type(cleanup_error).__name__ + ")."
                )
        _cleanup_arm_files(workspace, keep_profile=False)
        failure = {
            "schema": "marketworld-uvicorn-admission-arm-failure-v1",
            "arm": arm,
            "profile_enabled": profile_enabled,
            "stage": stage,
            "exception_type": type(exc).__name__,
        }
        worker_failure = _read_safe_worker_failure(failure_marker)
        if worker_failure is not None:
            exc.add_note(
                "Uvicorn worker diagnostic: "
                f"stage={worker_failure['stage']}, "
                f"exception_type={worker_failure['exception_type']}, "
                f"subreason={worker_failure['subreason']}."
            )
            failure["worker_stage"] = worker_failure["stage"]
            failure["worker_exception_type"] = worker_failure["exception_type"]
            failure["worker_subreason"] = worker_failure["subreason"]
        (workspace / "arm-failure.json").write_text(
            json.dumps(failure, sort_keys=True) + "\n", encoding="utf-8",
        )
        raise


def compare(
    root: Path, *, pairs: int = 500, workers: int = 8, repeats: int = 3,
) -> dict[str, Any]:
    if not 1 <= pairs <= MAX_PAIRS or not 1 <= workers <= 32 or not 3 <= repeats <= 9:
        raise ValueError("pairs/workers/repeats outside the bounded benchmark limits")
    if root.exists() and any(root.iterdir()):
        raise ValueError("benchmark output directory must be new or empty")
    root.mkdir(parents=True, exist_ok=True)
    observations: dict[str, list[dict[str, Any]]] = {arm: [] for arm in ARMS}
    with TemporaryDirectory(dir=root) as scratch:
        scratch_path = Path(scratch)
        source = scratch_path / "initial.sqlite3"
        config = InitManifest.model_validate({
            "run_id": RUN, "seed": 42, "duration_ticks": 10,
            "instruments": [{
                "instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100,
            }],
            "participants": [{"participant_id": "buyer", "cash_minor": 100 * pairs}],
        })
        manifest = initialize_v10(source, config)
        tokens = manifest["participant_tokens"]
        if not isinstance(tokens, dict):
            raise RuntimeError("initializer omitted participant credentials")
        token = str(tokens["buyer"])
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        baseline_state: str | None = None
        for repeat in range(repeats):
            (root / f"repeat-{repeat + 1:02d}").mkdir()
            for arm in _arm_order(repeat):
                result = _run_arm(root / f"repeat-{repeat + 1:02d}", source, token,
                                  arm, pairs, workers, profile_enabled=False)
                if result["initial_database_sha256"] != source_hash:
                    raise RuntimeError("candidate arm did not start from identical bytes")
                state_fingerprint = str(result["recovery"]["state_fingerprint"])
                if baseline_state is None:
                    baseline_state = state_fingerprint
                elif state_fingerprint != baseline_state:
                    raise RuntimeError("final semantic state differs across admission arms")
                observations[arm].append(result)
        diagnostic_root = root / "profile-diagnostic"
        diagnostic_root.mkdir()
        diagnostics: dict[str, dict[str, Any]] = {}
        diagnostic_order = _arm_order(repeats)
        for arm in diagnostic_order:
            result = _run_arm(
                diagnostic_root, source, token, arm, pairs, workers,
                profile_enabled=True,
            )
            if result["initial_database_sha256"] != source_hash:
                raise RuntimeError("profile diagnostic used different initial database bytes")
            state_fingerprint = str(result["recovery"]["state_fingerprint"])
            if baseline_state is not None and state_fingerprint != baseline_state:
                raise RuntimeError("profile diagnostic changed the final semantic state")
            diagnostics[arm] = result
    medians = {
        arm: statistics.median(row["actions_per_second"] for row in rows)
        for arm, rows in observations.items()
    }
    sequence_digests = {
        str(row["sequence_evidence_sha256"])
        for rows in observations.values() for row in rows
    }
    result = {
        "schema": "marketworld-uvicorn-admission-compare-v1",
        "source": _source_identity(),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "sqlite": sqlite3.sqlite_version,
        },
        "configuration": {
            "pairs": pairs, "workers": workers, "repeats": repeats,
            "arms": {arm: {"group_size": ARM_SETTINGS[arm][0],
                           "wait_seconds": ARM_SETTINGS[arm][1]} for arm in ARMS},
            "durability": {"journal_mode": "DELETE", "synchronous": "FULL"},
            "transport": "real loopback TCP via single-worker Uvicorn",
            "input_sha256": _digest(["ACME", "buy@100", "quantity=1", pairs]),
        },
        "samples": observations,
        "profile_diagnostic": {
            "order": list(diagnostic_order),
            "samples": diagnostics,
            "purpose": (
                "separate profiler/resource-sampler probe; excluded from baseline medians"
            ),
            "overhead_vs_baseline_median": {
                arm: diagnostics[arm]["actions_per_second"] / medians[arm] - 1
                for arm in ARMS
            },
            "overhead_evidence": (
                "one sample per arm; descriptive only, not a stable overhead estimate"
            ),
        },
        "median_actions_per_second": medians,
        "speedup_vs_single": {
            arm: medians[arm] / medians["single"] for arm in ("greedy", "grouped")
        },
        "exact_final_semantic_state": True,
        "per_action_sequence_evidence_identical_across_samples": len(sequence_digests) == 1,
        "limitations": [
            "Noncrossing one-participant submit/cancel pairs; fills are not covered.",
            "Local loopback transport does not represent remote network latency.",
            "Final independent recovery is outside the measured request interval.",
            "No production default or durability setting is changed.",
        ],
    }
    (root / "uvicorn-admission-report.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path)
    parser.add_argument("--pairs", type=int, default=500)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--database", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--profile", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--arm", choices=ARMS, help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--failure-marker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        if args.database is None or args.arm is None or args.port is None:
            parser.error("incomplete worker arguments")
        global _WORKER_STAGE
        _WORKER_STAGE = "startup"
        try:
            return _worker(args)
        except BaseException as exc:
            _safe_worker_failure(args.failure_marker, _WORKER_STAGE, exc)
            raise
    if args.workdir is None:
        parser.error("--workdir is required")
    print(json.dumps(compare(args.workdir, pairs=args.pairs, workers=args.workers,
                             repeats=args.repeats), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
