"""Same-source paired transaction batching at unchanged FULL/DELETE durability."""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.benchmarks.hybrid_writer_compare import RUN, trade_pairs, v8_session
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid


def compare(root: Path, pairs: int = 2000, repeats: int = 3) -> dict[str, Any]:
    if not 128 <= pairs <= 20000 or not 1 <= repeats <= 5:
        raise ValueError("invalid group comparison size")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    source = root / "initial.sqlite3"
    initial = root / "sealed.sqlite3"
    with v8_session(source) as (manager, store):
        manager.create_run(ExperimentConfig(
            RUN, 42, (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),), 100,
        ))
        buyer = manager.register_participant(RUN, "buyer", cash_minor=(pairs + 64) * 100)
        seller = manager.register_participant(RUN, "seller", positions={"ACME": pairs + 64})
        manager.start_run(RUN)
        trade_pairs(manager, buyer, seller, 0, 64)
        head = manager.checkpoint_run(RUN)
    build_hybrid_direct(source, initial, RUN, through_sequence=head, compact=True)
    sizes = (1, 8, 32, 128, 256)
    samples: dict[int, list[dict[str, Any]]] = {size: [] for size in sizes}
    expected = None
    for repeat in range(repeats):
        for size in (sizes if repeat % 2 == 0 else tuple(reversed(sizes))):
            path = root / f"sample-{repeat}-{size}.sqlite3"
            shutil.copyfile(initial, path)
            latencies = []
            with open_group_writer(path, RUN) as writer:
                start = time.perf_counter()
                pending: list[Submit] = []
                for index in range(64, 64 + pairs):
                    for command in (
                        Submit(seller, f"a{index}", f"a{index}", "ACME", Side.SELL, 100, 1),
                        Submit(buyer, f"b{index}", f"b{index}", "ACME", Side.BUY, 100, 1),
                    ):
                        pending.append(command)
                        if len(pending) == size:
                            then = time.perf_counter()
                            receipts = writer.commit(pending)
                            latencies.append(time.perf_counter() - then)
                            if (
                                len(receipts) != len(pending)
                                or not all(r.accepted for r in receipts)
                            ):
                                raise RuntimeError("group changed order outcome")
                            pending.clear()
                if pending:
                    then = time.perf_counter()
                    receipts = writer.commit(pending)
                    latencies.append(time.perf_counter() - then)
                    if len(receipts) != len(pending) or not all(r.accepted for r in receipts):
                        raise RuntimeError("group changed final order outcome")
                elapsed = time.perf_counter() - start
                writer.checkpoint()
            state = recover_hybrid(path)["runs"][RUN]
            identity = (state["state_fingerprint"], state["head_sequence"])
            if expected is None:
                expected = identity
            elif identity != expected:
                raise RuntimeError("group size changed recovered state")
            ordered = sorted(latencies)
            samples[size].append({
                "seconds": elapsed, "actions_per_second": 2 * pairs / elapsed,
                "group_transactions": len(latencies),
                "p50_group_ack_seconds": statistics.median(latencies),
                "p95_group_ack_seconds": ordered[(len(ordered) * 95 + 99) // 100 - 1],
                "retained_database_bytes": path.stat().st_size,
            })
    medians = {
        str(size): {
            field: statistics.median(row[field] for row in rows)
            for field in ("seconds", "actions_per_second", "p95_group_ack_seconds")
        }
        for size, rows in samples.items()
    }
    report = {
        "actions_per_sample": 2 * pairs, "repeats": repeats,
        "exact_recovered_state_match": True,
        "durability": "DELETE journal + FULL sync for every group size",
        "medians": medians, "samples": samples,
        "scope": "explicit operator groups; not HTTP latency or automatic group scheduling",
        "notes": [
            "Size 1 uses identical group API as baseline; all samples start from one sealed V10.",
            "Sequential matched pairs, alternating group-size order; "
            "timing excludes startup and checkpoint.",
            "Acknowledgement latency is per group, not per independently arriving command.",
            "All sample files retained. No simulated fsync or weaker durability.",
        ],
    }
    (root / "group-report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8",
    )
    return report


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=2000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, args.pairs, args.repeats), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
