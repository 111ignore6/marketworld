from pathlib import Path

import pytest

from marketworld.benchmarks.online_storage_certification import certify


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
