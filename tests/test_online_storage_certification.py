from pathlib import Path

import pytest

from marketworld.benchmarks.online_storage_certification import (
    _certification_gates,
    certify,
)


def test_online_million_gates_enforce_workspace_limit() -> None:
    arms = {
        "v10": {"retained_file_family_bytes": 500},
        "v11": {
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
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_001,
        million_scale=True,
    )["sampled_workspace_peak_le_1gb"] is False


@pytest.mark.parametrize("identifiers", ["short", "long"])
def test_v11_online_full_prefix_seal_matches_v8(
    tmp_path: Path, identifiers: str,
) -> None:
    report = certify(
        tmp_path / "online-storage",
        pairs=20,
        identifiers=identifiers,
    )

    assert report["workload"]["durable_actions"] == 40
    assert report["workload"]["fills"] == 20
    assert len(report["workload"]["source_head_hash"]) == 64
    assert report["range_block_version"] == 3
    assert report["range_codec"] == "zstd-19"
    assert report["arms"]["v10"]["exact_independent_v8_state_match"] is True
    assert report["arms"]["v11"]["online_seal_verified"] is True
    assert report["arms"]["v11"]["exact_independent_v8_state_match"] is True
    assert report["arms"]["v11"]["exact_raw_evidence_match"] is True
    assert report["arms"]["v11"]["exact_metadata_match"] is True
    assert report["arms"]["v11"]["source_bytes_unchanged"] is True
    assert report["arms"]["v11"]["schema_version"] == 11
    assert (tmp_path / "online-storage" / "online-v11.sqlite3").is_file()
    assert not (tmp_path / "online-storage" / "online-v10.sqlite3").exists()
