import sqlite3
from pathlib import Path

import pytest

from marketworld.benchmarks.online_storage_certification import (
    _certification_gates,
    _nearest_rank,
    certify,
)


def test_online_million_gates_enforce_workspace_limit() -> None:
    arms = {
        "v10": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v11": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v13": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v14": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v15": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v16": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
    }

    assert _certification_gates(
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_000,
        million_scale=True,
    )["sampled_workspace_peak_le_1gb"] is True
    assert _certification_gates(
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_000,
        million_scale=True,
    )["v10_online_file_family_le_20pct_of_v8"] is True
    assert _certification_gates(
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_001,
        million_scale=True,
    )["sampled_workspace_peak_le_1gb"] is False


def test_online_million_gates_require_eighty_percent_reduction() -> None:
    arms = {
        "v10": {
            "retained_file_family_bytes": 201,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v11": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v13": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v14": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v15": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v16": {
            "retained_file_family_bytes": 201,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
    }

    gates = _certification_gates(
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_000,
        million_scale=True,
    )

    assert gates["v10_online_full_prefix_le_50pct_of_v8"] is True
    assert gates["v10_online_file_family_le_20pct_of_v8"] is False
    assert gates["v16_online_file_family_le_20pct_of_v8"] is False


def test_single_pair_online_schedule_keeps_partial_and_final_seals(
    tmp_path: Path,
) -> None:
    report = certify(
        tmp_path / "single-pair-online-storage",
        pairs=1,
        identifiers="short",
    )

    for arm in ("v10", "v11", "v13", "v14", "v15", "v16"):
        online = report["arms"][arm]
        assert online["online_seal_verified"] is True
        assert online["seal_phase_count"] == 2
        assert online["online_seal_phases"][-1]["through_sequence"] == (
            report["workload"]["head_sequence"]
        )


@pytest.mark.parametrize("identifiers", ["short", "long"])
def test_online_storage_candidates_full_prefix_seal_matches_v8(
    tmp_path: Path, identifiers: str,
) -> None:
    report = certify(
        tmp_path / "online-storage",
        pairs=20,
        identifiers=identifiers,
    )

    assert report["workload"]["durable_actions"] == 40
    assert report["workload"]["fills"] == 20
    assert report["workload"]["identifiers"] == identifiers
    assert report["workload"]["order_identifiers"] == (
        "sha256-128bit-hex" if identifiers == "long" else "short"
    )
    assert len(report["workload"]["source_head_hash"]) == 64
    assert report["range_block_version"] == 6
    assert report["report_version"] == 8
    assert report["range_codec"] == "zstd-19"
    assert report["stage_profile"]["schema_version"] == 1
    assert report["stage_profile"]["resource_sample_interval_seconds"] == 0.1
    assert "physical device writes" in report["stage_profile"]["byte_semantics"]
    profile_names = {
        name
        for stage in report["stages"].values()
        for name in stage["profile_stages"]
    }
    assert {
        "raw_row_read",
        "event_block_encoding",
        "compression.zstd-19",
        "decompression.zstd-19",
        "sqlite_write",
        "sqlite_commit_sync",
        "hash_verification",
        "integrity_check",
        "foreign_key_check",
        "independent_recovery",
        "state_replay",
        "checkpoint_prefix_restore",
        "locator_build",
        "locator_merge",
    } <= profile_names


    sample = next(
        iter(report["stages"]["online-v13"]["profile_stages"].values())
    )
    assert {
        "calls",
        "wall_seconds",
        "cpu_seconds",
        "input_bytes",
        "output_bytes",
        "sampled_peak_rss_bytes",
        "sampled_peak_workspace_bytes",
        "sampled_peak_sqlite_sidecar_bytes",
        "resource_samples",
    } <= sample.keys()
    assert report["arms"]["v10"]["exact_independent_v8_state_match"] is True
    for arm in ("v10", "v11", "v13", "v14", "v15", "v16"):
        online = report["arms"][arm]
        assert online["seal_schedule"] == (
            "write-and-seal-bounded-prefixes-with-final-hot-suffix"
        )
        assert online["seal_chunk_target_percent"] == 20
        assert online["seal_chunk_pairs"] == 4
        assert online["seal_phase_count"] == 5
        assert len(online["online_seal_phases"]) == 5
        assert all(phase["verified"] for phase in online["online_seal_phases"])
        phase_sequences = [
            phase["through_sequence"] for phase in online["online_seal_phases"]
        ]
        assert phase_sequences == sorted(set(phase_sequences))
        assert phase_sequences[-1] == report["workload"]["head_sequence"]
        assert 0 < online["first_seal_through_sequence"] < report["workload"]["head_sequence"]
    assert report["arms"]["v11"]["online_seal_verified"] is True
    assert report["arms"]["v11"]["exact_independent_v8_state_match"] is True
    assert report["arms"]["v11"]["exact_raw_evidence_match"] is True
    assert report["arms"]["v11"]["exact_metadata_match"] is True
    assert report["arms"]["v11"]["source_bytes_unchanged"] is True
    assert report["arms"]["v11"]["candidate_bytes_unchanged"] is True
    assert report["arms"]["v11"]["schema_version"] == 11
    assert report["arms"]["v11"]["group_max_actions"] == 256
    assert report["arms"]["v11"]["batch_absence_prefetch"] is True
    reference_count_key = (
        "range_block_version_5_count" if identifiers == "long"
        else "range_block_version_4_count"
    )
    assert report["arms"]["v10"][reference_count_key] > 0
    assert report["arms"]["v11"][reference_count_key] > 0
    assert report["arms"]["v13"][reference_count_key] > 0
    vacuum = report["arms"]["v11"]["first_incremental_vacuum"]
    assert vacuum["free_pages_before"] >= vacuum["free_pages_after"]
    assert vacuum["bytes_reclaimed"] >= 0
    assert not (tmp_path / "online-storage" / "online-v11.sqlite3").exists()
    assert not (tmp_path / "online-storage" / "online-v10.sqlite3").exists()
    assert report["arms"]["v13"]["online_seal_verified"] is True
    assert report["arms"]["v13"]["exact_independent_v8_state_match"] is True
    assert report["arms"]["v13"]["exact_raw_evidence_match"] is True
    assert report["arms"]["v13"]["source_bytes_unchanged"] is True
    assert report["arms"]["v13"]["schema_version"] == 13
    assert report["arms"]["v13"]["group_max_actions"] == 256
    assert report["arms"]["v13"]["locator_segment_count"] > 0
    assert report["arms"]["v13"]["locator_payload_bytes"] > 0
    assert report["arms"]["v13"]["locator_fingerprint_bits"] == 32
    assert report["arms"]["v13"]["locator_segment_bytes_written"] >= (
        report["arms"]["v13"]["locator_payload_bytes"]
    )
    assert report["arms"]["v13"][reference_count_key] > 0
    assert not (tmp_path / "online-storage" / "online-v13.sqlite3").exists()
    assert report["arms"]["v14"]["online_seal_verified"] is True
    assert report["arms"]["v14"]["exact_independent_v8_state_match"] is True
    assert report["arms"]["v14"]["schema_version"] == 14
    assert report["arms"]["v14"]["kway_locator_fanout"] == 8
    assert report["arms"]["v14"]["locator_segment_count"] > 0
    assert report["arms"]["v14"]["locator_fingerprint_bits"] == 32
    assert not (tmp_path / "online-storage" / "online-v14.sqlite3").exists()
    assert (tmp_path / "online-storage" / "online-v15.sqlite3").is_file()
    assert report["arms"]["v15"]["schema_version"] == 15
    assert report["arms"]["v15"]["range_block_version_6_count"] > 0
    assert report["arms"]["v15"]["exact_independent_v8_state_match"] is True
    with sqlite3.connect(tmp_path / "online-storage" / "online-v15.sqlite3") as db:
        assert db.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type IN ('view','trigger') "
            "AND name LIKE '%fingerprint%'",
        ).fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM sealed_action_fingerprint_runs").fetchone()[0] == 1

    assert (tmp_path / "online-storage" / "online-v16.sqlite3").is_file()
    assert report["arms"]["v16"]["schema_version"] == 16
    assert report["arms"]["v16"]["single_run_row_locator"] is True
    assert report["arms"]["v16"]["locator_fingerprint_bits"] == 32
    assert report["arms"]["v16"]["range_block_version_6_count"] > 0
    assert report["arms"]["v16"]["exact_independent_v8_state_match"] is True
    with sqlite3.connect(tmp_path / "online-storage" / "online-v16.sqlite3") as db:
        assert db.execute(
            "SELECT type,name FROM sqlite_master WHERE name LIKE '%fingerprint%' "
            "ORDER BY type,name",
        ).fetchall() == [("table", "sealed_action_fingerprint_single")]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("range_codec", ("zstd-5", "zstd-9"))
def test_online_storage_uses_selected_codec_for_every_seal(
    tmp_path: Path, range_codec: str,
) -> None:
    report = certify(
        tmp_path / f"online-storage-{range_codec}",
        pairs=20,
        identifiers="short",
        range_codec=range_codec,
    )

    assert report["range_codec"] == range_codec
    assert report["arms"]["v10"]["range_codec"] == range_codec
    assert report["range_block_version"] == 6
    profile_names = {
        name
        for stage in report["stages"].values()
        for name in stage["profile_stages"]
    }
    assert f"compression.{range_codec}" in profile_names
    assert f"decompression.{range_codec}" in profile_names
    for arm in ("v15", "v16"):
        with sqlite3.connect(
            tmp_path / f"online-storage-{range_codec}" / f"online-{arm}.sqlite3",
        ) as db:
            assert db.execute(
                "SELECT DISTINCT codec FROM sealed_blocks ORDER BY codec",
            ).fetchall() == [(range_codec,)]


@pytest.mark.parametrize(
    ("workload", "actions", "fills"),
    [
        ("matched", 16, 8),
        ("resting", 8, 0),
        ("cancel", 16, 0),
        ("multi", 16, 8),
        ("mixed", 14, 4),
    ],
)
def test_online_workload_shapes_recover_exactly(
    tmp_path: Path, workload: str, actions: int, fills: int,
) -> None:
    report = certify(
        tmp_path / f"online-{workload}",
        pairs=8,
        identifiers="short",
        range_codec="zstd-5",
        workload=workload,
        arm_names=("v14",),
    )

    assert report["workload"]["scenario"] == workload
    assert report["workload"]["durable_actions"] == actions
    assert report["workload"]["fills"] == fills
    assert report["arms"]["v14"]["workload_scenario"] == workload
    assert report["arms"]["v14"]["exact_independent_v8_state_match"] is True
    assert report["arms"]["v14"]["exact_raw_evidence_match"] is True
    latency = report["arms"]["v14"]["group_commit_latency_ms"]
    assert latency["samples"] > 0
    assert latency["p50"] <= latency["p95"] <= latency["p99"]


def test_online_latency_percentiles_use_nearest_rank() -> None:
    assert _nearest_rank([4, 1, 3, 2], 0.50) == 2
    assert _nearest_rank([4, 1, 3, 2], 0.95) == 4


def test_million_actions_require_all_storage_arms_before_workdir_creation(
    tmp_path: Path,
) -> None:
    root = tmp_path / "cancel-million-subset"
    with pytest.raises(ValueError, match="requires every storage arm"):
        certify(
            root,
            pairs=500_000,
            identifiers="short",
            workload="cancel",
            arm_names=("v14",),
        )
    assert not root.exists()
