from pathlib import Path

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
