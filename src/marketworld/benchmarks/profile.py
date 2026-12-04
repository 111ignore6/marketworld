"""Deterministic end-to-end performance and storage profiler.

Run with:
    python -m marketworld.benchmarks.profile --pairs 1000 --workload matched

The profile measures both the in-memory market path and the SQLite-backed
participant gateway. Workload shapes isolate matching, resting-book growth,
cancellation churn, and multi-instrument overhead.
"""

from __future__ import annotations  # noqa: I001

import argparse
import json
import os
import platform
import sqlite3
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Sequence
from pathlib import Path

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Order, Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun
from marketworld.storage.sqlite import SQLiteStore


INSTRUMENT_ID = "MW-PROFILE"
PRICE_TICKS = 10_000
PROFILE_VERSION = 6
WORKLOADS = ("matched", "resting", "cancel", "multi")


def percentile(samples: Sequence[int], percentile_value: float) -> int:
    """Return a nearest-rank percentile from integer nanosecond samples."""
    if not samples:
        raise ValueError("percentile requires at least one sample")
    if not 0 <= percentile_value <= 100:
        raise ValueError("percentile must be between 0 and 100")
    ordered = sorted(samples)
    rank = max(1, int((percentile_value * len(ordered) + 99.999999) // 100))
    return ordered[min(rank - 1, len(ordered) - 1)]


def sqlite_file_sizes(database_path: Path) -> dict[str, int]:
    """Report actual main database, WAL, and shared-memory file sizes."""
    paths = {
        "database_bytes": database_path,
        "wal_bytes": Path(f"{database_path}-wal"),
        "shm_bytes": Path(f"{database_path}-shm"),
    }
    return {
        name: path.stat().st_size if path.exists() else 0
        for name, path in paths.items()
    }


def _latency_summary(samples: Sequence[int]) -> dict[str, int]:
    return {
        "p50_ns": percentile(samples, 50),
        "p95_ns": percentile(samples, 95),
        "p99_ns": percentile(samples, 99),
        "max_ns": max(samples),
    }


def _rss_peak_bytes() -> int | None:
    """Return process peak resident memory where the platform exposes it."""
    if sys.platform == "win32":
        # The resource module is absent on Windows. The process working set
        # peak is the closest native equivalent to ru_maxrss and uses only the
        # standard library, so hosted Windows profiles report real RSS too.
        import ctypes
        from ctypes import wintypes

        class _ProcessMemoryCountersEx(ctypes.Structure):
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

        counters = _ProcessMemoryCountersEx()
        counters.cb = ctypes.sizeof(counters)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        get_process_memory_info = psapi.GetProcessMemoryInfo
        get_process_memory_info.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_ProcessMemoryCountersEx),
            wintypes.DWORD,
        ]
        get_process_memory_info.restype = wintypes.BOOL
        if not get_process_memory_info(
            kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb,
        ):
            return None
        return int(counters.PeakWorkingSetSize)
    try:
        import resource
    except ImportError:
        return None
    peak = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    # Linux and most BSDs report KiB; macOS reports bytes.
    return peak if sys.platform == "darwin" else peak * 1024


def _instrument_ids(workload: str) -> tuple[str, ...]:
    if workload not in WORKLOADS:
        raise ValueError(f"unsupported workload: {workload}")
    if workload == "multi":
        return tuple(f"{INSTRUMENT_ID}-{index:02d}" for index in range(4))
    return (INSTRUMENT_ID,)


def _position_allocations(
    pairs: int, instrument_ids: Sequence[str]
) -> dict[str, int]:
    base, remainder = divmod(pairs, len(instrument_ids))
    return {
        instrument_id: quantity
        for index, instrument_id in enumerate(instrument_ids)
        if (quantity := base + int(index < remainder)) > 0
    }


def _action_count(pairs: int, workload: str) -> int:
    return pairs if workload == "resting" else pairs * 2


def _config(run_id: str, instrument_ids: Sequence[str]) -> ExperimentConfig:
    return ExperimentConfig(
        run_id=run_id,
        seed=20261130,
        instruments=tuple(
            InstrumentSpec(
                instrument_id,
                f"MarketWorld profiling instrument {index + 1}",
                initial_price_ticks=PRICE_TICKS,
            )
            for index, instrument_id in enumerate(instrument_ids)
        ),
        duration_ticks=10,
        fee_bps=0,
    )


def _assert_account_state(
    buyer_positions: dict[str, int],
    seller_positions: dict[str, int],
    seller_reserved: dict[str, int],
    pairs: int,
    workload: str,
    allocations: dict[str, int],
) -> dict[str, int]:
    if workload in {"matched", "multi"}:
        expected_buyer = allocations
        expected_seller = {key: 0 for key in allocations}
        expected_reserved = {key: 0 for key in allocations}
    elif workload == "resting":
        expected_buyer = {key: 0 for key in allocations}
        expected_seller = allocations
        expected_reserved = allocations
    else:
        expected_buyer = {key: 0 for key in allocations}
        expected_seller = allocations
        expected_reserved = {key: 0 for key in allocations}

    for instrument_id in allocations:
        if buyer_positions.get(instrument_id, 0) != expected_buyer[instrument_id]:
            raise RuntimeError(
                f"buyer position mismatch for {instrument_id}: "
                f"{buyer_positions.get(instrument_id, 0)}"
            )
        if seller_positions.get(instrument_id, 0) != expected_seller[instrument_id]:
            raise RuntimeError(
                f"seller position mismatch for {instrument_id}: "
                f"{seller_positions.get(instrument_id, 0)}"
            )
        if seller_reserved.get(instrument_id, 0) != expected_reserved[instrument_id]:
            raise RuntimeError(
                f"seller reservation mismatch for {instrument_id}: "
                f"{seller_reserved.get(instrument_id, 0)}"
            )

    return {
        "buyer_position_quantity": sum(buyer_positions.values()),
        "seller_position_quantity": sum(seller_positions.values()),
        "seller_reserved_quantity": sum(seller_reserved.values()),
        "expected_open_order_quantity": pairs if workload == "resting" else 0,
    }


def _profile_in_memory(pairs: int, workload: str) -> dict[str, object]:
    instrument_ids = _instrument_ids(workload)
    allocations = _position_allocations(pairs, instrument_ids)
    run = ExperimentRun(_config("profile-memory", instrument_ids))
    run.register_participant("buyer", cash_minor=PRICE_TICKS * pairs + 1)
    run.register_participant("seller", positions=allocations)
    run.start()

    samples: list[int] = []
    trades = 0
    started = time.perf_counter()

    for index in range(pairs):
        instrument_id = instrument_ids[index % len(instrument_ids)]
        ask = Order(
            f"memory-ask-{index}",
            "seller",
            instrument_id,
            Side.SELL,
            PRICE_TICKS,
            1,
            0,
        )
        before = time.perf_counter_ns()
        run.submit_order(ask)
        samples.append(time.perf_counter_ns() - before)

        if workload in {"matched", "multi"}:
            bid = Order(
                f"memory-bid-{index}",
                "buyer",
                instrument_id,
                Side.BUY,
                PRICE_TICKS,
                1,
                0,
            )
            before = time.perf_counter_ns()
            trades += len(run.submit_order(bid))
            samples.append(time.perf_counter_ns() - before)

    if workload == "cancel":
        for index in range(pairs):
            before = time.perf_counter_ns()
            run.cancel_order(f"memory-ask-{index}", participant_id="seller")
            samples.append(time.perf_counter_ns() - before)

    elapsed = time.perf_counter() - started
    buyer = run.account("buyer")
    seller = run.account("seller")
    state = _assert_account_state(
        buyer.positions,
        seller.positions,
        seller.reserved_positions,
        pairs,
        workload,
        allocations,
    )
    action_count = _action_count(pairs, workload)
    if len(samples) != action_count or run.market_revision != action_count:
        raise RuntimeError("in-memory benchmark action count is inconsistent")
    if trades != (pairs if workload in {"matched", "multi"} else 0):
        raise RuntimeError("in-memory benchmark trade count is inconsistent")

    return {
        "elapsed_seconds": elapsed,
        "actions": action_count,
        "trades": trades,
        "actions_per_second": action_count / elapsed if elapsed else 0.0,
        "trades_per_second": trades / elapsed if elapsed else 0.0,
        "action_latency": _latency_summary(samples),
        "account_state": state,
    }


def _profile_persistent(
    database_path: Path, pairs: int, workload: str
) -> dict[str, object]:
    instrument_ids = _instrument_ids(workload)
    allocations = _position_allocations(pairs, instrument_ids)
    store = SQLiteStore(database_path)
    recovered_store: SQLiteStore | None = None
    store_closed = False
    try:
        manager = RunManager(store)
        manager.create_run(_config("profile-persisted", instrument_ids))
        buyer_token = manager.register_participant(
            "profile-persisted", "buyer", cash_minor=PRICE_TICKS * pairs + 1
        )
        seller_token = manager.register_participant(
            "profile-persisted", "seller", positions=allocations
        )
        buyer = manager.authenticate("profile-persisted", buyer_token)
        seller = manager.authenticate("profile-persisted", seller_token)
        manager.start_run("profile-persisted")

        baseline_stats = store.database_stats()
        samples: list[int] = []
        trades = 0
        tracemalloc.start()
        started = time.perf_counter()

        for index in range(pairs):
            instrument_id = instrument_ids[index % len(instrument_ids)]
            before = time.perf_counter_ns()
            manager.submit_order(
                seller,
                f"ask-action-{index}",
                f"persisted-ask-{index}",
                instrument_id,
                Side.SELL,
                PRICE_TICKS,
                1,
            )
            samples.append(time.perf_counter_ns() - before)

            if workload in {"matched", "multi"}:
                before = time.perf_counter_ns()
                receipt = manager.submit_order(
                    buyer,
                    f"bid-action-{index}",
                    f"persisted-bid-{index}",
                    instrument_id,
                    Side.BUY,
                    PRICE_TICKS,
                    1,
                )
                samples.append(time.perf_counter_ns() - before)
                trades += len(receipt.trades)

        if workload == "cancel":
            for index in range(pairs):
                before = time.perf_counter_ns()
                receipt = manager.cancel_order(
                    seller, f"cancel-action-{index}", f"persisted-ask-{index}"
                )
                samples.append(time.perf_counter_ns() - before)
                if not receipt.accepted:
                    raise RuntimeError("cancellation workload produced a rejected action")

        elapsed = time.perf_counter() - started
        _, action_peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        action_count = _action_count(pairs, workload)
        live_run = manager.get_run("profile-persisted")
        live_buyer = live_run.account("buyer")
        live_seller = live_run.account("seller")
        state = _assert_account_state(
            live_buyer.positions,
            live_seller.positions,
            live_seller.reserved_positions,
            pairs,
            workload,
            allocations,
        )
        if len(samples) != action_count or trades != (
            pairs if workload in {"matched", "multi"} else 0
        ):
            raise RuntimeError("persistent benchmark action/trade count is inconsistent")
        if live_run.market_revision != action_count:
            raise RuntimeError("persistent benchmark market revision is inconsistent")

        after_actions_stats = store.database_stats()
        after_actions_object_bytes = store.storage_object_bytes()
        after_actions_files = sqlite_file_sizes(database_path)

        tracemalloc.start()
        verify_started = time.perf_counter()
        hash_chain_valid = store.verify_hash_chain("profile-persisted")
        verify_seconds = time.perf_counter() - verify_started
        _, verify_peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        if not hash_chain_valid:
            raise RuntimeError("profile run hash chain failed verification")

        checkpoint_result = store.checkpoint_wal("PASSIVE")
        after_checkpoint_files = sqlite_file_sizes(database_path)
        store.close()
        store_closed = True
        after_close_files = sqlite_file_sizes(database_path)

        tracemalloc.start()
        recovery_started = time.perf_counter()
        recovered_store = SQLiteStore(database_path)
        recovered_manager = RunManager(recovered_store)
        recovery_seconds = time.perf_counter() - recovery_started
        _, recovery_peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        recovered_run = recovered_manager.get_run("profile-persisted")
        recovered_buyer = recovered_run.account("buyer")
        recovered_seller = recovered_run.account("seller")
        recovered_state = _assert_account_state(
            recovered_buyer.positions,
            recovered_seller.positions,
            recovered_seller.reserved_positions,
            pairs,
            workload,
            allocations,
        )
        if recovered_state != state:
            raise RuntimeError("recovered account state differs from the live state")
        if recovered_run.market_revision != action_count:
            raise RuntimeError("recovered market revision differs from the expected result")

        final_stats = recovered_store.database_stats()
        final_object_bytes = recovered_store.storage_object_bytes()
        final_files = sqlite_file_sizes(database_path)
        recovered_store.close()
        recovered_store = None

        final_database_bytes = int(final_files["database_bytes"])
        baseline_allocated_bytes = int(baseline_stats["allocated_bytes"])
        incremental_database_bytes = max(
            0, final_database_bytes - baseline_allocated_bytes
        )
        return {
            "elapsed_seconds": elapsed,
            "actions": action_count,
            "trades": trades,
            "actions_per_second": action_count / elapsed if elapsed else 0.0,
            "trades_per_second": trades / elapsed if elapsed else 0.0,
            "action_latency": _latency_summary(samples),
            "python_traced_peak_bytes_during_actions": action_peak_bytes,
            "account_state": state,
            "hash_chain_verification": {
                "valid": hash_chain_valid,
                "elapsed_seconds": verify_seconds,
                "python_traced_peak_bytes": verify_peak_bytes,
            },
            "recovery": {
                "elapsed_seconds": recovery_seconds,
                "actions_replayed_per_second": (
                    action_count / recovery_seconds if recovery_seconds else 0.0
                ),
                "python_traced_peak_bytes": recovery_peak_bytes,
                "recovered_market_revision": recovered_run.market_revision,
            },
            "storage": {
                "baseline_allocated_bytes": baseline_allocated_bytes,
                "after_actions_allocated_bytes": after_actions_stats["allocated_bytes"],
                "after_actions_files": after_actions_files,
                "after_passive_checkpoint_files": after_checkpoint_files,
                "wal_checkpoint_passive_result": list(checkpoint_result),
                "after_close_files": after_close_files,
                "final_database_stats": final_stats,
                "after_actions_object_bytes": after_actions_object_bytes,
                "final_object_bytes": final_object_bytes,
                "final_files": final_files,
                "incremental_database_bytes": incremental_database_bytes,
                "incremental_database_bytes_per_action": (
                    incremental_database_bytes / action_count
                ),
                "incremental_database_bytes_per_trade": (
                    incremental_database_bytes / trades if trades else None
                ),
            },
        }
    finally:
        if recovered_store is not None:
            recovered_store.close()
        if not store_closed:
            store.close()


def run_profile(
    database_path: Path, pairs: int, workload: str = "matched"
) -> dict[str, object]:
    """Run equivalent in-memory and durable workloads for a selected market shape."""
    if isinstance(pairs, bool) or not isinstance(pairs, int) or pairs <= 0:
        raise ValueError("pairs must be a positive integer")
    if workload not in WORKLOADS:
        raise ValueError(f"workload must be one of: {', '.join(WORKLOADS)}")
    if database_path.exists():
        raise FileExistsError(f"refusing to overwrite existing database: {database_path}")
    database_path.parent.mkdir(parents=True, exist_ok=True)

    instrument_ids = _instrument_ids(workload)
    action_count = _action_count(pairs, workload)
    memory_result = _profile_in_memory(pairs, workload)
    persistent_result = _profile_persistent(database_path, pairs, workload)
    return {
        "profile_version": PROFILE_VERSION,
        "workload": {
            "mode": workload,
            "matched_pairs_or_orders": pairs,
            "actions": action_count,
            "expected_trades": pairs if workload in {"matched", "multi"} else 0,
            "instrument_count": len(instrument_ids),
            "instrument_ids": list(instrument_ids),
            "participant_count": 2,
            "price_ticks": PRICE_TICKS,
            "fee_bps": 0,
            "logical_tick": 0,
            "notes": {
                "matched": "One resting ask followed by one crossing bid per pair.",
                "resting": "All asks remain open; no crossing orders are submitted.",
                "cancel": "All asks are posted first, then cancelled in a second pass.",
                "multi": "Matched pairs are distributed round-robin across four instruments.",
            }[workload],
        },
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
            "sqlite": sqlite3.sqlite_version,
            "github_sha": os.environ.get("GITHUB_SHA"),
        },
        "in_memory_market": memory_result,
        "sqlite_gateway": persistent_result,
        "process_peak_rss_bytes": _rss_peak_bytes(),
        "measurement_notes": [
            (
                "The in-memory and SQLite gateway profiles use the same deterministic "
                "workload shape and participant actions."
            ),
            (
                "Action latency includes Python gateway, in-memory matching, and "
                "for SQLite, durable receipt writes."
            ),
            (
                "Incremental database bytes are the final main database file size "
                "minus the allocated size before the action workload; WAL and SHM "
                "are reported separately."
            ),
            (
                "Python traced memory excludes native SQLite allocations; process "
                "peak RSS is reported separately when supported."
            ),
            (
                "These synthetic profiles isolate workload shapes; they do not "
                "certify the 30-day/one-hour target or realistic market behavior."
            ),
        ],
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Profile MarketWorld performance and storage."
    )
    parser.add_argument(
        "--pairs", type=int, default=1000,
        help="matched pairs, resting orders, or order/cancel pairs to execute",
    )
    parser.add_argument(
        "--workload", choices=WORKLOADS, default="matched",
        help="market workload shape to profile",
    )
    parser.add_argument(
        "--database",
        type=Path,
        help="new SQLite database path to retain; omitted uses a temporary database",
    )
    parser.add_argument(
        "--json-output",
        type=Path,
        help="optional path for the machine-readable JSON report",
    )
    args = parser.parse_args(argv)

    if args.database is not None:
        report = run_profile(
            args.database.expanduser().resolve(), args.pairs, args.workload
        )
    else:
        with tempfile.TemporaryDirectory(prefix="marketworld-profile-") as directory:
            report = run_profile(
                Path(directory) / "profile.sqlite3", args.pairs, args.workload
            )

    output = json.dumps(report, indent=2, sort_keys=True)
    if args.json_output is not None:
        output_path = args.json_output.expanduser().resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(output + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
