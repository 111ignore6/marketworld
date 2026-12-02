"""Compare redundant payload scans against verified-header MMR construction."""

from __future__ import annotations

import argparse
import json
import secrets
import sqlite3
import statistics
import time
from collections.abc import Sequence
from contextlib import closing, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from marketworld.benchmarks.profile import run_profile
from marketworld.storage import incremental_anchor
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.incremental_anchor import (
    PrefixAnchor,
    _append_block,
    _scan_verified_frontier,
    create_incremental_anchor,
    decode_anchor,
)
from marketworld.storage.sealed_catalog import FIELDS
from marketworld.storage.sealed_range import RangeBlock, SealError, decode_range

RUN = "profile-persisted"


def legacy_frontier(
    db: sqlite3.Connection, run_id: str, version: int, through: int, head_hash: bytes,
    *, old: PrefixAnchor | None = None, decode_payloads: bool = True,
) -> tuple[list[bytes | None], int]:
    """Full-row reference: previous audited path decodes every payload again."""
    frontier: list[bytes | None] = []
    count = 0
    first = 1
    previous = None
    matched = old is None
    for row in db.execute(
        f"SELECT {FIELDS} FROM sealed_blocks WHERE run_id=? ORDER BY first_sequence",
        (run_id,),
    ):
        block = RangeBlock(*row)
        if decode_payloads:
            decode_range(block)
        if (
            block.first_sequence != first or block.previous_hash != previous
            or not first <= block.last_sequence <= through
        ):
            raise SealError("invalid reference directory")
        frontier, count = _append_block(frontier, count, run_id, version, block)
        if old is not None and block.last_sequence == old.through_sequence:
            matched = (
                count == old.block_count and tuple(frontier) == old.frontier
                and block.head_hash == old.head_hash
            )
        first = block.last_sequence + 1
        previous = block.head_hash
    if first != through + 1 or previous != head_hash or not matched:
        raise SealError("invalid reference frontier")
    return frontier, count


def compare(workdir: Path, pairs: int = 8000, repeats: int = 3,
            codec: str = "zstd") -> dict[str, Any]:
    if not 1 <= pairs <= 50000 or not 1 <= repeats <= 7:
        raise ValueError("invalid benchmark size")
    workdir.mkdir(parents=True, exist_ok=False)
    key = secrets.token_bytes(32)
    samples: dict[str, list[dict[str, float]]] = {"legacy": [], "projected": []}
    scan_samples: dict[str, list[float]] = {"legacy": [], "projected": []}
    with TemporaryDirectory(dir=workdir) as scratch:
        source, candidate = Path(scratch) / "source.db", Path(scratch) / "v10.db"
        run_profile(source, pairs=pairs)
        build_hybrid_direct(source, candidate, RUN, through_sequence=pairs * 2,
                            block_rows=256, codec=codec, compact=True)
        expected = create_incremental_anchor(source, candidate, RUN, key=key)
        anchor = decode_anchor(expected, key)
        with closing(sqlite3.connect(candidate)) as db:
            db.execute("BEGIN")
            payload_bytes = int(db.execute(
                "SELECT COALESCE(SUM(length(timeline)+length(trades)),0) FROM sealed_blocks"
            ).fetchone()[0])
            for repeat in range(repeats):
                order = ("legacy", "projected") if repeat % 2 == 0 else ("projected", "legacy")
                for arm in order:
                    started = time.perf_counter()
                    args = (db, RUN, anchor.version, anchor.through_sequence, anchor.head_hash)
                    if arm == "legacy":
                        result = legacy_frontier(*args, decode_payloads=False)
                    else:
                        result = _scan_verified_frontier(*args)
                    scan_samples[arm].append(time.perf_counter() - started)
                    if result != (list(anchor.frontier), anchor.block_count):
                        raise RuntimeError("frontier changed")
            db.rollback()
        for repeat in range(repeats):
            order = ("legacy", "projected") if repeat % 2 == 0 else ("projected", "legacy")
            for arm in order:
                with (
                    patch.object(incremental_anchor, "_scan_verified_frontier", legacy_frontier)
                    if arm == "legacy" else nullcontext()
                ):
                    wall, cpu = time.perf_counter(), time.process_time()
                    actual = create_incremental_anchor(source, candidate, RUN, key=key)
                    samples[arm].append({
                        "wall_seconds": time.perf_counter() - wall,
                        "cpu_seconds": time.process_time() - cpu,
                    })
                if actual != expected:
                    raise RuntimeError("authenticated token changed")
        result_report = {
            "actions": pairs * 2,
            "blocks": anchor.block_count,
            "repeats": repeats,
            "codec": codec,
            "database_bytes": candidate.stat().st_size,
            "legacy_payload_bytes_projected_into_python": payload_bytes,
            "exact_token_match": True,
            "standalone_frontier_scan_samples": scan_samples,
            "standalone_frontier_scan_median": {
                arm: statistics.median(values) for arm, values in scan_samples.items()
            },
            "full_audit_samples": samples,
            "full_audit_median_wall_seconds": {
                arm: statistics.median(row["wall_seconds"] for row in values)
                for arm, values in samples.items()
            },
            "notes": [
                "Same V8/V10 pair, alternating order, warmed by initial complete audit.",
                "Scan-only reference includes full payload projection but no decoding.",
                "Full audit reference decodes payloads again after identical full verification.",
                "Payload projection bytes are not actual physical I/O or process RSS.",
                "Neither mode changes MMR, token, durability or storage format.",
            ],
        }
    (workdir / "frontier-compare.json").write_text(
        json.dumps(result_report, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result_report


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=8000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--codec", choices=("deflate", "zstd"), default="zstd")
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, args.pairs, args.repeats, args.codec), indent=2))


if __name__ == "__main__":
    main()
