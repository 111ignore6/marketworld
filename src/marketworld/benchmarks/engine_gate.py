"""Same-source V8/V10 write, maintenance and recovery comparison.

Reference V8 grouping is lab-only. No production V8 interface is restored.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import statistics
import time
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from sqlite3 import Connection
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.benchmarks.wal_budget_compare import family_bytes, lab_writer
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import ActionReceipt, RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.group_commit import Cancel, Command, Submit
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sqlite import SQLiteStore, StorageError

RUN = "engine-gate"
ARMS = ("v8_delete", "v10_delete", "v8_wal", "v10_wal")


class _ReferenceGroupStore(SQLiteStore):
    """Use the same transaction granularity as V10 for the reference arm."""

    _group = False
    _failed = False

    @contextmanager
    def transaction(self) -> Iterator[Connection]:
        if self._group:
            if self._failed or not self._connection.in_transaction:
                raise StorageError("invalid reference group")
            try:
                yield self._connection
            except BaseException:
                self._failed = True
                raise
        else:
            with super().transaction() as db:
                yield db

    @contextmanager
    def group(self) -> Iterator[None]:
        with super().transaction():
            self._group = True
            self._failed = False
            try:
                yield
                if self._failed or not self._connection.in_transaction:
                    raise StorageError("reference group failed")
            finally:
                self._group = False
                self._failed = False


@contextmanager
def _reference(path: Path, wal: bool) -> Iterator[_ReferenceGroupStore]:
    store = _ReferenceGroupStore(path)
    db = store._connection
    try:
        mode = "WAL" if wal else "DELETE"
        if db.execute(f"PRAGMA journal_mode={mode}").fetchone()[0] != mode.lower():
            raise StorageError("reference journal mode differs")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA wal_autocheckpoint=256")
        db.execute("PRAGMA journal_size_limit=0")
        yield store
    finally:
        try:
            if wal:
                if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] != 0:
                    raise StorageError("reference WAL checkpoint busy")
                if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                    raise StorageError("reference close mode differs")
        finally:
            store.close()


def _reference_commit(
    store: _ReferenceGroupStore, manager: RunManager, commands: Sequence[Command],
) -> tuple[ActionReceipt, ...]:
    receipts = []
    with store.group():
        manager.get_run(RUN)
        for command in commands:
            principal = manager.authenticate(RUN, command.token)
            if isinstance(command, Submit):
                receipt = manager.submit_order(
                    principal, command.action_id, command.order_id, command.instrument_id,
                    command.side, command.price_ticks, command.quantity,
                    command.expected_revision,
                )
            else:
                receipt = manager.cancel_order(
                    principal, command.action_id, command.order_id, command.expected_revision,
                )
            receipts.append(receipt)
    return tuple(receipts)


def _storage_diagnostics(path: Path) -> dict[str, Any]:
    """Break persistent file-family and SQLite page costs down when available."""
    family = {}
    for suffix in ("", "-wal", "-shm", "-journal"):
        name = path.name + suffix
        try:
            family[name] = path.with_name(name).stat().st_size
        except FileNotFoundError:
            continue
    page_count = page_size = freelist_count = None
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            page_count = int(db.execute("PRAGMA page_count").fetchone()[0])
            page_size = int(db.execute("PRAGMA page_size").fetchone()[0])
            freelist_count = int(db.execute("PRAGMA freelist_count").fetchone()[0])
            rows = db.execute(
                """
                SELECT s.type || ':' || d.name, SUM(d.pgsize)
                FROM dbstat AS d JOIN sqlite_schema AS s ON s.name = d.name
                GROUP BY s.type, d.name ORDER BY s.type, d.name
                """,
            ).fetchall()
    except sqlite3.OperationalError:
        object_bytes = None
    else:
        object_bytes = {str(name): int(page_bytes) for name, page_bytes in rows}
    return {
        "file_family_bytes": family,
        "sqlite_page_count": page_count,
        "sqlite_page_size": page_size,
        "sqlite_freelist_pages": freelist_count,
        "sqlite_object_page_bytes": object_bytes,
    }


def _cycle(
    path: Path, arm: str, commands: list[Command], codec: str, block_rows: int,
    expected_trades: int,
) -> tuple[dict[str, Any], tuple[ActionReceipt, ...]]:
    wal = arm.endswith("_wal")
    hybrid = arm.startswith("v10")
    peak = family_bytes(path)
    started = time.perf_counter()
    receipts: list[ActionReceipt] = []
    if hybrid:
        with lab_writer(path, RUN, 256 if wal else None) as writer:
            opened = time.perf_counter()
            for offset in range(0, len(commands), 32):
                receipts.extend(writer.commit(commands[offset:offset + 32]))
                peak = max(peak, family_bytes(path))
            written = time.perf_counter()
            head = writer.checkpoint()
            checkpointed = time.perf_counter()
            writer.seal(
                through_sequence=head, codec=codec, block_rows=block_rows, hot_preflight=True,
            )
            sealed = time.perf_counter()
            peak = max(peak, family_bytes(path))
    else:
        with _reference(path, wal) as store:
            manager = RunManager(store, checkpoint_interval_events=None)
            manager.get_run(RUN)
            opened = time.perf_counter()
            for offset in range(0, len(commands), 32):
                receipts.extend(_reference_commit(store, manager, commands[offset:offset + 32]))
                peak = max(peak, family_bytes(path))
            written = time.perf_counter()
            head = manager.checkpoint_run(RUN)
            checkpointed = sealed = time.perf_counter()
            peak = max(peak, family_bytes(path))
    closed = time.perf_counter()
    if not all(receipt.accepted for receipt in receipts):
        raise RuntimeError("unexpected action rejection")
    if sum(len(receipt.trades) for receipt in receipts) != expected_trades:
        raise RuntimeError("unexpected fill count")
    recovery_start = time.perf_counter()
    if hybrid:
        state = recover_hybrid(path)["runs"][RUN]
        identity = (state["head_sequence"], state["state_fingerprint"])
    else:
        with _reference(path, False) as store:
            manager = RunManager(store, checkpoint_interval_events=None)
            identity = (store.timeline_head_sequence(RUN), _state_fingerprint(
                manager.get_run(RUN).export_state(include_journal=False),
            ))
    recovered = time.perf_counter()
    if identity[0] != head:
        raise RuntimeError("recovered head differs")
    # Retry a known committed group after independent restart.
    retry_start = time.perf_counter()
    if hybrid:
        with lab_writer(path, RUN, 256 if wal else None) as writer:
            retry_open = time.perf_counter()
            retries = writer.commit(commands[:32])
            retry_end = time.perf_counter()
    else:
        with _reference(path, wal) as store:
            manager = RunManager(store, checkpoint_interval_events=None)
            retry_open = time.perf_counter()
            retries = _reference_commit(store, manager, commands[:32])
            retry_end = time.perf_counter()
    if retries != tuple(receipts[:32]):
        raise RuntimeError("reopened receipt identity differs")
    return ({
        "actions_per_second": len(commands) / (written - opened),
        "startup_seconds": opened - started, "write_seconds": written - opened,
        "checkpoint_seconds": checkpointed - written,
        "seal_seconds": sealed - checkpointed, "close_seconds": closed - sealed,
        "lifecycle_seconds": closed - started, "recovery_seconds": recovered - recovery_start,
        "retry_startup_seconds": retry_open - retry_start,
        "retry_group_ms": 1000 * (retry_end - retry_open),
        "sampled_peak_family_bytes": peak, "retained_bytes": family_bytes(path),
        "storage_diagnostics": _storage_diagnostics(path),
        "head_sequence": head, "state_fingerprint": identity[1],
    }, tuple(receipts))


def compare(
    root: Path, *, pairs: int = 2000, cycles: int = 3, codec: str = "zstd",
    block_rows: int = 1024, workload: str = "matched",
) -> dict[str, Any]:
    if not 16 <= pairs <= 20000 or not 1 <= cycles <= 16 or pairs * cycles > 100000:
        raise ValueError("invalid engine gate workload")
    if not 1 <= block_rows <= 16384:
        raise ValueError("invalid engine gate block size")
    if workload not in {"matched", "resting", "cancel", "mixed", "multi"}:
        raise ValueError("invalid engine gate workload shape")
    root.mkdir(parents=True, exist_ok=False)
    results: list[dict[str, Any]] = []
    with TemporaryDirectory(dir=root) as directory:
        folder = Path(directory)
        source = folder / "initial.db"
        instrument_ids = ("ACME", "BETA") if workload == "multi" else ("ACME",)
        lane_count = 2 if workload == "multi" else 1
        with _reference(source, False) as store:
            manager = RunManager(store, checkpoint_interval_events=None)
            manager.create_run(ExperimentConfig(
                RUN, 42,
                tuple(InstrumentSpec(
                    instrument_id, instrument_id.title(), initial_price_ticks=100,
                ) for instrument_id in instrument_ids),
                100,
            ))
            buyers = [
                manager.register_participant(
                    RUN, f"buyer-{lane}", cash_minor=100 * pairs * cycles,
                )
                for lane in range(lane_count)
            ]
            sellers = [
                manager.register_participant(
                    RUN, f"seller-{lane}",
                    positions={instrument_id: pairs * cycles for instrument_id in instrument_ids},
                )
                for lane in range(lane_count)
            ]
            manager.start_run(RUN)
            genesis = manager.checkpoint_run(RUN)
        initial = folder / "v10-initial.db"
        build_hybrid_direct(source, initial, RUN, through_sequence=genesis,
                            codec=codec, block_rows=block_rows, compact=True)
        paths = {arm: folder / f"{arm}.db" for arm in ARMS}
        for arm, path in paths.items():
            shutil.copyfile(initial if arm.startswith("v10") else source, path)
        for cycle in range(cycles):
            commands: list[Command] = []
            expected_trades = 0
            for index in range(cycle * pairs, (cycle + 1) * pairs):
                lane = (index // 2) % lane_count
                instrument_id = instrument_ids[index % len(instrument_ids)]
                buyer, seller = buyers[lane], sellers[lane]
                shape = workload
                if workload == "mixed":
                    shape = ("matched", "resting", "cancel")[index % 3]
                if shape in {"matched", "multi"}:
                    commands.extend((
                        Submit(
                            seller, f"ask-{index}", f"ask-{index}", instrument_id,
                            Side.SELL, 100, 1,
                        ),
                        Submit(
                            buyer, f"bid-{index}", f"bid-{index}", instrument_id,
                            Side.BUY, 100, 1,
                        ),
                    ))
                    expected_trades += 1
                elif shape == "resting":
                    commands.extend((
                        Submit(
                            seller, f"ask-{index}", f"ask-{index}", instrument_id,
                            Side.SELL, 101, 1,
                        ),
                        Submit(
                            buyer, f"bid-{index}", f"bid-{index}", instrument_id,
                            Side.BUY, 99, 1,
                        ),
                    ))
                else:
                    commands.extend((
                        Submit(
                            seller, f"ask-{index}", f"ask-{index}", instrument_id,
                            Side.SELL, 101, 1,
                        ),
                        Cancel(seller, f"cancel-{index}", f"ask-{index}"),
                    ))
            rows: dict[str, Any] = {}
            expected: tuple[ActionReceipt, ...] | None = None
            offset = cycle % len(ARMS)
            for arm in ARMS[offset:] + ARMS[:offset]:
                row, receipts = _cycle(
                    paths[arm], arm, commands, codec, block_rows, expected_trades,
                )
                if expected is None:
                    expected = receipts
                elif receipts != expected:
                    raise RuntimeError("action receipts differ between engines")
                rows[arm] = row
            if len({(row["head_sequence"], row["state_fingerprint"])
                    for row in rows.values()}) != 1:
                raise RuntimeError("independent engine states differ")
            results.append(rows)
    metrics = ("actions_per_second", "recovery_seconds", "lifecycle_seconds",
               "retry_group_ms", "sampled_peak_family_bytes", "retained_bytes")
    medians = {
        arm: {metric: statistics.median(row[arm][metric] for row in results)
              for metric in metrics}
        for arm in ARMS
    }
    # Report failures as data rather than hide a slower dimension.
    gates = {
        journal: {
            "write_not_slower": medians[f"v10_{journal}"]["actions_per_second"]
            >= medians[f"v8_{journal}"]["actions_per_second"],
            "recovery_not_slower": results[-1][f"v10_{journal}"]["recovery_seconds"]
            <= results[-1][f"v8_{journal}"]["recovery_seconds"],
            "retained_not_larger": results[-1][f"v10_{journal}"]["retained_bytes"]
            <= results[-1][f"v8_{journal}"]["retained_bytes"],
            "lifecycle_not_slower": medians[f"v10_{journal}"]["lifecycle_seconds"]
            <= medians[f"v8_{journal}"]["lifecycle_seconds"],
        }
        for journal in ("delete", "wal")
    }
    report = {
        "pairs_per_cycle": pairs, "cycles": cycles, "actions_per_engine": 2 * pairs * cycles,
        "workload": workload,
        "block_rows": block_rows, "codec": codec,
        "exact_receipts_and_final_state": True, "medians": medians, "cycles_detail": results,
        "final_storage_diagnostics": {
            arm: results[-1][arm]["storage_diagnostics"] for arm in ARMS
        },
        "performance_gates": gates,
        "notes": [
            f"Same genesis, ordered {workload} commands, 32-action groups and FULL sync.",
            "Reference V8 grouping is a benchmark adapter only; no production V8 backend.",
            "Both engines checkpoint each cycle; V10 additionally seals and verifies.",
            "WAL uses 256-page autocheckpoint, explicit truncate and DELETE at close.",
            "Retained bytes include reusable pages, no VACUUM; peaks sampled after groups.",
            "Recovery includes independent open and close, not only reading checkpoint.",
            "Cycle medians span growing histories, not repeated identical-size samples.",
        ],
    }
    (root / "engine-gate.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return report


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=2000)
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--codec", choices=("deflate", "zstd", "lz4"), default="zstd")
    parser.add_argument("--block-rows", type=int, default=1024)
    parser.add_argument(
        "--workload", choices=("matched", "resting", "cancel", "mixed", "multi"),
        default="matched",
    )
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, pairs=args.pairs, cycles=args.cycles,
                             codec=args.codec, block_rows=args.block_rows,
                             workload=args.workload), indent=2))


if __name__ == "__main__":
    main()
