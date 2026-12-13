from __future__ import annotations

import copy
import hashlib
import sqlite3
from pathlib import Path
from typing import Any

import pytest

import marketworld.benchmarks.v14_checkpoint_layout_compare as paired
from marketworld.benchmarks.online_storage_certification import _workload_totals
from marketworld.benchmarks.storage_metrics import storage_diagnostics
from marketworld.benchmarks.v14_checkpoint_layout_request import (
    FULL_SCREEN_CASE_BY_ID,
    FULL_SCREEN_CASES,
    FULL_SCREEN_LAYOUTS,
    FULL_SCREEN_MARKER_PATH,
    FULL_SCREEN_REQUEST_SCHEMA,
    full_screen_matrix,
    validate_full_screen_request,
)

BASE_SHA = "1" * 40
WORKFLOW_SHA = "2" * 40
REQUEST_ID = "MW-V14-LAYOUT-PAIR-TEST"
PLATFORM_LINUX = "Linux-test"


def _certification(
    layout: str,
    *,
    repetition: int,
    platform_name: str = PLATFORM_LINUX,
    dbstat_available: bool = True,
    case_id: str = "long-cancel",
) -> dict[str, Any]:
    case = paired.CASE_BY_ID[case_id]
    case_fingerprint = hashlib.sha256(case_id.encode()).hexdigest()
    retained = 1_600 if layout == "default" else 1_500
    reduction = 100.0 * (2_000 - retained) / 2_000
    raw_match = layout == "default"
    semantic_match = True
    write_seconds = 4.0 + repetition / 100 + (0.25 if layout != "default" else 0)
    locator_bytes = 5_000 + repetition * 100 + (250 if layout != "default" else 0)
    family = {"online-v14.sqlite3": retained}
    diag = {
        "file_family_bytes": family.copy(),
        "sqlite_page_count": 4,
        "sqlite_page_size": 4096,
        "sqlite_freelist_pages": 0,
        "sqlite_compile_options": ["ENABLE_DBSTAT_VTAB"] if dbstat_available else [],
        "sqlite_dbstat_available": dbstat_available,
        "sqlite_dbstat_unavailable_reason": None if dbstat_available else "no such table: dbstat",
        "sqlite_object_page_bytes": {"table:timeline": retained - 100}
        if dbstat_available
        else None,
    }
    arm = {
        "kway_locator_fanout": 8,
        "exact_independent_v8_state_match": True,
        "exact_raw_evidence_match": raw_match,
        "exact_semantic_evidence_match": semantic_match,
        "source_bytes_unchanged": True,
        "candidate_bytes_unchanged": True,
        "retained_file_family_bytes": retained,
        "file_family": family,
        "sqlite_storage_diagnostics": diag,
        "initial_build_seconds": None,
        "write_seconds": write_seconds,
        "write_actions_per_second": case["durable_actions"] / write_seconds,
        "write_trades_per_second": case["fills"] / write_seconds,
        "group_commit_latency_ms": {
            "p50": 1.0 + repetition / 100,
            "p95": 2.0 + repetition / 100,
            "p99": 3.0 + repetition / 100,
            "samples": 395,
        },
        "locator_segment_bytes_written": locator_bytes,
        "online_seal_seconds": 2.0 + repetition / 100 + (0.2 if layout != "default" else 0),
        "first_online_seal_seconds": 0.5 + repetition / 100 + (0.1 if layout != "default" else 0),
        "final_online_seal_seconds": 1.0 + repetition / 100 + (0.15 if layout != "default" else 0),
        "independent_recovery_seconds": (
            3.0 + repetition / 100 + (0.5 if layout != "default" else 0)
        ),
    }
    return {
        "selected_arms": ["v14"],
        "checkpoint_layouts": {"v14": layout},
        "range_codec": case["range_codec"],
        "github_sha": WORKFLOW_SHA,
        "platform": platform_name,
        "python": "3.12.test",
        "sqlite": "3.test",
        "workload": {
            "pairs": case["pairs"],
            "durable_actions": case["durable_actions"],
            "fills": case["fills"],
            "scenario": case["workload"],
            "identifiers": case["identifiers"],
            "order_identifiers": (
                "sha256-128bit-hex" if case["identifiers"] == "long" else "short"
            ),
            "source_head_hash": case_fingerprint,
            "live_state_fingerprint": case_fingerprint,
            "head_sequence": 100_010,
        },
        "source_bytes_unchanged": True,
        "exact_raw_evidence_match": raw_match,
        "exact_semantic_evidence_match": semantic_match,
        "arms": {"v14": arm},
        "v8_source_file_family_bytes": 2_000,
        "file_family_reduction_percent_vs_v8": {"v14": reduction},
        "sampled_workspace_peak_bytes": 10_000,
        "max_stage_peak_rss_bytes": 20_000,
        "stages": {
            "generate-v8": {"peak_rss_bytes": 20_000},
            "online-v14": {"peak_rss_bytes": 20_000},
            "verify-v14": {"peak_rss_bytes": 20_000},
        },
    }


def _comparison(
    repetition: int,
    platform_name: str = PLATFORM_LINUX,
    *,
    dbstat_available: bool = True,
    case_id: str = "long-cancel",
) -> dict[str, Any]:
    order = ("default", paired.LAB_LAYOUT) if repetition == 1 else (paired.LAB_LAYOUT, "default")
    return paired.compare_layout_reports(
        _certification(
            "default",
            repetition=repetition,
            platform_name=platform_name,
            dbstat_available=dbstat_available,
            case_id=case_id,
        ),
        _certification(
            paired.LAB_LAYOUT,
            repetition=repetition,
            platform_name=platform_name,
            dbstat_available=dbstat_available,
            case_id=case_id,
        ),
        repetition=repetition,
        layout_order=order,
        benchmark_source_sha=BASE_SHA,
        workflow_commit_sha=WORKFLOW_SHA,
        request_id=REQUEST_ID,
        case_id=case_id,
    )


def _platform_summary(
    case_id: str,
    platform_name: str,
    *,
    dbstat_available: bool,
) -> dict[str, Any]:
    return paired.summarize_repetitions(
        [
            _comparison(
                1,
                platform_name,
                dbstat_available=dbstat_available,
                case_id=case_id,
            ),
            _comparison(
                2,
                platform_name,
                dbstat_available=dbstat_available,
                case_id=case_id,
            ),
        ],
        platform_name=platform_name,
        benchmark_source_sha=BASE_SHA,
        workflow_commit_sha=WORKFLOW_SHA,
        request_id=REQUEST_ID,
        case_id=case_id,
    )


@pytest.mark.parametrize("mutation", ["delta", "identity", "run_id", "raw_report", "report_hash"])
def test_pair_summary_rejects_tampered_derived_or_source_fields(mutation: str) -> None:
    comparisons = [_comparison(1), _comparison(2)]
    tampered = copy.deepcopy(comparisons)
    if mutation == "delta":
        tampered[0]["delta_lab_minus_default"]["retained_file_family_bytes"] += 1
    elif mutation == "identity":
        tampered[0]["input_identity"]["source_head_hash"] = "c" * 64
    elif mutation == "run_id":
        tampered[0]["certifications"]["default"]["comparison_run_id"] = "copied-report"
    elif mutation == "raw_report":
        tampered[0]["certifications"]["lab"]["report"]["workload"]["head_sequence"] += 1
    else:
        tampered[0]["certifications"]["default"]["report_sha256"] = "0" * 64

    with pytest.raises(ValueError):
        paired.summarize_repetitions(
            tampered,
            platform_name=PLATFORM_LINUX,
            benchmark_source_sha=BASE_SHA,
            workflow_commit_sha=WORKFLOW_SHA,
            request_id=REQUEST_ID,
        )


@pytest.mark.parametrize(
    "mutation",
    [
        "fanout",
        "semantic",
        "recovery",
        "source",
        "diagnostics",
        "reason",
        "compile_options",
        "family",
        "freelist",
    ],
)
def test_compare_layout_reports_fails_closed(mutation: str) -> None:
    default = _certification("default", repetition=1)
    lab = _certification(paired.LAB_LAYOUT, repetition=1)
    if mutation == "fanout":
        lab["arms"]["v14"]["kway_locator_fanout"] = 16
    elif mutation == "semantic":
        lab["arms"]["v14"]["exact_semantic_evidence_match"] = False
        lab["exact_semantic_evidence_match"] = False
    elif mutation == "recovery":
        lab["arms"]["v14"]["exact_independent_v8_state_match"] = False
    elif mutation == "source":
        lab["source_bytes_unchanged"] = False
    elif mutation == "diagnostics":
        lab["arms"]["v14"]["sqlite_storage_diagnostics"]["sqlite_dbstat_available"] = True
        lab["arms"]["v14"]["sqlite_storage_diagnostics"]["sqlite_object_page_bytes"] = None
    elif mutation == "reason":
        diag = lab["arms"]["v14"]["sqlite_storage_diagnostics"]
        diag["sqlite_dbstat_available"] = False
        diag["sqlite_object_page_bytes"] = None
        diag["sqlite_compile_options"] = []
        diag["sqlite_dbstat_unavailable_reason"] = "prefix; no such table: dbstat"
    elif mutation == "compile_options":
        lab["arms"]["v14"]["sqlite_storage_diagnostics"]["sqlite_compile_options"] = [1]
    elif mutation == "freelist":
        lab["arms"]["v14"]["sqlite_storage_diagnostics"]["sqlite_freelist_pages"] = 5
    else:
        lab["arms"]["v14"]["sqlite_storage_diagnostics"]["file_family_bytes"] = {}

    with pytest.raises(ValueError):
        paired.compare_layout_reports(
            default,
            lab,
            repetition=1,
            layout_order=("default", paired.LAB_LAYOUT),
            benchmark_source_sha=BASE_SHA,
            workflow_commit_sha=WORKFLOW_SHA,
            request_id=REQUEST_ID,
        )


def test_pair_accepts_explicitly_unavailable_dbstat_without_fake_object_bytes() -> None:
    default = _certification("default", repetition=1, dbstat_available=False)
    lab = _certification(paired.LAB_LAYOUT, repetition=1, dbstat_available=False)
    comparison = paired.compare_layout_reports(
        default,
        lab,
        repetition=1,
        layout_order=("default", paired.LAB_LAYOUT),
        benchmark_source_sha=BASE_SHA,
        workflow_commit_sha=WORKFLOW_SHA,
        request_id=REQUEST_ID,
    )
    delta = comparison["delta_lab_minus_default"]
    assert comparison["default"]["initial_build_seconds"] is None
    assert comparison["default"]["initial_build_timing_unavailable_reason"] == (
        "certify/build_hybrid_direct未提供build_seconds"
    )
    assert delta["initial_build_seconds"] is None
    assert delta["write_seconds"] == pytest.approx(0.25)
    assert delta["online_seal_seconds"] == pytest.approx(0.2)
    assert delta["first_online_seal_seconds"] == pytest.approx(0.1)
    assert delta["final_online_seal_seconds"] == pytest.approx(0.15)
    assert delta["independent_recovery_seconds"] == pytest.approx(0.5)
    assert comparison["default"]["write_actions_per_second"] == pytest.approx(
        100_000 / 4.01
    )
    assert comparison["lab"]["write_trades_per_second"] == 0
    assert comparison["default"]["group_commit_latency_ms"] == {
        "p50": 1.01, "p95": 2.01, "p99": 3.01, "samples": 395,
    }
    assert delta["group_commit_latency_ms"] == {
        "p50": 0, "p95": 0, "p99": 0, "samples": 395,
    }
    assert delta["locator_segment_bytes_written"] == 250
    assert delta["locator_segment_bytes_written_percent_vs_default"] == pytest.approx(
        250 / 5_100 * 100
    )
    assert delta["sqlite_object_page_bytes"] is None
    assert delta["sqlite_object_page_total_bytes"] is None
    assert delta["sqlite_dbstat_attribution_complete"] is False


@pytest.mark.parametrize(
    "field",
    [
        "write_actions_per_second",
        "write_trades_per_second",
        "group_commit_latency_ms",
        "locator_segment_bytes_written",
    ],
)
def test_pair_rejects_missing_full_screen_performance_fields(field: str) -> None:
    default = _certification("default", repetition=1)
    lab = _certification(paired.LAB_LAYOUT, repetition=1)
    del default["arms"]["v14"][field]
    with pytest.raises(ValueError):
        paired.compare_layout_reports(
            default,
            lab,
            repetition=1,
            layout_order=("default", paired.LAB_LAYOUT),
            benchmark_source_sha=BASE_SHA,
            workflow_commit_sha=WORKFLOW_SHA,
            request_id=REQUEST_ID,
        )


def test_pair_rejects_inconsistent_write_rates_and_latency_order() -> None:
    default = _certification("default", repetition=1)
    lab = _certification(paired.LAB_LAYOUT, repetition=1)
    default["arms"]["v14"]["write_actions_per_second"] *= 1.01
    with pytest.raises(ValueError, match="actions / write_seconds"):
        paired.compare_layout_reports(
            default,
            lab,
            repetition=1,
            layout_order=("default", paired.LAB_LAYOUT),
            benchmark_source_sha=BASE_SHA,
            workflow_commit_sha=WORKFLOW_SHA,
            request_id=REQUEST_ID,
        )

    default = _certification("default", repetition=1)
    default["arms"]["v14"]["group_commit_latency_ms"]["p99"] = 1
    with pytest.raises(ValueError, match="percentiles are out of order"):
        paired.compare_layout_reports(
            default,
            lab,
            repetition=1,
            layout_order=("default", paired.LAB_LAYOUT),
            benchmark_source_sha=BASE_SHA,
            workflow_commit_sha=WORKFLOW_SHA,
            request_id=REQUEST_ID,
        )


def test_pair_rejects_one_sided_initial_build_timing() -> None:
    default = _certification("default", repetition=1)
    lab = _certification(paired.LAB_LAYOUT, repetition=1)
    default["arms"]["v14"]["initial_build_seconds"] = 1.2
    with pytest.raises(ValueError, match="initial-build timing availability"):
        paired.compare_layout_reports(
            default,
            lab,
            repetition=1,
            layout_order=("default", paired.LAB_LAYOUT),
            benchmark_source_sha=BASE_SHA,
            workflow_commit_sha=WORKFLOW_SHA,
            request_id=REQUEST_ID,
        )


def test_pair_rejects_missing_initial_build_timing_keys() -> None:
    default = _certification("default", repetition=1)
    lab = _certification(paired.LAB_LAYOUT, repetition=1)
    del default["arms"]["v14"]["initial_build_seconds"]
    del lab["arms"]["v14"]["initial_build_seconds"]
    with pytest.raises(ValueError, match="explicitly provide"):
        paired.compare_layout_reports(
            default,
            lab,
            repetition=1,
            layout_order=("default", paired.LAB_LAYOUT),
            benchmark_source_sha=BASE_SHA,
            workflow_commit_sha=WORKFLOW_SHA,
            request_id=REQUEST_ID,
        )


def test_repeat_summary_rejects_dbstat_capability_drift() -> None:
    with pytest.raises(ValueError, match="input config"):
        paired.summarize_repetitions(
            [
                _comparison(1, dbstat_available=True),
                _comparison(2, dbstat_available=False),
            ],
            platform_name=PLATFORM_LINUX,
            benchmark_source_sha=BASE_SHA,
            workflow_commit_sha=WORKFLOW_SHA,
            request_id=REQUEST_ID,
        )


def test_platform_aggregate_allows_different_dbstat_capability_by_os() -> None:
    reports = [
        _platform_summary(case["case_id"], "Linux hosted", dbstat_available=True)
        for case in paired.FOCUSED_CASES
    ] + [
        _platform_summary(case["case_id"], "Windows hosted", dbstat_available=False)
        for case in paired.FOCUSED_CASES
    ]
    aggregate = paired.aggregate_platform_reports(reports)
    assert aggregate["sample_count"] == 12
    assert [case["case_id"] for case in aggregate["cases"]] == [
        case["case_id"] for case in paired.FOCUSED_CASES
    ]
    linux_summary, windows_summary = aggregate["cases"][0]["platforms"]
    assert linux_summary["comparisons"][0]["delta_lab_minus_default"][
        "sqlite_dbstat_attribution_complete"
    ] is True
    assert windows_summary["comparisons"][0]["delta_lab_minus_default"][
        "sqlite_dbstat_attribution_complete"
    ] is False


def test_storage_diagnostics_reports_dbstat_capability_and_reason(tmp_path: Path) -> None:
    database = tmp_path / "diagnostics.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE sample (value INTEGER)")
        connection.execute("INSERT INTO sample VALUES (1)")
    diagnostics = storage_diagnostics(database)
    assert isinstance(diagnostics["sqlite_compile_options"], list)
    assert isinstance(diagnostics["sqlite_dbstat_available"], bool)
    if diagnostics["sqlite_dbstat_available"]:
        assert isinstance(diagnostics["sqlite_object_page_bytes"], dict)
        assert diagnostics["sqlite_dbstat_unavailable_reason"] is None
    else:
        assert diagnostics["sqlite_object_page_bytes"] is None
        assert isinstance(diagnostics["sqlite_dbstat_unavailable_reason"], str)
        assert diagnostics["sqlite_dbstat_unavailable_reason"]


def test_storage_diagnostics_reraises_unrelated_sqlite_operational_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Cursor:
        def __init__(self, rows: list[tuple[Any, ...]]) -> None:
            self.rows = rows

        def fetchone(self) -> tuple[Any, ...]:
            return self.rows[0]

        def __iter__(self):  # type: ignore[no-untyped-def]
            return iter(self.rows)

    class Database:
        def execute(self, statement: str) -> Cursor:
            if statement == "PRAGMA page_count":
                return Cursor([(4,)])
            if statement == "PRAGMA page_size":
                return Cursor([(4096,)])
            if statement == "PRAGMA freelist_count":
                return Cursor([(0,)])
            if statement == "PRAGMA compile_options":
                return Cursor([("THREADSAFE=1",)])
            raise sqlite3.OperationalError("database disk image is malformed")

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "marketworld.benchmarks.storage_metrics.sqlite3.connect",
        lambda *_args, **_kwargs: Database(),
    )
    with pytest.raises(sqlite3.OperationalError, match="malformed"):
        storage_diagnostics(tmp_path / "unused.sqlite3")


def test_pair_rejects_wrong_workflow_commit_provenance() -> None:
    with pytest.raises(ValueError, match="github_sha"):
        paired.compare_layout_reports(
            _certification("default", repetition=1),
            _certification(paired.LAB_LAYOUT, repetition=1),
            repetition=1,
            layout_order=("default", paired.LAB_LAYOUT),
            benchmark_source_sha=BASE_SHA,
            workflow_commit_sha=BASE_SHA,
            request_id=REQUEST_ID,
        )


def test_repeat_summary_requires_two_unique_reversed_runs() -> None:
    one = _comparison(1)
    two = _comparison(2)
    summary = paired.summarize_repetitions(
        [one, two],
        platform_name=PLATFORM_LINUX,
        benchmark_source_sha=BASE_SHA,
        workflow_commit_sha=WORKFLOW_SHA,
        request_id=REQUEST_ID,
    )
    assert summary["repeat_count"] == 2
    assert (
        summary["comparisons"][0]["delta_lab_minus_default"]["retained_file_family_bytes"] == -100
    )
    assert (
        summary["comparisons"][0]["delta_lab_minus_default"][
            "retained_file_family_percent_vs_default"
        ]
        < 0
    )

    with pytest.raises(ValueError, match="unique"):
        paired.summarize_repetitions(
            [one, copy.deepcopy(one)],
            platform_name=PLATFORM_LINUX,
            benchmark_source_sha=BASE_SHA,
            workflow_commit_sha=WORKFLOW_SHA,
            request_id=REQUEST_ID,
        )

    changed_source = _comparison(2)
    changed_source["input_identity"]["source_head_hash"] = "c" * 64
    with pytest.raises(ValueError, match="source fingerprint"):
        paired.summarize_repetitions(
            [one, changed_source],
            platform_name=PLATFORM_LINUX,
            benchmark_source_sha=BASE_SHA,
            workflow_commit_sha=WORKFLOW_SHA,
            request_id=REQUEST_ID,
        )


def test_platform_aggregate_rebuilds_each_comparison_projection() -> None:
    reports = [
        _platform_summary(case["case_id"], "Linux test", dbstat_available=True)
        for case in paired.FOCUSED_CASES
    ] + [
        _platform_summary(case["case_id"], "Windows test", dbstat_available=False)
        for case in paired.FOCUSED_CASES
    ]
    valid = paired.aggregate_platform_reports(reports)
    assert valid["sample_count"] == 12
    assert valid["workflow_commit_sha"] == WORKFLOW_SHA

    tampered = copy.deepcopy(reports)
    target = next(
        report
        for report in tampered
        if report["case_id"] == "long-mixed" and report["platform"] == "Windows test"
    )
    target["comparisons"][1]["delta_lab_minus_default"]["online_seal_seconds"] += 1
    with pytest.raises(ValueError, match="projection"):
        paired.aggregate_platform_reports(tampered)


@pytest.mark.parametrize("problem", ["missing_case", "duplicate_case", "cross_case_data"])
def test_multi_case_aggregate_rejects_missing_duplicate_or_mixed_case_reports(
    problem: str,
) -> None:
    reports = [
        _platform_summary(case["case_id"], platform_name, dbstat_available=dbstat)
        for case in paired.FOCUSED_CASES
        for platform_name, dbstat in (("Linux test", True), ("Windows test", False))
    ]
    if problem == "missing_case":
        reports.pop()
    elif problem == "duplicate_case":
        duplicate = next(
            report
            for report in reports
            if report["case_id"] == "long-cancel" and report["platform"] == "Linux test"
        )
        reports[-1] = copy.deepcopy(duplicate)
    else:
        report = next(
            report
            for report in reports
            if report["case_id"] == "long-cancel" and report["platform"] == "Windows test"
        )
        report["case_id"] = "short-resting"

    with pytest.raises(ValueError):
        paired.aggregate_platform_reports(reports)



def test_windows_only_aggregate_accepts_complete_reports_and_rejects_linux_extras() -> None:
    reports = [
        _platform_summary(case["case_id"], "Windows test", dbstat_available=False)
        for case in paired.FOCUSED_CASES
    ]
    summary = paired.aggregate_platform_reports(reports, platforms=("windows",))
    assert summary["platforms"] == ["windows"]
    assert summary["sample_count"] == 6
    assert all(len(case["platforms"]) == 1 for case in summary["cases"])
    with pytest.raises(ValueError, match="expected exactly 3"):
        paired.aggregate_platform_reports(reports[:-1], platforms=("windows",))
    linux_extra = [
        _platform_summary(paired.FOCUSED_CASES[0]["case_id"], "Linux test", dbstat_available=True)
    ]
    with pytest.raises(ValueError, match="unexpected linux"):
        paired.aggregate_platform_reports([*reports[:-1], *linux_extra], platforms=("windows",))


def test_windows_only_full_screen_aggregate_uses_20_groups_and_80_raw_certifications() -> None:
    reports = [
        _platform_summary(case["case_id"], "Windows test", dbstat_available=False)
        for case in FULL_SCREEN_CASES
    ]
    summary = paired.aggregate_platform_reports(
        reports, full_screen=True, platforms=("windows",),
    )
    assert summary["platforms"] == ["windows"]
    assert summary["case_count"] == 20
    assert summary["platform_group_count"] == summary["expected_platform_group_count"] == 20
    assert summary["sample_count"] == 40
    assert summary["paired_comparison_count"] == summary["expected_paired_comparison_count"] == 40
    assert summary["raw_certification_count"] == summary["expected_raw_certification_count"] == 80
    assert len(summary["layout_screen_by_group"]) == 20

def test_focused_cases_exactly_match_100k_actions_and_expected_fills() -> None:
    assert [case["case_id"] for case in paired.FOCUSED_CASES] == [
        "long-cancel",
        "long-mixed",
        "short-resting",
    ]
    for case in paired.FOCUSED_CASES:
        actions, fills = _workload_totals(case["pairs"], case["workload"])
        assert actions == case["durable_actions"] == 100_000
        assert fills == case["fills"]
    assert paired.CASE_BY_ID["long-cancel"]["pairs"] == 50_000
    assert paired.CASE_BY_ID["long-mixed"]["pairs"] == 57_143
    assert paired.CASE_BY_ID["short-resting"]["pairs"] == 100_000


def test_short_resting_pair_matches_certifier_short_identifier_schema() -> None:
    default_report = _certification("default", repetition=1, case_id="short-resting")
    lab_report = _certification(paired.LAB_LAYOUT, repetition=1, case_id="short-resting")
    assert default_report["workload"]["order_identifiers"] == "short"

    comparison = paired.compare_layout_reports(
        default_report,
        lab_report,
        repetition=1,
        layout_order=("default", paired.LAB_LAYOUT),
        benchmark_source_sha=BASE_SHA,
        request_id=REQUEST_ID,
        workflow_commit_sha=WORKFLOW_SHA,
        case_id="short-resting",
    )
    assert comparison["case_id"] == "short-resting"

    mismatched_lab_report = copy.deepcopy(lab_report)
    mismatched_lab_report["workload"]["order_identifiers"] = "sha256-128bit-hex"
    with pytest.raises(ValueError, match="report workload differs from focused case"):
        paired.compare_layout_reports(
            default_report,
            mismatched_lab_report,
            repetition=1,
            layout_order=("default", paired.LAB_LAYOUT),
            benchmark_source_sha=BASE_SHA,
            request_id=REQUEST_ID,
            workflow_commit_sha=WORKFLOW_SHA,
            case_id="short-resting",
        )


def test_workflow_router_maps_empty_and_six_entry_case_matrices() -> None:
    workflow = Path(".github/workflows/online-storage-workload-screen.yml").read_text(
        encoding="utf-8"
    )
    output_mapping = (
        "cases_json: ${{ steps.push-route.outputs.cases_json || steps.route.outputs.cases_json "
        "|| '{\"include\":[]}' }}"
    )
    assert output_mapping in workflow
    assert "echo 'cases_json={\"include\":[]}' >> \"$GITHUB_OUTPUT\"" in workflow
    assert "matrix: ${{ fromJSON(needs.route-request.outputs.cases_json) }}" in workflow
    assert "mode == 'focused-cases'" in workflow
    assert "for case in expected[\"cases\"]" in workflow
    assert 'for case in expected["cases"]' in workflow
    assert '"os": "windows-latest"' in workflow
    assert "max-parallel: 2" in workflow
    quality_workflow = (
        Path(__file__).parents[1] / ".github/workflows/quality.yml"
    ).read_text(encoding="utf-8")
    assert "os: [windows-latest]" in quality_workflow
    assert "ubuntu-latest" not in quality_workflow
    assert 'request["base_code_sha"] != before' in workflow
    assert 'event_ref != "refs/heads/work/next-stage-observatory"' in workflow
    assert 'if set(request) != set(expected) | {"request_id", "base_code_sha"}' in workflow
    full_matrix_condition = (
        "needs.route-request.outputs.mode == 'full' || "
        "needs.route-request.outputs.mode == 'dispatch-focused'"
    )
    assert full_matrix_condition in workflow
    assert "marketworld-v14-checkpoint-layout-cases-request-v2" in workflow
    push_paths = workflow.split("  workflow_dispatch:", maxsplit=1)[0]
    legacy_marker = ".github/benchmark-requests/v14-checkpoint-layout-pair.json"
    cases_marker = ".github/benchmark-requests/v14-checkpoint-layout-cases.json"
    assert '".github/benchmark-requests/online-storage-workload-screen.txt"' in push_paths
    assert f'"{FULL_SCREEN_MARKER_PATH}"' in push_paths
    assert f'"{cases_marker}"' in push_paths
    assert legacy_marker not in push_paths
    assert f'legacy_pair_marker = "{legacy_marker}"' in workflow
    assert f'cases_marker = "{cases_marker}"' in workflow
    assert "if legacy_pair_marker in changed and cases_marker not in changed:" in workflow
    assert "if full_layout_marker in changed:" in workflow
    assert "validate_full_screen_request(" in workflow
    assert "full_screen_matrix()" in workflow
    assert "matrix.case_id == 'short-matched-zstd-5' && matrix.os == 'windows-latest'" in workflow
    assert 'mode=full-v14-layout' in workflow
    assert "needs.route-request.outputs.mode == 'full-v14-layout'" in workflow
    assert "--run-mode \"$RUN_MODE\"" in workflow
    assert "Validate complete V14 layout screen reports" in workflow
    assert "--full-screen" in workflow
    assert (
        "if: ${{ always() && github.event_name != 'workflow_dispatch' "
        "&& needs.route-request.outputs.mode == 'full' }}"
    ) in workflow
    focused_path_guard = (
        'if event_ref != "refs/heads/work/next-stage-observatory" '
        "or changed != {cases_marker}:"
    )
    assert focused_path_guard in workflow
    expected_matrix = [
        {"os": "windows-latest", **case}
        for case in paired.FOCUSED_CASES
    ]
    assert len(expected_matrix) == 3
    assert all(item["os"] == "windows-latest" for item in expected_matrix)
    for case in paired.FOCUSED_CASES:
        marker_case = (
            f'{{"case_id": "{case["case_id"]}", "pairs": {case["pairs"]}, '
            f'"identifiers": "{case["identifiers"]}", "workload": "{case["workload"]}", '
            f'"range_codec": "{case["range_codec"]}", '
            f'"durable_actions": {case["durable_actions"]}, "fills": {case["fills"]}}}'
        )
        assert marker_case in workflow
    assert {(item["case_id"], item["os"]) for item in expected_matrix} == {
        (case["case_id"], "windows-latest")
        for case in paired.FOCUSED_CASES
    }


def test_full_screen_request_contract_and_complete_matrix_are_fixed() -> None:
    cases = full_screen_matrix()
    assert len(FULL_SCREEN_CASES) == 20
    assert len(cases) == 20
    assert len({(case["case_id"], case["os"]) for case in cases}) == 20
    assert {case["os"] for case in cases} == {"windows-latest"}
    assert {case["identifiers"] for case in cases} == {"short", "long"}
    assert {case["workload"] for case in cases} == {
        "matched", "resting", "cancel", "multi", "mixed",
    }
    assert {case["range_codec"] for case in cases} == {"zstd-5", "zstd-19"}
    assert all(case["os"] == "windows-latest" for case in cases)
    for case in FULL_SCREEN_CASES:
        actions, fills = _workload_totals(case["pairs"], case["workload"])
        assert actions == case["durable_actions"] == 100_000
        assert fills == case["fills"]

    sha = "a" * 40
    request = {
        "schema": FULL_SCREEN_REQUEST_SCHEMA,
        "base_code_sha": sha,
        "request_id": "MW-V14-LAYOUT-FULL-TEST",
        "repeats": 2,
        "checkpoint_layouts": list(FULL_SCREEN_LAYOUTS),
    }
    assert validate_full_screen_request(request, parent_sha=sha) == request


@pytest.mark.parametrize(
    ("field", "value", "parent_sha", "message"),
    [
        ("extra", "unexpected", "a" * 40, "unknown fields"),
        ("repeats", 3, "a" * 40, "exactly two repeats"),
        ("checkpoint_layouts", ["default"], "a" * 40, "exactly default and lab"),
        ("base_code_sha", "B" * 40, "B" * 40, "lowercase Git SHA"),
        ("base_code_sha", "b" * 40, "a" * 40, "equal the marker commit parent"),
    ],
)
def test_full_screen_request_rejects_changed_contract_fields(
    field: str,
    value: object,
    parent_sha: str,
    message: str,
) -> None:
    request: dict[str, object] = {
        "schema": FULL_SCREEN_REQUEST_SCHEMA,
        "base_code_sha": "a" * 40,
        "request_id": "MW-V14-LAYOUT-FULL-TEST",
        "repeats": 2,
        "checkpoint_layouts": list(FULL_SCREEN_LAYOUTS),
    }
    request[field] = value
    with pytest.raises(ValueError, match=message):
        validate_full_screen_request(request, parent_sha=parent_sha)


def test_full_screen_aggregate_requires_40_groups_and_reports_threshold_counts() -> None:
    reports = [
        _platform_summary(case["case_id"], platform_name, dbstat_available=dbstat)
        for case in FULL_SCREEN_CASES
        for platform_name, dbstat in (("Linux test", True), ("Windows test", False))
    ]
    summary = paired.aggregate_platform_reports(reports, full_screen=True)
    assert summary["schema"] == paired.FULL_SCREEN_SUMMARY_SCHEMA
    assert summary["case_count"] == 20
    assert summary["platform_group_count"] == summary["expected_platform_group_count"] == 40
    assert summary["sample_count"] == 80
    assert summary["repeat_count_per_platform_group"] == 2
    assert summary["paired_comparison_count"] == summary[
        "expected_paired_comparison_count"
    ] == 80
    assert summary["raw_certification_count"] == summary["expected_raw_certification_count"] == 160
    assert summary["default_80pct_platform_groups"] == 0
    assert summary["lab_80pct_platform_groups"] == 0
    assert len(summary["layout_screen_by_group"]) == 40

    with pytest.raises(ValueError, match="expected exactly 40"):
        paired.aggregate_platform_reports(reports[:-1], full_screen=True)

    duplicate = copy.deepcopy(reports)
    duplicate[-1] = copy.deepcopy(reports[0])
    with pytest.raises(ValueError, match="duplicate linux report"):
        paired.aggregate_platform_reports(duplicate, full_screen=True)

    mixed_sha = copy.deepcopy(reports)
    mixed_sha[-1]["workflow_commit_sha"] = "3" * 40
    with pytest.raises(ValueError, match="workflow commit SHA"):
        paired.aggregate_platform_reports(mixed_sha, full_screen=True)


def test_full_screen_runner_binds_parent_marker_and_reverses_layout_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int, str, str]] = []
    case_id = "short-matched-zstd-19"
    case = FULL_SCREEN_CASE_BY_ID[case_id]

    def fake_certify(
        path: Path,
        *,
        pairs: int,
        identifiers: str,
        range_codec: str,
        workload: str,
        arm_names: tuple[str, ...],
        checkpoint_layout: str,
        finalist_pair: bool,
    ) -> dict[str, Any]:
        path.mkdir(parents=True)
        calls.append((checkpoint_layout, pairs, range_codec, workload))
        repetition = (len(calls) - 1) // 2 + 1
        report = _certification(
            checkpoint_layout, repetition=repetition, case_id=case_id,
        )
        report["github_sha"] = WORKFLOW_SHA
        assert (pairs, identifiers, range_codec, workload) == (
            case["pairs"], case["identifiers"], case["range_codec"], case["workload"],
        )
        assert arm_names == ("v14",)
        assert finalist_pair is False
        return report

    outputs = {
        ("git", "rev-parse", "HEAD"): WORKFLOW_SHA,
        ("git", "rev-parse", f"{WORKFLOW_SHA}^"): BASE_SHA,
        ("git", "diff", "--name-only", BASE_SHA, WORKFLOW_SHA): (
            f"{FULL_SCREEN_MARKER_PATH}\n"
        ),
        ("git", "status", "--porcelain", "--untracked-files=no"): "",
    }

    def fake_check_output(args: list[str], **_kwargs: Any) -> str:
        return outputs[tuple(args)]

    monkeypatch.setenv("GITHUB_SHA", WORKFLOW_SHA)
    monkeypatch.setattr(paired.platform, "platform", lambda: PLATFORM_LINUX)
    monkeypatch.setattr(paired.subprocess, "check_output", fake_check_output)
    monkeypatch.setattr(paired, "certify", fake_certify)
    result = paired.run_comparison(
        tmp_path / "full-case",
        first_layout_order="default-first",
        benchmark_source_sha=BASE_SHA,
        request_id=REQUEST_ID,
        case_id=case_id,
        run_mode="full-screen",
    )
    assert [call[0] for call in calls] == [
        "default", paired.LAB_LAYOUT, paired.LAB_LAYOUT, "default",
    ]
    assert result["case_id"] == case_id
    assert result["repeat_count"] == 2


def test_focused_runner_cannot_select_full_screen_case_before_git_or_benchmark(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        paired.subprocess,
        "check_output",
        lambda *_args, **_kwargs: pytest.fail("must reject case scope before git checks"),
    )
    monkeypatch.setattr(
        paired,
        "certify",
        lambda *_args, **_kwargs: pytest.fail("must reject case scope before benchmark"),
    )
    with pytest.raises(ValueError, match="outside the fixed focused matrix"):
        paired.run_comparison(
            tmp_path / "wrong-scope",
            first_layout_order="default-first",
            benchmark_source_sha=BASE_SHA,
            request_id=REQUEST_ID,
            case_id="short-matched-zstd-19",
            run_mode="focused-cases",
        )
    assert not (tmp_path / "wrong-scope").exists()


def test_runner_binds_base_parent_and_rejects_dirty_tracked_checkout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs = {
        ("git", "rev-parse", "HEAD"): WORKFLOW_SHA,
        ("git", "rev-parse", f"{WORKFLOW_SHA}^"): BASE_SHA,
        (
            "git",
            "diff",
            "--name-only",
            BASE_SHA,
            WORKFLOW_SHA,
        ): ".github/benchmark-requests/v14-checkpoint-layout-cases.json\n",
        ("git", "status", "--porcelain", "--untracked-files=no"): " M tracked.py\n",
    }

    def fake_check_output(args: list[str], **_kwargs: Any) -> str:
        return outputs[tuple(args)]

    monkeypatch.setenv("GITHUB_SHA", WORKFLOW_SHA)
    monkeypatch.setattr(paired.subprocess, "check_output", fake_check_output)
    root = tmp_path / "dirty"
    with pytest.raises(ValueError, match="tracked worktree"):
        paired.run_comparison(
            root,
            first_layout_order="default-first",
            benchmark_source_sha=BASE_SHA,
            request_id=REQUEST_ID,
        )
    assert not root.exists()


def test_runner_rejects_wrong_commit_parent_before_benchmark(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs = {
        ("git", "rev-parse", "HEAD"): WORKFLOW_SHA,
        ("git", "rev-parse", f"{WORKFLOW_SHA}^"): "3" * 40,
    }

    def fake_check_output(args: list[str], **_kwargs: Any) -> str:
        if tuple(args) not in outputs:
            pytest.fail("benchmark or later provenance checks must not run")
        return outputs[tuple(args)]

    monkeypatch.setenv("GITHUB_SHA", WORKFLOW_SHA)
    monkeypatch.setattr(paired.subprocess, "check_output", fake_check_output)
    root = tmp_path / "wrong-parent"
    with pytest.raises(ValueError, match="parent"):
        paired.run_comparison(
            root,
            first_layout_order="default-first",
            benchmark_source_sha=BASE_SHA,
            request_id=REQUEST_ID,
        )
    assert not root.exists()


def test_runner_rejects_legacy_v1_marker_provenance_before_benchmark(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs = {
        ("git", "rev-parse", "HEAD"): WORKFLOW_SHA,
        ("git", "rev-parse", f"{WORKFLOW_SHA}^"): BASE_SHA,
        (
            "git",
            "diff",
            "--name-only",
            BASE_SHA,
            WORKFLOW_SHA,
        ): ".github/benchmark-requests/v14-checkpoint-layout-pair.json\n",
    }

    def fake_check_output(args: list[str], **_kwargs: Any) -> str:
        if tuple(args) not in outputs:
            pytest.fail("legacy marker must be rejected before worktree or benchmark checks")
        return outputs[tuple(args)]

    monkeypatch.setenv("GITHUB_SHA", WORKFLOW_SHA)
    monkeypatch.setattr(paired.subprocess, "check_output", fake_check_output)
    root = tmp_path / "legacy-marker"
    with pytest.raises(ValueError, match="v2 cases marker"):
        paired.run_comparison(
            root,
            first_layout_order="default-first",
            benchmark_source_sha=BASE_SHA,
            request_id=REQUEST_ID,
            case_id="long-cancel",
        )
    assert not root.exists()
