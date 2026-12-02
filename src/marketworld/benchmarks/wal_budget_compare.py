"""Private-copy V10 journal-budget experiment with exact economic recovery."""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import statistics
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.storage.action_locator import FINGERPRINT_VERSION
from marketworld.storage.group_commit import Command, GroupWriter, Submit
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import _operator_store
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest, initialize_v10

RUN = "wal-budget"
POLICIES = {"delete": None, "wal64": 64, "wal256": 256, "wal1000": 1000}


@contextmanager
def lab_writer(path: Path, run_id: str, pages: int | None) -> Iterator[GroupWriter]:
    """Only for disposable experiment files; never a normal service selector."""
    if pages is not None and not 1 <= pages <= 1000:
        raise ValueError("invalid experimental checkpoint page count")
    with _operator_store(path) as store:
        db = store._connection
        if db.execute("PRAGMA user_version").fetchone()[0] != FINGERPRINT_VERSION:
            raise StorageError("WAL experiment requires V10")
        if pages is not None:
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise StorageError("WAL experiment unavailable")
            db.execute("PRAGMA synchronous=FULL")
            db.execute(f"PRAGMA wal_autocheckpoint={pages}")
            db.execute("PRAGMA journal_size_limit=0")
        try:
            with store.snapshot():
                manager = RunManager(store, checkpoint_interval_events=None)
                manager.get_run(run_id)
                writer = GroupWriter(store, manager, run_id)
            try:
                yield writer
            finally:
                writer.close()
        finally:
            if pages is not None:
                checkpoint = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                if checkpoint[0] != 0:
                    raise StorageError("experimental WAL checkpoint busy")
                if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                    raise StorageError("could not restore DELETE journal")


def family_bytes(path: Path) -> int:
    total = 0
    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            total += path.with_name(path.name + suffix).stat().st_size
        except FileNotFoundError:
            pass
    return total


def _run_sample(
    path: Path, pages: int | None, commands: Sequence[Command],
) -> dict[str, Any]:
    peak = family_bytes(path)
    fills = 0
    latencies: list[float] = []
    with lab_writer(path, RUN, pages) as writer:
        db = writer._store._connection
        mode = db.execute("PRAGMA journal_mode").fetchone()[0]
        sync = db.execute("PRAGMA synchronous").fetchone()[0]
        if sync != 2 or mode != ("delete" if pages is None else "wal"):
            raise RuntimeError("durability policy differs")
        page_size = int(db.execute("PRAGMA page_size").fetchone()[0])
        start = time.perf_counter()
        for offset in range(0, len(commands), 32):
            begin = time.perf_counter()
            receipts = writer.commit(commands[offset:offset + 32])
            latencies.append(time.perf_counter() - begin)
            if not all(receipt.accepted for receipt in receipts):
                raise RuntimeError("unexpected rejected order")
            fills += sum(len(receipt.trades) for receipt in receipts)
            peak = max(peak, family_bytes(path))
        elapsed = time.perf_counter() - start
        before_close = time.perf_counter()
    close_seconds = time.perf_counter() - before_close
    for suffix in ("-wal", "-shm", "-journal", ".writer-lock"):
        if path.with_name(path.name + suffix).exists():
            raise RuntimeError("unexpected retained sidecar")
    ordered = sorted(latencies)
    return {
        "actions_per_second": len(commands) / elapsed,
        "wall_seconds": elapsed,
        "group_p95_ms": 1000 * ordered[(95 * len(ordered) + 99) // 100 - 1],
        "group_count": len(ordered), "fills": fills,
        "checkpoint_pages": pages, "sqlite_page_size": page_size,
        "sampled_peak_family_bytes": peak,
        "final_bytes": path.stat().st_size, "close_ms": 1000 * close_seconds,
    }


def compare(root: Path, *, pairs: int = 2000, repeats: int = 3) -> dict[str, Any]:
    if not 1 <= pairs <= 20000 or not 1 <= repeats <= 5:
        raise ValueError("invalid WAL workload")
    root.mkdir(parents=True, exist_ok=False)
    samples: dict[str, list[dict[str, Any]]] = {name: [] for name in POLICIES}
    expected: dict[str, Any] | None = None
    with TemporaryDirectory(dir=root) as directory:
        source = Path(directory) / "initial.db"
        initial = initialize_v10(source, InitManifest.model_validate({
            "run_id": RUN, "seed": 42, "duration_ticks": 10,
            "instruments": [{"instrument_id": "ACME", "name": "Acme",
                             "initial_price_ticks": 100}],
            "participants": [
                {"participant_id": "buyer", "cash_minor": 100 * pairs},
                {"participant_id": "seller", "positions": {"ACME": pairs}},
            ],
        }))
        tokens = initial["participant_tokens"]
        assert isinstance(tokens, dict)
        head = int(str(initial["head_sequence"]))
        commands: list[Command] = []
        for i in range(pairs):
            for side, participant in ((Side.SELL, "seller"), (Side.BUY, "buyer")):
                key = f"{participant}-{i}"
                commands.append(Submit(str(tokens[participant]), key, key, "ACME", side, 100, 1))
        arms = list(POLICIES)
        for repeat in range(repeats):
            offset = repeat % len(arms)
            for arm in arms[offset:] + arms[:offset]:
                path = Path(directory) / "sample.db"
                shutil.copyfile(source, path)
                sample = _run_sample(path, POLICIES[arm], commands)
                recovered = recover_hybrid(path)
                state = recovered["runs"][RUN]
                if (not recovered["verified"] or state["head_sequence"] != head + pairs * 2
                        or sample["fills"] != pairs):
                    raise RuntimeError("WAL workload evidence differs")
                if expected is None:
                    expected = state
                elif expected != state:
                    raise RuntimeError("WAL final semantic state differs")
                samples[arm].append(sample)
                path.unlink()
    fields = ("actions_per_second", "sampled_peak_family_bytes", "group_p95_ms",
              "final_bytes", "close_ms")
    medians = {
        arm: {field: statistics.median(row[field] for row in rows) for field in fields}
        for arm, rows in samples.items()
    }
    result = {
        "pairs": pairs, "repeats": repeats, "samples": samples, "medians": medians,
        "exact_final_semantic_state": True,
        "sqlite_version": sqlite3.sqlite_version,
        "notes": [
            "Identical V10 genesis and deterministic matched pairs, 32-action FULL groups.",
            "WAL uses journal_size_limit=0 and different autocheckpoint page thresholds.",
            "Sampled after commits; transient rollback journal peaks can be missed.",
            "Checkpoint thresholds and journal_size_limit are not active-WAL hard caps.",
            "Final checkpoint and return to DELETE excluded from throughput, timed separately.",
            "No network, no external long reader in throughput trial; private copies only.",
        ],
    }
    (root / "wal-budget.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=2000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, pairs=args.pairs, repeats=args.repeats), indent=2))


if __name__ == "__main__":
    main()
