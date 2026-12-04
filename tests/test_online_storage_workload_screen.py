from __future__ import annotations

from copy import deepcopy

import pytest

from marketworld.benchmarks.online_storage_workload_screen import summarize_reports


def _reports() -> list[dict[str, object]]:
    reports: list[dict[str, object]] = []
    for workload in ("matched", "resting", "cancel", "multi", "mixed"):
        for identifiers in ("short", "long"):
            source = f"{workload}-{identifiers}"
            for platform in ("Linux-6.8", "Windows-2025"):
                for codec in ("zstd-5", "zstd-19"):
                    for repetition in (1, 2):
                        reports.append({
                            "github_sha": "abc123",
                            "platform": platform,
                            "range_codec": codec,
                            "max_stage_peak_rss_bytes": 1_000 + repetition,
                            "sampled_workspace_peak_bytes": 500,
                            "v8_sqlite_storage_diagnostics": {
                                "sqlite_object_page_bytes": {"table:timeline": 800},
                            },
                            "stages": {
                                stage_name: {
                                    "worker_seconds": 1.0,
                                    "subprocess_wall_seconds": 1.1,
                                    "peak_rss_bytes": 1_000,
                                    "sampled_workspace_peak_bytes": 500,
                                    "profile_stages": {
                                        "example": {
                                            "calls": 1,
                                            "cpu_seconds": 0.5,
                                            "wall_seconds": 0.6,
                                            "input_bytes": 100,
                                            "output_bytes": 50,
                                        },
                                    },
                                }
                                for stage_name in (
                                    "generate-v8", "online-v14", "verify-v14",
                                    "online-v16", "verify-v16",
                                )
                            },
                            "v8_source_file_family_bytes": 1_000,
                            "file_family_reduction_percent_vs_v8": {
                                "v14": 81.0,
                                "v16": 79.0,
                            },
                            "exact_raw_evidence_match": True,
                            "source_bytes_unchanged": True,
                            "workload": {
                                "scenario": workload,
                                "identifiers": identifiers,
                                "durable_actions": 100_000,
                                "fills": 25_000,
                                "pairs": 50_000,
                                "order_identifiers": (
                                    "short" if identifiers == "short" else "sha256-128bit-hex"
                                ),
                                "source_head_hash": source,
                                "live_state_fingerprint": source,
                                "head_sequence": 100_000,
                            },
                            "screen": {
                                "repetition": repetition,
                                "codec_order": (
                                    ["zstd-5", "zstd-19"]
                                    if repetition == 1 else ["zstd-19", "zstd-5"]
                                ),
                                "selected_arms": ["v14", "v16"],
                                "arm_order": (
                                    ["v14", "v16"]
                                    if repetition == 1 else ["v16", "v14"]
                                ),
                            },
                            "checkpoint_layouts": {
                                "v14": "default",
                                "v16": "default",
                            },
                            "arms": {
                                "v14": {
                                    **_arm(codec, family_bytes=190),
                                    "kway_locator_fanout": 8,
                                    "sqlite_storage_diagnostics": {
                                        "sqlite_object_page_bytes": {
                                            "table:sealed_blocks": 100,
                                        },
                                    },
                                },
                                "v16": {
                                    **_arm(codec, family_bytes=210),
                                    "single_run_row_locator": True,
                                    "sqlite_storage_diagnostics": {
                                        "sqlite_object_page_bytes": {
                                            "table:sealed_blocks": 110,
                                        },
                                    },
                                },
                            },
                        })
    return reports


def _arm(codec: str, *, family_bytes: int) -> dict[str, object]:
    return {
        "range_codec": codec,
        "exact_independent_v8_state_match": True,
        "source_bytes_unchanged": True,
        "write_actions_per_second": 2_000.0,
        "write_trades_per_second": 1_000.0,
        "write_seconds": 50.0,
        "online_seal_seconds": 10.0,
        "independent_recovery_seconds": 8.0,
        "retained_file_family_bytes": family_bytes,
        "locator_segment_bytes_written": 80,
        "group_commit_latency_ms": {"p50": 1.0, "p95": 2.0, "p99": 3.0},
    }


def test_summary_uses_published_max_stage_rss_schema() -> None:
    summary = summarize_reports(_reports())

    assert summary["sample_count"] == 80
    assert summary["schema"] == "marketworld-online-workload-screen-v3"
    assert len(summary["reports"]) == 40
    first = summary["reports"][0]
    assert first["median_max_stage_peak_rss_bytes"] == 1_001.5
    assert [sample["max_stage_peak_rss_bytes"] for sample in first["certification_samples"]] == [
        1_001,
        1_002,
    ]
    assert first["arms"]["v14"]["median_file_family_reduction_percent_vs_v8"] == 81.0
    assert first["arms"]["v16"]["median_file_family_reduction_percent_vs_v8"] == 79.0
    assert first["arms"]["v16"]["clears_80pct_file_family_screen"] is False
    assert first["v8_sqlite_storage_diagnostics"]["sqlite_object_page_bytes"] == {
        "table:timeline": 800,
    }
    assert first["arms"]["v14"]["samples"][0]["sqlite_storage_diagnostics"][
        "sqlite_object_page_bytes"
    ] == {"table:sealed_blocks": 100}
    assert first["certification_samples"][0]["stages"]["online-v14"]["profile_stages"]["example"][
        "wall_seconds"
    ] == 0.6


def test_summary_fails_when_a_real_rss_measurement_is_missing() -> None:
    reports = _reports()
    del reports[0]["max_stage_peak_rss_bytes"]

    with pytest.raises(ValueError, match="max_stage_peak_rss_bytes"):
        summarize_reports(reports)


def test_summary_fails_when_a_matrix_sample_is_missing() -> None:
    reports = _reports()

    with pytest.raises(ValueError, match="expected 80"):
        summarize_reports(reports[:-1])


def test_summary_fails_when_reports_mix_commits() -> None:
    reports = _reports()
    reports[-1]["github_sha"] = "different"

    with pytest.raises(ValueError, match="one GitHub commit"):
        summarize_reports(reports)


def test_summary_fails_when_independent_recovery_is_not_exact() -> None:
    reports = _reports()
    broken = deepcopy(reports[0])
    broken["arms"]["v16"]["exact_independent_v8_state_match"] = False  # type: ignore[index]
    reports[0] = broken

    with pytest.raises(ValueError, match="exact_independent_v8_state_match"):
        summarize_reports(reports)


def test_summary_rejects_non_alternating_candidate_order() -> None:
    reports = _reports()
    reports[0]["screen"]["arm_order"] = ["v16", "v14"]  # type: ignore[index]

    with pytest.raises(ValueError, match="arm order is not alternating"):
        summarize_reports(reports)


def test_full_screen_rejects_experimental_checkpoint_layouts() -> None:
    reports = _reports()
    reports[0]["checkpoint_layouts"] = {
        "v14": "lab-reservation-history-v1",
        "v16": "default",
    }

    with pytest.raises(ValueError, match="requires default checkpoint layouts"):
        summarize_reports(reports)
