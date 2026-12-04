from __future__ import annotations

import pytest

from marketworld.benchmarks.zstd_lifecycle_compare import CODECS, compare


def test_zstd_lifecycle_compare_runs_full_v14_restore_for_each_level(tmp_path) -> None:
    pytest.importorskip("zstandard")
    report = compare(
        tmp_path / "zstd-lifecycle",
        pairs=8,
        identifiers="short",
        repeats=2,
    )

    assert report["report_version"] == 2
    assert report["levels"] == CODECS
    assert report["all_recoveries_exact_and_immutable"] is True
    assert report["durability"] == "DELETE journal / FULL synchronous"
    assert set(report["arms"]) == set(CODECS)
    for codec, arm in report["arms"].items():
        assert len(arm["repeats"]) == 2
        for repeat in arm["repeats"]:
            assert repeat["codec"] == codec
            assert repeat["range_block_version"] in (4, 5)
            assert repeat["durability"]["journal_mode"] == "delete"
            assert repeat["durability"]["synchronous_pragma"] == 2
            assert repeat["recovery"]["exact_v8_state_match"] is True
            assert repeat["recovery"]["candidate_bytes_unchanged"] is True
            assert "compression." + codec in repeat["seal"]["stages"]
            # The build and recovery have isolated profilers, so the same
            # named operation retains separate phase-local resource samples.
            assert "decompression." + codec in repeat["seal"]["stages"]
            assert "decompression." + codec in repeat["recovery"]["stages"]
            assert repeat["seal"]["sampled_resources"]["resource_samples"] > 0
            assert repeat["recovery"]["sampled_resources"]["resource_samples"] > 0
            assert repeat["seal"]["sampled_resources"]["sampled_peak_rss_bytes"] > 0
            assert repeat["seal"]["sampled_resources"]["sampled_peak_workspace_bytes"] > 0
            assert repeat["recovery"]["sampled_resources"]["sampled_peak_rss_bytes"] > 0
            assert repeat["recovery"]["sampled_resources"]["sampled_peak_workspace_bytes"] > 0
            for name in (
                "checkpoint_prefix_restore", "decompression." + codec,
                "foreign_key_check", "hash_verification", "integrity_check", "state_replay",
            ):
                stage = repeat["recovery"]["stages"][name]
                assert stage["resource_samples"] > 0
                assert stage["sampled_peak_rss_bytes"] > 0
                assert stage["sampled_peak_workspace_bytes"] > 0
            assert repeat["sampled_peak_experiment_workspace_bytes"] > (
                repeat["sampled_peak_workspace_bytes"]
            )
            assert repeat["payload"]["codec_counts"] == {
                codec: repeat["payload"]["block_count"],
            }
            assert repeat["sampled_peak_workspace_bytes"] > 0
