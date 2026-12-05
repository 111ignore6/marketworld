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
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.benchmarks.online_storage_certification import certify

SCHEMA = "marketworld-v14-checkpoint-layout-pair-v1"
LAYOUTS = ("default", "lab-reservation-history-v1")
LAB_LAYOUT = LAYOUTS[1]
TARGET_PAIRS = 100_000
TARGET_WORKLOAD = "resting"
TARGET_IDENTIFIERS = "long"
TARGET_CODEC = "zstd-5"
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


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


def _dict(value: object, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object")
    return value


def _layout_arm(report: dict[str, Any], layout: str) -> dict[str, Any]:
    if report.get("selected_arms") != ["v14"]:
        raise ValueError("each layout report must select exactly V14")
    if report.get("checkpoint_layouts") != {"v14": layout}:
        raise ValueError("V14 checkpoint layout does not match the requested arm")
    workload = _dict(report.get("workload"), "workload")
    expected = {
        "pairs": TARGET_PAIRS,
        "durable_actions": TARGET_PAIRS,
        "fills": 0,
        "scenario": TARGET_WORKLOAD,
        "identifiers": TARGET_IDENTIFIERS,
        "order_identifiers": "sha256-128bit-hex",
    }
    if any(workload.get(key) != value for key, value in expected.items()):
        raise ValueError("report workload differs from the fixed 100k long-ID resting request")
    if report.get("range_codec") != TARGET_CODEC:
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

    baseline_arm = _layout_arm(default_report, "default")
    lab_arm = _layout_arm(lab_report, LAB_LAYOUT)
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
                "comparison_run_id": f"{request_id}-r{repetition}-default",
                "report_sha256": raw_hashes["default"],
                "report": default_report,
            },
            "lab": {
                "comparison_run_id": f"{request_id}-r{repetition}-lab",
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
) -> dict[str, Any]:
    if len(comparisons) != 2 or {item.get("repetition") for item in comparisons} != {1, 2}:
        raise ValueError("exactly two unique paired repetitions are required")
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
        "request_id": request_id,
        "workload": {
            "pairs": TARGET_PAIRS,
            "durable_actions": TARGET_PAIRS,
            "fills": 0,
            "scenario": TARGET_WORKLOAD,
            "identifiers": TARGET_IDENTIFIERS,
            "range_codec": TARGET_CODEC,
        },
        "repeat_count": 2,
        "comparisons": [first, second],
    }


def aggregate_platform_reports(reports: Sequence[dict[str, Any]]) -> dict[str, Any]:
    if len(reports) != 2:
        raise ValueError("both Linux and Windows paired reports are required")
    by_platform: dict[str, dict[str, Any]] = {}
    for report in reports:
        if report.get("schema") != SCHEMA:
            raise ValueError("unsupported paired report schema")
        try:
            validated = summarize_repetitions(
                report.get("comparisons", []),
                platform_name=str(report.get("platform", "")),
                benchmark_source_sha=str(report.get("benchmark_source_sha", "")),
                request_id=str(report.get("request_id", "")),
                workflow_commit_sha=str(report.get("workflow_commit_sha", "")),
            )
        except (TypeError, KeyError) as exc:
            raise ValueError("platform report is missing paired repetition evidence") from exc
        if validated != report:
            raise ValueError("platform report summary does not match its repeated comparisons")
        platform_name = str(report.get("platform", ""))
        normalized = platform_name.casefold()
        key = "windows" if "windows" in normalized else "linux" if "linux" in normalized else ""
        if not key or key in by_platform:
            raise ValueError("reports must contain one Linux and one Windows result")
        by_platform[key] = report
    if set(by_platform) != {"linux", "windows"}:
        raise ValueError("reports must contain both Linux and Windows")
    linux, windows = by_platform["linux"], by_platform["windows"]
    for field in (
        "benchmark_source_sha",
        "workflow_commit_sha",
        "request_id",
        "workload",
        "repeat_count",
    ):
        if linux.get(field) != windows.get(field):
            raise ValueError(f"platform reports differ in {field}")
    for index in range(2):
        left = linux["comparisons"][index]
        right = windows["comparisons"][index]
        left_identity = dict(left["input_identity"])
        right_identity = dict(right["input_identity"])
        for runtime_field in (
            "platform",
            "python",
            "sqlite",
            "sqlite_dbstat_available",
            "sqlite_compile_options",
            "sqlite_dbstat_unavailable_reason",
        ):
            left_identity.pop(runtime_field, None)
            right_identity.pop(runtime_field, None)
        if left_identity != right_identity:
            raise ValueError("cross-platform report source fingerprint or input config differs")
        for platform_report in (linux, windows):
            comparison = platform_report["comparisons"][index]
            if comparison.get("workflow_commit_sha") != platform_report["workflow_commit_sha"]:
                raise ValueError(
                    "certification report workflow SHA does not match its platform summary"
                )
            for layout in ("default", "lab"):
                certification = comparison["certifications"][layout]
                raw = certification["report"]
                digest = hashlib.sha256(
                    json.dumps(raw, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
                ).hexdigest()
                if digest != certification.get("report_sha256"):
                    raise ValueError("certification report hash does not match embedded evidence")
                if raw.get("github_sha") != platform_report["workflow_commit_sha"]:
                    raise ValueError(
                        "embedded certification SHA does not match the workflow commit"
                    )
    return {
        "schema": "marketworld-v14-checkpoint-layout-pair-summary-v1",
        "benchmark_source_sha": linux["benchmark_source_sha"],
        "workflow_commit_sha": linux["workflow_commit_sha"],
        "request_id": linux["request_id"],
        "platforms": [linux, windows],
        "repeat_count_per_platform": 2,
        "sample_count": 4,
    }


def run_comparison(
    root: Path,
    *,
    first_layout_order: str,
    benchmark_source_sha: str,
    request_id: str,
) -> dict[str, Any]:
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
        raise ValueError("cannot verify the focused workflow commit ancestry") from exc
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
        raise ValueError("cannot inspect files changed by the focused request commit") from exc
    if changed != [".github/benchmark-requests/v14-checkpoint-layout-pair.json"]:
        raise ValueError("focused request commit contains changes outside its dedicated marker")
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
                pairs=TARGET_PAIRS,
                identifiers=TARGET_IDENTIFIERS,
                range_codec=TARGET_CODEC,
                workload=TARGET_WORKLOAD,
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
            )
        )
    result = summarize_repetitions(
        comparisons,
        platform_name=platform.platform(),
        benchmark_source_sha=benchmark_source_sha,
        request_id=request_id,
        workflow_commit_sha=workflow_commit_sha,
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
    parser.add_argument("--input", type=Path, help="directory of Linux/Windows JSON summaries")
    parser.add_argument("--output", type=Path, help="aggregate JSON output path")
    args = parser.parse_args(argv)
    if args.input is not None:
        paths = sorted(args.input.rglob("v14-checkpoint-layout-pair.json"))
        reports = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
        summary = aggregate_platform_reports(reports)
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
    )
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
