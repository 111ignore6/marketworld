"""Small full-process acceptance of the archive scale profiler."""

import json
from pathlib import Path

import pytest

from marketworld.benchmarks.archive_scale import run_scale, workspace_bytes


@pytest.mark.parametrize("workload", ["matched", "resting", "cancel", "multi"])
def test_archive_scale_roundtrip(tmp_path: Path, workload: str) -> None:
    root = tmp_path / workload
    report = run_scale(root, pairs=4, workload=workload, codec="deflate")
    assert report["verified"] is True
    assert report["exact_state_match"] is True
    assert report["workload"]["actions"] == (4 if workload == "resting" else 8)
    assert report["source_database_bytes"] == (root / "source.sqlite3").stat().st_size
    assert report["archive_bytes"] == (root / "source.mwn").stat().st_size
    assert report["two_archive_copies_bytes"] == 2 * report["archive_bytes"]
    assert set(report["stages"]) == {"generate", "archive", "restore", "verify"}
    for stage in report["stages"].values():
        assert stage["sampled_workspace_peak_bytes"] >= stage["workspace_bytes_before"]
        assert stage["sampled_workspace_peak_bytes"] >= stage["workspace_bytes_after"]
        assert stage["subprocess_wall_seconds"] >= 0
        assert stage["process_peak_rss_bytes"] is None or stage["process_peak_rss_bytes"] > 0
    assert json.loads((root / "report.json").read_text(encoding="utf-8")) == report
    with pytest.raises(FileExistsError):
        run_scale(root, pairs=4, workload=workload, codec="deflate")


def test_workspace_counts_staging_files(tmp_path: Path) -> None:
    stage = tmp_path / ".mw-next-test"
    stage.mkdir()
    (tmp_path / "source.sqlite3").write_bytes(b"abc")
    (stage / "verification.sqlite3-wal").write_bytes(b"12345")
    assert workspace_bytes(tmp_path) == 8


def test_invalid_arguments_do_not_create_workspace(tmp_path: Path) -> None:
    root = tmp_path / "invalid"
    with pytest.raises(ValueError):
        run_scale(root, pairs=0)
    assert not root.exists()
