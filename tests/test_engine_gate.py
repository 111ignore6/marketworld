"""Equal-durability engine gate smoke test."""

from pathlib import Path

from marketworld.benchmarks.engine_gate import compare


def test_engine_gate(tmp_path: Path) -> None:
    report = compare(tmp_path / "gate", pairs=16, cycles=2, codec="deflate")
    assert report["exact_receipts_and_final_state"]
    assert report["actions_per_engine"] == 64
    assert set(report["performance_gates"]) == {"delete", "wal"}
    assert len(report["cycles_detail"]) == 2
