"""Paired native V10 recovery and random receipt evidence on identical sealed files."""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import time
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.benchmarks.hybrid_advanced import RUN_ID, _generate, _recover_v8
from marketworld.storage.block_kernel import use_kernel
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid

POLICIES = (128, 256, 1024)
BACKENDS = ("python", "rust")


def compare(
    root: Path, *, pairs: int = 6000, repeats: int = 3, probes: int = 128,
) -> dict[str, Any]:
    if not 512 <= pairs <= 50000 or not 1 <= repeats <= 5 or not 1 <= probes <= 512:
        raise ValueError("invalid native V10 comparison bounds")
    root.mkdir(parents=True, exist_ok=False)
    results: dict[str, Any] = {}
    with TemporaryDirectory(dir=root) as directory:
        folder = Path(directory)
        source = folder / "source.db"
        with use_kernel("python"):
            head = _generate(source, pairs, "short")
            expected = _recover_v8(source)
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
            raw = db.execute(
                "SELECT * FROM timeline WHERE run_id=? AND action_id IS NOT NULL "
                "AND participant_id IS NOT NULL ORDER BY sequence", (RUN_ID,),
            ).fetchall()
        selected = Random(42).sample(raw, min(probes, len(raw)))
        keys = [(row[4], row[5]) for row in selected]
        # Persist identical bytes once per size using the reference encoder.
        for size in POLICIES:
            path = folder / f"v10-{size}.db"
            with use_kernel("python"):
                start = time.perf_counter()
                build_hybrid_direct(source, path, RUN_ID, through_sequence=head,
                                    block_rows=size, codec="zstd", compact=True)
                build_seconds = time.perf_counter() - start
            samples: dict[str, list[dict[str, float]]] = {name: [] for name in BACKENDS}
            for repeat in range(repeats):
                order = BACKENDS if repeat % 2 == 0 else tuple(reversed(BACKENDS))
                for backend in order:
                    with use_kernel(backend):
                        start = time.perf_counter()
                        state = recover_hybrid(path)["runs"]
                        recovery = time.perf_counter() - start
                        if state != expected:
                            raise RuntimeError("native recovery changed market state")
                        with closing(sqlite3.connect(
                            path.as_uri() + "?mode=ro", uri=True,
                        )) as db:
                            db.execute("PRAGMA query_only=ON")
                            db.execute("BEGIN")
                            reader = EvidenceReader(db, RUN_ID)
                            reader.admit_indexed_ranges()
                            start = time.perf_counter()
                            found = [reader.action(pid, aid) for pid, aid in keys]
                            elapsed = time.perf_counter() - start
                            if found != selected:
                                raise RuntimeError("native exact evidence differs")
                            if any(
                                actual is None
                                or tuple(map(type, actual)) != tuple(map(type, original))
                                for actual, original in zip(found, selected, strict=True)
                            ):
                                raise RuntimeError("native evidence types differ")
                        samples[backend].append({
                            "recovery_seconds": recovery,
                            "point_seconds": elapsed,
                            "point_pooled_per_second": len(keys) / elapsed,
                        })
            results[str(size)] = {
                "database_bytes": path.stat().st_size, "build_seconds": build_seconds,
                "samples": samples,
                "medians": {
                    backend: {field: statistics.median(row[field] for row in rows)
                              for field in rows[0]}
                    for backend, rows in samples.items()
                },
            }
            path.unlink()
        source_bytes = source.stat().st_size
    report = {
        "actions": pairs * 2, "fills": pairs, "probes": len(keys), "repeats": repeats,
        "source_bytes": source_bytes, "policies": results, "all_exact": True,
        "notes": [
            "Same source and exact bytes for both kernels at each block size.",
            "All history sealed, Zstd, random original action identities, warm OS cache.",
            "Point lookup reads raw event evidence, not full HTTP receipt.",
            "Full semantic recovery includes chain, locator, checkpoint and ledger checks.",
            "Native path enforces identical expanded scalar budget during column decoding.",
            "No network, production default change, or new format.",
        ],
    }
    (root / "native-v10.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return report


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=6000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--probes", type=int, default=128)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, pairs=args.pairs, repeats=args.repeats,
                             probes=args.probes), indent=2))


if __name__ == "__main__":
    main()
