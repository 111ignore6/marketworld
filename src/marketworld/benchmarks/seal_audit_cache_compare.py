"""Same-source repeated seal audit comparison with bounded semantic summaries."""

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
from marketworld.storage.seal_audit_cache import (
    MAX_SUMMARIES,
    MAX_SUMMARY_BYTES,
    MAX_SUMMARY_ROWS,
    SealAuditCache,
)
from marketworld.storage.v10_init import InitManifest, initialize_v10

RUN = "seal-audit-cache"


def compare(root: Path, *, pairs: int = 1000, cycles: int = 6, repeats: int = 3) -> dict[str, Any]:
    if not 32 <= pairs <= 5000 or not 2 <= cycles <= 16 or not 1 <= repeats <= 5:
        raise ValueError("invalid workload")
    if pairs * cycles > 50000:
        raise ValueError("invalid workload")
    root.mkdir(parents=True, exist_ok=False)
    samples: dict[str, list[dict[str, Any]]] = {"full": [], "summary": []}
    expected: dict[str, Any] | None = None
    with TemporaryDirectory(dir=root) as directory:
        initial = Path(directory) / "initial.db"
        report = initialize_v10(initial, InitManifest.model_validate({
            "run_id": RUN, "seed": 42, "duration_ticks": 100,
            "instruments": [{"instrument_id": "ACME", "name": "Acme",
                             "initial_price_ticks": 100}],
            "participants": [
                {"participant_id": "buyer", "cash_minor": 100 * pairs * cycles},
                {"participant_id": "seller", "positions": {"ACME": pairs * cycles}},
            ],
        }))
        tokens = report["participant_tokens"]
        assert isinstance(tokens, dict)
        commands = [
            Submit(str(tokens[pid]), f"{pid}-{i}", f"{pid}-{i}", "ACME", side, 100, 1)
            for i in range(pairs * cycles)
            for pid, side in (("seller", Side.SELL), ("buyer", Side.BUY))
        ]
        for repeat in range(repeats):
            arms = ("full", "summary") if repeat % 2 == 0 else ("summary", "full")
            for arm in arms:
                path = Path(directory) / "sample.db"
                shutil.copyfile(initial, path)
                fills = 0
                seal_seconds = 0.0
                cycle_metrics: list[dict[str, int | float]] = []
                cache = SealAuditCache() if arm == "summary" else None
                start = time.perf_counter()
                with lab_writer(path, RUN, 256) as writer:
                    writer._store._seal_audit_cache = cache
                    for cycle in range(cycles):
                        begin = cycle * pairs * 2
                        end = begin + pairs * 2
                        for offset in range(begin, end, 32):
                            receipts = writer.commit(commands[offset:min(offset + 32, end)])
                            if not all(r.accepted for r in receipts):
                                raise RuntimeError("unexpected rejection")
                            fills += sum(len(r.trades) for r in receipts)
                        head = writer.checkpoint()
                        before = time.perf_counter()
                        writer.seal(through_sequence=head, codec="zstd",
                                    block_rows=256, hot_preflight=True)
                        elapsed = time.perf_counter() - before
                        seal_seconds += elapsed
                        cycle_metrics.append({
                            "cycle": cycle + 1,
                            "seal_seconds": elapsed,
                            "cache_rows": cache.rows if cache else 0,
                            "digest_bytes": cache.digest_bytes if cache else 0,
                            "budget_rejections": cache.budget_rejections if cache else 0,
                        })
                lifecycle = time.perf_counter() - start
                start = time.perf_counter()
                recovered = recover_hybrid(path)
                recovery_seconds = time.perf_counter() - start
                if expected is None:
                    expected = recovered
                if recovered != expected or not recovered["verified"] or fills != pairs * cycles:
                    raise RuntimeError("market evidence changed")
                if cache is not None and (
                    len(cache._entries) > MAX_SUMMARIES
                    or cache.rows > MAX_SUMMARY_ROWS
                    or cache.bytes > MAX_SUMMARY_BYTES
                ):
                    raise RuntimeError("audit cache exceeded admission budget")
                samples[arm].append({
                    "seal_seconds": seal_seconds, "lifecycle_seconds": lifecycle,
                    "reused_rows": cache.reused_rows if cache else 0,
                    "verified_rows": cache.verified_rows if cache else 0,
                    "cache_rows": cache.rows if cache else 0,
                    "cache_blocks": len(cache._entries) if cache else 0,
                    "cache_hits": cache.hits if cache else 0,
                    "cache_misses": cache.misses if cache else 0,
                    "cache_logical_bytes": cache.bytes if cache else 0,
                    "digest_bytes": cache.digest_bytes if cache else 0,
                    "budget_rejections": cache.budget_rejections if cache else 0,
                    "cycle_metrics": cycle_metrics,
                    "recovery_seconds": recovery_seconds, "bytes": path.stat().st_size,
                })
                path.unlink()
    medians = {
        arm: {
            key: statistics.median(row[key] for row in rows)
            for key in rows[0]
            if key != "cycle_metrics"
        }
        for arm, rows in samples.items()
    }
    result = {
        "actions": pairs * cycles * 2, "cycles": cycles, "repeats": repeats,
        "samples": samples, "medians": medians,
        "exact_recovered_state": True,
        "cache_budget": {
            "blocks": MAX_SUMMARIES,
            "rows": MAX_SUMMARY_ROWS,
            "logical_bytes": MAX_SUMMARY_BYTES,
        },
        "notes": [
            "Same V10 code, genesis, workload, hot preflight, locator and catalog checks.",
            "Summary hits rehash all current compressed content, not only claimed digest.",
            "Full control has no summary cache; its zero counters mean not instrumented.",
            "WAL/FULL, 32-action groups, 256-row zstd blocks, same Python reference kernel.",
            "Independent recovery always fully audits; cache budgets are not RSS.",
        ],
    }
    (root / "seal-audit-cache.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=1000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--cycles", type=int, default=6)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, pairs=args.pairs, cycles=args.cycles,
                             repeats=args.repeats), indent=2))


if __name__ == "__main__":
    main()
