"""Deterministic end-to-end performance and storage profiler.

Run with:
    python -m marketworld.benchmarks.profile --pairs 1000

The profile intentionally measures both the in-memory market path and the
SQLite-backed participant gateway so engine cost can be distinguished from
persistence and recovery cost.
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
PROFILE_VERSION = 3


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
    """Return process peak RSS where the stdlib exposes it."""
    try:
        import resource
    except ImportError:
        return None
    peak = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    # Linux and most BSDs report KiB; macOS reports bytes.
    return peak if sys.platform == "darwin" else peak * 1024


def _config(run_id: str) -> ExperimentConfig:
    return ExperimentConfig(
        run_id=run_id,
        seed=20261130,
        instruments=(
            InstrumentSpec(
                INSTRUMENT_ID,
                "MarketWorld profiling instrument",
                initial_price_ticks=PRICE_TICKS,
            ),
        ),
        duration_ticks=10,
        fee_bps=0,
    )


def _profile_in_memory(pairs: int) -> dict[str, object]:
    run = ExperimentRun(_config("profile-memory"))
    run.register_participant("buyer", cash_minor=PRICE_TICKS * pairs + 1)
    run.register_participant("seller", positions={INSTRUMENT_ID: pairs})
    run.start()

    samples: list[int] = []
    trades = 0
    started = time.perf_counter()
    for index in range(pairs):
        ask = Order(
            f"memory-ask-{index}",
            "seller",
            INSTRUMENT_ID,
            Side.SELL,
            PRICE_TICKS,
            1,
            0,
        )
        before = time.perf_counter_ns()
        run.submit_order(ask)
        samples.append(time.perf_counter_ns() - before)

        bid = Order(
            f"memory-bid-{index}",
            "buyer",
            INSTRUMENT_ID,
            Side.BUY,
            PRICE_TICKS,
            1,
            0,
        )
        before = time.perf_counter_ns()
        trades += len(run.submit_order(bid))
        samples.append(time.perf_counter_ns() - before)

    elapsed = time.perf_counter() - started
    buyer = run.account("buyer")
    seller = run.account("seller")
    if trades != pairs or buyer.positions.get(INSTRUMENT_ID, 0) != pairs:
        raise RuntimeError("in-memory benchmark workload did not settle as expected")
    if seller.positions.get(INSTRUMENT_ID, 0) != 0:
        raise RuntimeError("in-memory benchmark seller inventory is inconsistent")

    action_count = pairs * 2
    return {
        "elapsed_seconds": elapsed,
        "actions": action_count,
        "trades": trades,
        "actions_per_second": action_count / elapsed if elapsed else 0.0,
        "trades_per_second": trades / elapsed if elapsed else 0.0,
        "action_latency": _latency_summary(samples),
    }


def _profile_persistent(database_path: Path, pairs: int) -> dict[str, object]:
    store = SQLiteStore(database_path)
    recovered_store: SQLiteStore | None = None
    store_closed = False
    try:
        manager = RunManager(store)
        manager.create_run(_config("profile-persisted"))
        buyer_token = manager.register_participant(
            "profile-persisted", "buyer", cash_minor=PRICE_TICKS * pairs + 1
        )
        seller_token = manager.register_participant(
            "profile-persisted", "seller", positions={INSTRUMENT_ID: pairs}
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
            before = time.perf_counter_ns()
            manager.submit_order(
                seller,
                f"ask-action-{index}",
                f"persisted-ask-{index}",
                INSTRUMENT_ID,
                Side.SELL,
                PRICE_TICKS,
                1,
            )
            samples.append(time.perf_counter_ns() - before)

            before = time.perf_counter_ns()
            receipt = manager.submit_order(
                buyer,
                f"bid-action-{index}",
                f"persisted-bid-{index}",
                INSTRUMENT_ID,
                Side.BUY,
                PRICE_TICKS,
                1,
            )
            samples.append(time.perf_counter_ns() - before)
            trades += len(receipt.trades)
        elapsed = time.perf_counter() - started
        _, action_peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        action_count = pairs * 2
        buyer_account = manager.get_run("profile-persisted").account("buyer")
        seller_account = manager.get_run("profile-persisted").account("seller")
        if trades != pairs or buyer_account.positions.get(INSTRUMENT_ID, 0) != pairs:
            raise RuntimeError("persistent benchmark workload did not settle as expected")
        if seller_account.positions.get(INSTRUMENT_ID, 0) != 0:
            raise RuntimeError("persistent benchmark seller inventory is inconsistent")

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
        if recovered_buyer.positions.get(INSTRUMENT_ID, 0) != pairs:
            raise RuntimeError("recovered buyer position differs from the expected result")
        if recovered_seller.positions.get(INSTRUMENT_ID, 0) != 0:
            raise RuntimeError("recovered seller position differs from the expected result")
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


def run_profile(database_path: Path, pairs: int) -> dict[str, object]:
    """Run equivalent in-memory and durable matched-order workloads."""
    if pairs <= 0:
        raise ValueError("pairs must be positive")
    if database_path.exists():
        raise FileExistsError(f"refusing to overwrite existing database: {database_path}")
    database_path.parent.mkdir(parents=True, exist_ok=True)

    memory_result = _profile_in_memory(pairs)
    persistent_result = _profile_persistent(database_path, pairs)
    return {
        "profile_version": PROFILE_VERSION,
        "workload": {
            "matched_pairs": pairs,
            "actions": pairs * 2,
            "expected_trades": pairs,
            "instrument_count": 1,
            "participant_count": 2,
            "price_ticks": PRICE_TICKS,
            "fee_bps": 0,
            "logical_tick": 0,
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
                "Market-only and SQLite gateway results use the same deterministic "
                "matched-order workload."
            ),
            (
                "Action latency includes Python gateway, in-memory matching, and "
                "(for SQLite) durable receipt writes."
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
                "This synthetic profile is a repeatable baseline, not a claim that "
                "the 30-day/one-hour target has been met."
            ),
        ],
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Profile MarketWorld performance and storage.")
    parser.add_argument("--pairs", type=int, default=1000, help="matched ask/bid pairs to execute")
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
        report = run_profile(args.database.expanduser().resolve(), args.pairs)
    else:
        with tempfile.TemporaryDirectory(prefix="marketworld-profile-") as directory:
            report = run_profile(Path(directory) / "profile.sqlite3", args.pairs)

    output = json.dumps(report, indent=2, sort_keys=True)
    if args.json_output is not None:
        output_path = args.json_output.expanduser().resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(output + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
