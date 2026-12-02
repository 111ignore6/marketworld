"""Compare inline and prepared seal publication on identical V10 hot history."""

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

from marketworld.benchmarks.wal_budget_compare import lab_writer
from marketworld.market.models import Side
from marketworld.storage.group_commit import Submit
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.v10_init import InitManifest, initialize_v10

RUN = "prepared-seal"


def compare(root: Path, *, pairs: int = 2000, repeats: int = 3) -> dict[str, Any]:
    if not 32 <= pairs <= 2047 or not 1 <= repeats <= 5:
        raise ValueError("invalid workload")
    root.mkdir(parents=True, exist_ok=False)
    samples: dict[str, list[dict[str, Any]]] = {"inline": [], "prepared": []}
    expected: dict[str, Any] | None = None
    with TemporaryDirectory(dir=root) as directory:
        initial = Path(directory) / "initial.db"
        report = initialize_v10(initial, InitManifest.model_validate({
            "run_id": RUN, "seed": 42, "duration_ticks": 100,
            "instruments": [{"instrument_id": "ACME", "name": "Acme",
                             "initial_price_ticks": 100}],
            "participants": [
                {"participant_id": "buyer", "cash_minor": 100 * pairs},
                {"participant_id": "seller", "positions": {"ACME": pairs}},
            ],
        }))
        tokens = report["participant_tokens"]
        assert isinstance(tokens, dict)
        commands = [
            Submit(str(tokens[pid]), f"{pid}-{i}", f"{pid}-{i}", "ACME", side, 100, 1)
            for i in range(pairs)
            for pid, side in (("seller", Side.SELL), ("buyer", Side.BUY))
        ]
        for repeat in range(repeats):
            arms = ("inline", "prepared") if repeat % 2 == 0 else ("prepared", "inline")
            for arm in arms:
                path = Path(directory) / "sample.db"
                shutil.copyfile(initial, path)
                fills = 0
                with lab_writer(path, RUN, 256) as writer:
                    for offset in range(0, len(commands), 32):
                        receipts = writer.commit(commands[offset:offset + 32])
                        if not all(r.accepted for r in receipts):
                            raise RuntimeError("unexpected rejection")
                        fills += sum(len(r.trades) for r in receipts)
                    head = writer.checkpoint()
                    start = time.perf_counter()
                    if arm == "prepared":
                        plan = writer.prepare_seal(
                            through_sequence=head, codec="zstd", block_rows=256,
                        )
                        prepared = time.perf_counter()
                        writer.publish_prepared(plan)
                    else:
                        prepared = start
                        writer.seal(through_sequence=head, codec="zstd",
                                    block_rows=256, hot_preflight=True)
                    finished = time.perf_counter()
                    preparation_seconds = prepared - start
                    publication_seconds = finished - prepared
                start = time.perf_counter()
                recovered = recover_hybrid(path)
                recovery_seconds = time.perf_counter() - start
                if expected is None:
                    expected = recovered
                if recovered != expected or not recovered["verified"] or fills != pairs:
                    raise RuntimeError("market evidence changed")
                samples[arm].append({
                    "prepare_seconds": preparation_seconds,
                    "publish_seconds": publication_seconds,
                    "total_seal_seconds": preparation_seconds + publication_seconds,
                    "recovery_seconds": recovery_seconds, "bytes": path.stat().st_size,
                })
                path.unlink()
    medians = {
        arm: {key: statistics.median(row[key] for row in rows) for key in rows[0]}
        for arm, rows in samples.items()
    }
    result = {
        "actions": pairs * 2, "repeats": repeats, "samples": samples, "medians": medians,
        "exact_recovered_state": True,
        "notes": [
            "Same V10 code, genesis, workload, hot preflight and full post-audit.",
            "Prepare uses separate read-only snapshot; publish rechecks exact source rows.",
            "Publish wall time includes writer lock and commit, not measured lock wait.",
            "WAL/FULL, 32-action groups, 256-row zstd blocks, same Python reference kernel.",
            "No concurrent writer in timing trial; no claim of actual online latency.",
        ],
    }
    (root / "prepared-seal.json").write_text(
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
