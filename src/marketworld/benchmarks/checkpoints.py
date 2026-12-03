"""Deterministic checkpoint creation and recovery profiler.

Run with:
    python -m marketworld.benchmarks.checkpoints --pairs 1000

The benchmark builds one durable run, checkpoints halfway through its action
history, and compares recovery from the valid checkpoint with full replay of
the exact same timeline after deliberately invalidating only the checkpoint
blob in a disposable database copy. Both paths still verify the complete
hash chain; the comparison isolates the benefit of skipping simulation replay.
"""

from __future__ import annotations  # noqa: I001

import argparse
import gc
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Mapping, Sequence
from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import (
    ActionReceipt,
    ParticipantPrincipal,
    RunManager,
)
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun
from marketworld.runs.checkpoint import checkpoint_uncompressed_size
from marketworld.storage.sqlite import SQLiteStore


RUN_ID = "checkpoint-profile"
INSTRUMENT_ID = "MW-CHECKPOINT"
PRICE_TICKS = 10_000
PROFILE_VERSION = 10


class _TimedSQLiteStore(SQLiteStore):
    """Measure full evidence-chain verification performed during recovery."""

    def __init__(self, path: Path) -> None:
        self.hash_verification_seconds = 0.0
        super().__init__(path)

    def verify_hash_chain(self, run_id: str) -> bool:
        started = time.perf_counter()
        try:
            return super().verify_hash_chain(run_id)
        finally:
            self.hash_verification_seconds += time.perf_counter() - started


class _CountingRunManager(RunManager):
    """Count action commands that recovery actually re-executes."""

    def __init__(self, store: SQLiteStore) -> None:
        self.replayed_actions = 0
        super().__init__(store)

    def _execute_action(
        self,
        run: ExperimentRun,
        principal: ParticipantPrincipal,
        action_id: str,
        payload: Mapping[str, Any],
    ) -> ActionReceipt:
        self.replayed_actions += 1
        return super()._execute_action(run, principal, action_id, payload)


def _state_fingerprint(state: dict[str, object]) -> str:
    """Hash canonical JSON incrementally without materializing another full copy."""
    encoder = json.JSONEncoder(
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    digest = sha256()
    for chunk in encoder.iterencode(state):
        digest.update(chunk.encode("utf-8"))
    return digest.hexdigest()


def _peak_rss_bytes() -> int | None:
    """Return this process' peak RSS where the platform exposes it."""
    if sys.platform == "win32":
        return None
    try:
        import resource
    except ImportError:
        return None
    peak = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    # Linux and most BSDs report KiB; macOS reports bytes.
    return peak if sys.platform == "darwin" else peak * 1024


def _current_rss_bytes() -> int | None:
    """Read current resident memory on Linux without adding a runtime dependency."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        resident_pages = int(Path("/proc/self/statm").read_text().split()[1])
        return resident_pages * int(os.sysconf("SC_PAGE_SIZE"))
    except (OSError, IndexError, ValueError):
        return None


def _malloc_trim() -> bool | None:
    """Ask glibc to return free heap pages; diagnostic only, never production behavior."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        import ctypes

        libc = ctypes.CDLL(None)
        trim = libc.malloc_trim
        trim.argtypes = [ctypes.c_size_t]
        trim.restype = ctypes.c_int
        return bool(trim(0))
    except (AttributeError, OSError):
        return None


def _config() -> ExperimentConfig:
    return ExperimentConfig(
        run_id=RUN_ID,
        seed=20261201,
        instruments=(
            InstrumentSpec(
                INSTRUMENT_ID,
                "MarketWorld checkpoint profiling instrument",
                initial_price_ticks=PRICE_TICKS,
            ),
        ),
        duration_ticks=10,
        fee_bps=0,
    )


def _execute_pairs(manager: RunManager, pairs: range, buyer: ParticipantPrincipal,
                   seller: ParticipantPrincipal) -> int:
    """Execute deterministic one-lot matches and return the number of trades."""
    trades = 0
    for index in pairs:
        manager.submit_order(
            seller,
            f"ask-action-{index}",
            f"ask-{index}",
            INSTRUMENT_ID,
            Side.SELL,
            PRICE_TICKS,
            1,
        )
        receipt = manager.submit_order(
            buyer,
            f"bid-action-{index}",
            f"bid-{index}",
            INSTRUMENT_ID,
            Side.BUY,
            PRICE_TICKS,
            1,
        )
        trades += len(receipt.trades)
    return trades


def _prepare_database(database_path: Path, pairs: int) -> dict[str, object]:
    """Build the shared timeline and persist a checkpoint halfway through it."""
    store = SQLiteStore(database_path)
    try:
        manager = RunManager(store)
        manager.create_run(_config())
        buyer_token = manager.register_participant(
            RUN_ID, "buyer", cash_minor=PRICE_TICKS * pairs + 1
        )
        seller_token = manager.register_participant(
            RUN_ID, "seller", positions={INSTRUMENT_ID: pairs}
        )
        buyer = manager.authenticate(RUN_ID, buyer_token)
        seller = manager.authenticate(RUN_ID, seller_token)
        manager.start_run(RUN_ID)

        prefix_pairs = pairs // 2
        prefix_trades = _execute_pairs(
            manager, range(prefix_pairs), buyer, seller
        )
        if prefix_trades != prefix_pairs:
            raise RuntimeError("checkpoint prefix did not settle every expected trade")

        # Flush the prefix WAL before measuring page/file growth. Otherwise a
        # preallocated WAL can hide the checkpoint's actual database footprint.
        store.checkpoint_wal("TRUNCATE")
        before_stats = store.database_stats()
        tracing_started = not tracemalloc.is_tracing()
        if tracing_started:
            tracemalloc.start()
        try:
            tracemalloc.reset_peak()
            checkpoint_started = time.perf_counter_ns()
            checkpoint_sequence = manager.checkpoint_run(RUN_ID)
            checkpoint_elapsed_ns = time.perf_counter_ns() - checkpoint_started
            _, checkpoint_peak_bytes = tracemalloc.get_traced_memory()
        finally:
            if tracing_started:
                tracemalloc.stop()

        store.checkpoint_wal("TRUNCATE")
        after_stats = store.database_stats()
        checkpoint = store.latest_checkpoint(RUN_ID)
        if checkpoint is None or checkpoint["valid"] is not True:
            raise RuntimeError("newly written checkpoint failed its blob digest check")
        blob = checkpoint["state_blob"]
        if not isinstance(blob, bytes):
            raise RuntimeError("checkpoint storage did not return a byte blob")
        compression = checkpoint["compression"]
        if not isinstance(compression, str):
            raise RuntimeError("checkpoint storage returned an invalid codec label")
        uncompressed_bytes = checkpoint_uncompressed_size(blob, compression)

        suffix_trades = _execute_pairs(
            manager, range(prefix_pairs, pairs), buyer, seller
        )
        if suffix_trades != pairs - prefix_pairs:
            raise RuntimeError("checkpoint suffix did not settle every expected trade")
        run = manager.get_run(RUN_ID)
        if run.market_revision != pairs * 2:
            raise RuntimeError("prepared run has an unexpected market revision")
        final_state = run.export_state(include_journal=False)
        state_fingerprint = _state_fingerprint(final_state)
        del final_state
        storage_object_bytes = store.storage_object_bytes()

        return {
            "checkpoint_sequence": checkpoint_sequence,
            "prefix_pairs": prefix_pairs,
            "suffix_pairs": pairs - prefix_pairs,
            "prefix_actions": prefix_pairs * 2,
            "suffix_actions": (pairs - prefix_pairs) * 2,
            "creation_seconds": checkpoint_elapsed_ns / 1_000_000_000,
            "python_traced_peak_bytes": checkpoint_peak_bytes,
            "compressed_bytes": len(blob),
            "uncompressed_bytes": uncompressed_bytes,
            "compression": compression,
            "compression_ratio": (
                uncompressed_bytes / len(blob) if blob else None
            ),
            "database_file_bytes_before": before_stats["database_file_bytes"],
            "database_file_bytes_after": after_stats["database_file_bytes"],
            "database_file_bytes_added": (
                int(after_stats["database_file_bytes"])
                - int(before_stats["database_file_bytes"])
            ),
            "storage_object_bytes": storage_object_bytes,
            "allocated_page_bytes_before": before_stats["allocated_bytes"],
            "allocated_page_bytes_after": after_stats["allocated_bytes"],
            "allocated_page_bytes_added": (
                int(after_stats["allocated_bytes"])
                - int(before_stats["allocated_bytes"])
            ),
            "state_fingerprint": state_fingerprint,
        }
    finally:
        store.close()


def _recover_database(database_path: Path) -> tuple[dict[str, object], str]:
    """Recover a run while timing hash verification and counting replayed actions."""
    store = _TimedSQLiteStore(database_path)
    tracing_started = not tracemalloc.is_tracing()
    if tracing_started:
        tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        started = time.perf_counter_ns()
        manager = _CountingRunManager(store)
        recovery_elapsed_ns = time.perf_counter_ns() - started
        python_current_bytes, peak_bytes = tracemalloc.get_traced_memory()
        process_peak_rss_bytes = _peak_rss_bytes()
        current_rss_after_recovery = _current_rss_bytes()
        sqlite_stats = store.database_stats()
        if tracing_started:
            tracemalloc.stop()
            tracing_started = False
        gc.collect()
        current_rss_after_gc = _current_rss_bytes()
        malloc_trim_returned = _malloc_trim()
        current_rss_after_malloc_trim = _current_rss_bytes()

        run = manager.get_run(RUN_ID)
        if run.market_revision <= 0:
            raise RuntimeError("recovered run has no market activity")
        state = run.export_state(include_journal=False)
        state_fingerprint = _state_fingerprint(state)
        del state
        return (
            {
                "recovery_seconds": recovery_elapsed_ns / 1_000_000_000,
                "hash_chain_verification_seconds": store.hash_verification_seconds,
                "simulation_actions_replayed": manager.replayed_actions,
                "python_traced_current_bytes": python_current_bytes,
                "python_traced_peak_bytes": peak_bytes,
                "process_peak_rss_bytes": process_peak_rss_bytes,
                "current_rss_after_recovery_bytes": current_rss_after_recovery,
                "current_rss_after_gc_bytes": current_rss_after_gc,
                "malloc_trim_returned_memory": malloc_trim_returned,
                "current_rss_after_malloc_trim_bytes": current_rss_after_malloc_trim,
                "sqlite_cache_size_pages": sqlite_stats["cache_size_pages"],
                "sqlite_mmap_size_bytes": sqlite_stats["mmap_size_bytes"],
                "sqlite_temp_store": sqlite_stats["temp_store"],
                "recovered_market_revision": run.market_revision,
                "recovered_tick": run.current_tick,
                "recovered_status": run.status.value,
                "database_bytes": int(store.database_stats()["total_file_bytes"]),
            },
            state_fingerprint,
        )
    finally:
        if tracing_started:
            tracemalloc.stop()
        store.close()


def _recover_database_subprocess(
    database_path: Path,
) -> tuple[dict[str, object], str]:
    """Measure one recovery in a fresh process so peak RSS is path-specific."""
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "marketworld.benchmarks.checkpoints",
            "--recover-database",
            str(database_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(completed.stdout)
    if not isinstance(payload, dict):
        raise RuntimeError("recovery worker returned an invalid report")
    recovery = payload.get("recovery")
    fingerprint = payload.get("state_fingerprint")
    if not isinstance(recovery, dict) or not isinstance(fingerprint, str):
        raise RuntimeError("recovery worker report is missing required fields")
    return recovery, fingerprint


def run_checkpoint_profile(workdir: Path, pairs: int) -> dict[str, object]:
    """Compare valid checkpoint recovery with full replay on identical evidence."""
    if isinstance(pairs, bool) or not isinstance(pairs, int) or pairs < 2:
        raise ValueError("pairs must be an integer of at least 2")
    if workdir.exists() and (not workdir.is_dir() or any(workdir.iterdir())):
        raise FileExistsError(f"refusing to use a non-empty benchmark directory: {workdir}")
    workdir.mkdir(parents=True, exist_ok=True)

    checkpoint_path = workdir / "checkpointed.sqlite3"
    full_replay_path = workdir / "full-replay.sqlite3"
    prepared = _prepare_database(checkpoint_path, pairs)
    expected_fingerprint = prepared.pop("state_fingerprint")
    if not isinstance(expected_fingerprint, str):
        raise RuntimeError("prepared checkpoint workload did not produce a state fingerprint")

    # Both databases retain exactly the same timeline. Only the disposable
    # full-replay copy has its snapshot blob damaged, forcing safe fallback.
    shutil.copy2(checkpoint_path, full_replay_path)
    with sqlite3.connect(full_replay_path) as connection:
        cursor = connection.execute(
            "UPDATE checkpoints SET state_blob = ? WHERE run_id = ?",
            (b"deliberately-corrupt-profile-blob", RUN_ID),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("expected exactly one checkpoint row to corrupt")

    checkpoint_recovery, checkpoint_fingerprint = _recover_database_subprocess(
        checkpoint_path
    )
    full_replay_recovery, full_replay_fingerprint = _recover_database_subprocess(
        full_replay_path
    )
    equivalent = (
        checkpoint_fingerprint == full_replay_fingerprint == expected_fingerprint
    )
    if not equivalent:
        raise RuntimeError("checkpoint recovery and full replay produced different states")

    total_actions = pairs * 2
    full_actions_value = full_replay_recovery["simulation_actions_replayed"]
    checkpoint_actions_value = checkpoint_recovery["simulation_actions_replayed"]
    if (
        isinstance(full_actions_value, bool)
        or not isinstance(full_actions_value, int)
        or isinstance(checkpoint_actions_value, bool)
        or not isinstance(checkpoint_actions_value, int)
    ):
        raise RuntimeError("recovery action counts are not integers")
    full_actions = full_actions_value
    checkpoint_actions = checkpoint_actions_value
    if full_actions != total_actions:
        raise RuntimeError(
            f"full replay executed {full_actions} actions; expected {total_actions}"
        )
    expected_suffix_actions = (pairs - pairs // 2) * 2
    if checkpoint_actions != expected_suffix_actions:
        raise RuntimeError(
            "checkpoint replay action count differs from the expected suffix: "
            f"{checkpoint_actions} != {expected_suffix_actions}"
        )

    checkpoint_seconds_value = checkpoint_recovery["recovery_seconds"]
    full_seconds_value = full_replay_recovery["recovery_seconds"]
    if not isinstance(checkpoint_seconds_value, (int, float)) or isinstance(
        checkpoint_seconds_value, bool
    ):
        raise RuntimeError("checkpoint recovery time is not numeric")
    if not isinstance(full_seconds_value, (int, float)) or isinstance(
        full_seconds_value, bool
    ):
        raise RuntimeError("full replay recovery time is not numeric")
    checkpoint_seconds = float(checkpoint_seconds_value)
    full_seconds = float(full_seconds_value)
    return {
        "profile_version": PROFILE_VERSION,
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
            "sqlite": sqlite3.sqlite_version,
            "github_sha": os.environ.get("GITHUB_SHA"),
        },
        "workload": {
            "matched_pairs": pairs,
            "actions": total_actions,
            "trades": pairs,
            "instrument_count": 1,
            "participant_count": 2,
            "prefix_pairs": pairs // 2,
            "suffix_pairs": pairs - pairs // 2,
        },
        "checkpoint": prepared,
        "recovery": {
            "checkpointed": checkpoint_recovery,
            "full_replay": full_replay_recovery,
            "startup_ratio_full_over_checkpointed": (
                full_seconds / checkpoint_seconds if checkpoint_seconds else None
            ),
            "simulation_replay_actions_saved": full_actions - checkpoint_actions,
            "simulation_replay_action_reduction": (
                1 - checkpoint_actions / full_actions if full_actions else 0.0
            ),
        },
        "equivalence": {
            "exact_exported_state_match": equivalent,
            "market_revision": checkpoint_recovery["recovered_market_revision"],
        },
        "measurement_notes": [
            (
                "The checkpoint and full-replay databases contain identical timeline "
                "evidence. The full-replay copy differs only in its deliberately "
                "corrupted checkpoint blob."
            ),
            (
                "Both recovery paths verify the complete hash chain. Checkpoint "
                "recovery also validates the prefix envelope before replaying the suffix."
            ),
            (
                "Startup timing includes database open, full hash-chain verification, "
                "checkpoint validation and state reconstruction."
            ),
            (
                "Durable checkpoints externalize the append-only accounting journal. "
                "The snapshot stores current accounts, reservations and a canonical "
                "journal digest; recovery rebuilds the journal by streaming verified "
                "registration and normalized trade evidence from SQLite, then checks "
                "the digest before accepting the snapshot."
            ),
            (
                "Python traced memory excludes native SQLite allocations. Each recovery "
                "runs in a fresh process so process peak RSS is path-specific; RSS includes "
                "the interpreter and native allocations. No fixed threshold is asserted."
            ),
            (
                "State equivalence fingerprints the compact exported state, including "
                "the canonical digest of the complete accounting journal. Separate "
                "persistence tests compare every restored journal entry; the benchmark "
                "does not materialize a second full journal object tree."
            ),
        ],
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Measure MarketWorld checkpoint size, creation and recovery."
    )
    parser.add_argument(
        "--pairs", type=int, default=1000,
        help="matched order pairs; checkpoint is created halfway through",
    )
    parser.add_argument(
        "--workdir", type=Path,
        help="empty directory for the two benchmark databases; omitted uses a temporary directory",
    )
    parser.add_argument("--json-output", type=Path, help="optional machine-readable report path")
    parser.add_argument(
        "--recover-database",
        type=Path,
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args(argv)

    if args.recover_database is not None:
        recovery, fingerprint = _recover_database(args.recover_database.expanduser().resolve())
        print(
            json.dumps(
                {"recovery": recovery, "state_fingerprint": fingerprint},
                sort_keys=True,
            )
        )
        return

    if args.workdir is not None:
        report = run_checkpoint_profile(args.workdir.expanduser().resolve(), args.pairs)
    else:
        with tempfile.TemporaryDirectory(prefix="marketworld-checkpoint-profile-") as directory:
            report = run_checkpoint_profile(Path(directory), args.pairs)

    output = json.dumps(report, indent=2, sort_keys=True)
    if args.json_output is not None:
        output_path = args.json_output.expanduser().resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(output + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
