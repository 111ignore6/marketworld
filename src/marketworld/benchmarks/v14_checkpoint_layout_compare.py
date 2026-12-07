"""Paired V14 default-versus-lab checkpoint layout screen."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import shutil
import statistics
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.benchmarks.online_storage_certification import certify
from marketworld.benchmarks.v14_checkpoint_layout_request import (
    FULL_SCREEN_CASE_BY_ID,
    FULL_SCREEN_CASES,
    FULL_SCREEN_MARKER_PATH,
    FULL_SCREEN_REPEATS,
)

SCHEMA = "marketworld-v14-checkpoint-layout-case-v2"
SUMMARY_SCHEMA = "marketworld-v14-checkpoint-layout-cases-summary-v1"
FULL_SCREEN_SUMMARY_SCHEMA = "marketworld-v14-checkpoint-layout-full-screen-summary-v1"
LAYOUTS = ("default", "lab-reservation-history-v1")
LAB_LAYOUT = LAYOUTS[1]
FOCUSED_MARKER_PATH = ".github/benchmark-requests/v14-checkpoint-layout-cases.json"
FOCUSED_CASES = (
    {
        "case_id": "long-cancel",
        "pairs": 50_000,
        "identifiers": "long",
        "workload": "cancel",
        "range_codec": "zstd-5",
        "durable_actions": 100_000,
        "fills": 0,
    },
    {
        "case_id": "long-mixed",
        "pairs": 57_143,
        "identifiers": "long",
        "workload": "mixed",
        "range_codec": "zstd-5",
        "durable_actions": 100_000,
        "fills": 28_571,
    },
    {
        "case_id": "short-resting",
        "pairs": 100_000,
        "identifiers": "short",
        "workload": "resting",
        "range_codec": "zstd-5",
        "durable_actions": 100_000,
        "fills": 0,
    },
)
FOCUSED_CASE_BY_ID = {case["case_id"]: case for case in FOCUSED_CASES}
CASE_BY_ID = {**FOCUSED_CASE_BY_ID, **FULL_SCREEN_CASE_BY_ID}
REQUEST_SCHEMA = "marketworld-v14-checkpoint-layout-cases-request-v2"
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def _case(case_id: str) -> dict[str, Any]:
    try:
        return CASE_BY_ID[case_id]
    except KeyError as exc:
        raise ValueError(f"unsupported V14 layout case: {case_id}") from exc


def _integer(value: object, field: str, *, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{field} must be an integer >= {minimum}")
    return value


def _finite(value: object, field: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite number")
    number = float(value)
    if not math.isfinite(number) or (positive and number <= 0):
        raise ValueError(f"{field} must be a finite {'positive ' if positive else ''}number")
    return number


def _write_metrics(arm: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    write_seconds = _finite(arm.get("write_seconds"), "write_seconds", positive=True)
    actions_per_second = _finite(
        arm.get("write_actions_per_second"), "write_actions_per_second", positive=True,
    )
    trades_per_second = _finite(
        arm.get("write_trades_per_second"), "write_trades_per_second",
    )
    if trades_per_second < 0:
        raise ValueError("write_trades_per_second must not be negative")
    expected_actions_rate = int(case["durable_actions"]) / write_seconds
    expected_trades_rate = int(case["fills"]) / write_seconds
    if not math.isclose(actions_per_second, expected_actions_rate, rel_tol=1e-12):
        raise ValueError("write_actions_per_second does not match actions / write_seconds")
    if not math.isclose(trades_per_second, expected_trades_rate, rel_tol=1e-12, abs_tol=1e-12):
        raise ValueError("write_trades_per_second does not match fills / write_seconds")

    latency = _dict(arm.get("group_commit_latency_ms"), "group_commit_latency_ms")
    percentiles = {
        name: _finite(latency.get(name), f"group_commit_latency_ms.{name}")
        for name in ("p50", "p95", "p99")
    }
    if any(value < 0 for value in percentiles.values()):
        raise ValueError("group commit latency percentiles must not be negative")
    if not percentiles["p50"] <= percentiles["p95"] <= percentiles["p99"]:
        raise ValueError("group commit latency percentiles are out of order")
    latency_samples = _integer(
        latency.get("samples"), "group_commit_latency_ms.samples", minimum=1,
    )
    return {
        "write_actions_per_second": actions_per_second,
        "write_trades_per_second": trades_per_second,
        "group_commit_latency_ms": {**percentiles, "samples": latency_samples},
        "locator_segment_bytes_written": _integer(
            arm.get("locator_segment_bytes_written"),
            "locator_segment_bytes_written",
        ),
    }


def _dict(value: object, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object")
    return value


def _layout_arm(report: dict[str, Any], layout: str, case_id: str) -> dict[str, Any]:
    if report.get("selected_arms") != ["v14"]:
        raise ValueError("each layout report must select exactly V14")
    if report.get("checkpoint_layouts") != {"v14": layout}:
        raise ValueError("V14 checkpoint layout does not match the requested arm")
    case = _case(case_id)
    workload = _dict(report.get("workload"), "workload")
    expected = {
        "pairs": case["pairs"],
        "durable_actions": case["durable_actions"],
        "fills": case["fills"],
        "scenario": case["workload"],
        "identifiers": case["identifiers"],
        "order_identifiers": (
            "sha256-128bit-hex" if case["identifiers"] == "long" else "short"
        ),
    }
    if any(workload.get(key) != value for key, value in expected.items()):
        raise ValueError(f"report workload differs from focused case {case_id}")
    if report.get("range_codec") != case["range_codec"]:
        raise ValueError("report must use Zstd 5")
    if report.get("source_bytes_unchanged") is not True:
        raise ValueError("V8 source bytes changed during certification")
    arm = _dict(_dict(report.get("arms"), "arms").get("v14"), "V14 arm")
    if arm.get("kway_locator_fanout") != 8:
        raise ValueError("V14 must use the fixed 8-way locator")
    if arm.get("exact_independent_v8_state_match") is not True:
        raise ValueError("V14 failed exact independent V8 state recovery")
    if arm.get("source_bytes_unchanged") is not True:
        raise ValueError("V14 report does not confirm the source was unchanged")
    if arm.get("candidate_bytes_unchanged") is not True:
        raise ValueError("V14 candidate changed during independent recovery")
    if layout == "default":
        if arm.get("exact_raw_evidence_match") is not True:
            raise ValueError("default V14 must match raw evidence exactly")
    elif layout == LAB_LAYOUT:
        if arm.get("exact_semantic_evidence_match") is not True:
            raise ValueError("lab V14 must match business evidence semantically")
    else:
        raise ValueError("unsupported checkpoint layout")

    diagnostics = _dict(arm.get("sqlite_storage_diagnostics"), "V14 SQLite diagnostics")
    dbstat_available = diagnostics.get("sqlite_dbstat_available")
    if type(dbstat_available) is not bool:
        raise ValueError("SQLite dbstat availability must be explicit")
    compile_options = diagnostics.get("sqlite_compile_options")
    if not isinstance(compile_options, list) or not all(
        isinstance(option, str) for option in compile_options
    ):
        raise ValueError("SQLite diagnostics require compile options as a string list")
    objects_raw = diagnostics.get("sqlite_object_page_bytes")
    if dbstat_available:
        objects = _dict(objects_raw, "SQLite dbstat objects")
        if not objects:
            raise ValueError("SQLite dbstat object diagnostics are empty")
        if diagnostics.get("sqlite_dbstat_unavailable_reason") is not None:
            raise ValueError("available SQLite dbstat must not have an unavailable reason")
    else:
        if objects_raw is not None:
            raise ValueError("unavailable SQLite dbstat must not contain fabricated object bytes")
        reason = diagnostics.get("sqlite_dbstat_unavailable_reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("unavailable SQLite dbstat requires an explicit reason")
        normalized_reason = reason.strip().casefold()
        if normalized_reason not in (
            "no such table: dbstat",
            "no such module: dbstat",
        ):
            raise ValueError(
                "SQLite dbstat unavailable reason is not a recognized capability error"
            )
        objects = None
    page_count = _integer(diagnostics.get("sqlite_page_count"), "sqlite_page_count", minimum=1)
    freelist_pages = _integer(
        diagnostics.get("sqlite_freelist_pages"), "sqlite_freelist_pages"
    )
    if freelist_pages > page_count:
        raise ValueError("SQLite freelist page count exceeds the database page count")
    retained = _integer(
        arm.get("retained_file_family_bytes"), "retained_file_family_bytes", minimum=1
    )
    family = _dict(arm.get("file_family"), "V14 file family")
    if sum(_integer(v, "file family member bytes") for v in family.values()) != retained:
        raise ValueError("V14 file-family bytes do not reconcile")
    diagnostic_family = _dict(diagnostics.get("file_family_bytes"), "diagnostic file family")
    if diagnostic_family != family:
        raise ValueError("SQLite diagnostics and V14 file-family bytes differ")
    page_size = _integer(diagnostics.get("sqlite_page_size"), "sqlite_page_size", minimum=1)
    if objects is not None:
        object_bytes = sum(_integer(v, "SQLite object page bytes") for v in objects.values())
        if object_bytes > page_count * page_size:
            raise ValueError("SQLite dbstat object pages exceed the database page count")
    v8_bytes = _integer(
        report.get("v8_source_file_family_bytes"), "V8 source file family", minimum=1
    )
    reductions = _dict(report.get("file_family_reduction_percent_vs_v8"), "file family reductions")
    expected_reduction = 100.0 * (v8_bytes - retained) / v8_bytes
    actual_reduction = _finite(reductions.get("v14"), "V14 file-family reduction")
    if not math.isclose(actual_reduction, expected_reduction, rel_tol=0, abs_tol=1e-9):
        raise ValueError("V14 file-family reduction percentage does not reconcile")
    _integer(report.get("sampled_workspace_peak_bytes"), "sampled_workspace_peak_bytes")
    if report["sampled_workspace_peak_bytes"] > 1_000_000_000:
        raise ValueError("sampled workspace exceeds the 1 GB screen limit")
    _integer(report.get("max_stage_peak_rss_bytes"), "max_stage_peak_rss_bytes", minimum=1)
    stages = _dict(report.get("stages"), "stages")
    if len(stages) != 3:
        raise ValueError("single V14 screen must contain generator, online and verify stages")
    for stage_name, stage_raw in stages.items():
        stage = _dict(stage_raw, f"stage {stage_name}")
        _integer(stage.get("peak_rss_bytes"), f"{stage_name}.peak_rss_bytes", minimum=1)

    if "initial_build_seconds" not in arm:
        raise ValueError("certification report must explicitly provide initial_build_seconds")
    initial_build_seconds = arm["initial_build_seconds"]
    if initial_build_seconds is not None:
        _finite(initial_build_seconds, "initial_build_seconds", positive=True)
    for field in (
        "write_seconds",
        "online_seal_seconds",
        "first_online_seal_seconds",
        "final_online_seal_seconds",
        "independent_recovery_seconds",
    ):
        _finite(arm.get(field), field, positive=True)
    _write_metrics(arm, case)
    return arm


def _paired_identity(report: dict[str, Any]) -> dict[str, Any]:
    workload = _dict(report.get("workload"), "workload")
    arm = _dict(report.get("arms"), "arms")["v14"]
    diagnostics = _dict(arm.get("sqlite_storage_diagnostics"), "V14 SQLite diagnostics")
    return {
        "source_head_hash": workload.get("source_head_hash"),
        "live_state_fingerprint": workload.get("live_state_fingerprint"),
        "head_sequence": workload.get("head_sequence"),
        "pairs": workload.get("pairs"),
        "durable_actions": workload.get("durable_actions"),
        "fills": workload.get("fills"),
        "scenario": workload.get("scenario"),
        "identifiers": workload.get("identifiers"),
        "order_identifiers": workload.get("order_identifiers"),
        "range_codec": report.get("range_codec"),
        "github_sha": report.get("github_sha"),
        "platform": report.get("platform"),
        "python": report.get("python"),
        "sqlite": report.get("sqlite"),
        "sqlite_dbstat_available": diagnostics.get("sqlite_dbstat_available"),
        "sqlite_compile_options": diagnostics.get("sqlite_compile_options"),
        "sqlite_dbstat_unavailable_reason": diagnostics.get("sqlite_dbstat_unavailable_reason"),
        "v8_source_file_family_bytes": report.get("v8_source_file_family_bytes"),
        "kway_locator_fanout": _dict(report.get("arms"), "arms")["v14"].get("kway_locator_fanout"),
    }


def compare_layout_reports(
    default_report: dict[str, Any],
    lab_report: dict[str, Any],
    *,
    repetition: int,
    layout_order: Sequence[str],
    benchmark_source_sha: str,
    request_id: str,
    workflow_commit_sha: str,
    case_id: str = "long-cancel",
) -> dict[str, Any]:
    """Validate and compare one V14 default/lab matched-input pair."""
    if repetition not in (1, 2):
        raise ValueError("repetition must be 1 or 2")
    if tuple(layout_order) not in (("default", LAB_LAYOUT), (LAB_LAYOUT, "default")):
        raise ValueError("layout order must contain default and lab exactly once")
    if not _SHA_RE.fullmatch(benchmark_source_sha):
        raise ValueError("benchmark_source_sha must be a full lowercase Git SHA")
    if not _SHA_RE.fullmatch(workflow_commit_sha):
        raise ValueError("workflow_commit_sha must be a full lowercase Git SHA")
    if not request_id or len(request_id) > 96 or not re.fullmatch(r"[A-Za-z0-9_-]+", request_id):
        raise ValueError("request_id is invalid")

    baseline_arm = _layout_arm(default_report, "default", case_id)
    lab_arm = _layout_arm(lab_report, LAB_LAYOUT, case_id)
    default_write_metrics = _write_metrics(baseline_arm, _case(case_id))
    lab_write_metrics = _write_metrics(lab_arm, _case(case_id))
    if (
        default_write_metrics["group_commit_latency_ms"]["samples"]
        != lab_write_metrics["group_commit_latency_ms"]["samples"]
    ):
        raise ValueError("paired layouts have different group-commit sample counts")
    if (
        default_report.get("github_sha") != workflow_commit_sha
        or lab_report.get("github_sha") != workflow_commit_sha
    ):
        raise ValueError("certification github_sha does not match the actual workflow commit")
    default_identity = _paired_identity(default_report)
    lab_identity = _paired_identity(lab_report)
    if default_identity != lab_identity:
        raise ValueError("V14 layout reports differ in workload, source, or runtime identity")
    if default_report.get("exact_raw_evidence_match") is not True:
        raise ValueError("default V14 raw evidence comparison failed")
    if lab_report.get("exact_semantic_evidence_match") is not True:
        raise ValueError("lab V14 semantic evidence comparison failed")

    default_bytes = int(baseline_arm["retained_file_family_bytes"])
    lab_bytes = int(lab_arm["retained_file_family_bytes"])
    default_initial_build = baseline_arm.get("initial_build_seconds")
    lab_initial_build = lab_arm.get("initial_build_seconds")
    if (default_initial_build is None) != (lab_initial_build is None):
        raise ValueError("paired layouts differ in initial-build timing availability")
    initial_build_delta = (
        None
        if default_initial_build is None or lab_initial_build is None
        else _finite(lab_initial_build, "lab initial build seconds")
        - _finite(default_initial_build, "default initial build seconds")
    )
    default_diag = _dict(baseline_arm["sqlite_storage_diagnostics"], "default diagnostics")
    lab_diag = _dict(lab_arm["sqlite_storage_diagnostics"], "lab diagnostics")
    default_objects_raw = default_diag["sqlite_object_page_bytes"]
    lab_objects_raw = lab_diag["sqlite_object_page_bytes"]
    if default_diag["sqlite_dbstat_available"] != lab_diag["sqlite_dbstat_available"]:
        raise ValueError("paired layouts differ in SQLite dbstat availability")
    if default_diag["sqlite_dbstat_available"]:
        default_objects = _dict(default_objects_raw, "default dbstat")
        lab_objects = _dict(lab_objects_raw, "lab dbstat")
        object_delta_values = {
            key: int(lab_objects.get(key, 0)) - int(default_objects.get(key, 0))
            for key in sorted(set(default_objects) | set(lab_objects))
        }
        object_deltas: dict[str, int] | None = object_delta_values
        object_delta_total: int | None = sum(object_delta_values.values())
    else:
        if default_objects_raw is not None or lab_objects_raw is not None:
            raise ValueError("unavailable SQLite dbstat cannot contain fabricated object bytes")
        object_deltas = None
        object_delta_total = None
    reduction = default_report["file_family_reduction_percent_vs_v8"]["v14"]
    lab_reduction = lab_report["file_family_reduction_percent_vs_v8"]["v14"]
    raw_hashes = {
        layout: hashlib.sha256(
            json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest()
        for layout, report in (("default", default_report), (LAB_LAYOUT, lab_report))
    }
    return {
        "case_id": case_id,
        "repetition": repetition,
        "layout_order": list(layout_order),
        "input_identity": default_identity,
        "benchmark_source_sha": benchmark_source_sha,
        "workflow_commit_sha": workflow_commit_sha,
        "request_id": request_id,
        "default": {
            "retained_file_family_bytes": default_bytes,
            "file_family": baseline_arm["file_family"],
            "sqlite_storage_diagnostics": default_diag,
            "file_family_reduction_percent_vs_v8": reduction,
            "meets_80pct_file_family_screen": float(reduction) >= 80.0,
            "initial_build_seconds": default_initial_build,
            "initial_build_timing_unavailable_reason": (
                "certify/build_hybrid_direct未提供build_seconds"
                if default_initial_build is None
                else None
            ),
            "write_seconds": baseline_arm["write_seconds"],
            **default_write_metrics,
            "online_seal_seconds": baseline_arm["online_seal_seconds"],
            "first_online_seal_seconds": baseline_arm["first_online_seal_seconds"],
            "final_online_seal_seconds": baseline_arm["final_online_seal_seconds"],
            "independent_recovery_seconds": baseline_arm["independent_recovery_seconds"],
            "peak_rss_bytes": default_report["max_stage_peak_rss_bytes"],
            "sampled_workspace_peak_bytes": default_report["sampled_workspace_peak_bytes"],
            "raw_evidence_match": baseline_arm["exact_raw_evidence_match"],
            "independent_state_match": baseline_arm["exact_independent_v8_state_match"],
            "source_bytes_unchanged": baseline_arm["source_bytes_unchanged"],
        },
        "lab": {
            "retained_file_family_bytes": lab_bytes,
            "file_family": lab_arm["file_family"],
            "sqlite_storage_diagnostics": lab_diag,
            "file_family_reduction_percent_vs_v8": lab_reduction,
            "meets_80pct_file_family_screen": float(lab_reduction) >= 80.0,
            "initial_build_seconds": lab_initial_build,
            "initial_build_timing_unavailable_reason": (
                "certify/build_hybrid_direct未提供build_seconds"
                if lab_initial_build is None
                else None
            ),
            "write_seconds": lab_arm["write_seconds"],
            **lab_write_metrics,
            "online_seal_seconds": lab_arm["online_seal_seconds"],
            "first_online_seal_seconds": lab_arm["first_online_seal_seconds"],
            "final_online_seal_seconds": lab_arm["final_online_seal_seconds"],
            "independent_recovery_seconds": lab_arm["independent_recovery_seconds"],
            "peak_rss_bytes": lab_report["max_stage_peak_rss_bytes"],
            "sampled_workspace_peak_bytes": lab_report["sampled_workspace_peak_bytes"],
            "semantic_evidence_match": lab_arm["exact_semantic_evidence_match"],
            "independent_state_match": lab_arm["exact_independent_v8_state_match"],
            "source_bytes_unchanged": lab_arm["source_bytes_unchanged"],
        },
        "delta_lab_minus_default": {
            "retained_file_family_bytes": lab_bytes - default_bytes,
            "retained_file_family_percent_vs_default": 100.0
            * (lab_bytes - default_bytes)
            / default_bytes,
            "file_family_reduction_percentage_points_vs_v8": lab_reduction - reduction,
            "sqlite_object_page_bytes": object_deltas,
            "sqlite_object_page_total_bytes": object_delta_total,
            "sqlite_dbstat_attribution_complete": default_diag["sqlite_dbstat_available"],
            "initial_build_seconds": initial_build_delta,
            "write_seconds": float(lab_arm["write_seconds"])
            - float(baseline_arm["write_seconds"]),
            "write_actions_per_second": (
                lab_write_metrics["write_actions_per_second"]
                - default_write_metrics["write_actions_per_second"]
            ),
            "write_actions_per_second_percent_vs_default": (
                100.0
                * (
                    lab_write_metrics["write_actions_per_second"]
                    - default_write_metrics["write_actions_per_second"]
                )
                / default_write_metrics["write_actions_per_second"]
            ),
            "write_trades_per_second": (
                lab_write_metrics["write_trades_per_second"]
                - default_write_metrics["write_trades_per_second"]
            ),
            "write_trades_per_second_percent_vs_default": (
                None
                if default_write_metrics["write_trades_per_second"] == 0
                else 100.0
                * (
                    lab_write_metrics["write_trades_per_second"]
                    - default_write_metrics["write_trades_per_second"]
                )
                / default_write_metrics["write_trades_per_second"]
            ),
            "group_commit_latency_ms": {
                **{
                    percentile: (
                        lab_write_metrics["group_commit_latency_ms"][percentile]
                        - default_write_metrics["group_commit_latency_ms"][percentile]
                    )
                    for percentile in ("p50", "p95", "p99")
                },
                "samples": default_write_metrics["group_commit_latency_ms"]["samples"],
            },
            "locator_segment_bytes_written": (
                lab_write_metrics["locator_segment_bytes_written"]
                - default_write_metrics["locator_segment_bytes_written"]
            ),
            "locator_segment_bytes_written_percent_vs_default": (
                None
                if default_write_metrics["locator_segment_bytes_written"] == 0
                else 100.0
                * (
                    lab_write_metrics["locator_segment_bytes_written"]
                    - default_write_metrics["locator_segment_bytes_written"]
                )
                / default_write_metrics["locator_segment_bytes_written"]
            ),
            "online_seal_seconds": float(lab_arm["online_seal_seconds"])
            - float(baseline_arm["online_seal_seconds"]),
            "first_online_seal_seconds": float(lab_arm["first_online_seal_seconds"])
            - float(baseline_arm["first_online_seal_seconds"]),
            "final_online_seal_seconds": float(lab_arm["final_online_seal_seconds"])
            - float(baseline_arm["final_online_seal_seconds"]),
            "independent_recovery_seconds": float(lab_arm["independent_recovery_seconds"])
            - float(baseline_arm["independent_recovery_seconds"]),
            "peak_rss_bytes": int(lab_report["max_stage_peak_rss_bytes"])
            - int(default_report["max_stage_peak_rss_bytes"]),
            "sampled_workspace_peak_bytes": int(lab_report["sampled_workspace_peak_bytes"])
            - int(default_report["sampled_workspace_peak_bytes"]),
        },
        "certifications": {
            "default": {
                "comparison_run_id": f"{request_id}-{case_id}-r{repetition}-default",
                "report_sha256": raw_hashes["default"],
                "report": default_report,
            },
            "lab": {
                "comparison_run_id": f"{request_id}-{case_id}-r{repetition}-lab",
                "report_sha256": raw_hashes[LAB_LAYOUT],
                "report": lab_report,
            },
        },
    }


def summarize_repetitions(
    comparisons: Sequence[dict[str, Any]],
    *,
    platform_name: str,
    benchmark_source_sha: str,
    request_id: str,
    workflow_commit_sha: str,
    case_id: str = "long-cancel",
) -> dict[str, Any]:
    case = _case(case_id)
    if len(comparisons) != 2 or {item.get("repetition") for item in comparisons} != {1, 2}:
        raise ValueError("exactly two unique paired repetitions are required")
    if any(item.get("case_id") != case_id for item in comparisons):
        raise ValueError("paired comparisons do not belong to the requested case")
    by_repeat = {int(item["repetition"]): item for item in comparisons}
    first, second = by_repeat[1], by_repeat[2]
    if first.get("layout_order") == second.get("layout_order"):
        raise ValueError("layout execution order must reverse across repetitions")
    identities = [item.get("input_identity") for item in (first, second)]
    if identities[0] != identities[1]:
        raise ValueError(
            "source fingerprint, head sequence, or input config changed across repetitions"
        )
    if any(item.get("benchmark_source_sha") != benchmark_source_sha for item in comparisons):
        raise ValueError("benchmark source SHA differs across repetitions")
    if any(item.get("workflow_commit_sha") != workflow_commit_sha for item in comparisons):
        raise ValueError("workflow commit SHA differs across repetitions")
    if any(
        item.get("input_identity", {}).get("github_sha") != workflow_commit_sha
        for item in comparisons
    ):
        raise ValueError("certification github_sha does not match the workflow commit")
    if any(item.get("request_id") != request_id for item in comparisons):
        raise ValueError("request ID differs across repetitions")
    if any(item.get("input_identity", {}).get("platform") != platform_name for item in comparisons):
        raise ValueError("platform summary does not match the certification reports")
    run_ids = [
        item["certifications"][layout]["comparison_run_id"]
        for item in comparisons
        for layout in ("default", "lab")
    ]
    report_hashes = [
        item["certifications"][layout]["report_sha256"]
        for item in comparisons
        for layout in ("default", "lab")
    ]
    if len(set(run_ids)) != 4 or len(set(report_hashes)) != 4:
        raise ValueError("each independent certification must have a unique ID and report hash")
    for comparison in comparisons:
        certifications = _dict(comparison.get("certifications"), "certifications")
        default_cert = _dict(certifications.get("default"), "default certification")
        lab_cert = _dict(certifications.get("lab"), "lab certification")
        if not isinstance(default_cert.get("report"), dict) or not isinstance(
            lab_cert.get("report"), dict
        ):
            raise ValueError("paired report is missing its embedded certification evidence")
        rebuilt = compare_layout_reports(
            default_cert["report"],
            lab_cert["report"],
            repetition=int(comparison["repetition"]),
            layout_order=comparison["layout_order"],
            benchmark_source_sha=benchmark_source_sha,
            request_id=request_id,
            workflow_commit_sha=workflow_commit_sha,
            case_id=case_id,
        )
        if json.dumps(
            rebuilt, sort_keys=True, separators=(",", ":"), allow_nan=False
        ) != json.dumps(
            comparison,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ):
            raise ValueError(
                "paired comparison projection differs from its raw certification evidence"
            )
        for layout in ("default", "lab"):
            certification = comparison["certifications"][layout]
            raw_report = certification["report"]
            digest = hashlib.sha256(
                json.dumps(
                    raw_report, sort_keys=True, separators=(",", ":"), allow_nan=False
                ).encode()
            ).hexdigest()
            if digest != certification.get("report_sha256"):
                raise ValueError("certification report hash does not match embedded report")
            if raw_report.get("github_sha") != workflow_commit_sha:
                raise ValueError("certification report SHA does not match the workflow commit")
    return {
        "schema": SCHEMA,
        "platform": platform_name,
        "benchmark_source_sha": benchmark_source_sha,
        "workflow_commit_sha": workflow_commit_sha,
        "case_id": case_id,
        "request_id": request_id,
        "workload": {
            "pairs": case["pairs"],
            "durable_actions": case["durable_actions"],
            "fills": case["fills"],
            "scenario": case["workload"],
            "identifiers": case["identifiers"],
            "range_codec": case["range_codec"],
        },
        "repeat_count": 2,
        "comparisons": [first, second],
    }


def aggregate_platform_reports(
    reports: Sequence[dict[str, Any]], *, full_screen: bool = False,
    platforms: Sequence[str] = ("linux", "windows"),
) -> dict[str, Any]:
    selected_cases = FULL_SCREEN_CASES if full_screen else FOCUSED_CASES
    selected_ids = {str(case["case_id"]) for case in selected_cases}
    selected_platforms = tuple(platforms)
    if (
        not selected_platforms
        or len(set(selected_platforms)) != len(selected_platforms)
        or any(item not in ("linux", "windows") for item in selected_platforms)
    ):
        raise ValueError("platforms must be a non-empty unique subset of Linux and Windows")
    expected_keys = {
        (case["case_id"], platform_key)
        for case in selected_cases
        for platform_key in selected_platforms
    }
    if len(reports) != len(expected_keys):
        expected_count = len(expected_keys)
        raise ValueError(
            f"expected exactly {expected_count} platform/case reports, found {len(reports)}"
        )
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    request_id: str | None = None
    benchmark_source_sha: str | None = None
    workflow_commit_sha: str | None = None
    for report in reports:
        if report.get("schema") != SCHEMA:
            raise ValueError("unsupported paired report schema")
        case_id = str(report.get("case_id", ""))
        case = _case(case_id)
        try:
            validated = summarize_repetitions(
                report.get("comparisons", []),
                platform_name=str(report.get("platform", "")),
                benchmark_source_sha=str(report.get("benchmark_source_sha", "")),
                request_id=str(report.get("request_id", "")),
                workflow_commit_sha=str(report.get("workflow_commit_sha", "")),
                case_id=case_id,
            )
        except (TypeError, KeyError) as exc:
            raise ValueError("platform report is missing paired repetition evidence") from exc
        if validated != report:
            raise ValueError("platform report summary does not match its repeated comparisons")
        for field_name, current in (
            ("request_id", request_id),
            ("benchmark_source_sha", benchmark_source_sha),
            ("workflow_commit_sha", workflow_commit_sha),
        ):
            value = str(report.get(field_name, ""))
            if current is not None and current != value:
                raise ValueError(f"platform reports differ in {field_name}")
            if field_name == "request_id":
                request_id = value
            elif field_name == "benchmark_source_sha":
                benchmark_source_sha = value
            else:
                workflow_commit_sha = value
        platform_name = str(report.get("platform", ""))
        normalized = platform_name.casefold()
        platform_key = (
            "windows" if "windows" in normalized else "linux" if "linux" in normalized else ""
        )
        if not platform_key:
            raise ValueError("reports must identify a Linux or Windows platform")
        if platform_key not in selected_platforms:
            raise ValueError(f"unexpected {platform_key} report for selected platforms")
        case_reports = grouped.setdefault(case_id, {})
        if platform_key in case_reports:
            raise ValueError(f"duplicate {platform_key} report for {case_id}")
        expected_workload = {
            "pairs": case["pairs"],
            "durable_actions": case["durable_actions"],
            "fills": case["fills"],
            "scenario": case["workload"],
            "identifiers": case["identifiers"],
            "range_codec": case["range_codec"],
        }
        if report.get("workload") != expected_workload:
            raise ValueError(f"platform report workload differs from case {case_id}")
        case_reports[platform_key] = report

    actual_keys = {
        (case_id, platform_key)
        for case_id, case_reports in grouped.items()
        for platform_key in case_reports
    }
    if actual_keys != expected_keys or set(grouped) != selected_ids:
        raise ValueError(
            "every requested case requires exactly one report for each selected platform"
        )

    case_summaries: list[dict[str, Any]] = []
    for case in selected_cases:
        case_id = str(case["case_id"])
        selected_reports = [grouped[case_id][key] for key in selected_platforms]
        if len(selected_reports) > 1:
            for index in range(2):
                reference = selected_reports[0]["comparisons"][index]
                for other_report in selected_reports[1:]:
                    other = other_report["comparisons"][index]
                    if reference.get("repetition") != other.get("repetition"):
                        raise ValueError(f"platform repetition mismatch for {case_id}")
                    left_identity = dict(reference["input_identity"])
                    right_identity = dict(other["input_identity"])
                    for runtime_field in (
                        "platform", "python", "sqlite", "sqlite_dbstat_available",
                        "sqlite_compile_options", "sqlite_dbstat_unavailable_reason",
                    ):
                        left_identity.pop(runtime_field, None)
                        right_identity.pop(runtime_field, None)
                    if left_identity != right_identity:
                        raise ValueError(
                            "cross-platform source fingerprint or input config differs "
                            f"for {case_id}"
                        )
        case_summaries.append(
            {
                "case_id": case_id,
                "workload": dict(case),
                "platforms": selected_reports,
                "repeat_count_per_platform": 2,
                "sample_count": 2 * len(selected_platforms),
            }
        )
    summary = {
        "schema": FULL_SCREEN_SUMMARY_SCHEMA if full_screen else SUMMARY_SCHEMA,
        "benchmark_source_sha": benchmark_source_sha,
        "workflow_commit_sha": workflow_commit_sha,
        "request_id": request_id,
        "platforms": list(selected_platforms),
        "case_count": len(selected_cases),
        "cases": case_summaries,
        "sample_count": 2 * len(selected_platforms) * len(selected_cases),
    }
    if full_screen:
        # One group is a workload × ID × codec × platform combination. Decide
        # the 80% screen from the median of its two independent repetitions.
        group_results: dict[tuple[str, str], dict[str, Any]] = {}
        screen_by_group: list[dict[str, Any]] = []
        for case_summary in case_summaries:
            for platform_report in case_summary["platforms"]:
                case_id = str(case_summary["case_id"])
                platform_name = str(platform_report["platform"])
                medians = {
                    layout: statistics.median(
                        float(comparison[layout]["file_family_reduction_percent_vs_v8"])
                        for comparison in platform_report["comparisons"]
                    )
                    for layout in ("default", "lab")
                }
                group_results[(case_id, platform_name)] = {
                    layout: reduction >= 80.0 for layout, reduction in medians.items()
                }
                screen_by_group.append(
                    {
                        "case_id": case_id,
                        "platform": platform_name,
                        "default_median_reduction_percent": medians["default"],
                        "lab_median_reduction_percent": medians["lab"],
                        "default_clears_80pct": group_results[(case_id, platform_name)][
                            "default"
                        ],
                        "lab_clears_80pct": group_results[(case_id, platform_name)]["lab"],
                    }
                )
        platform_group_count = len(group_results)
        paired_count = sum(
            len(platform_report["comparisons"])
            for case_summary in case_summaries
            for platform_report in case_summary["platforms"]
        )
        expected_paired_count = platform_group_count * FULL_SCREEN_REPEATS
        expected_raw_count = platform_group_count * FULL_SCREEN_REPEATS * len(LAYOUTS)
        raw_count = sum(
            len(platform_report["comparisons"]) * len(LAYOUTS)
            for case_summary in case_summaries
            for platform_report in case_summary["platforms"]
        )
        summary.update(
            {
                "platform_group_count": platform_group_count,
                "expected_platform_group_count": len(selected_cases) * len(selected_platforms),
                "repeat_count_per_platform_group": FULL_SCREEN_REPEATS,
                "paired_comparison_count": paired_count,
                "expected_paired_comparison_count": expected_paired_count,
                "raw_certification_count": raw_count,
                "expected_raw_certification_count": expected_raw_count,
                "default_80pct_platform_groups": sum(
                    result["default"] for result in group_results.values()
                ),
                "lab_80pct_platform_groups": sum(
                    result["lab"] for result in group_results.values()
                ),
                "layout_screen_by_group": screen_by_group,
            }
        )
        expected_group_count = len(selected_cases) * len(selected_platforms)
        if (
            platform_group_count != expected_group_count
            or paired_count != expected_paired_count
            or raw_count != expected_raw_count
        ):
            raise ValueError(
                "full-screen summary must contain exactly "
                f"{expected_group_count} selected platform groups"
            )
    return summary


def run_comparison(
    root: Path,
    *,
    first_layout_order: str,
    benchmark_source_sha: str,
    request_id: str,
    case_id: str = "long-cancel",
    run_mode: str = "focused-cases",
) -> dict[str, Any]:
    case = _case(case_id)
    if run_mode not in ("focused-cases", "full-screen"):
        raise ValueError("run_mode must be focused-cases or full-screen")
    if run_mode == "focused-cases" and case_id not in FOCUSED_CASE_BY_ID:
        raise ValueError("focused request selected a case outside the fixed focused matrix")
    if run_mode == "full-screen" and case_id not in FULL_SCREEN_CASE_BY_ID:
        raise ValueError("full-screen request selected a case outside the fixed full matrix")
    if first_layout_order not in ("default-first", "lab-first"):
        raise ValueError("first_layout_order must be default-first or lab-first")
    if not _SHA_RE.fullmatch(benchmark_source_sha):
        raise ValueError("benchmark_source_sha must be a full lowercase Git SHA")
    workflow_commit_sha = os.environ.get("GITHUB_SHA")
    if not workflow_commit_sha or not _SHA_RE.fullmatch(workflow_commit_sha):
        raise ValueError("GITHUB_SHA must identify the focused workflow commit")
    try:
        checkout_sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        parent_sha = subprocess.check_output(
            ["git", "rev-parse", f"{workflow_commit_sha}^"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except subprocess.CalledProcessError as exc:
        raise ValueError("cannot verify the V14 layout workflow commit ancestry") from exc
    if checkout_sha != workflow_commit_sha or parent_sha != benchmark_source_sha:
        raise ValueError(
            "benchmark source SHA must be the workflow commit parent and checkout base"
        )
    try:
        changed = subprocess.check_output(
            ["git", "diff", "--name-only", benchmark_source_sha, workflow_commit_sha],
            text=True,
            stderr=subprocess.DEVNULL,
        ).splitlines()
    except subprocess.CalledProcessError as exc:
        raise ValueError("cannot inspect files changed by the V14 layout request commit") from exc
    expected_marker = (
        FOCUSED_MARKER_PATH if run_mode == "focused-cases" else FULL_SCREEN_MARKER_PATH
    )
    if changed != [expected_marker]:
        if run_mode == "focused-cases":
            raise ValueError(
                "focused request commit contains changes outside its v2 cases marker"
            )
        raise ValueError("V14 layout request commit must change only its selected marker")
    dirty = subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        text=True,
        stderr=subprocess.DEVNULL,
    )
    if dirty:
        raise ValueError("tracked worktree must be clean before benchmark execution")
    if root.exists():
        raise FileExistsError("comparison output directory already exists")
    root.mkdir(parents=True)
    comparisons: list[dict[str, Any]] = []
    first_order = (
        ("default", LAB_LAYOUT)
        if first_layout_order == "default-first"
        else (LAB_LAYOUT, "default")
    )
    for repetition in (1, 2):
        order = first_order if repetition == 1 else tuple(reversed(first_order))
        reports: dict[str, dict[str, Any]] = {}
        for layout in order:
            run_root = root / f"repeat-{repetition}-{layout}"
            report = certify(
                run_root,
                pairs=case["pairs"],
                identifiers=case["identifiers"],
                range_codec=case["range_codec"],
                workload=case["workload"],
                arm_names=("v14",),
                checkpoint_layout=layout,
                finalist_pair=False,
            )
            reports[layout] = report
            shutil.rmtree(run_root)
        comparisons.append(
            compare_layout_reports(
                reports["default"],
                reports[LAB_LAYOUT],
                repetition=repetition,
                layout_order=order,
                benchmark_source_sha=benchmark_source_sha,
                request_id=request_id,
                workflow_commit_sha=workflow_commit_sha,
                case_id=case_id,
            )
        )
    result = summarize_repetitions(
        comparisons,
        platform_name=platform.platform(),
        benchmark_source_sha=benchmark_source_sha,
        request_id=request_id,
        workflow_commit_sha=workflow_commit_sha,
        case_id=case_id,
    )
    output = root / "v14-checkpoint-layout-pair.json"
    output.write_text(
        json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument(
        "--first-layout-order", choices=("default-first", "lab-first"), required=True
    )
    parser.add_argument("--benchmark-source-sha", required=True)
    parser.add_argument("--request-id", required=True)
    parser.add_argument("--case-id", choices=tuple(CASE_BY_ID))
    parser.add_argument(
        "--run-mode", choices=("focused-cases", "full-screen"), default="focused-cases",
    )
    parser.add_argument("--full-screen", action="store_true")
    parser.add_argument("--input", type=Path, help="directory of platform JSON summaries")
    parser.add_argument(
        "--platforms", nargs="+", choices=("linux", "windows"),
        default=("linux", "windows"),
        help="platform reports required by this aggregate (default: both)",
    )
    parser.add_argument("--output", type=Path, help="aggregate JSON output path")
    args = parser.parse_args(argv)
    if args.input is not None:
        paths = sorted(args.input.rglob("v14-checkpoint-layout-pair.json"))
        reports = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
        summary = aggregate_platform_reports(
            reports, full_screen=args.full_screen, platforms=args.platforms,
        )
        if (
            summary["benchmark_source_sha"] != args.benchmark_source_sha
            or summary["request_id"] != args.request_id
            or summary["workflow_commit_sha"] != os.environ.get("GITHUB_SHA")
        ):
            raise ValueError("aggregate does not match the requested source SHA and request ID")
        output = args.output or (args.workdir / "v14-checkpoint-layout-pair-summary.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(summary, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
        )
        print(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False))
        return
    result = run_comparison(
        args.workdir,
        first_layout_order=args.first_layout_order,
        benchmark_source_sha=args.benchmark_source_sha,
        request_id=args.request_id,
        case_id=args.case_id or "",
        run_mode=args.run_mode,
    )
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
