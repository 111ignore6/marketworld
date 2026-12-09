"""Structure checks for the independent recovery memory attribution CLI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest

from marketworld.benchmarks.recovery_memory import (
    ARMS,
    SCHEMA,
    _time_buckets,
    main,
)

RUN_FIELDS = (
    "status",
    "current_tick",
    "market_revision",
    "head_sequence",
    "state_fingerprint",
)


def _read_report(path: Path) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


def test_cli_builds_fixture_and_reports_recovery_memory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    database = tmp_path / "hybrid.sqlite3"
    report_path = tmp_path / "report.json"
    exit_code = main(
        [
            "--database", str(database),
            "--build-actions", "200",
            "--arm", "both",
            "--output", str(report_path),
        ]
    )
    assert exit_code == 0
    printed = cast(dict[str, Any], json.loads(capsys.readouterr().out))
    report = _read_report(report_path)
    assert printed == report
    assert report["schema"] == SCHEMA

    fixture = cast(dict[str, Any], report["fixture"])
    assert fixture["actions"] == 200
    assert fixture["workload"] == "resting"
    assert fixture["exact_raw_evidence_match"] is True
    assert fixture["hot_sequence_count"] > 0

    database_info = cast(dict[str, Any], report["database"])
    assert database_info["path"] == str(database.resolve())
    assert database_info["database_bytes"] == database.stat().st_size
    assert database_info["sqlite_user_version"] == 9
    assert database_info["run_count"] == 1
    assert database_info["run_ids"] == ["profile-persisted"]

    arms = cast(dict[str, Any], report["arms"])
    assert set(arms) == set(ARMS)
    digests: set[str] = set()
    for name, arm_raw in arms.items():
        arm = cast(dict[str, Any], arm_raw)
        assert arm["arm"] == name
        for field in (
            "rss_before_bytes",
            "rss_peak_bytes",
            "rss_peak_at_seconds",
            "rss_peak_time_fraction",
            "rss_after_recovery_bytes",
            "rss_after_verification_bytes",
            "rss_released_bytes",
            "rss_retained_bytes",
            "retained_definition",
            "recovered_run_count",
            "recovered_runs",
            "sampling",
            "python_heap",
            "buckets",
            "schema",
        ):
            assert field in arm, field
        assert arm["retained_definition"] in {
            "held_state_and_store", "post_release_residue",
        }
        assert arm["sampling"]["interval_seconds"] == 0.1
        assert arm["recovered_run_count"] == 1
        # The structural contract the report promises: a peak cannot be smaller
        # than what is still resident, and the buckets cover the whole stage.
        assert arm["rss_peak_bytes"] >= arm["rss_retained_bytes"] >= 0
        assert 0.0 <= arm["rss_peak_time_fraction"] <= 1.0
        assert arm["rss_peak_bytes"] >= arm["rss_before_bytes"]
        buckets = cast(list[dict[str, Any]], arm["buckets"])
        assert len(buckets) == 10
        assert all(
            bucket["max_rss_bytes"] >= bucket["mean_rss_bytes"] >= 0
            for bucket in buckets
        )
        assert sum(int(bucket["sample_count"]) for bucket in buckets) >= 2
        run = cast(dict[str, Any], arm["recovered_runs"]["profile-persisted"])
        assert set(run) == set(RUN_FIELDS)
        assert run["market_revision"] == fixture["actions"]
        assert run["head_sequence"] == fixture["source_head_sequence"]
        digests.add(str(run["state_fingerprint"]))
    # Both arms must recover the same state; otherwise the two halves of the
    # measurement describe different recoveries.
    assert len(digests) == 1


def test_cli_python_heap_is_reported_separately(tmp_path: Path) -> None:
    database = tmp_path / "hybrid.sqlite3"
    report_path = tmp_path / "report.json"
    exit_code = main(
        [
            "--database", str(database),
            "--build-actions", "200",
            "--arm", "hold",
            "--python-heap",
            "--output", str(report_path),
        ]
    )
    assert exit_code == 0
    report = _read_report(report_path)
    arm = cast(dict[str, Any], report["arms"]["hold"])
    heap = cast(dict[str, Any], arm["python_heap"])
    assert heap["enabled"] is True
    assert heap["unit"] == "python_heap_bytes_not_process_rss"
    assert heap["traced_peak_bytes"] >= heap["traced_retained_bytes"] >= 0
    assert heap["traced_export_copy_bytes"] >= 0
    assert heap["traced_with_export_bytes"] >= heap["traced_after_bytes"]
    assert len(cast(list[dict[str, Any]], heap["top_files"])) > 0


def test_time_buckets_cover_the_stage() -> None:
    buckets = _time_buckets(
        [(1.0, 300), (2.0, 400)],
        duration_seconds=4.0,
        count=4,
        before_bytes=100,
        after_bytes=250,
    )
    assert [bucket["max_rss_bytes"] for bucket in buckets] == [100, 300, 400, 250]
    assert [bucket["sample_count"] for bucket in buckets] == [1, 1, 1, 1]
    assert [bucket["start_fraction"] for bucket in buckets] == [0.0, 0.25, 0.5, 0.75]
    assert all(bucket["carried_forward"] is False for bucket in buckets)

    carried = _time_buckets(
        [(0.1, 500)],
        duration_seconds=1.0,
        count=3,
        before_bytes=100,
        after_bytes=200,
    )
    # Bucket one has no sample and carries the last observed value forward.
    assert carried[1]["carried_forward"] is True
    assert carried[1]["max_rss_bytes"] == 500

    instant = _time_buckets(
        [], duration_seconds=0.0, count=3, before_bytes=10, after_bytes=20,
    )
    assert [bucket["max_rss_bytes"] for bucket in instant] == [20, 20, 20]
    assert all(bucket["start_seconds"] == 0.0 for bucket in instant)
