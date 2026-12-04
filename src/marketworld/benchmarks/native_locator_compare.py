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


def _compare_width(rows: int, repeats: int, fingerprint_bytes: int) -> dict[str, Any]:
    rng = random.Random(42)
    records = sorted(
        (rng.getrandbits(fingerprint_bytes * 8).to_bytes(fingerprint_bytes, "big"), i)
        for i in range(1, rows + 1)
    )
    with use_locator_kernel("python"):
        reference = io.BytesIO()
        write_locator(
            reference, records, count=rows, maximum=rows,
            fingerprint_bytes=fingerprint_bytes,
        )
        data = reference.getvalue()
        plain = PackedLocator.open(data)
        queries = [fp for fp, _ in rng.sample(records, min(2000, rows))]
        queries.extend(
            rng.getrandbits(fingerprint_bytes * 8).to_bytes(fingerprint_bytes, "big")
            for _ in range(1000)
        )
        rng.shuffle(queries)
        expected = plain.candidates_many(queries)
        membership = [*rng.sample(records, min(2048, rows)),
                      (b"\xff" * fingerprint_bytes, rows + 1)]
        expected_membership = plain.contains_many(membership)
    del plain, reference
    samples: dict[str, list[dict[str, float]]] = {"python": [], "rust": []}
    for repeat in range(repeats):
        order = ("python", "rust") if repeat % 2 == 0 else ("rust", "python")
        for arm in order:
            with use_locator_kernel(arm):
                build_started = time.perf_counter()
                output = io.BytesIO()
                write_locator(
                    output, records, count=rows, maximum=rows,
                    fingerprint_bytes=fingerprint_bytes,
                )
                encoded = output.getvalue()
                built = time.perf_counter()
                if encoded != data:
                    raise RuntimeError("native locator encoding differs from Python")
                packed = PackedLocator.open(encoded)
                admitted = time.perf_counter()
                result = packed.candidates_many(queries)
                queried = time.perf_counter()
                membership_result = packed.contains_many(membership)
                checked = time.perf_counter()
            if result != expected or membership_result != expected_membership:
                raise RuntimeError("native locator batch results differ from Python")
            samples[arm].append({
                "build_seconds": built - build_started,
                "admission_seconds": admitted - built,
                "batch_seconds": queried - admitted,
                "membership_seconds": checked - queried,
            })
    medians = {
        arm: {
            phase: statistics.median(sample[phase] for sample in values)
            for phase in (
                "build_seconds", "admission_seconds", "batch_seconds",
                "membership_seconds",
            )
        }
        for arm, values in samples.items()
    }
    return {
        "fingerprint_bytes": fingerprint_bytes,
        "rows": rows, "packed_bytes": len(data), "queries": len(queries),
        "membership_queries": len(membership),
        "repeats": repeats, "samples": samples, "medians": medians,
        "byte_identical_encoding": True,
        "exact_candidate_match": True, "exact_membership_match": True,
    }


def compare(rows: int, repeats: int) -> dict[str, Any]:
    if not 1 <= rows <= 1_000_000 or not 1 <= repeats <= 15:
        raise ValueError("invalid native locator comparison size")
    by_width = [_compare_width(rows, repeats, width) for width in (4, 8)]
    results = {str(item["fingerprint_bytes"] * 8): item for item in by_width}
    legacy = results["64"]
    speedups = {
        phase.removesuffix("_seconds"): (
            legacy["medians"]["python"][phase]
            / legacy["medians"]["rust"][phase]
        )
        for phase in (
            "build_seconds", "admission_seconds", "batch_seconds", "membership_seconds",
        )
    }
    return {
        "schema_version": 2,
        "rows": rows,
        "repeats": repeats,
        "fingerprint_widths_bits": [32, 64],
        "results_by_fingerprint_width_bits": results,
        "speedups_64_bit": speedups,
        "exact_byte_encoding_match": True,
        "exact_candidate_match": True,
        "exact_membership_match": True,
        "notes": [
            "Python and Rust encode the same sorted rows to byte-identical packed locators.",
            "Alternating warm runs measure encoding, admission, candidate lookup and membership.",
            "Excludes input sorting, SQLite IO, original identity checks and full recovery.",
            "This locator microbenchmark is not an end-to-end V10 performance result.",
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
