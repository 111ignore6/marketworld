"""Compare persistent group writer seal cycles with close/recover/offline sealing."""

from __future__ import annotations

import argparse
import json
import platform
import secrets
import shutil
import sqlite3
import statistics
import time
from collections.abc import Sequence
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.benchmarks.hybrid_writer_compare import RUN, trade_pairs, v8_session
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.anchor_proof import build_append_consistency, build_proof_nodes
from marketworld.storage.anchor_state import load_anchor, publish_anchor
from marketworld.storage.group_commit import GroupWriter, Submit, open_group_writer
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import seal_hybrid_hot
from marketworld.storage.incremental_anchor import create_incremental_anchor, decode_anchor


def _append(writer: GroupWriter, buyer: str, seller: str, start: int, pairs: int) -> None:
    pending: list[Submit] = []
    for index in range(start, start + pairs):
        pending.extend((
            Submit(seller, f"a{index}", f"a{index}", "ACME", Side.SELL, 100, 1),
            Submit(buyer, f"b{index}", f"b{index}", "ACME", Side.BUY, 100, 1),
        ))
        if len(pending) == 128 or index == start + pairs - 1:
            receipts = writer.commit(pending)
            if (len(receipts) != len(pending) or not all(r.accepted for r in receipts)
                    or any(len(r.trades) != i % 2 for i, r in enumerate(receipts))):
                raise RuntimeError("group changed matched receipts")
            pending.clear()


def compare(root: Path, pairs: int = 1000, cycles: int = 8,
            repeats: int = 2, *, initial_pairs: int = 64,
            include_hot: bool = False) -> dict[str, Any]:
    if not 1 <= cycles <= 64 or not 1 <= repeats <= 5 or not 1 <= pairs:
        raise ValueError("invalid cycle comparison size")
    if not 1 <= initial_pairs or initial_pairs + pairs * cycles > 500_000:
        raise ValueError("total action budget exceeds one million")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    key = secrets.token_bytes(32)
    arms = ("offline", "persistent", "hot") if include_hot else ("offline", "persistent")
    samples: dict[str, list[dict[str, Any]]] = {arm: [] for arm in arms}
    expected: dict[str, Any] | None = None
    with TemporaryDirectory(dir=root) as scratch:
        directory = Path(scratch)
        source, initial = directory / "initial.db", directory / "sealed.db"
        total_pairs = pairs * cycles + initial_pairs
        with v8_session(source) as (manager, store):
            manager.create_run(ExperimentConfig(
                RUN, 42, (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),), 100,
            ))
            buyer = manager.register_participant(RUN, "buyer", cash_minor=total_pairs * 100)
            seller = manager.register_participant(RUN, "seller", positions={"ACME": total_pairs})
            manager.start_run(RUN)
            trade_pairs(manager, buyer, seller, 0, initial_pairs)
            head = manager.checkpoint_run(RUN)
        build_hybrid_direct(source, initial, RUN, through_sequence=head,
                            codec="zstd", compact=True)
        initial_token = create_incremental_anchor(source, initial, RUN, key=key)
        source.unlink()
        for repeat in range(repeats):
            order = arms if repeat % 2 == 0 else tuple(reversed(arms))
            for arm in order:
                path, state_path = directory / "sample.db", directory / "anchor.db"
                shutil.copyfile(initial, path)
                token = initial_token
                publish_anchor(state_path, token, expected=None, key=key)
                phases = []
                started, cpu = time.perf_counter(), time.process_time()
                with ExitStack() as session:
                    persistent = None
                    open_count = 0
                    initial_open_seconds = 0.0
                    if arm != "offline":
                        open_started = time.perf_counter()
                        persistent = session.enter_context(open_group_writer(path, RUN))
                        initial_open_seconds = time.perf_counter() - open_started
                        open_count += 1
                    for cycle in range(cycles):
                        start = time.perf_counter()
                        with ExitStack() as scope:
                            writer = persistent
                            if writer is None:
                                writer = scope.enter_context(open_group_writer(path, RUN))
                                open_count += 1
                            opened = time.perf_counter()
                            _append(writer, buyer, seller, initial_pairs + cycle * pairs, pairs)
                            written = time.perf_counter()
                            head = writer.checkpoint()
                            checkpointed = time.perf_counter()
                            if persistent is not None:
                                report = writer.seal(
                                    through_sequence=head, codec="zstd",
                                    anchor_token=token, key=key, hot_preflight=arm == "hot",
                                )
                        if persistent is None:
                            report = seal_hybrid_hot(
                                path, RUN, through_sequence=head, codec="zstd",
                                anchor_token=token, key=key,
                            )
                        sealed = time.perf_counter()
                        new = report["anchor_token"]
                        if (not isinstance(new, bytes)
                                or decode_anchor(new, key).through_sequence != head):
                            raise RuntimeError("invalid committed anchor")
                        publish_anchor(state_path, new, expected=token, key=key)
                        token = new
                        phases.append({
                            "cycle": cycle + 1, "head": head,
                            "open_seconds": opened - start,
                            "write_seconds": written - opened,
                            "checkpoint_seconds": checkpointed - written,
                            "seal_seconds": sealed - checkpointed,
                            "publication_seconds": time.perf_counter() - sealed,
                            "database_bytes": path.stat().st_size,
                            "free_page_bytes": report["reusable_free_page_bytes"],
                            "hot_preflight_rows": report.get("hot_preflight_rows"),
                        })
                wall = time.perf_counter() - started
                cpu_seconds = time.process_time() - cpu
                final = recover_hybrid(path)
                if not final["verified"] or final["runs"][RUN]["head_sequence"] != head:
                    raise RuntimeError("final recovery failed")
                nodes = build_proof_nodes(path, token, key=key)
                build_append_consistency(nodes, initial_token, token, key=key)
                if load_anchor(state_path, key=key) != token:
                    raise RuntimeError("external anchor publication differs")
                if expected is None:
                    expected = final
                elif final != expected:
                    raise RuntimeError("persistent writer changed recovered state")
                samples[arm].append({
                    "wall_seconds": wall, "cpu_seconds": cpu_seconds,
                    "writer_open_count": open_count, "cycles": phases,
                    "initial_open_seconds": initial_open_seconds,
                    "retained_database_bytes": path.stat().st_size,
                })
                path.unlink()
                state_path.unlink()
    medians = {
        arm: statistics.median(row["wall_seconds"] for row in rows)
        for arm, rows in samples.items()
    }
    result = {
        "actions_per_sample": pairs * cycles * 2, "cycles": cycles,
        "pairs_per_cycle": pairs, "initial_actions": initial_pairs * 2, "repeats": repeats,
        "exact_recovered_state_match": True, "median_wall_seconds": medians,
        "speedup": medians["offline"] / medians["persistent"], "samples": samples,
        "hot_preflight_speedup_vs_persistent": (
            medians["persistent"] / medians["hot"] if include_hot else None
        ),
        "system": platform.system(), "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "notes": [
            "Identical initial candidate; group size 128, FULL/DELETE on both paths.",
            "Persistent path avoids repeated startup/replay; "
            "all seal paths fully verify evidence before committing.",
            "Optional hot arm uses a bounded mutable-suffix preflight and the identical "
            "complete post-seal verification; old history is not exempt from validation.",
            "Independent actions have independent storage timestamps; compare semantic state, "
            "not physical bytes or MMR token equality between arms.",
            "Final full recovery outside measured interval; temporary databases removed.",
        ],
    }
    (root / "persistent-writer.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=1000)
    parser.add_argument("--cycles", type=int, default=8)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--initial-pairs", type=int, default=64)
    parser.add_argument("--include-hot", action="store_true")
    args = parser.parse_args(argv)
    print(json.dumps(compare(
        args.workdir, args.pairs, args.cycles, args.repeats,
        initial_pairs=args.initial_pairs, include_hot=args.include_hot,
    ), indent=2))


if __name__ == "__main__":
    main()
