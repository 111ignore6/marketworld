from pathlib import Path

import marketworld.storage.stage_profile as stage_profile
from marketworld.storage.stage_profile import StageProfiler, profile_stage


def test_stage_profile_accumulates_time_and_byte_counts(tmp_path: Path) -> None:
    profiler = StageProfiler(tmp_path, sample_interval_seconds=0.01)

    with profiler:
        with profile_stage("event_block_encoding") as first:
            assert first is not None
            first.input_bytes = 100
            first.output_bytes = 40
        with profile_stage("event_block_encoding") as second:
            assert second is not None
            second.input_bytes = 50
            second.output_bytes = 20

    report = profiler.report()
    stage = report["event_block_encoding"]
    assert stage["calls"] == 2
    assert stage["wall_seconds"] >= 0
    assert stage["cpu_seconds"] >= 0
    assert stage["input_bytes"] == 150
    assert stage["output_bytes"] == 60


def test_stage_profile_is_a_noop_without_an_active_collector() -> None:
    with profile_stage("unprofiled") as sample:
        assert sample is None


def test_short_profiled_calls_do_not_sample_rss_per_call(
    tmp_path: Path, monkeypatch,
) -> None:
    rss_reads = 0

    def read_rss() -> int:
        nonlocal rss_reads
        rss_reads += 1
        return 1024

    monkeypatch.setattr(stage_profile, "_current_rss_bytes", read_rss)
    profiler = StageProfiler(tmp_path, sample_interval_seconds=60)
    with profiler:
        for _ in range(1000):
            with profile_stage("sqlite_commit_sync"):
                pass

    stage = profiler.report()["sqlite_commit_sync"]
    assert stage["calls"] == 1000
    assert rss_reads == 1
    assert stage["resource_samples"] == 1
    assert stage["sampled_peak_rss_bytes"] == 1024
