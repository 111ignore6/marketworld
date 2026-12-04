"""Smoke test the independent multi-cycle comparison."""

from pathlib import Path

from marketworld.benchmarks.hybrid_writer_compare import compare


def test_writer_compare_smoke(tmp_path: Path) -> None:
    report = compare(tmp_path / "lab", pairs=4, cycles=2, codec="deflate")
    assert report["exact_state_match"] is True
    assert len(report["reports"]) == 2
    assert report["resources"]["workspace_file_bytes_sampled_peak"] > 0
    assert report["resources"]["process_cpu_seconds"] >= 0
    for cycle in report["reports"]:
        assert set(cycle["representations"]) == {"v8", "v9", "v10"}
        assert cycle["representations"]["v10"]["seal"]["verified"] is True

def test_anchored_writer_workloads(tmp_path: Path) -> None:
    for workload in ("multi", "cancel", "resting"):
        report = compare(tmp_path / workload, 6, 2, "deflate",
                         workload=workload, include_v9=False)
        assert report["total_actions"] == 36
        assert report["exact_state_match"] is True
        roots = []
        for cycle in report["reports"]:
            assert set(cycle["representations"]) == {"v8", "v10"}
            roots.append(cycle["representations"]["v10"]["authenticated_root"])
        assert len(set(roots)) == 2
