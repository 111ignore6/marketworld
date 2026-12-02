"""Paired lab comparison for transaction-local append-head reuse."""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import statistics
import time
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.benchmarks.wal_budget_compare import lab_writer
from marketworld.market.models import Side
from marketworld.storage.group_commit import Submit
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.v10_init import InitManifest, initialize_v10


def _sample(
    source: Path, root: Path, run_id: str, commands: tuple[Submit, ...], *,
    reuse: bool, trace_sql: bool,
) -> tuple[dict[str, float | int], dict[str, Any]]:
    path = root / ("cached.sqlite3" if reuse else "per-action.sqlite3")
    shutil.copyfile(source, path)
    counts: Counter[str] = Counter()
    with lab_writer(path, run_id, None) as writer:
        writer._batch_absence = True
        store = writer._store
        if not reuse:
            def read_every_position(
                connection: sqlite3.Connection, selected_run: str,
                expected_head: int | None = None,
            ) -> tuple[int, bytes | None]:
                return store._read_next_timeline_position(
                    connection, selected_run, expected_head,
                )

            setattr(store, "_next_timeline_position", read_every_position)  # noqa: B010
        db = store._connection
        if trace_sql:
            def trace(statement: str) -> None:
                normalized = " ".join(statement.split())
                if normalized.startswith("SELECT r.head_sequence,r.head_hash"):
                    counts["fused_head_reads"] += 1

            db.set_trace_callback(trace)
        started = time.perf_counter()
        for offset in range(0, len(commands), 256):
            receipts = writer.commit(commands[offset:offset + 256])
            if not all(receipt.accepted for receipt in receipts):
                raise RuntimeError("paired write produced a rejected receipt")
        elapsed = time.perf_counter() - started
        if trace_sql:
            db.set_trace_callback(None)
    recovered = recover_hybrid(path)
    if recovered.get("verified") is not True:
        raise RuntimeError("paired candidate failed independent recovery")
    row: dict[str, float | int] = {
        "write_seconds": elapsed,
        "write_actions_per_second": len(commands) / elapsed,
    }
    if trace_sql:
        row["fused_head_reads"] = counts["fused_head_reads"]
    return row, recovered


def compare(root: Path, *, pairs: int = 1000, repeats: int = 3) -> dict[str, Any]:
    if type(pairs) is not int or not 16 <= pairs <= 5000:
        raise ValueError("pairs must be between 16 and 5000")
    if type(repeats) is not int or not 1 <= repeats <= 5:
        raise ValueError("repeats must be between 1 and 5")
    root.mkdir(parents=True, exist_ok=False)
    run_id = "head-reuse"
    source = root / "initial.sqlite3"
    manifest = InitManifest.model_validate({
        "run_id": run_id,
        "seed": 42,
        "duration_ticks": 10,
        "instruments": [{"instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100}],
        "participants": [
            {"participant_id": "buyer", "cash_minor": 100 * pairs},
            {"participant_id": "seller", "positions": {"ACME": pairs}},
        ],
    })
    initial = initialize_v10(source, manifest)
    tokens = initial["participant_tokens"]
    if not isinstance(tokens, dict):
        raise RuntimeError("initialization did not return participant tokens")
    commands = tuple(
        command
        for index in range(pairs)
        for command in (
            Submit(tokens["seller"], f"ask-{index}", f"ask-{index}", "ACME", Side.SELL, 100, 1),
            Submit(tokens["buyer"], f"bid-{index}", f"bid-{index}", "ACME", Side.BUY, 100, 1),
        )
    )
    samples: dict[str, list[dict[str, float | int]]] = {
        "transaction_local": [], "database_read_per_action": [],
    }
    expected: dict[str, Any] | None = None
    with TemporaryDirectory(dir=root) as scratch:
        work = Path(scratch)
        for repeat in range(repeats):
            arms: tuple[tuple[str, bool], ...] = (
                ("transaction_local", True), ("database_read_per_action", False),
            )
            if repeat % 2:
                arms = tuple(reversed(arms))
            for name, reuse in arms:
                (work / "cached.sqlite3").unlink(missing_ok=True)
                (work / "per-action.sqlite3").unlink(missing_ok=True)
                row, recovered = _sample(
                    source, work, run_id, commands, reuse=reuse, trace_sql=False,
                )
                samples[name].append(row)
                if expected is None:
                    expected = recovered
                elif recovered != expected:
                    raise RuntimeError("paired recovered states differ")
        trace_rows: dict[str, dict[str, float | int]] = {}
        for name, reuse in (("transaction_local", True), ("database_read_per_action", False)):
            (work / "cached.sqlite3").unlink(missing_ok=True)
            (work / "per-action.sqlite3").unlink(missing_ok=True)
            row, recovered = _sample(
                source, work, run_id, commands, reuse=reuse, trace_sql=True,
            )
            if recovered != expected:
                raise RuntimeError("traced recovery differs from timed samples")
            trace_rows[name] = row
    medians = {
        name: {
            "write_seconds": statistics.median(row["write_seconds"] for row in rows),
            "write_actions_per_second": statistics.median(
                row["write_actions_per_second"] for row in rows
            ),
        }
        for name, rows in samples.items()
    }
    result = {
        "actions": len(commands), "pairs": pairs, "repeats": repeats,
        "group_limit": 256, "batch_absence_enabled": True,
        "medians": medians, "samples": samples,
        "sql_trace_samples": trace_rows, "exact_independent_recovery_match": True,
        "notes": [
            "Disposable V10 lab files use the same FULL/DELETE durability and source copy.",
            "Timing runs omit SQL tracing; head-read counts come from separate diagnostic runs.",
            "Database-read arm retains the fused SQLite head/anchor query per action.",
            "Results measure GroupWriter local write throughput, not HTTP throughput.",
        ],
    }
    (root / "group-head-reuse.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=1000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, pairs=args.pairs, repeats=args.repeats), indent=2))


if __name__ == "__main__":
    main()
