"""Same-source V10 recovery comparison for incremental canonical journal hashing."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from marketworld.benchmarks.profile import run_profile
from marketworld.market.accounting import JournalEntry
from marketworld.market.journal_digest import JournalDigest
from marketworld.participants.service import RunManager
from marketworld.runs import checkpoint
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sqlite import SQLiteStore

RUN = "profile-persisted"


def _full_digest(journal: Iterable[JournalEntry]) -> str:
    digest = JournalDigest()
    for entry in journal:
        digest.append(entry)
    return digest.hexdigest()


def compare(root: Path, *, pairs: int = 4000, repeats: int = 3) -> dict[str, Any]:
    if not 10 <= pairs <= 50000 or not 1 <= repeats <= 7:
        raise ValueError("invalid recovery workload")
    root.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(dir=root) as scratch:
        source, candidate = Path(scratch) / "source.db", Path(scratch) / "candidate.db"
        run_profile(source, pairs=pairs, workload="multi")
        store = SQLiteStore(source)
        try:
            head = RunManager(store).checkpoint_run(RUN)
        finally:
            store.close()
        build_hybrid_direct(
            source, candidate, RUN, through_sequence=head, codec="zstd", compact=True,
        )
        expected = recover_hybrid(candidate)
        if expected["runs"][RUN]["head_sequence"] != head or not expected["verified"]:
            raise RuntimeError("baseline recovery failed")
        cached = checkpoint._journal_fingerprint
        original = JournalDigest.append
        count = 0

        def counted(self: JournalDigest, entry: JournalEntry) -> None:
            nonlocal count
            count += 1
            original(self, entry)

        samples: dict[str, list[dict[str, float | int]]] = {"full": [], "cached": []}
        for repeat in range(repeats):
            order = ("full", "cached") if repeat % 2 == 0 else ("cached", "full")
            for arm in order:
                count = 0
                with (
                    patch.object(
                        checkpoint, "_journal_fingerprint",
                        _full_digest if arm == "full" else cached,
                    ),
                    patch.object(JournalDigest, "append", counted),
                ):
                    start, cpu = time.perf_counter(), time.process_time()
                    actual = recover_hybrid(candidate)
                    wall, cpu_seconds = time.perf_counter() - start, time.process_time() - cpu
                if actual != expected:
                    raise RuntimeError("recovery fingerprint changed")
                samples[arm].append({
                    "wall_seconds": wall, "cpu_seconds": cpu_seconds, "hashed_entries": count,
                })
        medians = {
            arm: statistics.median(row["wall_seconds"] for row in rows)
            for arm, rows in samples.items()
        }
        full_counts = {row["hashed_entries"] for row in samples["full"]}
        cached_counts = {row["hashed_entries"] for row in samples["cached"]}
        # A valid checkpoint externalizes the openings and matched trades.
        # Refuse a misleading benchmark if it silently falls back to full replay.
        if full_counts != {2 * (pairs + 2)} or cached_counts != {pairs + 2}:
            raise RuntimeError(
                f"expected checkpoint digest reuse; got {full_counts=} {cached_counts=}"
            )
        result = {
            "actions": pairs * 2, "checkpoint_sequence": head,
            "candidate_bytes": candidate.stat().st_size, "repeats": repeats,
            "samples": samples, "median_wall_seconds": medians,
            "speedup": medians["full"] / medians["cached"],
            "exact_recovered_state_match": True, "verified_checkpoint_digest_reuse": True,
            "notes": [
                "Same V10 file; complete chain and semantic recovery in both arms.",
                "Only final journal fingerprint cache bypassed in full arm.",
                "Sparse reconciliation shared by both arms; no combined speedup claim.",
                "Construction excluded. Warm alternating runs, count instrumentation shared.",
            ],
        }
    (root / "journal-recovery.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=4000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, pairs=args.pairs, repeats=args.repeats), indent=2))


if __name__ == "__main__":
    main()
