"""Build offline statistical reports from online workload-screen v3 output."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from marketworld.benchmarks.online_storage_profile_report import (
    build_online_storage_certification_report,
    load_online_certification_profile,
)
from marketworld.benchmarks.statistical_observatory import (
    Statistic,
    bootstrap_ci,
    describe_samples,
    paired_bootstrap_difference,
)

SCHEMA = "marketworld-online-workload-screen-v3"
METRICS = (
    "actions_per_second",
    "trades_per_second",
    "write_seconds",
    "seal_seconds",
    "recovery_seconds",
    "file_family_bytes",
    "file_family_reduction_percent_vs_v8",
    "cumulative_locator_bytes_encoded",
    "online_stage_peak_rss_bytes",
    "online_stage_workspace_bytes",
)
LATENCY_PERCENTILES = ("p50", "p95", "p99")
CI_STATISTICS: tuple[Statistic, ...] = ("mean", "median")
BOOTSTRAP_RESAMPLES = 2_000
MIN_BOOTSTRAP_RESAMPLES = 1_000
MIN_TAIL_OBSERVATIONS = 100
_COMMIT_PATTERN = re.compile(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})\Z")
_DURABILITY_PATTERN = re.compile(
    r"\bSQLite\s+(?P<journal>[A-Za-z]+)/(?P<synchronous>[A-Za-z]+)\b",
    re.IGNORECASE,
)
_SQLITE_JOURNAL_MODES = {"DELETE", "TRUNCATE", "PERSIST", "MEMORY", "WAL", "OFF"}
_SQLITE_SYNCHRONOUS_MODES = {"OFF", "NORMAL", "FULL", "EXTRA"}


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


def _nearest_rank(values: list[float], fraction: float) -> float:
    if not values:
        raise ValueError("cannot compute a percentile without observations")
    ordered = sorted(values)
    index = max(0, math.ceil(len(ordered) * fraction) - 1)
    return ordered[index]


def _group_key(report: dict[str, Any], index: int) -> tuple[str, str, str, str, int, int]:
    location = f"reports[{index}]"
    platform = _nonempty_string(report.get("platform"), f"{location}.platform")
    workload = _nonempty_string(report.get("workload"), f"{location}.workload")
    identifiers = _nonempty_string(
        report.get("identifiers"), f"{location}.identifiers"
    )
    codec = _nonempty_string(report.get("codec"), f"{location}.codec")
    actions = _integer(report.get("actions"), f"{location}.actions")
    fills = _integer(report.get("fills"), f"{location}.fills")
    return platform, workload, identifiers, codec, actions, fills


def _source_hash(report: dict[str, Any], *, location: str) -> str:
    value = _nonempty_string(report.get("source_head_hash"), f"{location}.source_head_hash")
    if re.fullmatch(r"[0-9a-fA-F]{64}", value) is None:
        raise ValueError(f"{location}.source_head_hash must be a 64-character SHA-256 hex digest")
    return value.lower()


def _durability_from_protocol(sample_protocol: str) -> dict[str, object]:
    matches = [
        (match.group("journal").upper(), match.group("synchronous").upper())
        for match in _DURABILITY_PATTERN.finditer(sample_protocol)
    ]
    unique_modes = set(matches)
    if len(unique_modes) != 1:
        raise ValueError(
            "sample_protocol must declare exactly one consistent SQLite "
            "journal/synchronous durability mode (for example, SQLite DELETE/FULL)"
        )
    journal_mode, synchronous = next(iter(unique_modes))
    if (
        journal_mode not in _SQLITE_JOURNAL_MODES
        or synchronous not in _SQLITE_SYNCHRONOUS_MODES
    ):
        raise ValueError("sample_protocol contains an unknown SQLite durability mode")
    return {
        "database": "SQLite",
        "journal_mode": journal_mode,
        "synchronous": synchronous,
        "evidence_field": "sample_protocol",
        "evidence_scope": "artifact-level protocol declaration",
        "per_cell_structured_field_available": False,
    }


def _source_metadata(payload: dict[str, Any]) -> dict[str, Any]:
    source_commit = _nonempty_string(payload.get("code_commit"), "code_commit")
    if _COMMIT_PATTERN.fullmatch(source_commit) is None:
        raise ValueError("code_commit must be a full 40- or 64-character hexadecimal commit")

    raw_workflow_id = payload.get("workflow_run_id")
    if isinstance(raw_workflow_id, bool):
        raise ValueError("workflow_run_id must be a positive integer or decimal string")
    if isinstance(raw_workflow_id, int):
        if raw_workflow_id < 1:
            raise ValueError("workflow_run_id must be a positive integer or decimal string")
        workflow_run_id = str(raw_workflow_id)
    elif isinstance(raw_workflow_id, str) and raw_workflow_id.isdecimal():
        if int(raw_workflow_id) < 1:
            raise ValueError("workflow_run_id must be a positive integer or decimal string")
        workflow_run_id = raw_workflow_id
    else:
        raise ValueError("workflow_run_id must be a positive integer or decimal string")

    workflow_run_url = _nonempty_string(
        payload.get("workflow_run_url"), "workflow_run_url"
    )
    parsed_url = urlparse(workflow_run_url)
    if (
        parsed_url.scheme != "https"
        or not parsed_url.netloc
        or not parsed_url.path.rstrip("/").endswith(f"/actions/runs/{workflow_run_id}")
    ):
        raise ValueError("workflow_run_url must be an HTTPS Actions URL matching workflow_run_id")

    sample_count = _integer(payload.get("sample_count"), "sample_count", minimum=1)
    sample_protocol = _nonempty_string(payload.get("sample_protocol"), "sample_protocol")
    durability = _durability_from_protocol(sample_protocol)
    measurement_semantics = _nonempty_string(
        payload.get("measurement_semantics"), "measurement_semantics"
    )
    return {
        "schema": SCHEMA,
        "commit": source_commit,
        "workflow_run_id": raw_workflow_id,
        "workflow_run_url": workflow_run_url,
        "sample_count": sample_count,
        "sample_protocol": sample_protocol,
        "measurement_semantics": measurement_semantics,
        "durability": durability,
    }


def _arm_runs(
    report: dict[str, Any], *, arm: str, location: str
) -> dict[int, dict[str, Any]]:
    arms = _object(report.get("arms"), f"{location}.arms")
    arm_report = _object(arms.get(arm), f"{location}.arms.{arm}")
    samples = arm_report.get("samples")
    if not isinstance(samples, list):
        raise ValueError(f"{location}.arms.{arm}.samples must be a JSON array")
    runs: dict[int, dict[str, Any]] = {}
    for sample_index, raw_sample in enumerate(samples):
        sample_location = f"{location}.arms.{arm}.samples[{sample_index}]"
        sample = _object(raw_sample, sample_location)
        repeat = _integer(sample.get("repeat"), f"{sample_location}.repeat", minimum=1)
        if repeat in runs:
            raise ValueError(
                f"{sample_location}.repeat duplicates run ID {repeat} for arm {arm!r}"
            )
        runs[repeat] = sample
    return runs


def _validate_latency(
    sample: dict[str, Any], *, location: str
) -> tuple[dict[str, float], int, list[dict[str, Any]] | None]:
    raw_latency = _object(sample.get("group_commit_latency_ms"),
                           f"{location}.group_commit_latency_ms")
    values = {
        percentile: _measurement(
            raw_latency.get(percentile),
            f"{location}.group_commit_latency_ms.{percentile}",
        )
        for percentile in LATENCY_PERCENTILES
    }
    operation_samples = _integer(
        raw_latency.get("samples"),
        f"{location}.group_commit_latency_ms.samples",
        minimum=1,
    )
    raw_observations: list[dict[str, Any]] | None = None
    if "observations" in raw_latency:
        raw_value = raw_latency["observations"]
        if not isinstance(raw_value, list):
            raise ValueError(f"{location}.group_commit_latency_ms.observations must be an array")
        raw_observations = []
        successful = 0
        for index, raw_observation in enumerate(raw_value):
            observation_location = (
                f"{location}.group_commit_latency_ms.observations[{index}]"
            )
            observation = _object(raw_observation, observation_location)
            status = observation.get("status")
            if not isinstance(status, str) or status not in {"success", "failed", "missing"}:
                raise ValueError(f"{observation_location}.status is invalid")
            latency = observation.get("latency_ms")
            if status == "missing":
                if latency is not None:
                    raise ValueError(f"{observation_location}.latency_ms must be null when missing")
            else:
                latency = _measurement(latency, f"{observation_location}.latency_ms")
                if latency < 0:
                    raise ValueError(f"{observation_location}.latency_ms must not be negative")
            if status == "success":
                successful += 1
            failure_type = observation.get("failure_type")
            if status == "failed" and (
                not isinstance(failure_type, str) or not failure_type.strip()
            ):
                raise ValueError(
                    f"{observation_location}.failure_type is required for failures"
                )
            rejected_receipts = _integer(
                observation.get("rejected_receipts", 0),
                f"{observation_location}.rejected_receipts",
            )
            raw_observations.append({
                "status": status,
                "latency_ms": latency,
                "rejected_receipts": rejected_receipts,
            })
        if successful != operation_samples:
            raise ValueError(
                f"{location}.group_commit_latency_ms.samples must equal successful raw observations"
            )
        successful_values = [
            float(observation["latency_ms"])
            for observation in raw_observations
            if observation["status"] == "success"
        ]
        for percentile, fraction in (("p50", 0.50), ("p95", 0.95), ("p99", 0.99)):
            if values[percentile] != _nearest_rank(successful_values, fraction):
                raise ValueError(
                    f"{location}.group_commit_latency_ms.{percentile} "
                    "does not match raw observations"
                )
    return values, operation_samples, raw_observations


def _collect_metrics(
    runs: dict[int, dict[str, Any]], *, arm: str, location: str
) -> tuple[
    dict[str, dict[int, float]], dict[int, int],
    dict[int, list[dict[str, Any]] | None],
]:
    metrics: dict[str, dict[int, float]] = {name: {} for name in METRICS}
    for percentile in LATENCY_PERCENTILES:
        metrics[f"group_commit_latency_ms.{percentile}"] = {}
    latency_operation_counts: dict[int, int] = {}
    raw_latency_observations: dict[int, list[dict[str, Any]] | None] = {}

    for repeat, sample in runs.items():
        sample_location = f"{location}.arms.{arm}.repeat[{repeat}]"
        for name in METRICS:
            metrics[name][repeat] = _measurement(
                sample.get(name), f"{sample_location}.{name}"
            )
        latency_values, operation_samples, raw_observations = _validate_latency(
            sample, location=sample_location
        )
        latency_operation_counts[repeat] = operation_samples
        raw_latency_observations[repeat] = raw_observations
        for percentile, value in latency_values.items():
            metrics[f"group_commit_latency_ms.{percentile}"][repeat] = value
    return metrics, latency_operation_counts, raw_latency_observations


def _metric_summary(
    values_by_repeat: dict[int, float], *, seed: int
) -> dict[str, Any]:
    ordered_repeats = sorted(values_by_repeat)
    values = [values_by_repeat[repeat] for repeat in ordered_repeats]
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
        "observations_by_repeat": {
            str(repeat): values_by_repeat[repeat] for repeat in ordered_repeats
        },
    }


def _paired_summary(
    reference: dict[int, float],
    candidate: dict[int, float],
    *,
    seed: int,
) -> dict[str, Any]:
    repeat_ids = sorted(reference)
    reference_values = [reference[repeat] for repeat in repeat_ids]
    candidate_values = [candidate[repeat] for repeat in repeat_ids]
    return {
        "comparison": "candidate - reference",
        "paired_repeat_ids": repeat_ids,
        "bootstrap_ci": {
            statistic: paired_bootstrap_difference(
                reference_values,
                candidate_values,
                statistic=statistic,
                resamples=BOOTSTRAP_RESAMPLES,
                min_bootstrap_resamples=MIN_BOOTSTRAP_RESAMPLES,
                min_tail_observations=MIN_TAIL_OBSERVATIONS,
                seed=seed + offset,
            )
            for offset, statistic in enumerate(CI_STATISTICS)
        },
    }


def _latency_status_counts(
    observations: list[dict[str, Any]] | None,
) -> dict[str, int] | None:
    if observations is None:
        return None
    return {
        status: sum(observation["status"] == status for observation in observations)
        for status in ("success", "failed", "missing")
    }


def _group_report(
    key: tuple[str, str, str, str, int, int],
    report: dict[str, Any],
    *,
    source_head_hash: str,
    reference_arm: str,
    candidate_arm: str,
    seed_start: int,
) -> tuple[dict[str, Any], int, int]:
    location = f"group {key!r}"
    reference_runs = _arm_runs(report, arm=reference_arm, location=location)
    candidate_runs = _arm_runs(report, arm=candidate_arm, location=location)
    reference_ids = set(reference_runs)
    candidate_ids = set(candidate_runs)
    if reference_ids != candidate_ids:
        missing_candidate = sorted(reference_ids - candidate_ids)
        missing_reference = sorted(candidate_ids - reference_ids)
        raise ValueError(
            f"{location} repeat IDs are not paired: missing from {candidate_arm}="
            f"{missing_candidate}, missing from {reference_arm}={missing_reference}"
        )
    if len(reference_ids) < 2:
        raise ValueError(
            f"{location} requires at least two distinct paired repeat IDs for bootstrap CIs"
        )

    repeat_order = report.get("repeat_order")
    if not isinstance(repeat_order, list):
        raise ValueError(f"{location}.repeat_order must be a JSON array")
    ordered_ids = [
        _integer(value, f"{location}.repeat_order[{index}]", minimum=1)
        for index, value in enumerate(repeat_order)
    ]
    if len(ordered_ids) != len(set(ordered_ids)):
        raise ValueError(f"{location}.repeat_order contains duplicate repeat IDs")
    if set(ordered_ids) != reference_ids:
        raise ValueError(
            f"{location}.repeat_order does not exactly match arm repeat IDs"
        )

    reference_metrics, reference_latency_counts, reference_raw_latency = _collect_metrics(
        reference_runs, arm=reference_arm, location=location
    )
    candidate_metrics, candidate_latency_counts, candidate_raw_latency = _collect_metrics(
        candidate_runs, arm=candidate_arm, location=location
    )

    per_arm: dict[str, Any] = {}
    for arm_index, (arm_name, metrics, latency_counts, raw_latency) in enumerate(
        (
            (reference_arm, reference_metrics, reference_latency_counts, reference_raw_latency),
            (candidate_arm, candidate_metrics, candidate_latency_counts, candidate_raw_latency),
        )
    ):
        arm_seed = seed_start + arm_index * 10_000
        metric_reports: dict[str, Any] = {}
        for metric_index, (metric_name, values) in enumerate(metrics.items()):
            result = _metric_summary(values, seed=arm_seed + metric_index * 10)
            if metric_name.startswith("group_commit_latency_ms."):
                count_values = sorted(set(latency_counts.values()))
                expected_p99_tail = min(latency_counts.values()) * 0.01
                result["measurement_level"] = (
                    "within-run percentile values summarized across benchmark repeats"
                )
                result["description_population"] = (
                    "Each observation is the stored P50/P95/P99 for one whole run."
                )
                result["raw_latency_values_available"] = False
                result["underlying_operation_samples_by_repeat"] = {
                    str(repeat): latency_counts[repeat]
                    for repeat in sorted(latency_counts)
                }
                result["underlying_operation_sample_counts_consistent"] = (
                    len(count_values) == 1
                )
                if metric_name.endswith(".p99"):
                    result["per_run_p99_tail_diagnostic"] = {
                        "operation_samples_per_run": {
                            str(repeat): latency_counts[repeat]
                            for repeat in sorted(latency_counts)
                        },
                        "minimum_expected_upper_tail_observations": expected_p99_tail,
                        "status": (
                            "exploratory"
                            if expected_p99_tail < MIN_TAIL_OBSERVATIONS
                            else "diagnostic_threshold_met"
                        ),
                        "threshold": MIN_TAIL_OBSERVATIONS,
                        "threshold_note": (
                            "This is a diagnostic policy, not a universal statistical "
                            "sufficiency theorem. Raw operation latencies are absent; "
                            "the P99 cannot be recomputed from this report."
                        ),
                        "warning": (
                            "Each P99 is a precomputed per-run aggregate. With 395 "
                            "operation samples per run, only about 3.95 observations "
                            "lie in the upper 1%; this is exploratory, and raw latency "
                            "data are unavailable."
                            if count_values == [395]
                            else (
                                "Each P99 is a precomputed per-run aggregate. Only "
                                "about 1% of the listed operation samples lie in each "
                                "run's upper tail; support is limited, and raw latency "
                                "data are unavailable."
                            )
                        ),
                    }
                if metric_name.endswith(".p99"):
                    repeats = sorted(raw_latency)
                    all_raw_available = all(raw_latency[repeat] is not None for repeat in repeats)
                    raw_values = [
                        float(observation["latency_ms"])
                        for repeat in repeats
                        for observation in (raw_latency[repeat] or [])
                        if observation["status"] == "success"
                    ]
                    failure_count = sum(
                        observation["status"] == "failed"
                        for repeat in repeats
                        for observation in (raw_latency[repeat] or [])
                    )
                    missing_count = sum(
                        observation["status"] == "missing"
                        for repeat in repeats
                        for observation in (raw_latency[repeat] or [])
                    )
                    rejected_receipt_count = sum(
                        int(observation["rejected_receipts"])
                        for repeat in repeats
                        for observation in (raw_latency[repeat] or [])
                    )
                    result["group_commit_raw_observations"] = {
                        "available": all_raw_available,
                        "measurement_unit": "group_commit_acknowledgement",
                        "sample_count": len(raw_values) if all_raw_available else None,
                        "failed_count": failure_count if all_raw_available else None,
                        "missing_count": missing_count if all_raw_available else None,
                        "rejected_receipt_count": (
                            rejected_receipt_count if all_raw_available else None
                        ),
                        "p50_ms": (
                            _nearest_rank(raw_values, 0.50)
                            if all_raw_available and raw_values else None
                        ),
                        "p95_ms": (
                            _nearest_rank(raw_values, 0.95)
                            if all_raw_available and raw_values else None
                        ),
                        "p99_ms": (
                            _nearest_rank(raw_values, 0.99)
                            if all_raw_available and raw_values else None
                        ),
                        "percentile_method": "nearest_rank",
                        "status": (
                            "recomputed_from_raw_observations"
                            if all_raw_available and failure_count == 0 and missing_count == 0
                            else "raw_observations_include_failures_or_missing"
                            if all_raw_available
                            else "raw_observations_unavailable_or_incomplete"
                        ),
                        "observation_status_by_repeat": {
                            str(repeat): _latency_status_counts(raw_latency[repeat])
                            for repeat in repeats
                        },
                    }
            metric_reports[metric_name] = result
        per_arm[arm_name] = {"metrics": metric_reports}

    paired: dict[str, Any] = {}
    for metric_index, metric_name in enumerate(reference_metrics):
        paired[metric_name] = _paired_summary(
            reference_metrics[metric_name],
            candidate_metrics[metric_name],
            seed=seed_start + 20_000 + metric_index * 10,
        )

    result = {
        "platform": key[0],
        "workload": key[1],
        "identifiers": key[2],
        "codec": key[3],
        "actions": key[4],
        "fills": key[5],
        "source_head_hash": source_head_hash,
        "repeat_ids": sorted(reference_ids),
        "arms": per_arm,
        "paired_differences": paired,
    }
    return result, len(reference_ids), len(reference_ids)


def build_observatory_report(
    payload: dict[str, Any],
    *,
    reference_arm: str = "v14",
    candidate_arm: str = "v16",
    seed: int = 0,
) -> dict[str, Any]:
    """Validate and analyze every run in a workload-screen v3 summary."""
    if not reference_arm or not candidate_arm or reference_arm == candidate_arm:
        raise ValueError("reference and candidate arms must be distinct non-empty names")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    if payload.get("schema") != SCHEMA:
        raise ValueError(f"input schema must be {SCHEMA!r}")
    source_metadata = _source_metadata(payload)
    reports = payload.get("reports")
    if not isinstance(reports, list) or not reports:
        raise ValueError("reports must be a non-empty JSON array")

    grouped: dict[tuple[str, str, str, str, int, int], dict[str, Any]] = {}
    source_hash_by_group: dict[tuple[str, str, int, int], str] = {}
    source_hash_by_report: dict[tuple[str, str, str, str, int, int], str] = {}
    for index, raw_report in enumerate(reports):
        report = _object(raw_report, f"reports[{index}]")
        key = _group_key(report, index)
        if key in grouped:
            raise ValueError(f"duplicate report cell for group {key!r}")
        source_head_hash = _source_hash(report, location=f"reports[{index}]")
        source_key = (key[1], key[2], key[4], key[5])
        previous_source_hash = source_hash_by_group.get(source_key)
        if previous_source_hash is not None and previous_source_hash != source_head_hash:
            raise ValueError(
                "source_head_hash differs within workload/identifiers/actions/fills "
                f"source cell {source_key!r}"
            )
        source_hash_by_group[source_key] = source_head_hash
        source_hash_by_report[key] = source_head_hash
        grouped[key] = report

    group_reports: list[dict[str, Any]] = []
    observed_run_count = 0
    for index, key in enumerate(sorted(grouped)):
        group_result, reference_count, candidate_count = _group_report(
            key,
            grouped[key],
            source_head_hash=source_hash_by_report[key],
            reference_arm=reference_arm,
            candidate_arm=candidate_arm,
            seed_start=seed + index * 100_000,
        )
        observed_run_count += reference_count
        if reference_count != candidate_count:
            raise ValueError(f"group {key!r} has an unmatched arm run count")
        group_reports.append(group_result)

    sample_count = source_metadata["sample_count"]
    if sample_count != observed_run_count:
        raise ValueError(
            "sample_count does not match the number of paired run IDs across groups: "
            f"declared {sample_count}, observed {observed_run_count}"
        )
    return {
        "schema": "marketworld-statistical-observatory-report-v1",
        "source": source_metadata,
        "analysis": {
            "reference_arm": reference_arm,
            "candidate_arm": candidate_arm,
            "paired_difference_direction": "candidate - reference",
            "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
            "minimum_bootstrap_resamples_policy": MIN_BOOTSTRAP_RESAMPLES,
            "minimum_tail_observations_policy": MIN_TAIL_OBSERVATIONS,
            "seed": seed,
            "pairing_unit": "screen repeat ID; one value per whole benchmark run",
            "comparability_requirements": {
                "repeat_id_pairing_alone_is_sufficient": False,
                "requires_consistent_source_head_hash": True,
                "requires_same_declared_durability": True,
                "durability_evidence": (
                    "The v3 artifact has no per-cell structured durability field; "
                    "the report accepts only one explicit SQLite journal/synchronous "
                    "mode declared in the artifact-level sample_protocol."
                ),
            },
            "group_commit_latency_semantics": (
                "For each run, only the stored P50/P95/P99 summaries are available. "
                "Statistics and CIs summarize those run-level aggregates across "
                "repeats; no raw operation-latency distribution is reconstructed."
            ),
        },
        "groups": group_reports,
    }



def load_screen_input(path: Path) -> dict[str, Any]:
    """Load a JSON summary directly or select the sole v3 JSON in a ZIP archive."""
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                matches: list[dict[str, Any]] = []
                json_members = [
                    member
                    for member in archive.infolist()
                    if not member.is_dir() and member.filename.lower().endswith(".json")
                ]
                if not json_members:
                    raise ValueError("ZIP archive contains no JSON files")
                for member in json_members:
                    try:
                        payload = json.loads(archive.read(member).decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise ValueError(
                            f"invalid JSON member in ZIP archive: {member.filename}"
                        ) from exc
                    if isinstance(payload, dict) and payload.get("schema") == SCHEMA:
                        matches.append(payload)
            if len(matches) != 1:
                raise ValueError(
                    "ZIP archive must contain exactly one "
                    f"{SCHEMA} JSON document; found {len(matches)}"
                )
            return matches[0]
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"input is not valid UTF-8 JSON: {path}") from exc
        return _object(payload, "input")
    except OSError as exc:
        raise ValueError(f"cannot read input {path}: {exc}") from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marketworld-observatory",
        description=(
            "Build an offline statistical report from workload-screen v3 JSON/ZIP "
            "or compatible online-storage-certification v9 profiles."
        ),
    )
    input_group = parser.add_mutually_exclusive_group(required=True)
    input_group.add_argument("--input", type=Path)
    input_group.add_argument("--profiles", nargs="+", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--reference-arm", default="v14")
    parser.add_argument("--candidate-arm", default="v16")
    parser.add_argument("--seed", type=int, default=0)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.profiles is not None:
            payloads = [load_online_certification_profile(path) for path in args.profiles]
            result = build_online_storage_certification_report(
                payloads,
                seed=args.seed,
                input_basenames=[path.name for path in args.profiles],
            )
        else:
            assert args.input is not None
            payload = load_screen_input(args.input)
            result = build_observatory_report(
                payload,
                reference_arm=args.reference_arm,
                candidate_arm=args.candidate_arm,
                seed=args.seed,
            )
        rendered = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output is None:
            sys.stdout.write(rendered)
        else:
            try:
                with args.output.open("x", encoding="utf-8") as output_file:
                    output_file.write(rendered)
            except FileExistsError as exc:
                raise ValueError(f"output already exists: {args.output}") from exc
    except (OSError, TypeError, ValueError, zipfile.BadZipFile) as exc:
        print(f"marketworld-observatory: error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
