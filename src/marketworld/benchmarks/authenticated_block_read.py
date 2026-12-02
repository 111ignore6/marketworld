"""Measure authenticated reads from a real synthetic V10 candidate."""

import argparse
import json
import platform
import sqlite3
import statistics
import tempfile
import time
from contextlib import closing
from pathlib import Path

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
        result = {"system": platform.system(), "sqlite": sqlite3.sqlite_version,
                  "python": platform.python_version(), "blocks": anchor.block_count,
                  "database_bytes": candidate.stat().st_size, "samples": samples,
                  "node_digest_bytes": nodes.digest_bytes, "node_build_seconds": build_seconds}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
