"""The benchmark suite must produce one comparable row per workload."""

from __future__ import annotations

import pytest

from marketworld.benchmarks.suite import render, run_suite


def test_the_suite_reports_a_verified_row_per_workload() -> None:
    report = run_suite(workloads=("matched",), pairs=200)

    assert report["schema"] == "marketworld-benchmark-suite-v1"
    assert len(report["rows"]) == 1
    row = report["rows"][0]
    assert row["workload"] == "matched"
    assert row["durable_actions"] == 400
    assert row["fills"] == 200
    assert row["verified"] is True
    assert row["reference_peak_rss_bytes"] > 0
    assert row["candidate_peak_rss_bytes"] > 0
    assert row["retained_file_family_bytes"] > 0
    assert 0 < row["file_family_reduction_percent"] <= 100


def test_the_table_names_every_workload() -> None:
    report = run_suite(workloads=("matched", "resting"), pairs=200)
    table = render(report)

    assert "matched" in table
    assert "resting" in table
    assert "verified" in table


def test_the_suite_rejects_empty_input() -> None:
    with pytest.raises(ValueError):
        run_suite(workloads=(), pairs=10)
    with pytest.raises(ValueError):
        run_suite(workloads=("matched",), pairs=0)
