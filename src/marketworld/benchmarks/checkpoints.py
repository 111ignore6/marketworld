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
import json
import os
import platform
import shutil
import sqlite3
import sys
import tempfile
import time
import tracemalloc
import zlib
from collections.abc import Mapping, Sequence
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
from marketworld.storage.sqlite import SQLiteStore


RUN_ID = "checkpoint-profile"
INSTRUMENT_ID = "MW-CHECKPOINT"
PRICE_TICKS = 10_000
PROFILE_VERSION = 1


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
        uncompressed_bytes = len(zlib.decompress(blob))

        suffix_trades = _execute_pairs(
            manager, range(prefix_pairs, pairs), buyer, seller
        )
        if suffix_trades != pairs - prefix_pairs:
            raise RuntimeError("checkpoint suffix did not settle every expected trade")
        run = manager.get_run(RUN_ID)
        if run.market_revision != pairs * 2:
            raise RuntimeError("prepared run has an unexpected market revision")
        final_state = run.export_state()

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
            "compression_ratio": (
                uncompressed_bytes / len(blob) if blob else None
            ),
            "database_file_bytes_before": before_stats["database_file_bytes"],
            "database_file_bytes_after": after_stats["database_file_bytes"],
            "database_file_bytes_added": (
                int(after_stats["database_file_bytes"])
                - int(before_stats["database_file_bytes"])
            ),
            "allocated_page_bytes_before": before_stats["allocated_bytes"],
            "allocated_page_bytes_after": after_stats["allocated_bytes"],
            "allocated_page_bytes_added": (
                int(after_stats["allocated_bytes"])
                - int(before_stats["allocated_bytes"])
            ),
            "state": final_state,
        }
    finally:
        store.close()


def _recover_database(database_path: Path) -> tuple[dict[str, object], dict[str, object]]:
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
        _, peak_bytes = tracemalloc.get_traced_memory()

        run = manager.get_run(RUN_ID)
        if run.market_revision <= 0:
            raise RuntimeError("recovered run has no market activity")
        state = run.export_state()
        return (
            {
                "recovery_seconds": recovery_elapsed_ns / 1_000_000_000,
                "hash_chain_verification_seconds": store.hash_verification_seconds,
                "simulation_actions_replayed": manager.replayed_actions,
                "python_traced_peak_bytes": peak_bytes,
                "recovered_market_revision": run.market_revision,
                "recovered_tick": run.current_tick,
                "recovered_status": run.status.value,
                "database_bytes": int(store.database_stats()["total_file_bytes"]),
            },
            state,
        )
    finally:
        if tracing_started:
            tracemalloc.stop()
        store.close()


def run_checkpoint_profile(workdir: Path, pairs: int) -> dict[str, object]:
    """Compare valid checkpoint recovery with full replay on identical evidence."""
    if isinstance(pairs, bool) or pairs < 2:
        raise ValueError("pairs must be an integer of at least 2")
    if workdir.exists() and (not workdir.is_dir() or any(workdir.iterdir())):
        raise FileExistsError(f"refusing to use a non-empty benchmark directory: {workdir}")
    workdir.mkdir(parents=True, exist_ok=True)

    checkpoint_path = workdir / "checkpointed.sqlite3"
    full_replay_path = workdir / "full-replay.sqlite3"
    prepared = _prepare_database(checkpoint_path, pairs)
    expected_state = prepared.pop("state")
    if not isinstance(expected_state, dict):
        raise RuntimeError("prepared checkpoint workload did not produce a state object")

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

    checkpoint_recovery, checkpoint_state = _recover_database(checkpoint_path)
    full_replay_recovery, full_replay_state = _recover_database(full_replay_path)
    equivalent = checkpoint_state == full_replay_state == expected_state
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
                "The checkpoint includes the accounting journal. Its size therefore "
                "grows with settled historical activity; this benchmark reports rather "
                "than hides that cost."
            ),
            (
                "Python traced memory excludes native SQLite allocations. No fixed "
                "performance threshold is asserted because runner hardware varies."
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
    args = parser.parse_args(argv)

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
