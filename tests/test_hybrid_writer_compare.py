"""Smoke test the independent multi-cycle comparison."""

from pathlib import Path

from marketworld.benchmarks.hybrid_writer_compare import compare


def test_writer_compare_smoke(tmp_path: Path) -> None:
    report = compare(tmp_path / "lab", pairs=4, cycles=2, codec="deflate")
    assert report["exact_state_match"] is True
    assert len(report["reports"]) == 2
    for cycle in report["reports"]:
        assert set(cycle["representations"]) == {"v8", "v9", "v10"}
        assert cycle["representations"]["v10"]["seal"]["verified"] is True
