"""Diagnostic profiling and bounded seal cadence experiment on real V10.

Separate instrumented runs from paired wall-clock samples. No reduced audit.
"""
from __future__ import annotations

import argparse
import cProfile
import json
import pstats
import shutil
import statistics
import time
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast

from marketworld.benchmarks.wal_budget_compare import family_bytes, lab_writer
from marketworld.market.models import Side
from marketworld.storage.group_commit import Submit
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.v10_init import InitManifest, initialize_v10

RUN = "infrastructure-profile"


def _hotspots(profiler: cProfile.Profile) -> list[dict[str, Any]]:
    stats = cast(Any, pstats.Stats(profiler)).stats
    return [
        {"file": Path(key[0]).name, "line": key[1], "function": key[2],
         "calls": value[1], "self_seconds": value[2], "cumulative_seconds": value[3]}
        for key, value in sorted(stats.items(), key=lambda item: item[1][2], reverse=True)[:18]
    ]


def compare(
    root: Path, *, pairs: int = 1000, cycles: int = 6, repeats: int = 3,
) -> dict[str, Any]:
    if not 32 <= pairs <= 10000 or not 2 <= cycles <= 16 or not 1 <= repeats <= 5:
        raise ValueError("invalid infrastructure profile bounds")
    if pairs * cycles > 50000:
        raise ValueError("profile action budget exceeded")
    root.mkdir(parents=True, exist_ok=False)
    samples: dict[str, list[dict[str, Any]]] = {"eager": [], "bounded": []}
    expected: dict[str, Any] | None = None
    profiles: dict[str, Any] = {}
    with TemporaryDirectory(dir=root) as directory:
        initial = Path(directory) / "initial.db"
        config = InitManifest.model_validate({
            "run_id": RUN, "seed": 42, "duration_ticks": 100,
            "instruments": [{"instrument_id": "ACME", "name": "Acme",
                             "initial_price_ticks": 100}],
            "participants": [
                {"participant_id": "buyer", "cash_minor": 100 * pairs * cycles},
                {"participant_id": "seller", "positions": {"ACME": pairs * cycles}},
            ],
        })
        report = initialize_v10(initial, config)
        tokens = report["participant_tokens"]
        assert isinstance(tokens, dict)
        batches = [
            [
                Submit(str(tokens[pid]), f"{pid}-{i}", f"{pid}-{i}", "ACME", side, 100, 1)
                for i in range(cycle * pairs, (cycle + 1) * pairs)
                for pid, side in (("seller", Side.SELL), ("buyer", Side.BUY))
            ]
            for cycle in range(cycles)
        ]
        for repeat in range(repeats + 1):
            instrumented = repeat == repeats
            arms = ("eager", "bounded") if repeat % 2 == 0 else ("bounded", "eager")
            for arm in arms:
                path = Path(directory) / "sample.db"
                shutil.copyfile(initial, path)
                peak = family_bytes(path)
                write_seconds = checkpoint_seconds = seal_seconds = 0.0
                seals: list[float] = []
                phases = {key: cProfile.Profile() for key in ("write", "seal", "recovery")}
                counts: Counter[str] = Counter()
                active = ["idle"]

                def trace(
                    sql: str, counts: Counter[str] = counts, phase: list[str] = active,
                ) -> None:
                    normalized = sql.lstrip().upper()
                    if normalized.startswith("--"):
                        return
                    name = normalized.split(None, 1)[0] if normalized else "empty"
                    counts[f"{phase[0]}:{name}"] += 1

                start = time.perf_counter()
                with lab_writer(path, RUN, 256) as writer:
                    db = writer._store._connection
                    if instrumented:
                        db.set_trace_callback(trace)
                    hot = 0
                    fills = 0
                    for cycle, commands in enumerate(batches):
                        active[0] = "write"
                        before = time.perf_counter()
                        if instrumented:
                            phases["write"].enable()
                        for offset in range(0, len(commands), 32):
                            receipts = writer.commit(commands[offset:offset + 32])
                            if not all(r.accepted for r in receipts):
                                raise RuntimeError("unexpected rejection")
                            fills += sum(len(r.trades) for r in receipts)
                            peak = max(peak, family_bytes(path))
                        if instrumented:
                            phases["write"].disable()
                        write_seconds += time.perf_counter() - before
                        active[0] = "checkpoint"
                        before = time.perf_counter()
                        head = writer.checkpoint()
                        checkpoint_seconds += time.perf_counter() - before
                        hot += len(commands) + 1
                        # Bound the unsealed suffix by three cycles. Full audit
                        # stays mandatory at every actual seal.
                        if arm == "eager" or hot >= 3 * (2 * pairs + 1) or cycle == cycles - 1:
                            active[0] = "seal"
                            before = time.perf_counter()
                            if instrumented:
                                phases["seal"].enable()
                            writer.seal(through_sequence=head, codec="zstd",
                                        block_rows=256, hot_preflight=True)
                            if instrumented:
                                phases["seal"].disable()
                            elapsed = time.perf_counter() - before
                            seals.append(elapsed)
                            seal_seconds += elapsed
                            hot = 0
                        peak = max(peak, family_bytes(path))
                    db.set_trace_callback(None)
                lifecycle = time.perf_counter() - start
                if fills != pairs * cycles:
                    raise RuntimeError("unexpected fills")
                before = time.perf_counter()
                if instrumented:
                    phases["recovery"].enable()
                recovered = recover_hybrid(path)
                if instrumented:
                    phases["recovery"].disable()
                recovery = time.perf_counter() - before
                if expected is None:
                    expected = recovered
                if recovered != expected or not recovered["verified"]:
                    raise RuntimeError("seal schedule changed recovered state")
                if instrumented:
                    profiles[arm] = {
                        "sql_statement_counts": dict(counts),
                        "hotspots": {key: _hotspots(value) for key, value in phases.items()},
                    }
                else:
                    samples[arm].append({
                        "write_seconds": write_seconds, "checkpoint_seconds": checkpoint_seconds,
                        "seal_seconds": seal_seconds, "seal_count": len(seals),
                        "maximum_seal_seconds": max(seals), "lifecycle_seconds": lifecycle,
                        "recovery_seconds": recovery, "sampled_peak_family_bytes": peak,
                        "retained_bytes": family_bytes(path),
                        "lifecycle_actions_per_second": pairs * cycles * 2 / lifecycle,
                    })
                path.unlink()
    medians = {
        arm: {key: statistics.median(row[key] for row in rows) for key in rows[0]}
        for arm, rows in samples.items()
    }
    result = {
        "actions": pairs * cycles * 2, "cycles": cycles, "repeats": repeats,
        "medians": medians, "samples": samples, "exact_recovered_state": True,
        "profiles": profiles,
        "notes": [
            "One live V10 session per sample, WAL/FULL 256-page policy, 32-action groups.",
            "Same checkpoint cadence, seal every cycle vs at most every three cycles.",
            "All actual seals retain hot preflight and complete post-audit.",
            "Final storage includes reusable pages; no VACUUM.",
            "Separate cProfile and SQL trace run not included in wall-clock medians.",
            "SQL counts exclude nested trigger trace duplication only where marked by SQLite.",
            "Sampled peak can miss transient journal spikes. Not a production policy.",
        ],
    }
    (root / "infrastructure-profile.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=1000)
    parser.add_argument("--cycles", type=int, default=6)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    result = compare(args.workdir, pairs=args.pairs, cycles=args.cycles, repeats=args.repeats)
    # Full diagnostic detail in the artifact; concise summary in logs.
    print(json.dumps({k: v for k, v in result.items() if k != "samples"}, indent=2))


if __name__ == "__main__":
    main()
