"""Paired seal comparison: redundant pre-check versus transaction-fused recovery."""

from __future__ import annotations

import argparse
import json
import secrets
import shutil
import sqlite3
import statistics
import time
from collections.abc import Sequence
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from marketworld.benchmarks.profile import run_profile
from marketworld.storage import hybrid_writer
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.incremental_anchor import (
    audit_incremental_anchor,
    create_incremental_anchor,
    decode_anchor,
)
from marketworld.storage.sealed_range import SealError

RUN = "profile-persisted"


def compare(workdir: Path, pairs: int = 8000, repeats: int = 3) -> dict[str, Any]:
    if not 10 <= pairs <= 50000 or not 1 <= repeats <= 7:
        raise ValueError("invalid seal comparison size")
    workdir.mkdir(parents=True, exist_ok=False)
    key = secrets.token_bytes(32)
    samples: dict[str, list[dict[str, float | int]]] = {"redundant": [], "fused": []}
    original = hybrid_writer._recover_seal_start
    verify = hybrid_writer._HybridWriteStore.verify_hash_chain
    calls = 0

    def redundant_start(
        store: hybrid_writer._HybridWriteStore, db: sqlite3.Connection, run_id: str,
    ) -> None:
        original(store, db, run_id)
        if not store.verify_hash_chain(run_id):
            raise SealError("invalid original hybrid evidence")

    def counted(store: hybrid_writer._HybridWriteStore, run_id: str) -> bool:
        nonlocal calls
        calls += 1
        return verify(store, run_id)

    with TemporaryDirectory(dir=workdir) as scratch:
        root = Path(scratch)
        source, initial = root / "source.db", root / "initial.db"
        run_profile(source, pairs=pairs)
        build_hybrid_direct(source, initial, RUN, through_sequence=pairs,
                            codec="zstd", compact=True)
        token = create_incremental_anchor(source, initial, RUN, key=key)
        anchor = decode_anchor(token, key)
        expected = recover_hybrid(initial)
        expected_token: bytes | None = None
        for repeat in range(repeats):
            order = ("redundant", "fused") if repeat % 2 == 0 else ("fused", "redundant")
            for arm in order:
                path = root / f"{repeat}-{arm}.db"
                shutil.copyfile(initial, path)
                calls = 0
                with (
                    patch.object(hybrid_writer._HybridWriteStore, "verify_hash_chain", counted),
                    patch.object(hybrid_writer, "_recover_seal_start", redundant_start)
                    if arm == "redundant" else nullcontext(),
                ):
                    start, cpu = time.perf_counter(), time.process_time()
                    report = hybrid_writer.seal_hybrid_hot(
                        path, RUN, through_sequence=anchor.source_head_sequence,
                        codec="zstd", anchor_token=token, key=key,
                    )
                    elapsed, cpu_elapsed = time.perf_counter() - start, time.process_time() - cpu
                if calls != (3 if arm == "redundant" else 2):
                    raise RuntimeError("unexpected number of full verification passes")
                new_token = report["anchor_token"]
                if not isinstance(new_token, bytes):
                    raise RuntimeError("missing anchor")
                if expected_token is None:
                    expected_token = new_token
                if new_token != expected_token or recover_hybrid(path) != expected:
                    raise RuntimeError("seal result changed")
                audit_incremental_anchor(source, path, RUN, new_token, key=key)
                samples[arm].append({
                    "wall_seconds": elapsed, "cpu_seconds": cpu_elapsed,
                    "full_chain_calls": calls, "database_bytes": path.stat().st_size,
                })
                path.unlink()
        medians = {
            arm: statistics.median(row["wall_seconds"] for row in rows)
            for arm, rows in samples.items()
        }
        result = {
            "actions": pairs * 2, "initial_sealed_through": anchor.through_sequence,
            "sealed_through": anchor.source_head_sequence, "repeats": repeats,
            "exact_state_and_token_match": True, "full_source_audit_each_sample": True,
            "samples": samples, "median_wall_seconds": medians,
            "speedup": medians["redundant"] / medians["fused"],
            "notes": [
                "Same initial candidate copied outside timing; alternating arm order.",
                "Reference deliberately repeats the pre-check in the new fenced transaction.",
                "This isolates the extra full chain pass, not old lock timing.",
                "Both arms perform semantic recovery and complete post-seal verification.",
                "Additional independent recovery and source audit outside timed region.",
                "No relaxed durability, new format or physical power-loss claim.",
            ],
        }
    (workdir / "seal-admission.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=8000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, args.pairs, args.repeats), indent=2))


if __name__ == "__main__":
    main()
