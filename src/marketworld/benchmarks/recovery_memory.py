"""Attribute the memory of an independent hybrid recovery to state and buffers.

The certification stages verify a hybrid candidate in a fresh process and keep
only the peak RSS of that process, which cannot say how much of the peak was the
recovered state and how much was verification buffer. This tool measures the
recovery stage itself: it samples the current RSS from a background thread at a
fixed interval while one already-built hybrid database is recovered, and reports
the timeline, the peak, the retained bytes and the position of the peak in the
stage.

Two arms exist because the two halves of the number have different lifetimes:

``verify``
    Mirrors the certification stage. ``recover_hybrid`` opens a read-only store,
    replays the verified history, computes the state digest for every run and
    releases the state before returning. RSS read after the call is allocator
    residue, not retained state, so this arm measures the peak only.
``hold``
    Opens the cooperative writer, replays the same history, computes the same
    digest and then keeps the manager alive while RSS is measured. The retained
    delta is the recovered state plus the store's own caches, and the peak minus
    that delta is the transient share of the same stage.

``tracemalloc`` is opt-in (``--python-heap``) and is never mixed into the RSS
numbers: tracing adds its own overhead to RSS, so heap runs must stay separate
processes when the two are compared. Both are reported, with different units and
a different lifetime, because a Python-heap number is not a process number.

Usage:
    python -m marketworld.benchmarks.recovery_memory \
        --database scratch/hybrid-resting-20000.sqlite3 --arm both --python-heap

    # Build a disposable fixture first (resting load, 90% sealed):
    python -m marketworld.benchmarks.recovery_memory \
        --database scratch/hybrid-resting-5000.sqlite3 --build-actions 5000

Run one arm per process when the two halves are compared: ``--arm both`` is a
structural convenience, and the second arm inherits the first arm's allocator
residue because Python does not return every freed arena to the operating
system.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import sqlite3
import sys
import threading
import time
import tracemalloc
from collections.abc import Callable, Sequence
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Any

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.benchmarks.profile import WORKLOADS, _profile_persistent
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager

SCHEMA = "marketworld-recovery-memory-v1"
ARMS = ("verify", "hold")
# The profile fixture owns this run id; the hybrid candidate keeps it.
RUN_ID = "profile-persisted"
_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")


def _missing_reading() -> tuple[int, int] | None:
    return None


@lru_cache(maxsize=1)
def _windows_memory_reader() -> Callable[[], tuple[int, int] | None]:
    """Return a reader of (working set, peak working set) for this process."""
    if sys.platform != "win32":
        return _missing_reading
    import ctypes
    from ctypes import wintypes

    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
            ("PrivateUsage", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    get_memory_info = psapi.GetProcessMemoryInfo
    get_memory_info.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_ProcessMemoryCounters),
        wintypes.DWORD,
    ]
    get_memory_info.restype = wintypes.BOOL

    def read() -> tuple[int, int] | None:
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if not get_memory_info(
            kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        ):
            return None
        return int(counters.WorkingSetSize), int(counters.PeakWorkingSetSize)

    return read


def process_rss_bytes() -> int | None:
    """Return current resident bytes for this process, or None when unsupported."""
    if sys.platform == "win32":
        reading = _windows_memory_reader()()
        return None if reading is None else reading[0]
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/self/statm", encoding="ascii") as handle:
                fields = handle.read().split()
            return int(fields[1]) * int(os.sysconf("SC_PAGE_SIZE"))
        except (OSError, IndexError, ValueError):
            return None
    return None


def process_peak_rss_bytes() -> int | None:
    """Return the whole-process peak resident bytes where the platform exposes it."""
    if sys.platform == "win32":
        reading = _windows_memory_reader()()
        return None if reading is None else reading[1]
    try:
        import resource
    except ImportError:
        return None
    peak = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return peak if sys.platform == "darwin" else peak * 1024


def _require_rss(stage: str) -> int:
    reading = process_rss_bytes()
    if reading is None:
        raise RuntimeError(
            f"current RSS is unavailable on {sys.platform}; cannot attribute {stage}"
        )
    return reading


def _file_family_bytes(path: Path) -> dict[str, int]:
    sizes = {"database_bytes": path.stat().st_size}
    for suffix in _SIDECAR_SUFFIXES:
        sidecar = path.with_name(path.name + suffix)
        sizes[f"{suffix[1:]}_bytes"] = sidecar.stat().st_size if sidecar.exists() else 0
    return sizes


def inspect_database(database: Path) -> dict[str, Any]:
    """Read the run layout of a hybrid database without opening it for writes."""
    path = database.resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        version_row = connection.execute("PRAGMA user_version").fetchone()
        if version_row is None:
            raise RuntimeError(f"cannot read the schema version of {path}")
        rows = connection.execute(
            "SELECT run_id, head_sequence FROM runs ORDER BY run_id"
        ).fetchall()
        checkpoint_rows = _row_count(connection, "checkpoints")
    return {
        "path": str(path),
        **_file_family_bytes(path),
        "sqlite_user_version": int(version_row[0]),
        "run_count": len(rows),
        "run_ids": [str(row[0]) for row in rows],
        "head_sequences": {str(row[0]): int(row[1]) for row in rows},
        # Recovery restores a checkpoint prefix instead of replaying the sealed
        # prefix when one exists; report it so the measurement is interpretable.
        "checkpoint_rows": checkpoint_rows,
    }


def _row_count(connection: sqlite3.Connection, table: str) -> int | None:
    try:
        row = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
    except sqlite3.Error:
        return None
    return None if row is None else int(row[0])


class _RssSampler:
    """Sample current RSS from a daemon thread at a fixed wall-clock interval."""

    def __init__(
        self, interval_seconds: float, reader: Callable[[], int | None],
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("sampling interval must be positive")
        self._interval_seconds = interval_seconds
        self._reader = reader
        self._samples: list[tuple[float, int]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started_at = 0.0

    @property
    def samples(self) -> list[tuple[float, int]]:
        return self._samples

    @property
    def started_at(self) -> float:
        return self._started_at

    def start(self) -> None:
        self._started_at = time.perf_counter()
        self._thread = threading.Thread(
            target=self._run, name="recovery-rss-sampler", daemon=True,
        )
        self._thread.start()

    def elapsed(self) -> float:
        return time.perf_counter() - self._started_at

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=max(1.0, self._interval_seconds * 10))
            self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(self._interval_seconds):
            reading = self._reader()
            if reading is not None:
                self._samples.append((time.perf_counter() - self._started_at, reading))


def _time_buckets(
    samples: Sequence[tuple[float, int]],
    *,
    duration_seconds: float,
    count: int,
    before_bytes: int,
    after_bytes: int,
) -> list[dict[str, Any]]:
    """Bucket the RSS timeline by elapsed time; empty buckets carry the last value."""
    if count < 1:
        raise ValueError("bucket count must be positive")
    duration = max(0.0, duration_seconds)
    points: list[tuple[float, int]] = [(0.0, before_bytes)]
    points.extend(
        (max(0.0, elapsed), rss) for elapsed, rss in samples if elapsed <= duration
    )
    points.append((duration, after_bytes))
    points.sort(key=lambda point: point[0])
    grouped: list[list[int]] = [[] for _ in range(count)]
    for elapsed, rss in points:
        index = 0 if duration <= 0 else min(count - 1, int(elapsed / duration * count))
        grouped[index].append(rss)
    buckets: list[dict[str, Any]] = []
    previous: int | None = None
    for index, values in enumerate(grouped):
        if values:
            carried_forward = False
            maximum = max(values)
            mean = int(round(sum(values) / len(values)))
        else:
            carried_forward = True
            if previous is None:
                following = next(
                    (value for group in grouped[index + 1:] for value in group),
                    before_bytes,
                )
                maximum = mean = following
            else:
                maximum = mean = previous
        previous = maximum
        buckets.append(
            {
                "index": index,
                "start_fraction": index / count,
                "end_fraction": (index + 1) / count,
                "start_seconds": duration * index / count,
                "end_seconds": duration * (index + 1) / count,
                "max_rss_bytes": maximum,
                "mean_rss_bytes": mean,
                "sample_count": len(values),
                "carried_forward": carried_forward,
            }
        )
    return buckets


def _peak_reading(
    readings: Sequence[tuple[str, float, int]],
) -> tuple[int, float, str]:
    best_name, best_time, best_value = readings[0]
    for name, elapsed, value in readings[1:]:
        if value > best_value or (value == best_value and elapsed < best_time):
            best_name, best_time, best_value = name, elapsed, value
    return best_value, best_time, best_name


def _top_files(snapshot: tracemalloc.Snapshot, limit: int = 8) -> list[dict[str, Any]]:
    statistics = snapshot.statistics("filename")[:limit]
    return [
        {
            "file": statistic.traceback[0].filename if statistic.traceback else "unknown",
            "bytes": int(statistic.size),
            "blocks": int(statistic.count),
        }
        for statistic in statistics
    ]


def measure_recovery(
    database: Path,
    *,
    arm: str = "verify",
    interval_seconds: float = 0.1,
    buckets: int = 10,
    python_heap: bool = False,
) -> dict[str, Any]:
    """Recover one hybrid database and report the RSS timeline of the stage."""
    if arm not in ARMS:
        raise ValueError(f"arm must be one of: {', '.join(ARMS)}")
    if interval_seconds <= 0:
        raise ValueError("sampling interval must be positive")
    if buckets < 1:
        raise ValueError("bucket count must be positive")
    info = inspect_database(database)
    path = Path(str(info["path"]))
    gc.collect()
    # Warm the platform reader before tracing: the first RSS read imports ctypes
    # and builds the PSAPI bindings, and that allocation is not recovery memory.
    rss_before = _require_rss("before recovery")
    if python_heap:
        tracemalloc.start()
    traced_before = tracemalloc.get_traced_memory()[0] if python_heap else None
    sampler = _RssSampler(interval_seconds, process_rss_bytes)
    sampler.start()
    runs: dict[str, dict[str, Any]] = {}
    traced_peak: int | None = None
    traced_after: int | None = None
    traced_with_export: int | None = None
    top_files: list[dict[str, Any]] = []
    top_files_at_peak: list[dict[str, Any]] = []
    operation_seconds = 0.0
    after_recovery_at = 0.0
    after_verification_at = 0.0
    rss_after_recovery = rss_before
    rss_after_verification = rss_before
    try:
        if arm == "verify":
            recovered = recover_hybrid(path)
            operation_seconds = sampler.elapsed()
            rss_after_recovery = _require_rss("after recovery")
            after_recovery_at = operation_seconds
            raw_runs = recovered.get("runs")
            if not isinstance(raw_runs, dict):
                raise RuntimeError("independent recovery did not report runs")
            runs = {
                str(run_id): {str(key): value for key, value in record.items()}
                for run_id, record in raw_runs.items()
            }
            # The state is already released; this is the same instant.
            rss_after_verification = rss_after_recovery
            after_verification_at = operation_seconds
            if python_heap:
                traced_peak = tracemalloc.get_traced_memory()[1]
                traced_after = tracemalloc.get_traced_memory()[0]
                top_files = _top_files(tracemalloc.take_snapshot())
            del recovered
        else:
            with open_hybrid_manager(path) as manager:
                rss_after_recovery = _require_rss("after recovery")
                after_recovery_at = sampler.elapsed()
                for run_id in info["run_ids"]:
                    run = manager.get_run(run_id)
                    state = run.export_state(include_journal=False)
                    runs[run_id] = {
                        "status": run.status.value,
                        "current_tick": int(run.current_tick),
                        "market_revision": int(run.market_revision),
                        "head_sequence": int(info["head_sequences"][run_id]),
                        "state_fingerprint": _state_fingerprint(state),
                    }
                    if python_heap:
                        # Read the peak while the verification export exists: this
                        # copy is the transient half of the stage, not the state.
                        traced_with_export = tracemalloc.get_traced_memory()[0]
                        top_files_at_peak = _top_files(tracemalloc.take_snapshot())
                    # Hold the same digest as the verify arm, not the export copy.
                    del state
                operation_seconds = sampler.elapsed()
                rss_after_verification = _require_rss("after verification")
                after_verification_at = operation_seconds
                if python_heap:
                    traced_peak = tracemalloc.get_traced_memory()[1]
                    traced_after = tracemalloc.get_traced_memory()[0]
                    top_files = _top_files(tracemalloc.take_snapshot())
            del manager
        total_seconds = sampler.elapsed()
        sampler.stop()
        gc.collect()
        rss_released = _require_rss("after the recovered state is released")
        process_peak = process_peak_rss_bytes()
    finally:
        sampler.stop()
        if python_heap and tracemalloc.is_tracing():
            tracemalloc.stop()
    samples = [
        (max(0.0, elapsed), rss)
        for elapsed, rss in sampler.samples
        if elapsed <= operation_seconds
    ]
    readings: list[tuple[str, float, int]] = [("before", 0.0, rss_before)]
    readings.extend(("sample", elapsed, rss) for elapsed, rss in samples)
    readings.append(("after_recovery", after_recovery_at, rss_after_recovery))
    readings.append(("after_verification", after_verification_at, rss_after_verification))
    readings.append(("released", operation_seconds, rss_released))
    peak_bytes, peak_at, peak_reading = _peak_reading(readings)
    if operation_seconds > 0:
        peak_fraction = min(1.0, peak_at / operation_seconds)
    else:
        peak_fraction = 0.0
    retained_from = rss_after_verification if arm == "hold" else rss_released
    state_built_at: float | None = after_recovery_at if arm == "hold" else None
    verification_seconds: float | None = (
        operation_seconds - after_recovery_at if arm == "hold" else None
    )
    return {
        "schema": SCHEMA,
        "arm": arm,
        "database": info,
        "sampling": {
            "interval_seconds": interval_seconds,
            "sample_count": len(samples),
            "raw_sample_count": len(sampler.samples),
            "operation_seconds": operation_seconds,
            "total_seconds": total_seconds,
            # Only the hold arm can separate replay from the final export+digest:
            # recover_hybrid does both inside one call.
            "state_built_at_seconds": state_built_at,
            "state_built_fraction": (
                state_built_at / operation_seconds
                if state_built_at is not None and operation_seconds > 0
                else None
            ),
            "verification_seconds": verification_seconds,
        },
        "rss_before_bytes": rss_before,
        "rss_peak_bytes": peak_bytes,
        "rss_peak_at_seconds": peak_at,
        "rss_peak_time_fraction": peak_fraction,
        "rss_peak_reading": peak_reading,
        "rss_after_recovery_bytes": rss_after_recovery,
        "rss_after_verification_bytes": rss_after_verification,
        "rss_released_bytes": rss_released,
        "rss_retained_bytes": max(0, retained_from - rss_before),
        "retained_definition": (
            "held_state_and_store" if arm == "hold" else "post_release_residue"
        ),
        "peak_process_working_set_bytes": process_peak,
        "recovered_run_count": len(runs),
        "recovered_runs": runs,
        "python_heap": {
            "enabled": python_heap,
            "traced_before_bytes": traced_before,
            "traced_peak_bytes": traced_peak,
            "traced_with_export_bytes": traced_with_export,
            "traced_after_bytes": traced_after,
            "traced_retained_bytes": (
                max(0, traced_after - traced_before)
                if traced_before is not None and traced_after is not None
                else None
            ),
            "traced_export_copy_bytes": (
                max(0, traced_with_export - traced_after)
                if traced_with_export is not None and traced_after is not None
                else None
            ),
            "top_files": top_files,
            "top_files_at_peak": top_files_at_peak,
            "unit": "python_heap_bytes_not_process_rss",
        },
        "buckets": _time_buckets(
            samples,
            duration_seconds=operation_seconds,
            count=buckets,
            before_bytes=rss_before,
            after_bytes=rss_after_verification,
        ),
    }


def build_hybrid_fixture(
    database: Path,
    *,
    actions: int = 5000,
    workload: str = "resting",
    seal_percent: int = 90,
) -> dict[str, Any]:
    """Build a disposable single-run hybrid candidate with a sealed prefix.

    The V8 source comes from the persistent profiler; the candidate is written
    directly from that consistent snapshot, so the fixture has the same
    business evidence as a profile run and no hand-written rows.
    """
    if isinstance(actions, bool) or not isinstance(actions, int) or actions <= 0:
        raise ValueError("actions must be a positive integer")
    if workload not in WORKLOADS:
        raise ValueError(f"workload must be one of: {', '.join(WORKLOADS)}")
    if workload != "resting" and actions % 2:
        raise ValueError("non-resting workloads commit two actions per matched pair")
    if isinstance(seal_percent, bool) or not 1 <= seal_percent <= 99:
        raise ValueError("seal_percent must be between 1 and 99")
    target = database.resolve()
    if target.exists():
        raise FileExistsError(f"refusing to overwrite existing database: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    source = target.with_name(target.name + ".v8")
    for suffix in ("", *_SIDECAR_SUFFIXES):
        Path(str(source) + suffix).unlink(missing_ok=True)
    pairs = actions if workload == "resting" else actions // 2
    profile_report = _profile_persistent(source, pairs, workload)
    reported_actions = profile_report["actions"]
    if not isinstance(reported_actions, int) or reported_actions != actions:
        raise RuntimeError("profile fixture action count differs from the request")
    source_info = inspect_database(source)
    head = source_info["head_sequences"].get(RUN_ID)
    if not isinstance(head, int):
        raise RuntimeError("profile fixture did not keep the expected run")
    sealed_through = max(1, head * seal_percent // 100)
    build = build_hybrid_direct(source, target, RUN_ID, through_sequence=sealed_through)
    for suffix in ("", *_SIDECAR_SUFFIXES):
        Path(str(source) + suffix).unlink(missing_ok=True)
    return {
        "actions": actions,
        "workload": workload,
        "pairs": pairs,
        "seal_percent": seal_percent,
        "source_head_sequence": head,
        "sealed_through_sequence": sealed_through,
        "hot_sequence_count": head - sealed_through,
        "exact_raw_evidence_match": build.get("exact_raw_evidence_match"),
        "exact_metadata_match": build.get("exact_metadata_match"),
        "database": inspect_database(target),
    }


def run_measurements(
    database: Path,
    *,
    arms: Sequence[str] = ("verify",),
    interval_seconds: float = 0.1,
    buckets: int = 10,
    python_heap: bool = False,
) -> dict[str, Any]:
    """Measure each requested arm and return one JSON-serializable report."""
    selected = tuple(arms)
    if not selected:
        raise ValueError("at least one arm is required")
    for arm in selected:
        if arm not in ARMS:
            raise ValueError(f"arm must be one of: {', '.join(ARMS)}")
    return {
        "schema": SCHEMA,
        "database": inspect_database(database),
        "arms": {
            arm: measure_recovery(
                database,
                arm=arm,
                interval_seconds=interval_seconds,
                buckets=buckets,
                python_heap=python_heap,
            )
            for arm in selected
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marketworld-recovery-memory",
        description="Attribute hybrid recovery memory to state and verification buffers.",
    )
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--arm", choices=(*ARMS, "both"), default="verify")
    parser.add_argument(
        "--interval", type=float, default=0.1, help="RSS sampling interval in seconds",
    )
    parser.add_argument("--buckets", type=int, default=10)
    parser.add_argument(
        "--python-heap", action="store_true",
        help="trace the Python heap as well (separate unit; slower and it inflates RSS)",
    )
    parser.add_argument(
        "--build-actions", type=int, default=0,
        help="build a disposable resting hybrid fixture with this many actions first",
    )
    parser.add_argument("--build-workload", choices=WORKLOADS, default="resting")
    parser.add_argument("--seal-percent", type=int, default=90)
    parser.add_argument("--output", type=Path, default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    fixture: dict[str, Any] | None = None
    if arguments.build_actions:
        fixture = build_hybrid_fixture(
            arguments.database,
            actions=arguments.build_actions,
            workload=arguments.build_workload,
            seal_percent=arguments.seal_percent,
        )
    report = run_measurements(
        arguments.database,
        arms=("verify", "hold") if arguments.arm == "both" else (arguments.arm,),
        interval_seconds=arguments.interval,
        buckets=arguments.buckets,
        python_heap=bool(arguments.python_heap),
    )
    if fixture is not None:
        report["fixture"] = fixture
    text = json.dumps(report, indent=2, sort_keys=True)
    if arguments.output is not None:
        arguments.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
