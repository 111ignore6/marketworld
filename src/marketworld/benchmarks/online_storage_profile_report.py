"""Offline summary for compatible online storage certification v9 profiles."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Sequence
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from marketworld.benchmarks.statistical_observatory import (
    Statistic,
    bootstrap_ci,
    describe_samples,
)

ONLINE_CERTIFICATION_REPORT_VERSION = 9
ONLINE_CERTIFICATION_SCHEMA = "marketworld-online-storage-certification-observatory-v1"
BOOTSTRAP_RESAMPLES = 2_000
MIN_BOOTSTRAP_RESAMPLES = 1_000
MIN_TAIL_OBSERVATIONS = 100
CI_STATISTICS: tuple[Statistic, ...] = ("mean", "median")
_COMMIT_PATTERN = re.compile(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})\Z")


def _object(value: Any, location: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{location} must be a JSON object")
    return value


def _nonempty_string(value: Any, location: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{location} must be a non-empty string")
    return value


def _integer(value: object, location: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{location} must be an integer >= {minimum}")
    return value


def _measurement(value: Any, location: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{location} must be a numeric measurement")
    converted = float(value)
    if not math.isfinite(converted):
        raise ValueError(f"{location} must be finite")
    return converted


def _nonnegative_measurement(value: Any, location: str) -> float:
    converted = _measurement(value, location)
    if converted < 0:
        raise ValueError(f"{location} must be nonnegative")
    return converted


_CERTIFICATION_IDENTITY_FIELDS = (
    "platform",
    "python",
    "sqlite",
    "range_codec",
    "range_block_version",
    "selected_arms",
    "checkpoint_layouts",
    "github_sha",
    "certification_mode",
    "stage_profile",
    "workload",
)
_WORKLOAD_REQUIRED_FIELDS = (
    "durable_actions",
    "fills",
    "head_sequence",
    "identifiers",
    "live_state_fingerprint",
    "order_identifiers",
    "pairs",
    "scenario",
    "source_head_hash",
)
_PROFILE_METRICS = (
    "calls",
    "wall_seconds",
    "cpu_seconds",
    "input_bytes",
    "output_bytes",
    "sampled_peak_rss_bytes",
    "sampled_peak_workspace_bytes",
    "sampled_peak_sqlite_sidecar_bytes",
    "resource_samples",
)
_ARM_VERIFICATION_FIELDS = (
    "online_write_verified",
    "online_seal_verified",
    "exact_raw_evidence_match",
    "exact_semantic_evidence_match",
    "exact_metadata_match",
    "exact_independent_v8_state_match",
    "candidate_bytes_unchanged",
    "source_bytes_unchanged",
)


def _certification_profile_identity(
    report: dict[str, Any], *, index: int
) -> tuple[dict[str, Any], list[str]]:
    location = f"profiles[{index}]"
    required_top_level = (
        "report_version",
        *_CERTIFICATION_IDENTITY_FIELDS,
        "arms",
        "stages",
        "max_stage_peak_rss_bytes",
        "sampled_workspace_peak_bytes",
    )
    for field in required_top_level:
        if field not in report:
            raise ValueError(f"{location}.{field} is required")

    version = _integer(report["report_version"], f"{location}.report_version", minimum=1)
    if version != ONLINE_CERTIFICATION_REPORT_VERSION:
        raise ValueError(
            f"{location}.report_version must be {ONLINE_CERTIFICATION_REPORT_VERSION}"
        )
    for field in ("platform", "python", "sqlite", "range_codec", "certification_mode"):
        _nonempty_string(report[field], f"{location}.{field}")
    _integer(report["range_block_version"], f"{location}.range_block_version", minimum=1)

    raw_github_sha = report["github_sha"]
    if raw_github_sha is not None:
        github_sha = _nonempty_string(raw_github_sha, f"{location}.github_sha")
        if _COMMIT_PATTERN.fullmatch(github_sha) is None:
            raise ValueError(f"{location}.github_sha must be a full commit SHA or null")

    selected_arms = report["selected_arms"]
    if (
        not isinstance(selected_arms, list)
        or not selected_arms
        or any(not isinstance(arm, str) or not arm.strip() for arm in selected_arms)
    ):
        raise ValueError(f"{location}.selected_arms must be a non-empty array of names")
    if len(selected_arms) != len(set(selected_arms)):
        raise ValueError(f"{location}.selected_arms must not contain duplicates")

    layouts = _object(report["checkpoint_layouts"], f"{location}.checkpoint_layouts")
    for arm in selected_arms:
        _nonempty_string(layouts.get(arm), f"{location}.checkpoint_layouts.{arm}")
    if set(layouts) != set(selected_arms):
        raise ValueError(
            f"{location}.checkpoint_layouts must have exactly the selected arm keys"
        )

    workload = _object(report["workload"], f"{location}.workload")
    for field in _WORKLOAD_REQUIRED_FIELDS:
        if field not in workload:
            raise ValueError(f"{location}.workload.{field} is required")
    for field in ("durable_actions", "fills", "head_sequence", "pairs"):
        _integer(workload[field], f"{location}.workload.{field}")
    for field in ("identifiers", "order_identifiers", "scenario"):
        _nonempty_string(workload[field], f"{location}.workload.{field}")
    for field in ("live_state_fingerprint", "source_head_hash"):
        fingerprint = _nonempty_string(workload[field], f"{location}.workload.{field}")
        if re.fullmatch(r"[0-9a-fA-F]{64}", fingerprint) is None:
            raise ValueError(
                f"{location}.workload.{field} must be a 64-character SHA-256 hex digest"
            )

    _object(report["stage_profile"], f"{location}.stage_profile")
    _nonnegative_measurement(
        report["max_stage_peak_rss_bytes"],
        f"{location}.max_stage_peak_rss_bytes",
    )
    _nonnegative_measurement(
        report["sampled_workspace_peak_bytes"],
        f"{location}.sampled_workspace_peak_bytes",
    )
    _object(report["arms"], f"{location}.arms")
    _object(report["stages"], f"{location}.stages")
    identity = {field: report[field] for field in _CERTIFICATION_IDENTITY_FIELDS}
    return identity, selected_arms


def _certification_stage_profile(
    report: dict[str, Any], *, arm: str, phase: str, location: str
) -> tuple[dict[str, Any], dict[str, dict[str, float]]]:
    stage_name = f"{phase}-{arm}"
    stages = _object(report.get("stages"), f"{location}.stages")
    stage = _object(stages.get(stage_name), f"{location}.stages.{stage_name}")
    if stage.get("stage") != stage_name:
        raise ValueError(f"{location}.stages.{stage_name}.stage must match its key")
    phase_metrics: dict[str, Any] = {}
    for field in (
        "worker_seconds",
        "subprocess_wall_seconds",
        "peak_rss_bytes",
        "sampled_workspace_peak_bytes",
    ):
        phase_metrics[field] = _nonnegative_measurement(
            stage.get(field), f"{location}.stages.{stage_name}.{field}"
        )

    raw_profile_stages = _object(
        stage.get("profile_stages"), f"{location}.stages.{stage_name}.profile_stages"
    )
    if not raw_profile_stages:
        raise ValueError(f"{location}.stages.{stage_name}.profile_stages must not be empty")
    profile_stages: dict[str, dict[str, float]] = {}
    for profile_name, raw_profile in raw_profile_stages.items():
        profile_location = (
            f"{location}.stages.{stage_name}.profile_stages.{profile_name}"
        )
        _nonempty_string(profile_name, f"{location}.stages.{stage_name}.profile_stages key")
        profile = _object(raw_profile, profile_location)
        values: dict[str, float] = {}
        for field in _PROFILE_METRICS:
            if field not in profile:
                raise ValueError(f"{profile_location}.{field} is required")
            if field in ("calls", "input_bytes", "output_bytes", "resource_samples"):
                values[field] = float(_integer(profile[field], f"{profile_location}.{field}"))
            else:
                values[field] = _nonnegative_measurement(
                    profile[field], f"{profile_location}.{field}"
                )
        profile_stages[profile_name] = values
    return phase_metrics, profile_stages


def _certification_metric_summary(values: list[float], *, seed: int) -> dict[str, Any]:
    return {
        "description": describe_samples(values, min_tail_observations=MIN_TAIL_OBSERVATIONS),
        "bootstrap_ci": {
            statistic: bootstrap_ci(
                values,
                statistic=statistic,
                resamples=BOOTSTRAP_RESAMPLES,
                min_bootstrap_resamples=MIN_BOOTSTRAP_RESAMPLES,
                min_tail_observations=MIN_TAIL_OBSERVATIONS,
                seed=seed + offset,
            )
            for offset, statistic in enumerate(CI_STATISTICS)
        },
        "observations_by_report": {
            str(index + 1): value for index, value in enumerate(values)
        },
    }


def build_online_storage_certification_report(
    payloads: Sequence[dict[str, Any]],
    *,
    seed: int = 0,
    input_basenames: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Aggregate compatible report_version=9 profiles without dropping failed runs."""
    if isinstance(payloads, (str, bytes)) or not isinstance(payloads, Sequence):
        raise ValueError("profiles must be a sequence of report objects")
    if len(payloads) < 2:
        raise ValueError("at least two report_version=9 profiles are required")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    if input_basenames is not None:
        if len(input_basenames) != len(payloads):
            raise ValueError("input_basenames must match the number of profiles")
        for index, basename in enumerate(input_basenames):
            if (
                not isinstance(basename, str)
                or not basename.strip()
                or PurePosixPath(basename).name != basename
                or PureWindowsPath(basename).name != basename
            ):
                raise ValueError(
                    f"input_basenames[{index}] must be a basename without a directory path"
                )

    reports: list[dict[str, Any]] = []
    identity: dict[str, Any] | None = None
    selected_arms: list[str] | None = None
    for index, raw_report in enumerate(payloads):
        report = _object(raw_report, f"profiles[{index}]")
        current_identity, current_arms = _certification_profile_identity(
            report, index=index
        )
        if identity is None:
            identity = current_identity
            selected_arms = current_arms
        elif current_identity != identity:
            mismatched = [
                field
                for field in _CERTIFICATION_IDENTITY_FIELDS
                if current_identity[field] != identity[field]
            ]
            raise ValueError(
                f"profiles[{index}] mixes incompatible certification identity fields: "
                f"{', '.join(mismatched)}"
            )
        if current_arms != selected_arms:
            raise ValueError(f"profiles[{index}].selected_arms differs from earlier reports")
        reports.append(report)

    assert identity is not None and selected_arms is not None
    phase_profiles: dict[str, dict[str, dict[str, list[dict[str, float]]]]] = {
        arm: {phase: {} for phase in ("online", "verify")} for arm in selected_arms
    }
    arm_observations: dict[str, list[dict[str, Any]]] = {arm: [] for arm in selected_arms}
    file_keys_by_arm: dict[str, tuple[str, ...] | None] = {arm: None for arm in selected_arms}
    family_file_values: dict[str, dict[str, list[float]]] = {
        arm: {} for arm in selected_arms
    }
    global_resources: dict[str, list[float]] = {
        "max_stage_peak_rss_bytes": [],
        "sampled_workspace_peak_bytes": [],
    }

    for index, report in enumerate(reports):
        location = f"profiles[{index}]"
        arms = _object(report.get("arms"), f"{location}.arms")
        if set(arms) != set(selected_arms):
            raise ValueError(f"{location}.arms keys must exactly match selected_arms")
        global_resources["max_stage_peak_rss_bytes"].append(
            _nonnegative_measurement(
                report["max_stage_peak_rss_bytes"],
                f"{location}.max_stage_peak_rss_bytes",
            )
        )
        global_resources["sampled_workspace_peak_bytes"].append(
            _nonnegative_measurement(
                report["sampled_workspace_peak_bytes"],
                f"{location}.sampled_workspace_peak_bytes",
            )
        )
        for arm in selected_arms:
            arm_location = f"{location}.arms.{arm}"
            arm_report = _object(arms[arm], arm_location)
            required_arm_fields = (
                "independent_recovery_seconds",
                "write_seconds",
                "write_actions_per_second",
                "write_trades_per_second",
                "retained_file_family_bytes",
                "file_family",
                "source_head_hash",
                "live_state_fingerprint",
                *_ARM_VERIFICATION_FIELDS,
            )
            for field in required_arm_fields:
                if field not in arm_report:
                    raise ValueError(f"{arm_location}.{field} is required")
            workload = identity["workload"]
            if arm_report["source_head_hash"] != workload["source_head_hash"]:
                raise ValueError(f"{arm_location}.source_head_hash differs from workload")
            if arm_report["live_state_fingerprint"] != workload["live_state_fingerprint"]:
                raise ValueError(
                    f"{arm_location}.live_state_fingerprint differs from workload"
                )
            observation: dict[str, Any] = {
                field: _nonnegative_measurement(arm_report[field], f"{arm_location}.{field}")
                for field in (
                    "independent_recovery_seconds",
                    "write_seconds",
                    "write_actions_per_second",
                    "write_trades_per_second",
                )
            }
            observation["retained_file_family_bytes"] = float(
                _integer(arm_report["retained_file_family_bytes"],
                         f"{arm_location}.retained_file_family_bytes")
            )
            verification: dict[str, bool | None] = {}
            for field in _ARM_VERIFICATION_FIELDS:
                value = arm_report[field]
                if value is not None and not isinstance(value, bool):
                    raise ValueError(f"{arm_location}.{field} must be boolean or null")
                verification[field] = value

            phases: dict[str, dict[str, Any]] = {}
            for phase in ("online", "verify"):
                phase_metrics, profile_metrics = _certification_stage_profile(
                    report, arm=arm, phase=phase, location=location
                )
                phases[phase] = phase_metrics
                existing_names = set(phase_profiles[arm][phase])
                current_names = set(profile_metrics)
                if existing_names and existing_names != current_names:
                    raise ValueError(
                        f"{location} profile stage names differ for {arm}/{phase}"
                    )
                for profile_name, profile_values in profile_metrics.items():
                    phase_profiles[arm][phase].setdefault(profile_name, []).append(
                        profile_values
                    )

            recovery_profile = phase_profiles[arm]["verify"].get("independent_recovery")
            if recovery_profile is None:
                raise ValueError(
                    f"{location}.stages.verify-{arm}.profile_stages."
                    "independent_recovery is required"
                )
            file_family = _object(
                _object(report["stages"][f"online-{arm}"].get("result"),
                        f"{location}.stages.online-{arm}.result").get("file_family"),
                f"{location}.stages.online-{arm}.result.file_family",
            )
            if not file_family:
                raise ValueError(
                    f"{location}.stages.online-{arm}.result.file_family must not be empty"
                )
            file_keys = tuple(sorted(file_family))
            if file_keys_by_arm[arm] is None:
                file_keys_by_arm[arm] = file_keys
                family_file_values[arm] = {name: [] for name in file_keys}
            elif file_keys_by_arm[arm] != file_keys:
                raise ValueError(f"{location} file_family members differ for arm {arm}")
            file_sizes: dict[str, float] = {}
            for filename in file_keys:
                file_sizes[filename] = float(
                    _integer(file_family[filename],
                             f"{location}.stages.online-{arm}.result.file_family.{filename}")
                )
                family_file_values[arm][filename].append(file_sizes[filename])
            if sum(file_sizes.values()) != observation["retained_file_family_bytes"]:
                raise ValueError(
                    f"{arm_location}.retained_file_family_bytes does not equal file_family sum"
                )
            observation["file_family"] = file_sizes
            observation["phases"] = phases
            observation["verification"] = verification
            arm_observations[arm].append(observation)

    arms_output: dict[str, Any] = {}
    for arm_index, arm in enumerate(selected_arms):
        observations = arm_observations[arm]
        metrics: dict[str, list[float]] = {}
        for field in (
            "independent_recovery_seconds",
            "write_seconds",
            "write_actions_per_second",
            "write_trades_per_second",
            "retained_file_family_bytes",
        ):
            metrics[field] = [row[field] for row in observations]
        for phase in ("online", "verify"):
            for field in (
                "worker_seconds",
                "subprocess_wall_seconds",
                "peak_rss_bytes",
                "sampled_workspace_peak_bytes",
            ):
                metrics[f"{phase}_{field}"] = [
                    row["phases"][phase][field] for row in observations
                ]
        metrics["recovery_profile_wall_seconds"] = [
            stage_run["wall_seconds"]
            for stage_run in phase_profiles[arm]["verify"]["independent_recovery"]
        ]
        metrics["recovery_profile_cpu_seconds"] = [
            phase_profiles[arm]["verify"]["independent_recovery"][index]["cpu_seconds"]
            for index in range(len(observations))
        ]
        metric_reports = {
            name: _certification_metric_summary(
                values, seed=seed + arm_index * 100_000 + metric_index * 100
            )
            for metric_index, (name, values) in enumerate(metrics.items())
        }
        profile_reports: dict[str, Any] = {}
        for phase_index, phase in enumerate(("online", "verify")):
            profile_reports[phase] = {}
            for stage_index, (stage_name, stage_runs) in enumerate(
                sorted(phase_profiles[arm][phase].items())
            ):
                profile_reports[phase][stage_name] = {
                    field: _certification_metric_summary(
                        [run[field] for run in stage_runs],
                        seed=(
                            seed
                            + arm_index * 100_000
                            + 20_000
                            + phase_index * 10_000
                            + stage_index * 100
                            + field_index
                        ),
                    )
                    for field_index, field in enumerate(_PROFILE_METRICS)
                }
        arms_output[arm] = {
            "metrics": metric_reports,
            "profile_stages": profile_reports,
            "file_family": {
                "members": {
                    filename: _certification_metric_summary(
                        sizes,
                        seed=seed + arm_index * 100_000 + 50_000 + file_index * 100,
                    )
                    for file_index, (filename, sizes) in enumerate(
                        sorted(family_file_values[arm].items())
                    )
                }
            },
            "verification_observations": [
                {"report_index": index + 1, **row["verification"]}
                for index, row in enumerate(observations)
            ],
        }

    global_summaries = {
        name: _certification_metric_summary(
            values, seed=seed + 1_000_000 + index * 100
        )
        for index, (name, values) in enumerate(global_resources.items())
    }
    return {
        "schema": ONLINE_CERTIFICATION_SCHEMA,
        "source": {
            **identity,
            "report_version": ONLINE_CERTIFICATION_REPORT_VERSION,
            "report_count": len(reports),
            "input_reports": [
                {
                    "report_index": index + 1,
                    "basename": (
                        input_basenames[index]
                        if input_basenames is not None
                        else None
                    ),
                }
                for index in range(len(reports))
            ],
        },
        "analysis": {
            "seed": seed,
            "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
            "pairing_unit": "independent certification report; no cross-arm pairing is inferred",
            "small_sample_warning": (
                f"Only {len(reports)} independent reports were supplied. Bootstrap intervals "
                "are exploratory and do not establish certification or candidate ranking."
                if len(reports) < 10
                else None
            ),
            "timing_note": (
                "Profile stage wall/CPU durations are nested and may overlap; do not sum "
                "them to estimate phase or end-to-end time."
            ),
            "resource_peak_semantics": identity["stage_profile"].get(
                "resource_peak_semantics"
            ),
            "phase_cpu_note": (
                "The raw v9 schema records CPU time per instrumented profile stage, not "
                "as a separate whole-phase CPU total."
            ),
            "source_code_sha_status": (
                "missing_structured_sha"
                if identity["github_sha"] is None
                else "provided_but_not_authenticated"
            ),
            "source_code_sha_note": (
                "github_sha is null, so a structured source-code SHA is missing and this "
                "offline report cannot authenticate the code revision. workload.source_head_hash "
                "identifies the workload source and is not treated as a code SHA."
                if identity["github_sha"] is None
                else "github_sha is present, but this offline report only validates its format; "
                "it does not authenticate the repository or source-code association."
            ),
            "durability_status": "not_structured_in_v9",
            "durability_note": (
                "The v9 schema has no structured per-report durability field. Free-text notes "
                "are not parsed to infer durability, so this report does not establish that "
                "the profiles used matching durability settings."
            ),
        },
        "overall_resources": global_summaries,
        "arms": arms_output,
        "observations": {
            arm: [
                {"report_index": index + 1, **row}
                for index, row in enumerate(arm_observations[arm])
            ]
            for arm in selected_arms
        },
    }



def load_online_certification_profile(path: Path) -> dict[str, Any]:
    """Load one raw online_storage_certification report_version=9 JSON file."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"input is not valid UTF-8 JSON: {path}") from exc
    except OSError as exc:
        raise ValueError(f"cannot read input {path}: {exc}") from exc
    report = _object(payload, "input")
    if report.get("report_version") != ONLINE_CERTIFICATION_REPORT_VERSION:
        raise ValueError(
            f"input report_version must be {ONLINE_CERTIFICATION_REPORT_VERSION}: {path}"
        )
    return report

