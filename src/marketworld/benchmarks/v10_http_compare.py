"""Compare V8 and explicit V10 participant HTTP adapters on the same source."""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import time
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from fastapi.testclient import TestClient

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.market.instruments import InstrumentSpec
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sqlite import SQLiteStore

RUN = "http-profile"


def _actions(client: TestClient, buyer: str, seller: str, pairs: int) -> dict[str, Any]:
    # Identical serial client requests; no network transport or HTTP coalescing.
    url = f"/api/v1/runs/{RUN}/orders"
    latencies = []
    trades = 0
    started = time.perf_counter()
    for i in range(pairs):
        for side, token in (("sell", seller), ("buy", buyer)):
            action = f"{side}-{i}"
            before = time.perf_counter()
            response = client.post(
                url, headers={"Authorization": f"Bearer {token}", "Idempotency-Key": action},
                json={
                    "order_id": action, "instrument_id": "ACME", "side": side,
                    "price_ticks": 100, "quantity": 1,
                },
            )
            latencies.append(time.perf_counter() - before)
            response.raise_for_status()
            receipt = response.json()
            if not receipt["accepted"] or len(receipt["trades"]) != int(side == "buy"):
                raise RuntimeError("HTTP workload receipt differs")
            trades += len(receipt["trades"])
    wall = time.perf_counter() - started
    return {
        "actions": 2 * pairs, "trades": trades, "wall_seconds": wall,
        "actions_per_second": 2 * pairs / wall,
        "latency_p50_ms": 1000 * statistics.median(latencies),
        "latency_p95_ms": 1000 * sorted(latencies)[(95 * len(latencies) + 99) // 100 - 1],
    }


def compare(root: Path, *, pairs: int = 500, repeats: int = 3) -> dict[str, Any]:
    # Import with MARKETWORLD_DATABASE_PATH=:memory: in benchmark invocations
    # to avoid the existing default V8 module-level application file.
    from marketworld.api.app import create_app

    if not 1 <= pairs <= 10000 or not 1 <= repeats <= 5:
        raise ValueError("invalid HTTP benchmark size")
    root.mkdir(parents=True, exist_ok=False)
    results: dict[str, list[dict[str, Any]]] = {"v8": [], "v10": []}
    expected: str | None = None
    with TemporaryDirectory(dir=root) as directory:
        scratch = Path(directory)
        source, hybrid = scratch / "source.db", scratch / "initial-v10.db"
        store = SQLiteStore(source)
        try:
            manager = RunManager(store, checkpoint_interval_events=None)
            manager.create_run(ExperimentConfig(
                RUN, 42, (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),), 10,
            ))
            buyer = manager.register_participant(RUN, "buyer", cash_minor=100 * pairs)
            seller = manager.register_participant(RUN, "seller", positions={"ACME": pairs})
            manager.start_run(RUN)
            head = manager.checkpoint_run(RUN)
        finally:
            store.close()
        build_hybrid_direct(source, hybrid, RUN, through_sequence=head, compact=True)
        for repeat in range(repeats):
            order = ("v8", "v10") if repeat % 2 == 0 else ("v10", "v8")
            for arm in order:
                path = scratch / "sample.db"
                shutil.copyfile(source if arm == "v8" else hybrid, path)
                if arm == "v8":
                    store = SQLiteStore(path)
                    try:
                        # Compare equal durability settings, not default WAL/NORMAL vs FULL.
                        store._connection.execute("PRAGMA journal_mode=DELETE")
                        store._connection.execute("PRAGMA synchronous=FULL")
                        mode = store._connection.execute("PRAGMA journal_mode").fetchone()[0]
                        if mode != "delete":
                            raise RuntimeError("V8 comparison requires DELETE journal")
                        started = time.perf_counter()
                        manager = RunManager(store, checkpoint_interval_events=None)
                        with TestClient(create_app(manager)) as client:
                            startup = time.perf_counter() - started
                            sample = _actions(client, buyer, seller, pairs)
                        if not store.verify_hash_chain(RUN):
                            raise RuntimeError("V8 comparison evidence differs")
                        fingerprint = _state_fingerprint(
                            manager.get_run(RUN).export_state(include_journal=False),
                        )
                    finally:
                        store.close()
                else:
                    started = time.perf_counter()
                    with TestClient(create_app(v10_path=path)) as client:
                        startup = time.perf_counter() - started
                        sample = _actions(client, buyer, seller, pairs)
                    recovered = recover_hybrid(path)
                    if not recovered["verified"]:
                        raise RuntimeError("V10 comparison recovery failed")
                    fingerprint = str(recovered["runs"][RUN]["state_fingerprint"])
                if expected is None:
                    expected = fingerprint
                elif fingerprint != expected:
                    raise RuntimeError("HTTP backends produced different semantic state")
                sample.update({
                    "startup_seconds": startup, "database_bytes": path.stat().st_size,
                })
                results[arm].append(sample)
                path.unlink()
    report = {
        "pairs": pairs, "repeats": repeats, "samples": results,
        "median_actions_per_second": {
            arm: statistics.median(sample["actions_per_second"] for sample in samples)
            for arm, samples in results.items()
        },
        "exact_semantic_state_match": True,
        "notes": [
            "In-process TestClient; sequential requests, excludes real network transport.",
            "Same initial source; V8 forced to DELETE/FULL to match V10.",
            "V10 per-request transactions, no HTTP group coalescing.",
            "Initial prefix is small, no long-history or concurrent client claim.",
            "Final verification outside measured action latency.",
        ],
    }
    (root / "v10-http.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return report


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=500)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, pairs=args.pairs, repeats=args.repeats), indent=2))


if __name__ == "__main__":
    main()
