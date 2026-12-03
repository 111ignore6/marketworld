import sqlite3
from pathlib import Path

import pytest

from marketworld.benchmarks.online_storage_certification import (
    _certification_gates,
    certify,
)


def test_online_million_gates_enforce_workspace_limit() -> None:
    arms = {
        "v10": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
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
    }

    gates = _certification_gates(
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_000,
        million_scale=True,
    )

    assert gates["v10_online_full_prefix_le_50pct_of_v8"] is True
    assert gates["v10_online_file_family_le_20pct_of_v8"] is False


@pytest.mark.parametrize("identifiers", ["short", "long"])
def test_v10_v11_v13_online_full_prefix_seal_matches_v8(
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
    expected_range_version = 5 if identifiers == "long" else 4
    assert report["range_block_version"] == expected_range_version
    assert report["range_codec"] == "zstd-19"
    assert report["arms"]["v10"]["exact_independent_v8_state_match"] is True
    for arm in ("v10", "v11", "v13"):
        online = report["arms"][arm]
        assert online["seal_schedule"] == "write-and-seal-first-half-before-second-half"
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
    assert (tmp_path / "online-storage" / "online-v13.sqlite3").is_file()
    if identifiers == "long":
        from marketworld.storage.event_blocks import decode_rows, decompress
        from marketworld.storage.wire_schema import TIMELINE

        with sqlite3.connect(tmp_path / "online-storage" / "online-v13.sqlite3") as db:
            block = db.execute(
                "SELECT codec,timeline_count,timeline_raw_bytes,timeline "
                "FROM sealed_blocks WHERE version=5 LIMIT 1",
            ).fetchone()
        assert block is not None
        raw = decompress(bytes(block[3]), str(block[0]), int(block[2]))
        rows = decode_rows(
            raw, int(block[1]), len(TIMELINE), "column",
            compact_hex_identifiers=True,
        )
        assert any(
            event[3] == "submit_order" and event[6] == b"\x02"
            for event in rows
        )
    assert (tmp_path / "online-storage" / "online-v13.sqlite3").is_file()
