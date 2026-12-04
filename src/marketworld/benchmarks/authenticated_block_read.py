"""Measure authenticated reads from a real synthetic V10 candidate."""

import argparse
import json
import platform
import sqlite3
import statistics
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from random import Random

from marketworld.benchmarks.profile import run_profile
from marketworld.storage.anchor_proof import _peak, build_proof_nodes, read_authenticated_block
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.incremental_anchor import create_incremental_anchor, decode_anchor

RUN = "profile-persisted"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    args = parser.parse_args()
    samples = []
    with tempfile.TemporaryDirectory(dir=args.workdir) as scratch:
        source, candidate = Path(scratch) / "source.db", Path(scratch) / "v10.db"
        run_profile(source, pairs=8000)
        build_hybrid_direct(source, candidate, RUN, through_sequence=16000, block_rows=64,
                            codec="zstd", compact=True)
        key = bytes(32)
        token = create_incremental_anchor(source, candidate, RUN, key=key)
        anchor = decode_anchor(token, key)
        started = time.perf_counter()
        nodes = build_proof_nodes(candidate, token, key=key)
        build_seconds = time.perf_counter() - started
        with closing(sqlite3.connect(candidate)) as db:
            for sequence in (1, 8000, 8193, 16000):
                timings: dict[str, list[float]] = {"scan": [], "nodes": []}
                expected = read_authenticated_block(candidate, sequence, token, key=key)
                for trial in range(8):
                    for arm in list(timings)[::1 if trial % 2 == 0 else -1]:
                        start = time.perf_counter()
                        actual = read_authenticated_block(
                            candidate, sequence, token, key=key,
                            nodes=nodes if arm == "nodes" else None,
                        )
                        timings[arm].append(time.perf_counter() - start)
                        if actual != expected:
                            raise RuntimeError("indexed proof differs from scan")
                block, proof = expected
                offset, height, _ = _peak(anchor, proof.ordinal)
                full_payload = db.execute(
                    "SELECT sum(bytes) FROM (SELECT length(timeline)+length(trades) AS bytes "
                    "FROM sealed_blocks WHERE run_id=? ORDER BY first_sequence LIMIT ? OFFSET ?)",
                    (RUN, 1 << height, offset),
                ).fetchone()[0]
                samples.append({
                    "sequence": sequence, "ordinal": proof.ordinal, "peak_headers": 1 << height,
                    "peak_offset": offset, "sibling_bytes": len(proof.siblings) * 32,
                    "target_payload_bytes": len(block.timeline) + len(block.trades),
                    "full_peak_payload_bytes": full_payload,
                    "wall_seconds_median": {k: statistics.median(v) for k, v in timings.items()},
                })
        sample_order = list(nodes.starts)
        shuffled = sample_order.copy()
        Random(42).shuffle(shuffled)
        sweeps = {}
        for label, sequence_order in (("sequential", sample_order), ("random", shuffled)):
            sweep_times: dict[str, list[float]] = {"scan": [], "nodes": []}
            for index, sequence in enumerate(sequence_order):
                results = {}
                for arm in list(sweep_times)[::1 if index % 2 == 0 else -1]:
                    start = time.perf_counter()
                    results[arm] = read_authenticated_block(
                        candidate, sequence, token, key=key,
                        nodes=nodes if arm == "nodes" else None,
                    )
                    sweep_times[arm].append(time.perf_counter() - start)
                if results["scan"] != results["nodes"]:
                    raise RuntimeError("indexed proof differs from scan in directory sweep")
            sweeps[label] = {
                arm: {
                    "requests": len(values),
                    "median_seconds": statistics.median(values),
                    "p95_seconds": sorted(values)[(95 * len(values) + 99) // 100 - 1],
                    "total_seconds": sum(values),
                }
                for arm, values in sweep_times.items()
            }
        node_object_bytes = (
            sys.getsizeof(nodes) + sys.getsizeof(nodes.starts) + sys.getsizeof(nodes.levels)
            + sum(map(sys.getsizeof, nodes.starts)) + sum(map(sys.getsizeof, nodes.levels))
        )
        result = {"system": platform.system(), "sqlite": sqlite3.sqlite_version,
                  "python": platform.python_version(), "blocks": anchor.block_count,
                  "database_bytes": candidate.stat().st_size, "samples": samples,
                  "node_digest_bytes": nodes.digest_bytes, "node_build_seconds": build_seconds,
                  "node_object_bytes": node_object_bytes, "directory_sweeps": sweeps}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
