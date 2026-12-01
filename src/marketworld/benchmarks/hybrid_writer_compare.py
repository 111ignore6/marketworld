"""Independent append/seal/restart cycles on the same initial market snapshot."""

from __future__ import annotations

import argparse
import json
import shutil
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.sqlite import SQLiteStore

RUN = "independent-cycles"


@contextmanager
def v8_session(path: Path) -> Iterator[tuple[RunManager, SQLiteStore]]:
    store = SQLiteStore(path)
    try:
        # Match the experimental writer's rollback journal and FULL sync.
        db = store._connection
        if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
            raise RuntimeError("could not configure matched journal mode")
        db.execute("PRAGMA synchronous=FULL")
        yield RunManager(store, checkpoint_interval_events=None), store
    finally:
        store.close()


def trade_pairs(
    manager: RunManager, buyer_token: str, seller_token: str, start: int, count: int,
) -> None:
    buyer = manager.authenticate(RUN, buyer_token)
    seller = manager.authenticate(RUN, seller_token)
    for index in range(start, start + count):
        ask = manager.submit_order(
            seller, f"a{index}", f"a{index}", "ACME", Side.SELL, 100, 1,
        )
        bid = manager.submit_order(
            buyer, f"b{index}", f"b{index}", "ACME", Side.BUY, 100, 1,
        )
        if not ask.accepted or not bid.accepted or len(bid.trades) != 1:
            raise RuntimeError("unexpected synthetic order outcome")


def compare(root: Path, pairs: int, cycles: int, codec: str = "zstd") -> dict[str, Any]:
    if not 1 <= pairs <= 10_000 or not 1 <= cycles <= 10:
        raise ValueError("invalid writer comparison size")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    source = root / "initial.sqlite3"
    v8 = root / "v8.sqlite3"
    v9 = root / "v9.sqlite3"
    v10 = root / "v10.sqlite3"
    total_pairs = pairs * (cycles + 1)
    with v8_session(source) as (manager, store):
        manager.create_run(ExperimentConfig(
            RUN, 42, (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),), 100,
        ))
        buyer = manager.register_participant(RUN, "buyer", cash_minor=total_pairs * 100 + 1000)
        seller = manager.register_participant(RUN, "seller", positions={"ACME": total_pairs})
        manager.start_run(RUN)
        trade_pairs(manager, buyer, seller, 0, pairs)
        manager.checkpoint_run(RUN)
        initial_head = store.timeline_head_sequence(RUN)
    shutil.copyfile(source, v8)
    for path, compact in ((v9, False), (v10, True)):
        build_hybrid_direct(
            source, path, RUN, through_sequence=initial_head, codec=codec, compact=compact,
        )
    # No replica can consult the original source after this point.
    source.rename(root / "retained-initial.sqlite3")
    reports = []
    for cycle in range(1, cycles + 1):
        rows: dict[str, Any] = {}
        fingerprints = []
        for name, path in (("v8", v8), ("v9", v9), ("v10", v10)):
            started = time.perf_counter()
            if name == "v8":
                with v8_session(path) as (manager, store):
                    opened = time.perf_counter()
                    trade_pairs(manager, buyer, seller, cycle * pairs, pairs)
                    finished = time.perf_counter()
                    head = manager.checkpoint_run(RUN)
                    fingerprint = _state_fingerprint(
                        manager.get_run(RUN).export_state(include_journal=False),
                    )
            else:
                with open_hybrid_manager(path) as manager:
                    opened = time.perf_counter()
                    trade_pairs(manager, buyer, seller, cycle * pairs, pairs)
                    finished = time.perf_counter()
                    head = manager.checkpoint_run(RUN)
                    fingerprint = _state_fingerprint(
                        manager.get_run(RUN).export_state(include_journal=False),
                    )
            closed = time.perf_counter()
            rows[name] = {
                "startup_seconds": opened - started,
                "durable_action_seconds": finished - opened,
                "durable_actions_per_second": pairs * 2 / (finished - opened),
                "checkpoint_fingerprint_close_seconds": closed - finished,
                "before_seal_bytes": path.stat().st_size,
                "head_sequence": head,
                "state_fingerprint": fingerprint,
            }
            fingerprints.append(fingerprint)
            if name != "v8":
                begin_seal = time.perf_counter()
                seal = seal_hybrid_hot(path, RUN, through_sequence=head, codec=codec)
                rows[name]["seal_seconds"] = time.perf_counter() - begin_seal
                rows[name]["seal"] = seal
                actual = recover_hybrid(path)["runs"][RUN]["state_fingerprint"]
                if actual != fingerprint:
                    raise RuntimeError("sealed candidate changed market state")
            rows[name]["after_seal_bytes"] = path.stat().st_size
        if len(set(fingerprints)) != 1 or len({row["head_sequence"] for row in rows.values()}) != 1:
            raise RuntimeError("independent writers diverged")
        reports.append({"cycle": cycle, "representations": rows})
    with v8_session(v8) as (manager, store):
        if not store.verify_hash_chain(RUN):
            raise RuntimeError("final V8 hash chain failed")
        expected = _state_fingerprint(manager.get_run(RUN).export_state(include_journal=False))
    if any(
        recover_hybrid(path)["runs"][RUN]["state_fingerprint"] != expected
        for path in (v9, v10)
    ):
        raise RuntimeError("final restart state differs")
    report = {
        "initial_actions": pairs * 2, "actions_per_cycle": pairs * 2,
        "cycles": cycles, "exact_state_match": True, "reports": reports,
        "durability": "DELETE journal + FULL sync on all writers",
        "notes": [
            "Experimental single-run independent writer, no source synchronization.",
            "Synthetic matched pairs; fixed V8/V9/V10 execution order; single sample per cycle.",
            "Standalone seal fully verifies old/new chain and does not VACUUM.",
            "File lengths exclude journals and do not measure workspace peak.",
            "Not a production SLA or hard-crash/power-loss certification.",
        ],
    }
    (root / "writer-report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8",
    )
    return report


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=2000)
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--codec", choices=("zstd", "deflate", "lz4"), default="zstd")
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, args.pairs, args.cycles, args.codec),
                     indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
