"""Same-source V10 concurrent submit/cancel HTTP admission comparison."""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from fastapi.testclient import TestClient

from marketworld.api.app import create_app
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.v10_init import InitManifest, initialize_v10

RUN = "admission-profile"
OPERATOR = "benchmark-local-" + "x" * 32


def _sample(client: TestClient, token: str, pairs: int, workers: int) -> dict[str, Any]:
    base = f"/api/v1/runs/{RUN}"
    auth = {"Authorization": f"Bearer {token}"}

    def pair(i: int) -> tuple[float, float]:
        action = f"bid-{i}"
        start = time.perf_counter()
        response = client.post(
            base + "/orders", headers={**auth, "Idempotency-Key": action},
            json={
                "order_id": action, "instrument_id": "ACME", "side": "buy",
                "price_ticks": 100, "quantity": 1,
            },
        )
        submitted = time.perf_counter()
        response.raise_for_status()
        if not response.json()["accepted"] or response.json()["trades"]:
            raise RuntimeError("unexpected submit receipt")
        start_cancel = time.perf_counter()
        response = client.post(
            base + f"/orders/{action}/cancel",
            headers={**auth, "Idempotency-Key": f"cancel-{i}"}, json={},
        )
        cancelled = time.perf_counter()
        response.raise_for_status()
        if not response.json()["accepted"]:
            raise RuntimeError("unexpected cancel receipt")
        return submitted - start, cancelled - start_cancel

    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        latencies = sorted(value for pair_times in pool.map(pair, range(pairs))
                           for value in pair_times)
    elapsed = time.perf_counter() - start
    status = client.get(
        "/api/v1/operator/run", headers={"Authorization": f"Bearer {OPERATOR}"},
    )
    status.raise_for_status()
    stats = status.json()["admission"]
    if stats["actions"] != 2 * pairs or stats["queue_depth"] or stats["queue_rejections"]:
        raise RuntimeError("unexpected admission counters")
    return {
        "actions": 2 * pairs, "wall_seconds": elapsed,
        "actions_per_second": 2 * pairs / elapsed,
        "p50_ms": 1000 * statistics.median(latencies),
        "p95_ms": 1000 * latencies[(95 * len(latencies) + 99) // 100 - 1],
        "groups": stats["groups"], "largest_group": stats["largest_group"],
        "mean_group": stats["actions"] / stats["groups"],
        "queue_wait_ns": stats["queue_wait_ns"],
        "worker_execution_ns": stats["worker_execution_ns"],
        "writer_phase_ns": status.json()["writer_phase_ns"],
    }


def compare(root: Path, *, pairs: int = 500, workers: int = 8, repeats: int = 3) -> dict[str, Any]:
    if not 1 <= pairs <= 10000 or not 1 <= workers <= 32 or not 1 <= repeats <= 5:
        raise ValueError("invalid admission workload")
    root.mkdir(parents=True, exist_ok=False)
    samples: dict[str, list[dict[str, Any]]] = {"single": [], "greedy": [], "grouped": []}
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
            arms = ("single", "greedy", "grouped")
            order = arms[repeat % 3:] + arms[:repeat % 3]
            for arm in order:
                path = Path(directory) / "sample.db"
                shutil.copyfile(source, path)
                with TestClient(create_app(
                    v10_path=path, operator_token=OPERATOR,
                    action_group_size=1 if arm == "single" else 32,
                    action_wait_seconds=0.001 if arm == "grouped" else 0,
                )) as client:
                    sample = _sample(client, token, pairs, workers)
                recovered = recover_hybrid(path)
                if not recovered["verified"]:
                    raise RuntimeError("recovery failed")
                state = recovered["runs"][RUN]
                if state["head_sequence"] != head + pairs * 2:
                    raise RuntimeError("unexpected durable action count")
                if expected is None:
                    expected = state
                elif state != expected:
                    raise RuntimeError("final semantic state differs")
                sample["database_bytes"] = path.stat().st_size
                samples[arm].append(sample)
                path.unlink()
    if any(row["groups"] != 2 * pairs for row in samples["single"]):
        raise RuntimeError("single arm unexpectedly grouped")
    medians = {
        arm: statistics.median(row["actions_per_second"] for row in rows)
        for arm, rows in samples.items()
    }
    result = {
        "pairs": pairs, "workers": workers, "repeats": repeats, "samples": samples,
        "median_actions_per_second": medians,
        "speedup": {arm: medians[arm] / medians["single"] for arm in ("greedy", "grouped")},
        "exact_final_semantic_state": True,
        "notes": [
            "Same initial V10 file, FULL/DELETE, concurrent in-process HTTP clients.",
            "Noncrossing buy/cancel pairs; no fills and no inter-client dependencies.",
            "Arrival order may differ; final state is identical, not timeline hashes.",
            "All arms share queue/worker/auth; greedy groups only already queued actions.",
            "Final recovery is excluded from throughput; no network transport.",
        ],
    }
    (root / "http-admission.json").write_text(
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
