"""Small end-to-end gate exercises the same subprocess stages as million scale."""

from pathlib import Path

import pytest

from marketworld.benchmarks.million_certification import STAGES, run_certification


@pytest.mark.parametrize(
    ("construction", "omit_chain_hashes", "seal_percent", "omit_locator_run_id"),
    [
        ("clone", False, 90, False),
        ("direct", False, 90, False),
        ("direct", True, 100, True),
    ],
)
def test_single_source_certification(
    tmp_path: Path, construction: str, omit_chain_hashes: bool, seal_percent: int,
    omit_locator_run_id: bool,
) -> None:
    result = run_certification(
        tmp_path / "certify", pairs=8, codec="deflate", construction=construction,
        omit_chain_hashes=omit_chain_hashes, seal_percent=seal_percent,
        omit_locator_run_id=omit_locator_run_id,
    )
    assert result["construction"] == construction
    assert result["omitted_chain_hashes"] is omit_chain_hashes
    assert result["sealed_prefix_percent"] == seal_percent
    assert result["omitted_locator_run_id"] is omit_locator_run_id
    assert result["durable_actions"] == 16
    assert result["fills"] == 8
    assert result["exact_state_match"] is True
    assert result["exact_archive_tables_match"] is True
    assert result["million_action_scale"] is False
    assert result["million_action_performance_gates"] == {}
    assert set(result["stages"]) == set(STAGES)
    assert result["stages"]["generate"]["result"]["checkpoint_written"] is True
    assert all(size > 0 for size in result["database_bytes"].values())
