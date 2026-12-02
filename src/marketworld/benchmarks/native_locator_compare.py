"""Compare Python/Rust admission and batched candidate lookup on identical bytes."""

from __future__ import annotations

import argparse
import io
import json
import random
import statistics
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.storage.locator_kernel import use_locator_kernel
from marketworld.storage.packed_locator import PackedLocator, write_locator


def compare(rows: int, repeats: int) -> dict[str, Any]:
    if not 1 <= rows <= 1_000_000 or not 1 <= repeats <= 15:
        raise ValueError("invalid native locator comparison size")
    rng = random.Random(42)
    records = sorted(
        (rng.getrandbits(64).to_bytes(8, "big"), i) for i in range(1, rows + 1)
    )
    out = io.BytesIO()
    write_locator(out, records, count=rows, maximum=rows)
    data = out.getvalue()
    queries = [fp for fp, _ in rng.sample(records, min(2000, rows))]
    queries.extend(rng.getrandbits(64).to_bytes(8, "big") for _ in range(1000))
    rng.shuffle(queries)
    with use_locator_kernel("python"):
        expected = PackedLocator.open(data).candidates_many(queries)
    del records, out
    samples: dict[str, list[dict[str, float]]] = {"python": [], "rust": []}
    for repeat in range(repeats):
        order = ("python", "rust") if repeat % 2 == 0 else ("rust", "python")
        for arm in order:
            with use_locator_kernel(arm):
                start = time.perf_counter()
                packed = PackedLocator.open(data)
                admitted = time.perf_counter()
                result = packed.candidates_many(queries)
                queried = time.perf_counter()
            if result != expected:
                raise RuntimeError("native candidates differ from Python")
            samples[arm].append({
                "admission_seconds": admitted - start,
                "batch_seconds": queried - admitted,
            })
    medians = {
        arm: {
            phase: statistics.median(sample[phase] for sample in values)
            for phase in ("admission_seconds", "batch_seconds")
        }
        for arm, values in samples.items()
    }
    return {
        "rows": rows, "packed_bytes": len(data), "queries": len(queries),
        "repeats": repeats, "samples": samples, "medians": medians,
        "exact_candidate_match": True,
        "admission_speedup": medians["python"]["admission_seconds"]
        / medians["rust"]["admission_seconds"],
        "batch_speedup": medians["python"]["batch_seconds"]
        / medians["rust"]["batch_seconds"],
        "notes": [
            "Same immutable encoded bytes; alternating warm runs.",
            "Excludes sorting, encoding, IO, original identity checks and block recovery.",
            "This is not an end-to-end V10 performance result.",
        ],
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=1_000_000)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--json-output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = compare(args.rows, args.repeats)
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
