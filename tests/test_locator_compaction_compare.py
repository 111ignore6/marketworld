from __future__ import annotations

import pytest

from marketworld.benchmarks.locator_compaction_compare import (
    COLLISION_FP,
    _SizeTieredLocator,
    compare,
)
from marketworld.storage.segmented_locator import SegmentedLocator


def test_variable_batch_compaction_screen_checks_rows_misses_and_directory_cap(
    tmp_path,
) -> None:
    report = compare(
        tmp_path / "size-tiered",
        rows=1_000,
        batches=64,
        repeats=2,
        distribution="variable",
        arm_names=(
            "binary", "fanout-8", "size-tiered-r4-c16",
            "size-tiered-zstd3-r4-c16",
        ),
    )

    assert report["exact_all_rows_match"] is True
    assert report["locator_backend"] == "python"
    assert report["batch_size_summary"]["min"] < report["batch_size_summary"]["max"]

    for arm in report["arms"].values():
        assert "absent_key_populated_bucket" in arm["query_p50_p95_p99_ms"]
        assert "absent_key_empty_bucket" in arm["query_p50_p95_p99_ms"]

    tiered = report["arms"]["size-tiered-r4-c16"]
    assert tiered["final_segment_count"] <= 16
    assert tiered["peak_published_directory_segments"] <= 16
    assert all(
        segment["rows"] <= segment["sequence_span"]
        for segment in tiered["final_segment_layout"]["segments"]
    )

    zstd_tiered = report["arms"]["size-tiered-zstd3-r4-c16"]
    assert zstd_tiered["size_tier_includes_zstd3_bytes"] is True
    assert zstd_tiered["final_segment_count"] <= 16
    assert all(
        repeat["zstd3_dimension_cache"]["misses"] > 0
        for repeat in zstd_tiered["repeats"]
    )


def test_size_tiered_keeps_sparse_sequence_span_in_its_compaction_decision() -> None:
    snapshot = _SizeTieredLocator(fanout=2, size_ratio=4, max_directory_segments=8)
    first, _ = snapshot.append(10, [(b"\x01\x00\x00\x01", 1)], count=1)
    second, _ = first.append(110, [(b"\x02\x00\x00\x01", 11)], count=1)

    assert len(second.segments) == 2
    assert second.size_tier_merges == 0
    assert [segment.last - segment.first + 1 for segment in second.segments] == [10, 100]


def test_extreme_collision_bucket_is_rejected_at_the_query_budget() -> None:
    rows = [(COLLISION_FP, sequence) for sequence in range(1, 66)]
    locator, _ = SegmentedLocator(fingerprint_bytes=4).append(65, rows, count=len(rows))

    with pytest.raises(ValueError, match="collision bucket exceeds query bound"):
        locator.candidates(COLLISION_FP, limit=64)
