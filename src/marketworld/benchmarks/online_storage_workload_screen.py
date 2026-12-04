"""Validate and summarize the cross-platform online storage workload screen."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from statistics import median
from typing import Any

WORKLOADS = ("matched", "resting", "cancel", "multi", "mixed")
IDENTIFIERS = ("short", "long")
PLATFORMS = ("Linux", "Windows")
CODECS = ("zstd-5", "zstd-19")
ARMS = ("v14", "v16")
REPETITIONS = (1, 2)
EXPECTED_REPORTS = (
    len(WORKLOADS) * len(IDENTIFIERS) * len(PLATFORMS)
    * len(CODECS) * len(REPETITIONS)
)


def _object(value: Any, location: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{location} must be an object")
    return value


def _required_number(
    value: dict[str, Any], key: str, location: str, *, integer: bool = False,
) -> int | float:
    if key not in value:
        raise ValueError(f"{location} is missing required field {key!r}")
    result = value[key]
    if isinstance(result, bool):
        raise ValueError(f"{location}.{key} must be a numeric measurement")
    if isinstance(result, int):
        number: int | float = result
    elif isinstance(result, float):
        number = result
    else:
        raise ValueError(f"{location}.{key} must be a numeric measurement")
    if integer and not isinstance(number, int):
        raise ValueError(f"{location}.{key} must be a numeric measurement")
    if number < 0:
        raise ValueError(f"{location}.{key} must not be negative")
    return number


def _platform(report: dict[str, Any]) -> str:
    value = report.get("platform")
    if not isinstance(value, str):
        raise ValueError("report.platform must be a string")
    prefix = value.split("-", maxsplit=1)[0]
    if prefix not in PLATFORMS:
        raise ValueError(f"unsupported report platform: {value}")
    return prefix


def _validate_report(report: dict[str, Any]) -> tuple[str, str, str, str, int]:
    location = "report"
    workload = _object(report.get("workload"), f"{location}.workload")
    scenario = workload.get("scenario")
    identifiers = workload.get("identifiers")
    codec = report.get("range_codec")
    if scenario not in WORKLOADS:
        raise ValueError(f"unsupported workload scenario: {scenario!r}")
    if identifiers not in IDENTIFIERS:
        raise ValueError(f"unsupported identifier profile: {identifiers!r}")
    if codec not in CODECS:
        raise ValueError(f"unsupported range codec: {codec!r}")
    platform = _platform(report)

    durable_actions = _required_number(
        workload, "durable_actions", "report.workload", integer=True,
    )
    if durable_actions < 100_000:
        raise ValueError("workload screen reports must contain at least 100k actions")

    screen = _object(report.get("screen"), "report.screen")
    repetition = _required_number(screen, "repetition", "report.screen", integer=True)
    if repetition not in REPETITIONS:
        raise ValueError(f"unsupported repetition: {repetition}")
    expected_order = ["zstd-5", "zstd-19"] if repetition == 1 else ["zstd-19", "zstd-5"]
    if screen.get("codec_order") != expected_order:
        raise ValueError(f"{scenario}/{identifiers}/{repetition} is not alternating")
    expected_arm_order = list(ARMS) if repetition == 1 else list(reversed(ARMS))
    if screen.get("selected_arms") != list(ARMS):
        raise ValueError("workload screen must compare V14 and V16")
    if screen.get("arm_order") != expected_arm_order:
        raise ValueError(f"{scenario}/{identifiers}/{repetition} arm order is not alternating")

    checkpoint_layouts = report.get("checkpoint_layouts")
    if checkpoint_layouts is not None:
        layouts = _object(checkpoint_layouts, "report.checkpoint_layouts")
        if set(layouts) != set(ARMS) or any(
            not isinstance(layout, str) for layout in layouts.values()
        ):
            raise ValueError("report.checkpoint_layouts must name both finalist layouts")
        if any(layout != "default" for layout in layouts.values()):
            raise ValueError("full workload screen requires default checkpoint layouts")

    # This is the published schema from online_storage_certification.py. Keep it
    # required: a missing platform measurement must fail instead of being faked.
    rss = _required_number(
        report, "max_stage_peak_rss_bytes", "report", integer=True,
    )
    if rss == 0:
        raise ValueError("report.max_stage_peak_rss_bytes must be positive")
    _required_number(
        report, "sampled_workspace_peak_bytes", "report", integer=True,
    )

    arms = _object(report.get("arms"), "report.arms")
    if set(arms) != set(ARMS):
        raise ValueError("workload screen must compare exactly V14 and V16")
    for arm_name in ARMS:
        arm = _object(arms.get(arm_name), f"report.arms.{arm_name}")
        if arm.get("range_codec") != codec:
            raise ValueError(f"report and {arm_name.upper()} range codec differ")
        if arm_name == "v14" and arm.get("kway_locator_fanout") != 8:
            raise ValueError("workload screen must use V14 locator fanout 8")
        if arm_name == "v16" and arm.get("single_run_row_locator") is not True:
            raise ValueError("workload screen must use the V16 runless-row layout")
        for field in ("exact_independent_v8_state_match", "source_bytes_unchanged"):
            if arm.get(field) is not True:
                raise ValueError(f"{arm_name.upper()} report failed {field}")
        _required_number(
            _object(report.get("file_family_reduction_percent_vs_v8"),
                    "report.file_family_reduction_percent_vs_v8"),
            arm_name,
            "report.file_family_reduction_percent_vs_v8",
        )
    if report.get("exact_raw_evidence_match") is not True:
        raise ValueError("report failed exact raw evidence comparison")
    if report.get("source_bytes_unchanged") is not True:
        raise ValueError("report failed source immutability check")

    return platform, scenario, identifiers, codec, int(repetition)


def summarize_reports(
    reports: list[dict[str, Any]], *, run_id: str | None = None,
    server_url: str | None = None, repository: str | None = None,
) -> dict[str, Any]:
    """Validate all 80 samples and compare both finalists without filling gaps."""
    if len(reports) != EXPECTED_REPORTS:
        raise ValueError(
            f"expected {EXPECTED_REPORTS} platform/workload reports, found {len(reports)}"
        )

    grouped: dict[tuple[str, str, str, str, int], dict[str, Any]] = {}
    for index, raw_report in enumerate(reports):
        report = _object(raw_report, f"reports[{index}]")
        key = _validate_report(report)
        if key in grouped:
            raise ValueError(f"duplicate workload sample: {key}")
        grouped[key] = report
    if len(grouped) != EXPECTED_REPORTS:
        raise ValueError("one or more platform/workload/repetition samples are missing")
    commits = {report.get("github_sha") for report in reports}
    if len(commits) != 1 or not isinstance(next(iter(commits)), str):
        raise ValueError("reports must all identify one GitHub commit")

    # Every workload/ID pair must represent the identical action stream on all
    # platforms, codecs and repetitions.
    source_fields = (
        "durable_actions", "fills", "pairs", "scenario", "identifiers",
        "order_identifiers", "source_head_hash", "live_state_fingerprint",
        "head_sequence",
    )
    for workload_name in WORKLOADS:
        for identifier_name in IDENTIFIERS:
            cell = [
                report for (platform, scenario, identifiers, _codec, _repeat), report
                in grouped.items()
                if scenario == workload_name and identifiers == identifier_name
            ]
            if len(cell) != len(PLATFORMS) * len(CODECS) * len(REPETITIONS):
                raise ValueError(f"{workload_name}/{identifier_name} is incomplete")
            baseline = _object(cell[0].get("workload"), "report.workload")
            for report in cell[1:]:
                workload = _object(report.get("workload"), "report.workload")
                if any(workload.get(field) != baseline.get(field) for field in source_fields):
                    raise ValueError(
                        f"{workload_name}/{identifier_name} source evidence differs"
                    )

    workflow_url = None
    if run_id and server_url and repository:
        workflow_url = f"{server_url}/{repository}/actions/runs/{run_id}"
    summary: dict[str, Any] = {
        "schema": "marketworld-online-workload-screen-v3",
        "code_commit": reports[0].get("github_sha"),
        "workflow_run_id": run_id,
        "workflow_run_url": workflow_url,
        "sample_count": len(reports),
        "sample_protocol": (
            "100k durable actions per cell; V14 fanout 8 and V16 runless rows; "
            "two codec and candidate orders in reversed sequence; SQLite DELETE/FULL; "
            "complete independent recovery"
        ),
        "measurement_semantics": (
            "actions/s and trades/s cover online writes; group-commit P50/P95/P99 "
            "are nearest-rank milliseconds. RSS is the report's maximum stage peak "
            "process RSS; workspace is a 100 ms sampled logical file-size lower bound."
        ),
        "reports": [],
    }

    for workload_name in WORKLOADS:
        for identifier_name in IDENTIFIERS:
            for platform_name in PLATFORMS:
                for codec in CODECS:
                    samples = [
                        grouped[(platform_name, workload_name, identifier_name, codec, repeat)]
                        for repeat in REPETITIONS
                    ]
                    arm_samples: dict[str, list[dict[str, Any]]] = {
                        arm_name: [] for arm_name in ARMS
                    }
                    detailed_stages: list[dict[str, Any]] = []
                    for sample in samples:
                        sample_arms = _object(sample.get("arms"), "report.arms")
                        for arm_name in ARMS:
                            arm_samples[arm_name].append(
                                _object(sample_arms.get(arm_name),
                                        f"report.arms.{arm_name}")
                            )
                    peak_rss = [
                        int(_required_number(
                            sample, "max_stage_peak_rss_bytes", "report", integer=True,
                        ))
                        for sample in samples
                    ]
                    workspace = [
                        int(_required_number(
                            sample, "sampled_workspace_peak_bytes", "report", integer=True,
                        ))
                        for sample in samples
                    ]
                    for sample, rss_value, workspace_value in zip(
                        samples, peak_rss, workspace, strict=True,
                    ):
                        raw_stages = _object(sample.get("stages"), "report.stages")
                        stage_details: dict[str, Any] = {}
                        for stage_name in (
                            "generate-v8", "online-v14", "verify-v14",
                            "online-v16", "verify-v16",
                        ):
                            stage = _object(
                                raw_stages.get(stage_name),
                                f"report.stages.{stage_name}",
                            )
                            stage_details[stage_name] = {
                                "worker_seconds": stage.get("worker_seconds"),
                                "subprocess_wall_seconds": stage.get(
                                    "subprocess_wall_seconds"
                                ),
                                "peak_rss_bytes": stage.get("peak_rss_bytes"),
                                "sampled_workspace_peak_bytes": stage.get(
                                    "sampled_workspace_peak_bytes"
                                ),
                                "profile_stages": _object(
                                    stage.get("profile_stages"),
                                    f"report.stages.{stage_name}.profile_stages",
                                ),
                            }
                        detailed_stages.append({
                            "repeat": sample["screen"]["repetition"],
                            "max_stage_peak_rss_bytes": rss_value,
                            "sampled_workspace_peak_bytes": workspace_value,
                            "v8_sqlite_storage_diagnostics": sample.get(
                                "v8_sqlite_storage_diagnostics"
                            ),
                            "stages": stage_details,
                        })
                    candidate_summaries: dict[str, Any] = {}
                    for arm_name, arms in arm_samples.items():
                        reductions = [
                            float(_required_number(
                                _object(
                                    sample.get("file_family_reduction_percent_vs_v8"),
                                    "report.file_family_reduction_percent_vs_v8",
                                ),
                                arm_name,
                                "report.file_family_reduction_percent_vs_v8",
                            ))
                            for sample in samples
                        ]
                        online_stages = [
                            _object(
                                _object(sample.get("stages"), "report.stages").get(
                                    f"online-{arm_name}"
                                ),
                                f"report.stages.online-{arm_name}",
                            )
                            for sample in samples
                        ]
                        commit_latency: dict[str, float] = {}
                        for percentile in ("p50", "p95", "p99"):
                            latencies = [
                                _object(
                                    arm.get("group_commit_latency_ms"),
                                    f"report.arms.{arm_name}.group_commit_latency_ms",
                                )
                                for arm in arms
                            ]
                            commit_latency[percentile] = median(
                                float(_required_number(
                                    latency, percentile,
                                    f"report.arms.{arm_name}.group_commit_latency_ms",
                                ))
                                for latency in latencies
                            )
                        candidate_samples: list[dict[str, Any]] = []
                        for sample, arm, reduction, stage in zip(
                            samples, arms, reductions, online_stages, strict=True,
                        ):
                            candidate_samples.append({
                                "repeat": sample["screen"]["repetition"],
                                "actions_per_second": arm["write_actions_per_second"],
                                "trades_per_second": arm["write_trades_per_second"],
                                "group_commit_latency_ms": arm[
                                    "group_commit_latency_ms"
                                ],
                                "write_seconds": arm["write_seconds"],
                                "seal_seconds": arm["online_seal_seconds"],
                                "recovery_seconds": arm[
                                    "independent_recovery_seconds"
                                ],
                                "file_family_bytes": arm[
                                    "retained_file_family_bytes"
                                ],
                                "file_family_reduction_percent_vs_v8": reduction,
                                "cumulative_locator_bytes_encoded": arm[
                                    "locator_segment_bytes_written"
                                ],
                                "online_stage_peak_rss_bytes": stage[
                                    "peak_rss_bytes"
                                ],
                                "online_stage_workspace_bytes": stage[
                                    "sampled_workspace_peak_bytes"
                                ],
                                "sqlite_storage_diagnostics": arm.get(
                                    "sqlite_storage_diagnostics"
                                ),
                            })
                        candidate_summaries[arm_name] = {
                            "median_actions_per_second": median(
                                float(arm["write_actions_per_second"]) for arm in arms
                            ),
                            "median_trades_per_second": median(
                                float(arm["write_trades_per_second"]) for arm in arms
                            ),
                            "median_write_seconds": median(
                                float(arm["write_seconds"]) for arm in arms
                            ),
                            "median_seal_seconds": median(
                                float(arm["online_seal_seconds"]) for arm in arms
                            ),
                            "median_independent_recovery_seconds": median(
                                float(arm["independent_recovery_seconds"]) for arm in arms
                            ),
                            "median_file_family_bytes": median(
                                int(arm["retained_file_family_bytes"]) for arm in arms
                            ),
                            "median_file_family_reduction_percent_vs_v8": median(reductions),
                            "clears_80pct_file_family_screen": median(reductions) >= 80.0,
                            "median_cumulative_locator_bytes_encoded": median(
                                int(arm["locator_segment_bytes_written"]) for arm in arms
                            ),
                            "median_group_commit_latency_ms": commit_latency,
                            "median_online_stage_peak_rss_bytes": median(
                                int(_required_number(
                                    stage, "peak_rss_bytes", f"online-{arm_name}",
                                    integer=True,
                                ))
                                for stage in online_stages
                            ),
                            "median_online_stage_workspace_bytes": median(
                                int(_required_number(
                                    stage, "sampled_workspace_peak_bytes",
                                    f"online-{arm_name}", integer=True,
                                ))
                                for stage in online_stages
                            ),
                            "samples": candidate_samples,
                        }
                    summary["reports"].append({
                        "platform": platform_name,
                        "workload": workload_name,
                        "identifiers": identifier_name,
                        "codec": codec,
                        "repeat_order": list(REPETITIONS),
                        "actions": samples[0]["workload"]["durable_actions"],
                        "fills": samples[0]["workload"]["fills"],
                        "source_head_hash": samples[0]["workload"]["source_head_hash"],
                        "v8_source_file_family_bytes": samples[0]["v8_source_file_family_bytes"],
                        "v8_sqlite_storage_diagnostics": samples[0].get(
                            "v8_sqlite_storage_diagnostics"
                        ),
                        "median_max_stage_peak_rss_bytes": median(peak_rss),
                        "median_sampled_workspace_bytes": median(workspace),
                        "certification_samples": detailed_stages,
                        "arms": candidate_summaries,
                    })
    return summary


def _load_reports(directory: Path) -> list[dict[str, Any]]:
    paths = sorted(directory.rglob("online-storage-certification.json"))
    return [
        _object(json.loads(path.read_text(encoding="utf-8")), str(path))
        for path in paths
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("reports"))
    parser.add_argument("--output", type=Path, default=Path("online-workload-screen-summary.json"))
    args = parser.parse_args()
    summary = summarize_reports(
        _load_reports(args.input),
        run_id=os.environ.get("GITHUB_RUN_ID"),
        server_url=os.environ.get("GITHUB_SERVER_URL"),
        repository=os.environ.get("GITHUB_REPOSITORY"),
    )
    args.output.write_text(
        json.dumps(summary, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
