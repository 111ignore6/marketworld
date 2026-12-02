"""Isolate canonical encoder and source-row reuse on the same V10 code and genesis."""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import statistics
import time
from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from marketworld.benchmarks.wal_budget_compare import lab_writer
from marketworld.market.models import Side
from marketworld.storage import hybrid_writer
from marketworld.storage.group_commit import Submit
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sealed_range import RangeBlock, build_hot_range
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.v10_init import InitManifest, initialize_v10

RUN = "canonical-seal"


def _reference_json(value: Mapping[str, object] | Sequence[object]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _reference_hash(
    event_digest: bytes, run_id: str, participant_id: str, action_id: str,
    request_hash_blob: bytes,
) -> bytes:
    identity = _reference_json([run_id, participant_id, action_id]).encode("utf-8")
    return sha256(b"marketworld-action-v4\x00" + event_digest + identity
                  + b"\x00" + request_hash_blob).digest()


def _reference_range(
    db: sqlite3.Connection, run_id: str, first: int, last: int, *,
    identity_sink: list[tuple[str, str, str, int]], **kwargs: Any,
) -> RangeBlock:
    block = build_hot_range(db, run_id, first, last, **kwargs)
    identity_sink.extend((rid, pid, aid, seq) for rid, pid, aid, seq in db.execute(
        "SELECT run_id,participant_id,action_id,sequence FROM timeline "
        "WHERE run_id=? AND sequence BETWEEN ? AND ? "
        "AND participant_id IS NOT NULL AND action_id IS NOT NULL ORDER BY sequence",
        (run_id, first, last),
    ))
    return block


def compare(root: Path, *, pairs: int = 4000, repeats: int = 3) -> dict[str, Any]:
    if not 32 <= pairs <= 20000 or not 1 <= repeats <= 5:
        raise ValueError("invalid workload")
    root.mkdir(parents=True, exist_ok=False)
    samples: dict[str, list[dict[str, Any]]] = {"reference": [], "fused": []}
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
            arms = ("reference", "fused") if repeat % 2 == 0 else ("fused", "reference")
            for arm in arms:
                path = Path(directory) / "sample.db"
                shutil.copyfile(initial, path)
                with ExitStack() as scope:
                    if arm == "reference":
                        scope.enter_context(patch.object(
                            SQLiteStore, "_canonical_json", staticmethod(_reference_json),
                        ))
                        scope.enter_context(patch.object(
                            SQLiteStore, "_action_hash_v4", staticmethod(_reference_hash),
                        ))
                        scope.enter_context(patch.object(
                            hybrid_writer, "build_hot_range", _reference_range,
                        ))
                    fills = 0
                    with lab_writer(path, RUN, 256) as writer:
                        start = time.perf_counter()
                        for offset in range(0, len(commands), 32):
                            receipts = writer.commit(commands[offset:offset + 32])
                            if not all(r.accepted for r in receipts):
                                raise RuntimeError("unexpected rejection")
                            fills += sum(len(r.trades) for r in receipts)
                        write_seconds = time.perf_counter() - start
                        head = writer.checkpoint()
                        start = time.perf_counter()
                        writer.seal(through_sequence=head, codec="zstd",
                                    block_rows=256, hot_preflight=True)
                        seal_seconds = time.perf_counter() - start
                    start = time.perf_counter()
                    recovered = recover_hybrid(path)
                    recovery_seconds = time.perf_counter() - start
                if expected is None:
                    expected = recovered
                if recovered != expected or not recovered["verified"] or fills != pairs:
                    raise RuntimeError("market evidence changed")
                samples[arm].append({
                    "write_actions_per_second": pairs * 2 / write_seconds,
                    "write_seconds": write_seconds, "seal_seconds": seal_seconds,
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
            "Same code: reference restores original encoder construction and identity JSON.",
            "Reference also repeats SQL identity scan after verified range construction.",
            "Both arms retain empty-trades fast path; both run full post-seal and hot preflight.",
            "WAL/FULL, 32-action groups, 256-row zstd blocks, same native kernel.",
            "Compound optimization, not an isolated Rust or C language comparison.",
        ],
    }
    (root / "canonical-seal.json").write_text(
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
