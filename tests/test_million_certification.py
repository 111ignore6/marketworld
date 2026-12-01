"""Small end-to-end gate exercises the same subprocess stages as million scale."""

from pathlib import Path

import pytest

from marketworld.benchmarks.million_certification import STAGES, run_certification


@pytest.mark.parametrize("construction", ["clone", "direct"])
def test_single_source_certification(tmp_path: Path, construction: str) -> None:
    result = run_certification(
        tmp_path / "certify", pairs=8, codec="deflate", construction=construction,
    )
    assert result["construction"] == construction
    assert result["durable_actions"] == 16
    assert result["fills"] == 8
    assert result["exact_state_match"] is True
    assert result["exact_archive_tables_match"] is True
    assert result["million_action_scale"] is False
    assert result["million_action_performance_gates"] == {}
    assert set(result["stages"]) == set(STAGES)
    assert result["stages"]["generate"]["result"]["checkpoint_written"] is True
    assert all(size > 0 for size in result["database_bytes"].values())
