"""Compare exact online V10 sealing with and without stored event-chain hashes."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sqlite3
import statistics
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.benchmarks.profile import WORKLOADS, run_profile
from marketworld.storage.group_commit import open_group_writer
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid

RUN_ID = "profile-persisted"


def _family_bytes(path: Path) -> int:
    return sum(
        item.stat().st_size for item in path.parent.glob(path.name + "*")
        if item.is_file()
    )


def compare(
    root: Path, *, pairs: int = 5_000, workload: str = "matched", repeats: int = 3,
) -> dict[str, Any]:
    if pairs < 1 or not 1 <= repeats <= 7 or workload not in WORKLOADS:
        raise ValueError("invalid hashless seal comparison settings")
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    source = root / "source.sqlite3"
    generated = run_profile(source, pairs=pairs, workload=workload)
    generated_workload = generated["workload"]
    if not isinstance(generated_workload, dict):
        raise RuntimeError("profile omitted workload metadata")
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as db:
        head = int(db.execute(
            "SELECT head_sequence FROM runs WHERE run_id=?", (RUN_ID,),
        ).fetchone()[0])
    base = root / "base-v10.sqlite3"
    build_hybrid_direct(
        source, base, RUN_ID, through_sequence=1, codec="zstd", compact=True,
    )
    expected = recover_hybrid(base)
    arms = (False, True)
    samples: dict[str, list[dict[str, int | float]]] = {
        "stored_chain_hashes": [], "reconstructed_chain_hashes": [],
    }
    for repeat in range(repeats):
        order = arms if repeat % 2 == 0 else tuple(reversed(arms))
        for omit_hashes in order:
            arm = "reconstructed_chain_hashes" if omit_hashes else "stored_chain_hashes"
            candidate = root / f"{arm}-{repeat}.sqlite3"
            shutil.copyfile(base, candidate)
            started, cpu = time.perf_counter(), time.process_time()
            with open_group_writer(candidate, RUN_ID) as writer:
                report = writer.seal(
                    through_sequence=head, codec="zstd",
                    omit_chain_hashes=omit_hashes,
                )
            wall_seconds = time.perf_counter() - started
            cpu_seconds = time.process_time() - cpu
            recovery_started = time.perf_counter()
            recovered = recover_hybrid(candidate)
            recovery_seconds = time.perf_counter() - recovery_started
            if recovered != expected or not report["verified"]:
                raise RuntimeError("online seal changed independently recovered state")
            if bool(report["omitted_chain_hashes"]) != omit_hashes:
                raise RuntimeError("online seal report does not match requested format")
            samples[arm].append({
                "wall_seconds": wall_seconds,
                "cpu_seconds": cpu_seconds,
                "retained_file_family_bytes": _family_bytes(candidate),
                "recovery_seconds": recovery_seconds,
            })

    medians = {
        arm: {
            key: statistics.median(float(sample[key]) for sample in records)
            for key in records[0]
        }
        for arm, records in samples.items()
    }
    old_bytes = medians["stored_chain_hashes"]["retained_file_family_bytes"]
    compact_bytes = medians["reconstructed_chain_hashes"]["retained_file_family_bytes"]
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
        "full_state_match": True,
        "retained_file_family_reduction_percent": (
            100.0 * (old_bytes - compact_bytes) / old_bytes
        ),
        "medians": medians,
        "samples": samples,
        "notes": [
            "Same V10 source snapshot, FULL/DELETE durability and full independent recovery.",
            "Only sealed range hash representation differs; v2 reconstructs and validates hashes.",
            "File-family size includes the database and SQLite sidecars after writer close.",
            "This measures retained size, not peak staging disk or API request latency.",
        ],
    }
    with (root / "hashless-online-seal.json").open("x", encoding="utf-8") as output:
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
