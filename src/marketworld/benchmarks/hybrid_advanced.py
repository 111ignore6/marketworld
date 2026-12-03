"""Same-source V8/V9/V10 recovery, exact locator and retained size comparison."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import statistics
import time
from collections.abc import Sequence
from contextlib import closing
from hashlib import sha512
from pathlib import Path
from random import Random
from typing import Any

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.benchmarks.profile import percentile
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import CheckpointError
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.compact_locator import build_compact_locator
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.hybrid_candidate import build_hybrid
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sqlite import SQLiteStore

RUN_ID = "advanced-hybrid"


def _generate(
    path: Path, pairs: int, identifiers: str, report: dict[str, Any] | None = None,
) -> int:
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        specs = tuple(InstrumentSpec(
            instrument_id=f"asset-{i}", name=f"Asset {i}", initial_price_ticks=100,
        ) for i in range(4))
        manager.create_run(ExperimentConfig(RUN_ID, 42, specs, 2))
        buyer = manager.authenticate(RUN_ID, manager.register_participant(
            RUN_ID, "buyer", cash_minor=100 * pairs + 1,
        ))
        seller = manager.authenticate(RUN_ID, manager.register_participant(
            RUN_ID, "seller", positions={spec.instrument_id: pairs // 4 + 1 for spec in specs},
        ))
        manager.start_run(RUN_ID)
        samples: list[int] = []
        fills = 0
        started = time.perf_counter()
        for index in range(pairs):
            instrument = specs[index % 4].instrument_id
            for principal, side in ((seller, Side.SELL), (buyer, Side.BUY)):
                label = f"{side.value}-action-{index}"
                action = sha512(label.encode()).hexdigest() if identifiers == "long" else label
                sample = report is not None and index % 128 == 0
                before = time.perf_counter_ns() if sample else 0
                receipt = manager.submit_order(
                    principal, action, f"{side.value}-order-{index}",
                    instrument, side, 100, 1,
                )
                if sample:
                    samples.append(time.perf_counter_ns() - before)
                if not receipt.accepted:
                    raise RuntimeError("synthetic action rejected")
                fills += len(receipt.trades)
        elapsed = time.perf_counter() - started
        if fills != pairs:
            raise RuntimeError("unexpected synthetic fill count")
        manager.advance_run(RUN_ID, 2)
        checkpoint_error = None
        checkpoint_started = time.perf_counter()
        try:
            manager.checkpoint_run(RUN_ID)
        except CheckpointError as exc:
            if report is None:
                raise
            checkpoint_error = str(exc)
        checkpoint_seconds = time.perf_counter() - checkpoint_started
        head = store.timeline_head_sequence(RUN_ID)
        if report is not None:
            run = manager.get_run(RUN_ID)
            if run.market_revision != 2 * pairs:
                raise RuntimeError("unexpected market revision")
            report.update({
                "durable_actions": 2 * pairs,
                "fills": fills,
                "durable_action_seconds": elapsed,
                "durable_actions_per_second": 2 * pairs / elapsed,
                "latency_samples": len(samples),
                "sampled_p50_ns": percentile(samples, 50),
                "sampled_p95_ns": percentile(samples, 95),
                "sampled_p99_ns": percentile(samples, 99),
                "checkpoint_seconds": checkpoint_seconds,
                "checkpoint_error": checkpoint_error,
                "checkpoint_written": checkpoint_error is None,
                "head_sequence": head,
                "live_state_fingerprint": _state_fingerprint(
                    run.export_state(include_journal=False)
                ),
            })
        return head
    finally:
        store.close()


def _recover_v8(path: Path) -> dict[str, Any]:
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        run = manager.get_run(RUN_ID)
        return {RUN_ID: {
            "status": run.status.value, "current_tick": run.current_tick,
            "market_revision": run.market_revision,
            "head_sequence": store.timeline_head_sequence(RUN_ID),
            "state_fingerprint": _state_fingerprint(run.export_state(include_journal=False)),
        }}
    finally:
        store.close()


def _source_head_hash(path: Path) -> str:
    """Return the hash-chain head binding the generated logical event evidence."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT head_hash FROM runs WHERE run_id=?", (RUN_ID,)).fetchone()
    if row is None or not isinstance(row[0], bytes) or len(row[0]) != 32:
        raise RuntimeError("synthetic source head hash is invalid")
    return row[0].hex()


def _lookups(path: Path, keys: list[tuple[str, str]]) -> tuple[float, list[Any]]:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        reader = EvidenceReader(db, RUN_ID)
        start = time.perf_counter()
        result = [reader.action(pid, action) for pid, action in keys]
        return time.perf_counter() - start, result


def run_advanced(
    root: Path, pairs: int = 5000, identifiers: str = "short", repeats: int = 5,
) -> dict[str, Any]:
    if not 1 <= pairs <= 500_000 or identifiers not in ("short", "long"):
        raise ValueError("invalid workload")
    if not 1 <= repeats <= 10:
        raise ValueError("invalid repeats")
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    source, v9, v10 = (root / f"{name}.sqlite3" for name in ("v8", "v9", "v10"))
    head = _generate(source, pairs, identifiers)
    candidate = build_hybrid(
        source, v9, RUN_ID, through_sequence=max(1, head * 9 // 10),
        codec="zstd", block_rows=1024,
    )
    compact = build_compact_locator(v9, v10)
    expected = _recover_v8(source)
    paths = {"v8": source, "v9": v9, "v10": v10}
    recovery: dict[str, list[float]] = {name: [] for name in paths}
    order = list(paths)
    for index in range(repeats):
        for name in order[index % 3:] + order[:index % 3]:
            started = time.perf_counter()
            actual = _recover_v8(paths[name]) if name == "v8" else (
                recover_hybrid(paths[name])["runs"]
            )
            elapsed = time.perf_counter() - started
            if actual != expected:
                raise RuntimeError("direct recovery changed complete state")
            recovery[name].append(elapsed)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        keys = [(row[0], row[1]) for row in db.execute(
            "SELECT participant_id,action_id FROM timeline WHERE action_id IS NOT NULL "
            "ORDER BY sequence LIMIT 512"
        )]
    keys.extend([("buyer", f"missing-{i}") for i in range(32)])
    Random(42).shuffle(keys)
    lookup: dict[str, list[float]] = {"v9": [], "v10": []}
    for index in range(repeats):
        baseline_rows = None
        for name in (("v9", "v10") if index % 2 == 0 else ("v10", "v9")):
            elapsed, rows = _lookups(paths[name], keys)
            if baseline_rows is None:
                baseline_rows = rows
            elif rows != baseline_rows:
                raise RuntimeError("compact locator returned different exact raw identities")
            lookup[name].append(elapsed)
    result = {
        "report_version": 1, "github_sha": os.environ.get("GITHUB_SHA"),
        "identifiers": identifiers, "durable_actions": 2 * pairs,
        "database_bytes": {name: path.stat().st_size for name, path in paths.items()},
        "hybrid": candidate, "compact_locator": compact,
        "exact_recovered_state_match": True, "exact_lookup_rows_match": True,
        "recovery_seconds": recovery,
        "median_recovery_seconds": {
            name: statistics.median(samples) for name, samples in recovery.items()
        },
        "lookup_count_per_sample": len(keys),
        "lookup_seconds": lookup,
        "median_lookup_seconds": {
            name: statistics.median(samples) for name, samples in lookup.items()
        },
        "notes": [
            "Four-instrument matched workload, same source within each identifier mode.",
            "Long mode uses 128-character SHA-512 hex action IDs; original IDs retained "
            "inside compressed evidence, not replaced with probabilistic identity.",
            "Rotating recovery order, fresh connections/readers, shared process and warm OS cache.",
            "Recovery includes complete hash verification and state fingerprint; "
            "V9/V10 also certify the locator; V8 uses normal RunManager recovery.",
            "Lookup sample is the first 512 actions plus 32 misses in shuffled order.",
            "Retained DB lengths exclude source/candidate staging peak and dependencies.",
            "V9/V10 are offline read-only candidates; no live gateway timing.",
        ],
    }
    with (root / "advanced-report.json").open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=5000)
    parser.add_argument("--identifiers", choices=("short", "long"), default="short")
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args(argv)
    print(json.dumps(run_advanced(
        args.workdir, args.pairs, args.identifiers, args.repeats,
    ), indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
