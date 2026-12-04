"""Compare online V10/V11 sealing with identical single-run source evidence."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sqlite3
import statistics
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.benchmarks.profile import WORKLOADS, run_profile
from marketworld.storage.action_locator import FINGERPRINT_VERSION, SINGLE_RUN_FINGERPRINT_VERSION
from marketworld.storage.group_commit import open_group_writer
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid

RUN_ID = "profile-persisted"
ARMS = {
    "v10_run_id_locator": (FINGERPRINT_VERSION, False),
    "v11_runless_locator": (SINGLE_RUN_FINGERPRINT_VERSION, True),
}


def _family_bytes(path: Path) -> int:
    return sum(
        item.stat().st_size for item in path.parent.glob(path.name + "*")
        if item.is_file()
    )


def compare(
    root: Path, *, pairs: int = 5_000, workload: str = "matched", repeats: int = 3,
) -> dict[str, Any]:
    if pairs < 1 or not 1 <= repeats <= 7 or workload not in WORKLOADS:
        raise ValueError("invalid online locator comparison settings")
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    source = root / "source-v8.sqlite3"
    generated = run_profile(source, pairs=pairs, workload=workload)
    generated_workload = generated["workload"]
    if not isinstance(generated_workload, dict):
        raise RuntimeError("profile omitted workload metadata")
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as db:
        head = int(db.execute(
            "SELECT head_sequence FROM runs WHERE run_id=?", (RUN_ID,),
        ).fetchone()[0])
    source_bytes = _family_bytes(source)
    samples: dict[str, list[dict[str, int | float]]] = {name: [] for name in ARMS}
    expected: dict[str, Any] | None = None

    for repeat in range(repeats):
        names = tuple(ARMS)
        if repeat % 2:
            names = tuple(reversed(names))
        for name in names:
            version, omit_run_id = ARMS[name]
            candidate = root / f"{name}-{repeat}.sqlite3"
            build_started = time.perf_counter()
            build_hybrid_direct(
                source, candidate, RUN_ID, through_sequence=1,
                codec="zstd", compact=True, omit_chain_hashes=True,
                omit_locator_run_id=omit_run_id,
            )
            build_seconds = time.perf_counter() - build_started
            with open_group_writer(candidate, RUN_ID, required_version=version) as writer:
                seal_started = time.perf_counter()
                seal = writer.seal(
                    through_sequence=head, block_rows=1024, codec="zstd",
                    omit_chain_hashes=True,
                )
                seal_seconds = time.perf_counter() - seal_started
            if not seal["verified"] or not seal["omitted_chain_hashes"]:
                raise RuntimeError("online seal did not verify the requested range format")
            recovery_started = time.perf_counter()
            state = recover_hybrid(candidate)
            recovery_seconds = time.perf_counter() - recovery_started
            if not state["verified"] or state["runs"][RUN_ID]["head_sequence"] != head:
                raise RuntimeError("candidate failed independent full recovery")
            if expected is None:
                expected = state
            elif state != expected:
                raise RuntimeError("V10/V11 online sealing changed recovered state")
            samples[name].append({
                "build_seconds": build_seconds,
                "online_seal_seconds": seal_seconds,
                "independent_recovery_seconds": recovery_seconds,
                "retained_file_family_bytes": _family_bytes(candidate),
            })

    medians = {
        name: {
            key: statistics.median(float(sample[key]) for sample in records)
            for key in records[0]
        }
        for name, records in samples.items()
    }
    result = {
        "report_version": 1,
        "github_sha": os.environ.get("GITHUB_SHA"),
        "system": platform.system(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "workload": workload,
        "durable_actions": generated_workload["actions"],
        "trades": generated_workload["expected_trades"],
        "repeats": repeats,
        "v8_source_file_family_bytes": source_bytes,
        "full_state_match_across_all_arms": True,
        "storage_reduction_percent_vs_v8": {
            name: 100.0 * (
                source_bytes - medians[name]["retained_file_family_bytes"]
            ) / source_bytes
            for name in ARMS
        },
        "medians": medians,
        "samples": samples,
        "notes": [
            "One deterministic V8 source; exact typed rows verified in both candidates.",
            "Both use Zstd, hashless v2, FULL/DELETE durability and full independent recovery.",
            "Only locator schema differs: V10 stores run_id per key; V11 uses a single-run view.",
            "This 10k-scale comparison does not certify million-scale acceptance.",
        ],
    }
    with (root / "online-locator-compare.json").open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True)
        output.write("\n")
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=5_000)
    parser.add_argument("--workload", choices=WORKLOADS, default="matched")
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    print(json.dumps(compare(
        args.workdir, pairs=args.pairs, workload=args.workload, repeats=args.repeats,
    ), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
