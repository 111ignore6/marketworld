"""Compare direct trade projection with the original mapping on identical history."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from marketworld.benchmarks.profile import run_profile
from marketworld.participants.service import RunManager
from marketworld.storage import hybrid_recovery
from marketworld.storage.event_blocks import Row
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.wire_schema import TRADES

RUN = "profile-persisted"
NAMES = tuple(name for name, _ in TRADES)


def _legacy_trade(row: Row) -> dict[str, object]:
    return SQLiteStore._trade_record(dict(zip(NAMES, row, strict=True)))


def compare(workdir: Path, pairs: int = 8000, repeats: int = 3) -> dict[str, Any]:
    if not 10 <= pairs <= 50000 or not 1 <= repeats <= 7:
        raise ValueError("invalid recovery comparison size")
    workdir.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(dir=workdir) as scratch:
        root = Path(scratch)
        source, candidate = root / "source.db", root / "candidate.db"
        run_profile(source, pairs=pairs)
        store = SQLiteStore(source)
        try:
            manager = RunManager(store)
            manager.checkpoint_run(RUN)
            head = store.timeline_head_sequence(RUN)
        finally:
            store.close()
        build_hybrid_direct(source, candidate, RUN, through_sequence=head,
                            codec="zstd", compact=True)
        expected = recover_hybrid(candidate)
        samples: dict[str, list[dict[str, float | int]]] = {"legacy": [], "direct": []}
        project = hybrid_recovery._project_trade
        calls = 0

        def reference(row: Row) -> dict[str, object]:
            nonlocal calls
            calls += 1
            return _legacy_trade(row)

        def direct(row: Row) -> dict[str, object]:
            nonlocal calls
            calls += 1
            return project(row)

        for repeat in range(repeats):
            order = ("legacy", "direct") if repeat % 2 == 0 else ("direct", "legacy")
            for arm in order:
                calls = 0
                with patch.object(
                    hybrid_recovery, "_project_trade", reference if arm == "legacy" else direct,
                ):
                    start, cpu = time.perf_counter(), time.process_time()
                    result = recover_hybrid(candidate)
                    elapsed, cpu_elapsed = time.perf_counter() - start, time.process_time() - cpu
                if result != expected:
                    raise RuntimeError("recovery state changed")
                samples[arm].append({
                    "wall_seconds": elapsed, "cpu_seconds": cpu_elapsed, "trade_projections": calls,
                })
        counts = {row["trade_projections"] for rows in samples.values() for row in rows}
        if len(counts) != 1 or 0 in counts:
            raise RuntimeError("comparison must project the same non-empty trade history")
        medians = {
            arm: statistics.median(row["wall_seconds"] for row in rows)
            for arm, rows in samples.items()
        }
        report = {
            "actions": pairs * 2, "head_sequence": head, "repeats": repeats,
            "database_bytes": candidate.stat().st_size, "samples": samples,
            "median_wall_seconds": medians, "speedup": medians["legacy"] / medians["direct"],
            "exact_state_match": True, "same_projection_count": True,
            "notes": [
                "Same V10 file and checkpoint; both arms keep complete verification.",
                "Only trade projection is replaced. Block-range optimization stays enabled.",
                "Warm comparison, alternating order; no claim about physical I/O or RSS.",
            ],
        }
    (workdir / "recovery-projection.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return report


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=8000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, args.pairs, args.repeats), indent=2))


if __name__ == "__main__":
    main()
