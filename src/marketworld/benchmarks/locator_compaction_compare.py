"""Alternating fixed-fanout and size-tiered locator compaction screen."""

from __future__ import annotations

import argparse
import builtins
import hashlib
import json
import math
import os
import platform
import random
import statistics
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from marketworld.benchmarks.profile import _rss_peak_bytes
from marketworld.storage.locator_kernel import native_locator_kernel
from marketworld.storage.packed_locator import PackedLocator
from marketworld.storage.segmented_locator import (
    MAX_LEVEL,
    KWaySegmentedLocator,
    LocatorSegment,
    SegmentedLocator,
    _build,
    _merge_segments,
)

ROWS = 100_000
BATCHES = 978
FINGERPRINT_BYTES = 4
COLLISION_FP = b"\0" * FINGERPRINT_BYTES
MISS_FP = b"\xff" * FINGERPRINT_BYTES
QUERY_COUNT = 512
COLLISION_FIXTURE_ROWS = 100_000
ARM_ORDER = (
    "binary", "fanout-4", "fanout-8", "fanout-16",
    "size-tiered-r4-c16", "size-tiered-r4-c32", "size-tiered-r4-c64",
    "size-tiered-zstd3-r4-c16", "size-tiered-zstd3-r4-c64",
)


def _percentiles(values: Sequence[float]) -> dict[str, float]:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("cannot summarize an empty sample")

    def at(percentile: float) -> float:
        return ordered[max(0, math.ceil(percentile * len(ordered)) - 1)]

    return {
        "p50_ms": at(0.50) * 1000,
        "p95_ms": at(0.95) * 1000,
        "p99_ms": at(0.99) * 1000,
    }


def _make_batch_sizes(rows: int, batches: int, distribution: str) -> list[int]:
    if distribution == "equal":
        quotient, remainder = divmod(rows, batches)
        return [quotient + (1 if index < remainder else 0) for index in range(batches)]
    if distribution != "variable":
        raise ValueError("unsupported batch distribution")

    # Deterministic log-uniform weights generate a broad but bounded batch mix.
    rng = random.Random(0x4D57563135)
    weights = [2 ** rng.uniform(-2, 2) for _ in range(batches)]
    remainder = rows - batches
    total_weight = sum(weights)
    quotas = [remainder * weight / total_weight for weight in weights]
    sizes = [1 + math.floor(quota) for quota in quotas]
    left = rows - sum(sizes)
    fractions = sorted(
        range(batches), key=lambda index: (quotas[index] % 1, -index), reverse=True,
    )
    for index in fractions[:left]:
        sizes[index] += 1
    return sizes


def _make_batches(
    rows: int, batches: int, distribution: str,
) -> list[list[tuple[bytes, int]]]:
    batch_sizes = _make_batch_sizes(rows, batches, distribution)
    rng = random.Random(0x4D57563134)
    result: list[list[tuple[bytes, int]]] = []
    through = 0
    for batch_size in batch_sizes:
        batch: list[tuple[bytes, int]] = []
        for sequence in range(through + 1, through + batch_size + 1):
            fingerprint = (
                COLLISION_FP if sequence % 2048 == 0 and sequence <= COLLISION_FIXTURE_ROWS else
                bytes([rng.randrange(1, 255)]) + rng.getrandbits(24).to_bytes(3, "big")
            )
            batch.append((fingerprint, sequence))
        result.append(sorted(batch))
        through += batch_size
    return result


def _admit_segments(snapshot: Any) -> Any:
    admitted = tuple(
        LocatorSegment(
            segment.first,
            segment.last,
            segment.level,
            PackedLocator.open(segment.packed.data),
        )
        for segment in snapshot.segments
    )
    if isinstance(snapshot, KWaySegmentedLocator):
        return KWaySegmentedLocator(admitted, snapshot.fingerprint_bytes, snapshot.fanout)
    if isinstance(snapshot, _SizeTieredLocator):
        return _SizeTieredLocator(
            admitted,
            snapshot.fingerprint_bytes,
            snapshot.fanout,
            snapshot.size_ratio,
            snapshot.max_directory_segments,
            snapshot.include_zstd3_size,
            snapshot.size_tier_merges,
            snapshot.directory_cap_merges,
        )
    return SegmentedLocator(admitted, snapshot.fingerprint_bytes)


def _size_tier(size_bytes: int, ratio: int) -> int:
    """Map actual encoded bytes to a geometric size tier."""
    if type(size_bytes) is not int or size_bytes < 1 or type(ratio) is not int or ratio < 2:
        raise ValueError("invalid size-tier dimensions")
    tier, boundary = 0, 1
    while size_bytes >= boundary * ratio:
        boundary *= ratio
        tier += 1
    return min(tier, MAX_LEVEL)


@lru_cache(maxsize=1)
def _zstd3_compressor() -> Any:
    import zstandard

    return zstandard.ZstdCompressor(level=3)


@lru_cache(maxsize=8192)
def _zstd3_size(data: bytes) -> int:
    return len(_zstd3_compressor().compress(data))


def _segment_dimensions(
    segment: LocatorSegment, *, include_zstd3: bool = False,
) -> tuple[int, ...]:
    dimensions = (
        len(segment.packed.data),
        max(1, segment.packed.count),
        max(1, segment.last - segment.first + 1),
    )
    if include_zstd3:
        return (*dimensions, _zstd3_size(segment.packed.data))
    return dimensions


def _dimension_spread(
    segments: Sequence[LocatorSegment], *, include_zstd3: bool = False,
) -> float:
    dimensions = [
        _segment_dimensions(segment, include_zstd3=include_zstd3)
        for segment in segments
    ]
    return max(
        max(row[index] for row in dimensions) / min(row[index] for row in dimensions)
        for index in range(len(dimensions[0]))
    )


@dataclass(frozen=True, slots=True)
class _SizeTieredLocator:
    """Benchmark-only size-tiered policy; it is not a persisted storage format."""

    segments: tuple[LocatorSegment, ...] = ()
    fingerprint_bytes: int = FINGERPRINT_BYTES
    fanout: int = 8
    size_ratio: int = 2
    max_directory_segments: int = 64
    include_zstd3_size: bool = False
    size_tier_merges: int = 0
    directory_cap_merges: int = 0

    @property
    def through(self) -> int:
        return self.segments[-1].last if self.segments else 0

    @property
    def count(self) -> int:
        return sum(segment.packed.count for segment in self.segments)

    @property
    def bytes(self) -> int:
        return sum(len(segment.packed.data) for segment in self.segments)

    def append(
        self, last: int, rows: Sequence[tuple[builtins.bytes, int]], *, count: int,
    ) -> tuple[_SizeTieredLocator, int]:
        if (
            type(last) is not int or last <= self.through or type(count) is not int
            or count < 0 or len(rows) != count
        ):
            raise ValueError("invalid size-tier append dimensions")
        current = _build(
            self.through + 1, last, 0, rows, count, self.fingerprint_bytes,
        )
        current = LocatorSegment(
            current.first, current.last,
            _size_tier(len(current.packed.data), self.size_ratio), current.packed,
        )
        encoded = len(current.packed.data)
        remaining = list(self.segments)
        tier_merges = self.size_tier_merges
        cap_merges = self.directory_cap_merges

        # Compaction is restricted to a contiguous suffix, preserving sequence ranges.
        while True:
            suffix = [*remaining[-(self.fanout - 1):], current]
            if len(suffix) < self.fanout:
                break
            if _dimension_spread(
                suffix, include_zstd3=self.include_zstd3_size,
            ) > self.size_ratio:
                break
            del remaining[-(self.fanout - 1):]
            inputs = tuple(suffix)
            merged = _merge_segments(inputs, current.level + 1, self.fingerprint_bytes)
            encoded += len(merged.packed.data)
            current = LocatorSegment(
                merged.first, merged.last,
                _size_tier(len(merged.packed.data), self.size_ratio), merged.packed,
            )
            tier_merges += 1

        remaining.append(current)
        while len(remaining) > self.max_directory_segments:
            # Under the hard directory cap, merge the contiguous fanout window
            # with the narrowest spread across bytes, rows and sequence coverage.
            start = min(
                range(len(remaining) - self.fanout + 1),
                key=lambda index: (
                    _dimension_spread(
                        remaining[index:index + self.fanout],
                        include_zstd3=self.include_zstd3_size,
                    ),
                    sum(len(segment.packed.data)
                        for segment in remaining[index:index + self.fanout]),
                ),
            )
            inputs = tuple(remaining[start:start + self.fanout])
            del remaining[start:start + self.fanout]
            merged = _merge_segments(
                inputs, inputs[0].level + 1, self.fingerprint_bytes,
            )
            encoded += len(merged.packed.data)
            remaining.insert(start, LocatorSegment(
                merged.first, merged.last,
                _size_tier(len(merged.packed.data), self.size_ratio), merged.packed,
            ))
            cap_merges += 1

        return _SizeTieredLocator(
            tuple(remaining), self.fingerprint_bytes, self.fanout, self.size_ratio,
            self.max_directory_segments, self.include_zstd3_size,
            tier_merges, cap_merges,
        ), encoded

    def rows(self) -> Any:
        from heapq import merge

        return merge(*(segment.rows() for segment in self.segments))

    def candidates(self, fp: builtins.bytes, *, limit: int = 64) -> tuple[int, ...]:
        result: list[int] = []
        for segment in self.segments:
            result.extend(segment.candidates(fp, limit=max(1, limit - len(result))))
            if len(result) > limit:
                raise ValueError("segmented locator collision budget exceeded")
        return tuple(result)

    def contains(self, fp: builtins.bytes, sequence: int, *, limit: int = 4096) -> bool:
        for segment in self.segments:
            if segment.first <= sequence <= segment.last:
                return segment.packed.contains_many(
                    [(fp, sequence - segment.first + 1)], limit=limit,
                )[0]
        return False


def _time_queries(
    snapshot: Any,
    hits: Sequence[tuple[bytes, int]],
) -> dict[str, Any]:
    known = hits[::max(1, len(hits) // QUERY_COUNT)][:QUERY_COUNT]
    lookup: list[float] = []
    for fingerprint, sequence in known:
        started = time.perf_counter()
        candidate_sequences = snapshot.candidates(fingerprint, limit=64)
        lookup.append(time.perf_counter() - started)
        if sequence not in candidate_sequences:
            raise RuntimeError("candidate lookup lost an exact key")

    membership: list[float] = []
    for fingerprint, sequence in known:
        started = time.perf_counter()
        present = snapshot.contains(fingerprint, sequence)
        membership.append(time.perf_counter() - started)
        if not present:
            raise RuntimeError("known-sequence membership check failed")

    missing_empty_bucket: list[float] = []
    for _ in range(QUERY_COUNT):
        started = time.perf_counter()
        found = snapshot.candidates(MISS_FP, limit=64)
        missing_empty_bucket.append(time.perf_counter() - started)
        if found:
            raise RuntimeError("absent-key query returned a locator row")

    present_fingerprints = {fingerprint for fingerprint, _ in hits}
    missing_keys: set[bytes] = set()
    missing_populated_bucket: list[float] = []
    for index in range(QUERY_COUNT):
        source = hits[(index * 131) % len(hits)][0]
        candidate = bytearray(source)
        for salt in range(1, 256 * 256 + 1):
            candidate[-1] = (source[-1] + salt) & 0xFF
            candidate[-2] = (source[-2] + salt // 256) & 0xFF
            fingerprint = bytes(candidate)
            if fingerprint not in present_fingerprints and fingerprint not in missing_keys:
                missing_keys.add(fingerprint)
                break
        else:
            raise RuntimeError("could not generate a unique absent fingerprint")
        started = time.perf_counter()
        found = snapshot.candidates(fingerprint, limit=64)
        missing_populated_bucket.append(time.perf_counter() - started)
        if found:
            raise RuntimeError("absent key inside a populated bucket returned a locator row")

    started = time.perf_counter()
    collisions = snapshot.candidates(COLLISION_FP, limit=64)
    collision_seconds = time.perf_counter() - started
    expected_collisions = tuple(
        sequence for fingerprint, sequence in hits if fingerprint == COLLISION_FP
    )
    if collisions != expected_collisions:
        raise RuntimeError("constructed collision bucket changed")

    return {
        "candidate_lookup": _percentiles(lookup),
        "known_sequence_membership": _percentiles(membership),
        "absent_key_populated_bucket": _percentiles(missing_populated_bucket),
        "absent_key_empty_bucket": _percentiles(missing_empty_bucket),
        "constructed_collision_bucket": {
            "rows": len(collisions),
            "wall_ms": collision_seconds * 1000,
        },
    }


def _run_arm(
    name: str,
    batches: Sequence[Sequence[tuple[bytes, int]]],
    expected: Sequence[tuple[bytes, int]],
) -> dict[str, Any]:
    if name == "binary":
        snapshot: Any = SegmentedLocator(fingerprint_bytes=FINGERPRINT_BYTES)
    elif name.startswith("size-tiered-zstd3-"):
        ratio_text, cap_text = name.removeprefix("size-tiered-zstd3-r").split("-c", 1)
        snapshot = _SizeTieredLocator(
            fanout=8,
            size_ratio=int(ratio_text),
            max_directory_segments=int(cap_text),
            include_zstd3_size=True,
        )
    elif name.startswith("size-tiered-r"):
        ratio_text, cap_text = name.removeprefix("size-tiered-r").split("-c", 1)
        snapshot = _SizeTieredLocator(
            fanout=8, size_ratio=int(ratio_text), max_directory_segments=int(cap_text),
        )
    else:
        snapshot = KWaySegmentedLocator(
            fingerprint_bytes=FINGERPRINT_BYTES,
            fanout=int(name.removeprefix("fanout-")),
        )
    encoded_bytes = 0
    peak_published_segments = 0
    build_started = time.perf_counter()
    build_cpu_started = time.process_time()
    through = 0
    for batch in batches:
        through += len(batch)
        snapshot, written = snapshot.append(through, batch, count=len(batch))
        encoded_bytes += written
        peak_published_segments = max(peak_published_segments, len(snapshot.segments))
    build_seconds = time.perf_counter() - build_started
    build_cpu_seconds = time.process_time() - build_cpu_started
    final_rows = list(snapshot.rows())
    if final_rows != expected:
        raise RuntimeError(f"{name} final packed rows differ from input")

    identity = hashlib.sha256()
    for fingerprint, sequence in final_rows:
        identity.update(fingerprint)
        identity.update(sequence.to_bytes(8, "big"))
    queries = _time_queries(snapshot, expected)

    segment_rows = [segment.packed.count for segment in snapshot.segments]
    segment_bytes = [len(segment.packed.data) for segment in snapshot.segments]
    sequence_spans = [segment.last - segment.first + 1 for segment in snapshot.segments]
    try:
        import zstandard
    except ImportError:
        zstd_bytes = None
        zstd_segment_bytes = None
    else:
        compressor = zstandard.ZstdCompressor(level=3)
        zstd_segment_bytes = [
            len(compressor.compress(segment.packed.data)) for segment in snapshot.segments
        ]
        zstd_bytes = sum(zstd_segment_bytes)

    zstd_cache = _zstd3_size.cache_info()

    admission_samples: list[float] = []
    for _ in range(3):
        started = time.perf_counter()
        admitted = _admit_segments(snapshot)
        admission_samples.append(time.perf_counter() - started)
        if list(admitted.rows()) != expected:
            raise RuntimeError(f"{name} recovery admission changed locator rows")

    return {
        "name": name,
        "rows": snapshot.count,
        "final_packed_bytes": snapshot.bytes,
        "cumulative_encoded_bytes": encoded_bytes,
        "encoded_write_amplification": encoded_bytes / max(1, snapshot.bytes),
        "final_segment_count": len(snapshot.segments),
        "peak_published_directory_segments": peak_published_segments,
        "final_level_counts": {
            str(level): sum(segment.level == level for segment in snapshot.segments)
            for level in sorted({segment.level for segment in snapshot.segments})
        },
        "final_segment_layout": {
            "row_count_min_median_max": [
                min(segment_rows), statistics.median(segment_rows), max(segment_rows),
            ],
            "packed_bytes_min_median_max": [
                min(segment_bytes), statistics.median(segment_bytes), max(segment_bytes),
            ],
            "sequence_span_min_median_max": [
                min(sequence_spans), statistics.median(sequence_spans), max(sequence_spans),
            ],
            "zstd_level_3_bytes_posthoc": zstd_bytes,
            "segments": [
                {
                    "rows": segment.packed.count,
                    "packed_bytes": len(segment.packed.data),
                    "sequence_span": segment.last - segment.first + 1,
                    "zstd_level_3_bytes_posthoc": (
                        zstd_segment_bytes[index]
                        if zstd_segment_bytes is not None else None
                    ),
                }
                for index, segment in enumerate(snapshot.segments)
            ],
        },
        "size_tier_merges": getattr(snapshot, "size_tier_merges", 0),
        "directory_cap_merges": getattr(snapshot, "directory_cap_merges", 0),
        "size_tier_includes_zstd3_bytes": getattr(snapshot, "include_zstd3_size", False),
        "zstd3_dimension_cache": {
            "hits": zstd_cache.hits,
            "misses": zstd_cache.misses,
            "entries": zstd_cache.currsize,
        },
        "build_and_compaction_seconds": build_seconds,
        "build_and_compaction_cpu_seconds": build_cpu_seconds,
        "recovery_admission_seconds": {
            "samples": admission_samples,
            "median": statistics.median(admission_samples),
        },
        "queries": queries,
        "exact_rows_sha256": identity.hexdigest(),
    }


def compare(
    root: Path, *, rows: int = ROWS, batches: int = BATCHES, repeats: int = 3,
    distribution: str = "equal", arm_names: Sequence[str] | None = None,
) -> dict[str, Any]:
    if (
        type(rows) is not int or type(batches) is not int or type(repeats) is not int
        or rows < 1 or batches < 1 or batches > rows or repeats < 2
        or batches > 10_000 or rows > 1_000_000
    ):
        raise ValueError("invalid locator compaction screen dimensions")
    if distribution not in {"equal", "variable"}:
        raise ValueError("unsupported batch distribution")
    selected_arms = tuple(ARM_ORDER if arm_names is None else arm_names)
    if (
        len(selected_arms) < 2 or len(set(selected_arms)) != len(selected_arms)
        or "binary" not in selected_arms
        or any(name not in ARM_ORDER for name in selected_arms)
    ):
        raise ValueError("invalid locator compaction arm selection")
    backend = "rust" if native_locator_kernel() is not None else "python"
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    batch_rows = _make_batches(rows, batches, distribution)
    expected = sorted(row for batch in batch_rows for row in batch)
    order = selected_arms
    samples: dict[str, list[dict[str, Any]]] = {name: [] for name in order}
    run_order: list[list[str]] = []
    for repeat in range(repeats):
        names = list(order if repeat % 2 == 0 else reversed(order))
        run_order.append(names)
        for name in names:
            # Each policy/repeat gets a cold cache. Within an arm, the cache models
            # retaining a segment's measured compressed-size metadata for reuse.
            _zstd3_size.cache_clear()
            result = _run_arm(name, batch_rows, expected)
            result["repeat"] = repeat + 1
            samples[name].append(result)
    summary: dict[str, Any] = {}
    for name, arms in samples.items():
        summary[name] = {
            "final_packed_bytes": arms[-1]["final_packed_bytes"],
            "cumulative_encoded_bytes": arms[-1]["cumulative_encoded_bytes"],
            "encoded_write_amplification": arms[-1]["encoded_write_amplification"],
            "final_segment_count": arms[-1]["final_segment_count"],
            "peak_published_directory_segments": max(
                a["peak_published_directory_segments"] for a in arms
            ),
            "size_tier_merges_median": statistics.median(
                a["size_tier_merges"] for a in arms
            ),
            "directory_cap_merges_median": statistics.median(
                a["directory_cap_merges"] for a in arms
            ),
            "size_tier_includes_zstd3_bytes": (
                arms[-1]["size_tier_includes_zstd3_bytes"]
            ),
            "final_segment_layout": arms[-1]["final_segment_layout"],
            "build_compaction_median_seconds": statistics.median(
                a["build_and_compaction_seconds"] for a in arms
            ),
            "build_compaction_cpu_median_seconds": statistics.median(
                a["build_and_compaction_cpu_seconds"] for a in arms
            ),
            "recovery_admission_median_seconds": statistics.median(
                a["recovery_admission_seconds"]["median"] for a in arms
            ),
            "query_p50_p95_p99_ms": {
                mode: {
                    percentile: statistics.median(
                        a["queries"][mode][percentile] for a in arms
                    )
                    for percentile in ("p50_ms", "p95_ms", "p99_ms")
                }
                for mode in (
                    "candidate_lookup", "known_sequence_membership",
                    "absent_key_populated_bucket", "absent_key_empty_bucket",
                )
            },
            "repeats": arms,
        }
    baseline_bytes = summary["binary"]["final_packed_bytes"]
    result = {
        "report_version": 2,
        "experiment": "isolated-k-way-locator-compaction",
        "batch_distribution": distribution,
        "selected_arms": selected_arms,
        "rows": rows,
        "batches": batches,
        "batch_size_summary": {
            "min": min(map(len, batch_rows)),
            "median": statistics.median(map(len, batch_rows)),
            "p95": sorted(map(len, batch_rows))[math.ceil(0.95 * batches) - 1],
            "max": max(map(len, batch_rows)),
        },
        "fingerprint_bytes": FINGERPRINT_BYTES,
        "locator_backend": backend,
        "platform": platform.platform(),
        "processor": platform.processor(),
        "logical_cpu_count": os.cpu_count(),
        "python_version": sys.version.split()[0],
        "locator_backend_environment": os.getenv("MARKETWORLD_LOCATOR_KERNEL", "python"),
        "process_peak_rss_bytes": _rss_peak_bytes(),
        "repeats": repeats,
        "alternating_run_order": run_order,
        "same_input_sha256": hashlib.sha256(
            b"".join(fp + seq.to_bytes(8, "big") for fp, seq in expected)
        ).hexdigest(),
        "arms": summary,
        "storage_reduction_percent_vs_binary": {
            name: 100 * (1 - arm["final_packed_bytes"] / baseline_bytes)
            for name, arm in summary.items()
        },
        "exact_all_rows_match": len({
            repeat["exact_rows_sha256"]
            for arm in samples.values() for repeat in arm
        }) == 1,
        "notes": [
            "This isolates locator compaction; it does not represent SQLite file-family size.",
            "Cumulative encoded bytes are logical PackedLocator output, not physical device "
            "writes.",
            "Recovery measures packed-segment admission and exact row reconstruction.",
            "Peak RSS is the whole compare process; no per-arm RSS attribution is claimed. "
            "Published-directory peak excludes temporary merge inputs.",
            "Each arm uses identical sorted fingerprint/sequence batches and 4-byte tags.",
            "Size-tiered is a benchmark-only prototype: it compares actual Packed BLOB bytes, "
            "row counts and sequence spans across adjacent segments; directory caps merge "
            "the narrowest contiguous window on those dimensions. It is not a persisted format.",
            "Zstd-3 segment sizes are posthoc observations and do not drive the tier trigger.",
            "The size-tiered-zstd3 arms additionally use those compressed sizes in tier "
            "eligibility and directory-cap window selection.",
            "Each arm/repeat starts with a cold Zstd-size cache; reuse is limited to that "
            "arm and its cache hit/miss counts are reported.",
            "Size-tiered results do not enable asynchronous compaction or alter V13/V14.",
            "The constructed collision bucket is checked against all exact sequence rows.",
            "The performance dataset contains at most 48 forced same-fingerprint rows; "
            "an over-budget collision bucket is covered by a separate rejection test.",
        ],
    }
    (root / "locator-compaction-compare.json").write_text(
        json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--rows", type=int, default=ROWS)
    parser.add_argument("--batches", type=int, default=BATCHES)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--distribution", choices=("equal", "variable"), default="equal")
    parser.add_argument(
        "--arms", help="comma-separated subset; binary is required as the baseline",
    )
    args = parser.parse_args(argv)
    print(json.dumps(
        compare(
            args.workdir, rows=args.rows, batches=args.batches, repeats=args.repeats,
            distribution=args.distribution,
            arm_names=tuple(args.arms.split(",")) if args.arms else None,
        ),
        indent=2,
        sort_keys=True,
        allow_nan=False,
    ), flush=True)


if __name__ == "__main__":
    main()
