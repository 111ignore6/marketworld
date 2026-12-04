"""Matched V10 HTTP pipeline and FULL durability journal-mode experiment."""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import time
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from typing import Any

from fastapi.testclient import TestClient

from marketworld.api.app import create_app
from marketworld.benchmarks.http_admission_compare import OPERATOR, RUN, _sample
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.v10_init import InitManifest, initialize_v10


def compare(root: Path, *, pairs: int = 500, workers: int = 8, repeats: int = 3) -> dict[str, Any]:
    if not 1 <= pairs <= 10000 or not 1 <= workers <= 32 or not 1 <= repeats <= 5:
        raise ValueError("invalid pipeline workload")
    root.mkdir(parents=True, exist_ok=False)
    arms = ("thread_wait", "async_wait", "async_wal")
    samples: dict[str, list[dict[str, Any]]] = {arm: [] for arm in arms}
    expected: dict[str, Any] | None = None
    with TemporaryDirectory(dir=root) as directory:
        source = Path(directory) / "initial.db"
        config = InitManifest.model_validate({
            "run_id": RUN, "seed": 42, "duration_ticks": 10,
            "instruments": [{"instrument_id": "ACME", "name": "Acme",
                             "initial_price_ticks": 100}],
            "participants": [{"participant_id": "buyer", "cash_minor": 100 * pairs}],
        })
        report = initialize_v10(source, config)
        tokens = report["participant_tokens"]
        assert isinstance(tokens, dict)
        token = str(tokens["buyer"])
        head = int(str(report["head_sequence"]))
        for repeat in range(repeats):
            for arm in arms[repeat % 3:] + arms[:repeat % 3]:
                path = Path(directory) / "sample.db"
                shutil.copyfile(source, path)
                stop = Event()
                peak = [path.stat().st_size]

                def sample_size(
                    path: Path = path, stop: Event = stop, peak: list[int] = peak,
                ) -> None:
                    while not stop.is_set():
                        total = 0
                        for suffix in ("", "-wal", "-shm", "-journal"):
                            try:
                                total += path.with_name(path.name + suffix).stat().st_size
                            except FileNotFoundError:
                                pass
                        peak[0] = max(peak[0], total)
                        stop.wait(0.01)

                monitor = Thread(target=sample_size, daemon=True)
                monitor.start()
                try:
                    with TestClient(create_app(
                        v10_path=path, operator_token=OPERATOR,
                        async_action_wait=arm != "thread_wait",
                        experimental_wal=arm == "async_wal",
                    )) as client:
                        sample = _sample(client, token, pairs, workers)
                        before_shutdown = time.perf_counter()
                    sample["shutdown_ms"] = 1000 * (time.perf_counter() - before_shutdown)
                finally:
                    stop.set()
                    monitor.join()
                recovered = recover_hybrid(path)
                state = recovered["runs"][RUN]
                if not recovered["verified"] or state["head_sequence"] != head + pairs * 2:
                    raise RuntimeError("pipeline evidence differs")
                if expected is None:
                    expected = state
                elif expected != state:
                    raise RuntimeError("pipeline final state differs")
                sample["database_bytes"] = path.stat().st_size
                sample["sampled_peak_database_family_bytes"] = peak[0]
                for suffix in ("-wal", "-shm", "-journal"):
                    if path.with_name(path.name + suffix).exists():
                        raise RuntimeError("unexpected retained sidecar")
                samples[arm].append(sample)
                path.unlink()
    medians = {
        arm: statistics.median(row["actions_per_second"] for row in rows)
        for arm, rows in samples.items()
    }
    result = {
        "pairs": pairs, "workers": workers, "repeats": repeats, "samples": samples,
        "median_actions_per_second": medians,
        "exact_final_semantic_state": True,
        "notes": [
            "Same V10 genesis and zero-wait groups, FULL synchronous in all arms.",
            "Thread versus async differs only in receipt waiting, not entire old HTTP path.",
            "WAL is private-copy experiment, checkpointed and returned to DELETE on close.",
            "Sampled peak includes journal/WAL/SHM; short-lived peaks can be missed.",
            "Writer phase counters are aggregate wall time; auth is a subset of actions.",
            "Queue wait sums overlap across requests; not additive to total wall time.",
            "No network transport, power-loss test, or general WAL deployment claim.",
        ],
    }
    (root / "http-pipeline.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=500)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, pairs=args.pairs, workers=args.workers,
                             repeats=args.repeats), indent=2))


if __name__ == "__main__":
    main()
