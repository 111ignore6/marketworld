"""Independent append/seal/restart cycles on the same initial market snapshot."""

from __future__ import annotations

import argparse
import json
import platform
import secrets
import shutil
import sqlite3
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from threading import Event, Thread
from typing import Any

from marketworld.benchmarks.archive_scale import workspace_bytes
from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.benchmarks.profile import _rss_peak_bytes
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.anchor_state import publish_anchor
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.incremental_anchor import create_incremental_anchor, decode_anchor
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
    workload: str = "matched",
) -> None:
    buyer = manager.authenticate(RUN, buyer_token)
    seller = manager.authenticate(RUN, seller_token)
    for index in range(start, start + count):
        instrument = f"S{index % 4}" if workload == "multi" else "ACME"
        ask = manager.submit_order(
            seller, f"a{index}", f"a{index}", instrument, Side.SELL, 100, 1,
        )
        if workload == "cancel":
            if not ask.accepted or not manager.cancel_order(
                seller, f"c{index}", f"a{index}",
            ).accepted:
                raise RuntimeError("unexpected synthetic cancel outcome")
            continue
        price = 99 if workload == "resting" else 100
        expected_fills = int(workload != "resting")
        bid = manager.submit_order(
            buyer, f"b{index}", f"b{index}", instrument, Side.BUY, price, 1,
        )
        if (not ask.accepted or not bid.accepted or ask.trades
                or len(bid.trades) != expected_fills):
            raise RuntimeError("unexpected synthetic order outcome")


def _compare(
    root: Path, pairs: int, cycles: int, codec: str = "zstd", *,
    workload: str = "matched", include_v9: bool = True,
) -> dict[str, Any]:
    total_pairs = pairs * (cycles + 1)
    if (
        not 1 <= cycles <= 64 or not 1 <= pairs or total_pairs > 500_000
        or workload not in {"matched", "multi", "cancel", "resting"}
        or (workload == "resting" and total_pairs > 50_000)
    ):
        raise ValueError("invalid writer comparison size")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    source = root / "initial.sqlite3"
    v8 = root / "v8.sqlite3"
    v9 = root / "v9.sqlite3"
    v10 = root / "v10.sqlite3"
    arms = [("v8", v8), ("v9", v9), ("v10", v10)] if include_v9 else [("v8", v8), ("v10", v10)]
    symbols = tuple(f"S{i}" for i in range(4)) if workload == "multi" else ("ACME",)
    with v8_session(source) as (manager, store):
        manager.create_run(ExperimentConfig(
            RUN, 42, tuple(InstrumentSpec(symbol, symbol, initial_price_ticks=100)
                          for symbol in symbols), 100,
        ))
        buyer = manager.register_participant(RUN, "buyer", cash_minor=total_pairs * 100 + 1000)
        seller = manager.register_participant(
            RUN, "seller", positions={symbol: total_pairs for symbol in symbols},
        )
        manager.start_run(RUN)
        trade_pairs(manager, buyer, seller, 0, pairs, workload)
        manager.checkpoint_run(RUN)
        initial_head = store.timeline_head_sequence(RUN)
    shutil.copyfile(source, v8)
    for name, path in arms[1:]:
        build_hybrid_direct(
            source, path, RUN, through_sequence=initial_head, codec=codec, compact=name == "v10",
        )
    key = secrets.token_bytes(32)
    started = time.perf_counter()
    token = create_incremental_anchor(source, v10, RUN, key=key)
    token_path = root / "anchor.sqlite3"
    publish_anchor(token_path, token, expected=None, key=key)
    bootstrap_seconds = time.perf_counter() - started
    # No replica can consult the original source after this point.
    source.rename(root / "retained-initial.sqlite3")
    reports = []
    for cycle in range(1, cycles + 1):
        rows: dict[str, Any] = {}
        fingerprints = []
        shift = (cycle - 1) % len(arms)
        for name, path in arms[shift:] + arms[:shift]:
            started = time.perf_counter()
            if name == "v8":
                with v8_session(path) as (manager, store):
                    opened = time.perf_counter()
                    trade_pairs(manager, buyer, seller, cycle * pairs, pairs, workload)
                    finished = time.perf_counter()
                    head = manager.checkpoint_run(RUN)
                    fingerprint = _state_fingerprint(
                        manager.get_run(RUN).export_state(include_journal=False),
                    )
            else:
                with open_hybrid_manager(path) as manager:
                    opened = time.perf_counter()
                    trade_pairs(manager, buyer, seller, cycle * pairs, pairs, workload)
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
                seal = seal_hybrid_hot(
                    path, RUN, through_sequence=head, codec=codec,
                    anchor_token=token if name == "v10" else None,
                    key=key if name == "v10" else None,
                )
                if name == "v10":
                    next_token = seal.pop("anchor_token")
                    if not isinstance(next_token, bytes):
                        raise RuntimeError("missing standalone token")
                    publish_anchor(token_path, next_token, expected=token, key=key)
                    token = next_token
                    rows[name]["authenticated_root"] = decode_anchor(token, key).root.hex()
                rows[name]["seal_seconds"] = time.perf_counter() - begin_seal
                rows[name]["seal"] = seal
                actual = recover_hybrid(path)["runs"][RUN]["state_fingerprint"]
                if actual != fingerprint:
                    raise RuntimeError("sealed candidate changed market state")
            rows[name]["after_seal_bytes"] = path.stat().st_size
        if len(set(fingerprints)) != 1 or len({row["head_sequence"] for row in rows.values()}) != 1:
            raise RuntimeError("independent writers diverged")
        reports.append({"cycle": cycle, "representations": rows})
        with (root / "writer-progress.jsonl").open("a", encoding="utf-8") as progress:
            progress.write(json.dumps(reports[-1], allow_nan=False) + "\n")
    with v8_session(v8) as (manager, store):
        if not store.verify_hash_chain(RUN):
            raise RuntimeError("final V8 hash chain failed")
        expected = _state_fingerprint(manager.get_run(RUN).export_state(include_journal=False))
    if any(
        recover_hybrid(path)["runs"][RUN]["state_fingerprint"] != expected
        for _, path in arms[1:]
    ):
        raise RuntimeError("final restart state differs")
    report = {
        "initial_actions": pairs * 2, "actions_per_cycle": pairs * 2,
        "workload": workload, "total_actions": total_pairs * 2,
        "anchor_bootstrap_seconds": bootstrap_seconds,
        "cycles": cycles, "exact_state_match": True, "reports": reports,
        "durability": "DELETE journal + FULL sync on all writers",
        "notes": [
            "Experimental single-run independent writer, no source synchronization.",
            "Synthetic actions; execution order rotates each cycle; one sample per arm per cycle.",
            "Standalone seal fully verifies old/new chain and does not VACUUM.",
            "Per-arm database lengths exclude journals.",
            "Not a production SLA or hard-crash/power-loss certification.",
        ],
    }
    return report


def compare(
    root: Path, pairs: int, cycles: int, codec: str = "zstd", *,
    workload: str = "matched", include_v9: bool = True,
) -> dict[str, Any]:
    root = root.resolve()
    stopped = Event()
    peak = 0
    samples = 0
    interval = 0.1

    def sample() -> None:
        nonlocal peak, samples
        while not stopped.wait(interval):
            peak = max(peak, workspace_bytes(root))
            samples += 1

    observer = Thread(target=sample, name="writer-workspace-sampler")
    observer.start()
    started, cpu = time.perf_counter(), time.process_time()
    try:
        report = _compare(root, pairs, cycles, codec, workload=workload, include_v9=include_v9)
    finally:
        stopped.set()
        observer.join()
    report["resources"] = {
        "workspace_file_bytes_sampled_peak": max(peak, workspace_bytes(root)),
        "workspace_interval_samples": samples,
        "workspace_sample_interval_seconds": interval,
        "process_peak_rss_bytes": _rss_peak_bytes(),
        "process_cpu_seconds": time.process_time() - cpu,
        "wall_seconds": time.perf_counter() - started,
        "os": platform.system(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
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
    parser.add_argument(
        "--workload", choices=("matched", "multi", "cancel", "resting"), default="matched",
    )
    parser.add_argument("--skip-v9", action="store_true")
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, args.pairs, args.cycles, args.codec,
                             workload=args.workload, include_v9=not args.skip_v9),
                     indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
