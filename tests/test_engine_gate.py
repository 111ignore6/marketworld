"""Equal-durability engine gate smoke test."""

from pathlib import Path

import pytest

from marketworld.benchmarks.engine_gate import compare


@pytest.mark.parametrize("workload", ["matched", "resting", "cancel", "mixed", "multi"])
def test_engine_gate(tmp_path: Path, workload: str) -> None:
    report = compare(
        tmp_path / "gate", pairs=16, cycles=2, codec="deflate", workload=workload,
    )
    assert report["exact_receipts_and_final_state"]
    assert report["actions_per_engine"] == 64
    assert report["workload"] == workload
    assert set(report["performance_gates"]) == {"delete", "wal"}
    assert len(report["cycles_detail"]) == 2
    for row in report["cycles_detail"]:
        for arm in ("v8_delete", "v10_delete", "v8_wal", "v10_wal"):
            diagnostics = row[arm]["storage_diagnostics"]
            assert sum(diagnostics["file_family_bytes"].values()) == row[arm]["retained_bytes"]
            assert diagnostics["sqlite_page_count"] > 0
            objects = diagnostics["sqlite_object_page_bytes"]
            if objects is not None:
                assert sum(objects.values()) <= (
                    diagnostics["sqlite_page_count"] * diagnostics["sqlite_page_size"]
                )
