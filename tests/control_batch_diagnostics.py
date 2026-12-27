"""Bounded, data-minimizing diagnostics for real external-worker acceptance."""
from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from time import monotonic, time

from marketworld.control.cli import _worker_spec
from marketworld.control.registry import RunRecord, RunRegistry
from marketworld.control.worker import WorkerSpec

# The same worker module, interpreter and arguments as production. The only
# addition is a non-blocking watchdog that captures thread stacks after 10s.
# faulthandler prints frames, not locals. Never echo arbitrary stderr or stdout.
_TRACE_WORKER = (
    "import faulthandler,runpy,sys;"
    "module=sys.argv.pop(1);"
    "faulthandler.dump_traceback_later(10,repeat=True);"
    "runpy.run_module(module,run_name='__main__',alter_sys=True)"
)
_FRAME = re.compile(r'^  File "([^"\r\n]+)", line (\d+)(?:,)? in ([\w<>]+)$')
_WATCHDOG = re.compile(r"^Timeout \([\d:.]+\)!$")
_STATUS = {"scored", "unscored", "failed", "timeout", "interrupted"}


def diagnostic_worker_spec(record: RunRecord) -> WorkerSpec:
    spec = _worker_spec(None)(record)
    assert spec.command[1:3] == ("-m", "marketworld.scenarios.batch")
    return replace(
        spec, command=(spec.command[0], "-c", _TRACE_WORKER, *spec.command[2:]),
    )


def _size(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def _watchdog_stacks(path: Path) -> list[str]:
    """Only bounded, structured internal frames. No source lines or log messages."""
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 64 * 1024))
            tail = stream.read(64 * 1024).decode("utf-8", errors="replace")
    except OSError:
        return []
    frames = []
    watchdog = False
    for line in tail.splitlines():
        if _WATCHDOG.fullmatch(line):
            watchdog = True
            frames.append("watchdog timeout")
        if not watchdog:
            continue
        if line.startswith(("Thread 0x", "Current thread 0x")):
            frames.append("thread")
        match = _FRAME.fullmatch(line)
        if match is not None:
            # Only project/Python standard library frame metadata; avoid paths
            # or externally chosen file names, messages, seed or capabilities.
            filename, number, function = match.groups()
            normalized = filename.replace("\\", "/")
            if (
                "/marketworld/" in normalized or "/Lib/" in normalized
                or re.search(r"/lib/python\d+\.\d+/", normalized)
            ):
                basename = normalized.rsplit("/", 1)[-1]
                if re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*\.py", basename):
                    frames.append(f"{basename}:{number} {function}")
    return frames[-200:]


def batch_diagnostics(registry: RunRegistry, run_id: str, started: float) -> str:
    record = registry.get(run_id)
    workspace = Path(record.workspace)
    batch = workspace / "batch"
    trials = []
    for item in sorted(batch.glob("trial-*"))[:128]:
        if not re.fullmatch(r"trial-\d{4}", item.name):
            continue
        result_path = item / "result.json"
        evidence = {
            "trial": item.name,
            "result": result_path.is_file(),
            "world_manifest": (item / "world" / "manifest.json").is_file(),
            "world_report": (item / "world" / "report.json").is_file(),
            "database_bytes": _size(item / "world" / "market.sqlite3"),
            "wal_bytes": _size(item / "world" / "market.sqlite3-wal"),
        }
        try:
            with result_path.open("rb") as stream:
                result = json.loads(stream.read(1024 * 1024))
            if result.get("status") in _STATUS:
                evidence["status"] = result["status"]
            if type(result.get("wall_seconds")) in (float, int):
                evidence["wall_seconds"] = result["wall_seconds"]
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        trials.append(evidence)
    now = time()
    snapshot = {
        "elapsed_seconds": round(monotonic() - started, 3),
        "control_state": record.state.value,
        "failure_code": record.failure_code,
        "worker_pid": record.owner_pid,
        "heartbeat_age_seconds": (
            None if record.heartbeat_at is None else round(now - record.heartbeat_at, 3)
        ),
        "registry_events": [
            {"kind": event.kind, "age_seconds": round(now - event.at, 3)}
            for event in registry.events(run_id)[-32:]
        ],
        "batch_catalog": (batch / "batch-identity.json").is_file(),
        "batch_report": (batch / "batch-report.json").is_file(),
        "trials": trials,
        "worker_stdout_bytes": _size(workspace / "worker.stdout.log"),
        "worker_stderr_bytes": _size(workspace / "worker.stderr.log"),
        "worker_watchdog_stacks": _watchdog_stacks(workspace / "worker.stderr.log"),
    }
    return json.dumps(snapshot, sort_keys=True, allow_nan=False)
