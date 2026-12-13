"""Isolated million-action certification for the V14 checkpoint layout pair."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Sequence, Set
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from marketworld.benchmarks import online_storage_certification as online
from marketworld.benchmarks.statistical_observatory import (
    describe_samples,
    paired_bootstrap_difference,
)
from marketworld.benchmarks.storage_metrics import storage_diagnostics
from marketworld.benchmarks.v14_checkpoint_layout_compare import (
    FULL_SCREEN_SUMMARY_SCHEMA,
)
from marketworld.benchmarks.v14_checkpoint_layout_request import FULL_SCREEN_CASES

REQUEST_SCHEMA = "marketworld-v14-layout-million-request-v2"
REPORT_SCHEMA = "marketworld-v14-layout-million-report-v2"
FAILURE_SCHEMA = "marketworld-v14-layout-million-failure-v1"
PILOT_SUMMARY_SCHEMA = "marketworld-v14-layout-million-pilot-summary-v3"
BATCH_SUMMARY_SCHEMA = "marketworld-v14-layout-million-batch-summary-v3"
FULL_SUMMARY_SCHEMA = "marketworld-v14-layout-million-full-matrix-summary-v3"
STATISTICAL_ANALYSIS_SCHEMA = "marketworld-v14-layout-million-statistics-v1"
SCREEN_PROOF = {
    "run_id": "49092073346",
    "request_id": "V14-LAYOUT-WINDOWS-FULL-100K-20261213-01",
    "benchmark_source_sha": "5941d589cbf1189ab782b04df3bc4d3d603f4989",
    "workflow_commit_sha": "7aa91e96b931451211d319165515ceed21290c49",
    "summary_sha256": "28258beea6a98da837699c08a8ace052f284e9176deb4807dba8932193d719f5",
    "artifact_id": "16674596915",
    "artifact_digest": "sha256:a70860faab017e03085f634e064d15edf612353582756a36c7aa1b762bd9eb35",
    "summary_schema": FULL_SCREEN_SUMMARY_SCHEMA,
}
WORKLOADS = ("matched", "resting", "cancel", "multi", "mixed")
IDENTIFIERS = ("short", "long")
CODECS = ("zstd-5", "zstd-19")
PLATFORMS = ("Windows",)
REPEATS = (1, 2)
MILLION_PAIRS = {
    "matched": 500_000,
    "resting": 1_000_000,
    "cancel": 500_000,
    "multi": 500_000,
    "mixed": 571_429,
}
PILOT_DIMENSIONS = {
    "workload": "resting",
    "identifiers": "long",
    "range_codec": "zstd-5",
}
MILLION_ONLY_PATH = "src/marketworld/benchmarks/v14_layout_million_certification.py"
MILLION_ONLY_WORKFLOW = ".github/workflows/v14-layout-million-certification.yml"
PINNED_SCREEN_MARKER = ".github/benchmark-requests/v14-checkpoint-layout-full-screen.json"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def validate_screen_summary(
    summary_bytes: bytes,
    *,
    proof: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Require the exact successful full-screen proof and its acceptance counts."""
    expected = SCREEN_PROOF if proof is None else proof
    digest = hashlib.sha256(summary_bytes).hexdigest()
    if digest != expected["summary_sha256"]:
        raise ValueError("100k full-layout summary SHA256 differs from the pinned screen")
    try:
        summary = json.loads(summary_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("100k full-layout summary is not valid JSON") from exc
    if not isinstance(summary, dict):
        raise ValueError("100k full-layout summary must be an object")
    if summary.get("schema") != expected["summary_schema"]:
        raise ValueError("100k prerequisite must use the full-layout summary schema")
    for key in ("request_id", "benchmark_source_sha", "workflow_commit_sha"):
        proof_key = key
        if summary.get(key) != expected[proof_key]:
            raise ValueError(f"100k full-layout summary {key} differs from pinned proof")
    if summary.get("platforms") != ["windows"]:
        raise ValueError("100k full-layout summary must be Windows-only")
    fixed_counts = {
        "case_count": 20,
        "sample_count": 40,
        "platform_group_count": 20,
        "expected_platform_group_count": 20,
        "repeat_count_per_platform_group": 2,
        "paired_comparison_count": 40,
        "expected_paired_comparison_count": 40,
        "raw_certification_count": 80,
        "expected_raw_certification_count": 80,
        "default_80pct_platform_groups": 13,
        "lab_80pct_platform_groups": 20,
    }
    for key, value in fixed_counts.items():
        if type(summary.get(key)) is not int or summary[key] != value:
            raise ValueError(f"100k full-layout summary has invalid {key}")
    groups = summary.get("layout_screen_by_group")
    if not isinstance(groups, list) or len(groups) != 20:
        raise ValueError("100k full-layout summary must include all 20 Windows groups")
    identities: set[tuple[str, str]] = set()
    default_clearing_groups = 0
    expected_cases = {str(case["case_id"]) for case in FULL_SCREEN_CASES}
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("100k full-layout platform group must be an object")
        case_id = group.get("case_id")
        platform_name = group.get("platform")
        if not isinstance(case_id, str) or not isinstance(platform_name, str):
            raise ValueError("100k full-layout group identity is incomplete")
        if case_id not in expected_cases:
            raise ValueError("100k full-layout group contains an unknown case")
        if not platform_name.casefold().startswith("windows"):
            raise ValueError("100k full-layout group platform must be Windows")
        identity = (case_id, "windows")
        if identity in identities:
            raise ValueError("100k full-layout group identity is invalid or duplicated")
        identities.add(identity)
        if group.get("lab_clears_80pct") is not True:
            raise ValueError("100k full-layout screen did not clear lab 80% for every group")
        default_clears = group.get("default_clears_80pct")
        if type(default_clears) is not bool:
            raise ValueError("100k full-layout group lacks a boolean default screen result")
        default_clearing_groups += int(default_clears)
    if default_clearing_groups != summary["default_80pct_platform_groups"]:
        raise ValueError("100k full-layout default screen count differs from its group evidence")
    if len(identities) != 20:
        raise ValueError("100k full-layout summary does not cover all 20 Windows cases")
    if {case_id for case_id, _platform in identities} != expected_cases:
        raise ValueError("100k full-layout summary is missing one or more fixed cases")
    expected_identities = {(case_id, "windows") for case_id in expected_cases}
    if identities != expected_identities:
        raise ValueError("100k full-layout summary must include Windows for every case")

    case_entries = summary.get("cases")
    if not isinstance(case_entries, list) or len(case_entries) != 20:
        raise ValueError("100k full-layout summary must include all 20 raw case reports")
    raw_certifications = 0
    case_entry_ids: set[str] = set()
    for case in case_entries:
        if not isinstance(case, dict):
            raise ValueError("100k full-layout raw case report must be an object")
        case_id = case.get("case_id")
        if not isinstance(case_id, str) or case_id not in expected_cases:
            raise ValueError("100k full-layout raw case report has an unknown identity")
        if case_id in case_entry_ids:
            raise ValueError("100k full-layout raw case report is duplicated")
        case_entry_ids.add(case_id)
        platforms_for_case = case.get("platforms")
        if not isinstance(platforms_for_case, list) or len(platforms_for_case) != 1:
            raise ValueError("100k full-layout raw case must contain one Windows platform")
        platform_entry = platforms_for_case[0]
        if not isinstance(platform_entry, dict):
            raise ValueError("100k full-layout raw platform report must be an object")
        platform_name = platform_entry.get("platform")
        if not isinstance(platform_name, str) or not platform_name.casefold().startswith("windows"):
            raise ValueError("100k full-layout raw platform report must be Windows")
        comparisons = platform_entry.get("comparisons")
        if not isinstance(comparisons, list) or len(comparisons) != 2:
            raise ValueError("100k full-layout raw case must contain two paired repetitions")
        repetitions: set[int] = set()
        for comparison in comparisons:
            if not isinstance(comparison, dict):
                raise ValueError("100k full-layout paired comparison must be an object")
            repetition = comparison.get("repetition")
            if type(repetition) is not int or repetition not in (1, 2) or repetition in repetitions:
                raise ValueError("100k full-layout paired repetitions are invalid or duplicated")
            repetitions.add(repetition)
            certifications = comparison.get("certifications")
            if not isinstance(certifications, dict) or set(certifications) != {"default", "lab"}:
                raise ValueError("100k full-layout paired comparison lacks both layouts")
            for layout in ("default", "lab"):
                certification = certifications[layout]
                report = certification.get("report") if isinstance(certification, dict) else None
                if not isinstance(report, dict):
                    raise ValueError("100k full-layout certification report is missing")
                if report.get("exact_semantic_evidence_match") is not True:
                    raise ValueError("100k full-layout semantic evidence did not match")
                if report.get("source_bytes_unchanged") is not True:
                    raise ValueError("100k full-layout source bytes changed during certification")
                arms = report.get("arms")
                arm = arms.get("v14") if isinstance(arms, dict) else None
                if (
                    not isinstance(arm, dict)
                    or arm.get("exact_independent_v8_state_match") is not True
                    or arm.get("source_bytes_unchanged") is not True
                ):
                    raise ValueError("100k full-layout independent state or source check failed")
                raw_certifications += 1
        if repetitions != {1, 2}:
            raise ValueError("100k full-layout raw case is missing a required repetition")
    if case_entry_ids != expected_cases or raw_certifications != 80:
        raise ValueError("100k full-layout raw certification evidence is incomplete")
    return summary


def validate_request(request: object) -> dict[str, Any]:
    """Validate a pilot or one uniquely identified full-matrix batch request."""
    if not isinstance(request, dict):
        raise ValueError("million V14 layout request must be an object")
    expected_keys = {
        "schema",
        "screen_run_id",
        "screen_request_id",
        "screen_source_sha",
        "screen_workflow_sha",
        "screen_summary_sha256",
        "mode",
        "workload",
        "identifiers",
        "range_codec",
        "repetition",
    }
    if set(request) != expected_keys:
        raise ValueError("million V14 layout request has missing or unknown fields")
    if request.get("schema") != REQUEST_SCHEMA:
        raise ValueError("unsupported million V14 layout request schema")
    pinned = {
        "screen_run_id": SCREEN_PROOF["run_id"],
        "screen_request_id": SCREEN_PROOF["request_id"],
        "screen_source_sha": SCREEN_PROOF["benchmark_source_sha"],
        "screen_workflow_sha": SCREEN_PROOF["workflow_commit_sha"],
        "screen_summary_sha256": SCREEN_PROOF["summary_sha256"],
    }
    for key, value in pinned.items():
        if request.get(key) != value:
            raise ValueError(f"million request {key} does not match the pinned full screen")
    mode = request.get("mode")
    if mode not in ("pilot", "batch"):
        raise ValueError("million request mode must be pilot or batch")
    dimensions = {
        "workload": request.get("workload"),
        "identifiers": request.get("identifiers"),
        "range_codec": request.get("range_codec"),
    }
    if dimensions["workload"] not in WORKLOADS:
        raise ValueError("unsupported million workload")
    if dimensions["identifiers"] not in IDENTIFIERS:
        raise ValueError("unsupported million identifier profile")
    if dimensions["range_codec"] not in CODECS:
        raise ValueError("unsupported million range codec")
    repetition = request.get("repetition")
    if type(repetition) is not int or repetition not in REPEATS:
        raise ValueError("million request repetition must be 1 or 2")
    if mode == "pilot" and (dimensions != PILOT_DIMENSIONS or repetition not in REPEATS):
        raise ValueError("pilot is fixed to long/resting/Zstd 5 with two repetitions")
    return dict(request)


FULL_AGGREGATE_REQUEST_SCHEMA = "marketworld-v14-layout-million-full-aggregate-request-v1"


def validate_full_aggregate_request(request: object) -> list[dict[str, Any]]:
    """Require one run id for every workload/identifier/codec batch, exactly once."""
    if not isinstance(request, dict) or set(request) != {"schema", "batches"}:
        raise ValueError("full aggregate request shape is invalid")
    if request.get("schema") != FULL_AGGREGATE_REQUEST_SCHEMA:
        raise ValueError("unsupported full aggregate request schema")
    batches = request.get("batches")
    if not isinstance(batches, list) or len(batches) != len(WORKLOADS) * len(IDENTIFIERS) * len(
        CODECS
    ):
        raise ValueError("full aggregate requires exactly 20 batch run entries")
    expected = {
        (workload, identifier, codec)
        for workload in WORKLOADS
        for identifier in IDENTIFIERS
        for codec in CODECS
    }
    seen: set[tuple[str, str, str]] = set()
    run_ids: set[str] = set()
    validated: list[dict[str, Any]] = []
    for item in batches:
        if not isinstance(item, dict) or set(item) != {
            "workload",
            "identifiers",
            "range_codec",
            "run_id",
        }:
            raise ValueError("full aggregate batch entry has missing or unknown fields")
        dimension = (item["workload"], item["identifiers"], item["range_codec"])
        run_id = item["run_id"]
        if dimension not in expected or dimension in seen:
            raise ValueError("full aggregate batch dimensions are unknown or duplicated")
        if (
            not isinstance(run_id, str)
            or not run_id.isdigit()
            or int(run_id) <= 0
            or run_id in run_ids
        ):
            raise ValueError("full aggregate run ids must be unique positive decimal strings")
        seen.add(dimension)
        run_ids.add(run_id)
        validated.append(dict(item))
    if seen != expected:
        raise ValueError("full aggregate is missing one or more batch dimensions")
    return validated


def validate_screen_run_metadata(
    run: object,
    workflow: object,
    artifacts: object,
) -> None:
    """Bind the pinned artifact to the exact successful full-screen workflow run."""
    if not isinstance(run, dict) or not isinstance(workflow, dict):
        raise ValueError("GitHub returned invalid pinned screen metadata")
    if (
        run.get("id") != int(SCREEN_PROOF["run_id"])
        or run.get("name") != "online-storage-workload-screen"
        or run.get("event") != "push"
        or run.get("head_branch") != "work/next-stage-observatory"
        or run.get("head_sha") != SCREEN_PROOF["workflow_commit_sha"]
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
        or run.get("head_branch") != "work/next-stage-observatory"
        or run.get("workflow_id") != workflow.get("id")
        or workflow.get("path") != ".github/workflows/online-storage-workload-screen.yml"
    ):
        raise ValueError("pinned run is not the successful full-layout screen workflow")
    if not isinstance(artifacts, list):
        raise ValueError("pinned screen run lacks its unexpired aggregate summary artifact")
    matching_artifacts = [
        artifact
        for artifact in artifacts
        if isinstance(artifact, dict)
        and artifact.get("name") == "v14-checkpoint-layout-cases-summary"
    ]
    if len(matching_artifacts) != 1 or matching_artifacts[0].get("expired") is not False:
        raise ValueError("pinned screen run lacks its unique unexpired aggregate summary artifact")
    artifact = matching_artifacts[0]
    if (
        str(artifact.get("id")) != SCREEN_PROOF["artifact_id"]
        or artifact.get("digest") != SCREEN_PROOF["artifact_digest"]
    ):
        raise ValueError("pinned screen aggregate artifact ID or digest differs")


def _github_json(url: str, token: str) -> dict[str, Any]:
    parsed = urlsplit(url)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("authenticated GitHub API URL has an invalid port") from exc
    if (
        parsed.scheme != "https"
        or parsed.hostname != "api.github.com"
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
    ):
        raise ValueError(
            "authenticated GitHub API requests must target api.github.com over HTTPS on port 443"
        )
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    opener = urllib.request.build_opener(_NoRedirect())
    with opener.open(request, timeout=45) as response:
        if response.geturl() != url:
            raise ValueError("GitHub API response URL changed unexpectedly")
        value = json.loads(response.read())
    if not isinstance(value, dict):
        raise ValueError("GitHub API returned a non-object response")
    return value


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


def _validate_artifact_blob_url(url: str) -> None:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    trusted_host = (
        host in {"objects.githubusercontent.com", "release-assets.githubusercontent.com"}
        or host.endswith(".blob.core.windows.net")
        or host.endswith(".actions.githubusercontent.com")
        or bool(re.fullmatch(r"github-production-[a-z0-9-]+\.s3\.amazonaws\.com", host))
    )
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or not trusted_host
        or not parsed.path
    ):
        raise ValueError("GitHub artifact redirect target is not a trusted HTTPS blob URL")


def _artifact_blob_request(url: str) -> urllib.request.Request:
    """Construct the second, deliberately unauthenticated artifact download request."""
    _validate_artifact_blob_url(url)
    return urllib.request.Request(url, headers={"Accept": "application/octet-stream"})


def validate_full_batch_run_metadata(
    run: object,
    workflow: object,
    artifacts: object,
    *,
    run_id: str,
    source_sha: str,
    expected_source_sha: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Validate a real successful batch run and its two Windows repeat artifacts."""
    if not isinstance(run, dict) or not isinstance(workflow, dict):
        raise ValueError("GitHub returned invalid full-matrix batch metadata")
    if (
        run.get("id") != int(run_id)
        or run.get("event") != "workflow_dispatch"
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
        or run.get("head_sha") != source_sha
        or source_sha != expected_source_sha
        or run.get("workflow_id") != workflow.get("id")
        or workflow.get("path") != MILLION_ONLY_WORKFLOW
    ):
        raise ValueError("full-matrix batch run is not a successful matching workflow run")
    if not isinstance(artifacts, list):
        raise ValueError("GitHub returned invalid batch artifact metadata")
    found: dict[str, dict[str, Any]] = {}
    summary_artifact: dict[str, Any] | None = None
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        name = artifact.get("name")
        if isinstance(name, str) and name.startswith("v14-layout-million-"):
            if name == "v14-layout-million-summary":
                if summary_artifact is not None:
                    raise ValueError("full-matrix batch has duplicate summary artifacts")
                digest = artifact.get("digest")
                if (
                    artifact.get("expired") is not False
                    or not isinstance(digest, str)
                    or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                ):
                    raise ValueError("batch summary artifact is expired or lacks SHA256 metadata")
                summary_artifact = artifact
                continue
            if not re.fullmatch(r"v14-layout-million-windows-latest-r[12]", name):
                raise ValueError("full-matrix batch contains an unexpected report artifact")
            if name in found or artifact.get("expired") is not False:
                raise ValueError("full-matrix batch has duplicate or expired report artifacts")
            digest = artifact.get("digest")
            if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                raise ValueError("GitHub batch artifact lacks a verifiable SHA256 digest")
            found[name] = artifact
    expected = {
        f"v14-layout-million-windows-latest-r{repeat}"
        for repeat in REPEATS
    }
    if set(found) != expected:
        raise ValueError("full-matrix batch must contain exactly two Windows repeat artifacts")
    if summary_artifact is None:
        raise ValueError("full-matrix batch lacks its aggregate summary artifact")
    return [found[name] for name in sorted(expected)], summary_artifact


def _download_artifact_archive(
    artifact: dict[str, Any],
    *,
    repository: str,
    headers: dict[str, str],
) -> bytes:
    url = artifact.get("archive_download_url")
    if not isinstance(url, str) or not url.startswith(
        f"https://api.github.com/repos/{repository}/actions/artifacts/"
    ):
        raise ValueError("GitHub artifact lacks a same-repository archive URL")
    api_request = urllib.request.Request(url, headers=headers)
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(api_request, timeout=45):
            raise ValueError("GitHub artifact API did not return a redirect")
    except urllib.error.HTTPError as redirect:
        if redirect.code not in (301, 302, 303, 307, 308):
            raise ValueError("GitHub artifact API download request failed") from redirect
        blob_url = redirect.headers.get("Location")
        if not isinstance(blob_url, str):
            raise ValueError("GitHub artifact API redirect lacks a Location") from redirect
    blob_request = _artifact_blob_request(blob_url)
    blob_opener = urllib.request.build_opener(_NoRedirect())
    with blob_opener.open(blob_request, timeout=180) as response:
        archive_bytes = response.read(20 * 1024 * 1024 + 1)
    if not isinstance(archive_bytes, bytes):
        raise ValueError("GitHub artifact download did not return bytes")
    if len(archive_bytes) > 20 * 1024 * 1024:
        raise ValueError("batch artifact archive exceeds the 20 MiB safety limit")
    archive_sha = hashlib.sha256(archive_bytes).hexdigest()
    if artifact.get("digest") != f"sha256:{archive_sha}":
        raise ValueError("downloaded batch artifact archive digest mismatch")
    return archive_bytes


def _read_json_artifact(
    archive_bytes: bytes, expected_filename: str
) -> tuple[dict[str, Any], bytes]:
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        if (
            len(entries) != 1
            or Path(entries[0].filename).name != expected_filename
            or entries[0].file_size > 16 * 1024 * 1024
        ):
            raise ValueError("batch artifact contents are unexpected or oversized")
        raw = archive.read(entries[0])
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("batch artifact JSON is not an object")
    return value, raw


def fetch_full_matrix_reports(
    request: object,
    *,
    repository: str,
    token: str,
    expected_source_sha: str,
    output_dir: Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Download 20 authenticated GitHub batch artifacts with pinned archive digests."""
    batches = validate_full_aggregate_request(request)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("GitHub repository must be owner/name")
    if not re.fullmatch(r"[0-9a-f]{40}", expected_source_sha):
        raise ValueError("full aggregate source SHA must be a full Git commit hash")
    output_dir.mkdir(parents=True, exist_ok=False)
    all_reports: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []
    encoded_repo = repository
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    source_shas: set[str] = set()
    for batch in batches:
        run_id = str(batch["run_id"])
        run = _github_json(
            f"https://api.github.com/repos/{encoded_repo}/actions/runs/{run_id}", token
        )
        workflow_id = run.get("workflow_id")
        if type(workflow_id) is not int:
            raise ValueError("batch run does not identify its workflow")
        workflow = _github_json(
            f"https://api.github.com/repos/{encoded_repo}/actions/workflows/{workflow_id}", token
        )
        source_sha = run.get("head_sha")
        if not isinstance(source_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", source_sha):
            raise ValueError("batch run source SHA is invalid")
        if source_sha != expected_source_sha:
            raise ValueError("batch source SHA differs from the full-aggregate workflow source")
        source_shas.add(source_sha)
        artifacts_page = _github_json(
            f"https://api.github.com/repos/{encoded_repo}/actions/runs/{run_id}/artifacts?per_page=100",
            token,
        )
        artifacts = artifacts_page.get("artifacts")
        selected, summary_artifact = validate_full_batch_run_metadata(
            run,
            workflow,
            artifacts,
            run_id=run_id,
            source_sha=source_sha,
            expected_source_sha=expected_source_sha,
        )
        for artifact in selected:
            name = str(artifact["name"])
            archive_bytes = _download_artifact_archive(
                artifact, repository=repository, headers=headers
            )
            report, raw = _read_json_artifact(archive_bytes, "v14-layout-million-report.json")
            request_obj = validate_request(report.get("request"))
            if (
                request_obj["mode"] != "batch"
                or request_obj["workload"] != batch["workload"]
                or request_obj["identifiers"] != batch["identifiers"]
                or request_obj["range_codec"] != batch["range_codec"]
                or report.get("certification_run_id") != run_id
                or report.get("certification_source_sha") != source_sha
            ):
                raise ValueError(
                    "batch report request/run provenance differs from its GitHub entry"
                )
            # Verify every report's platform/repeat agrees with its artifact name.
            os_expected = "Windows"
            repeat_expected = int(name.rsplit("r", 1)[1])
            if (
                not str(report.get("platform", "")).casefold().startswith(os_expected.casefold())
                or request_obj["repetition"] != repeat_expected
            ):
                raise ValueError("batch report identity differs from its GitHub artifact name")
            report_path = output_dir / f"{run_id}-{name}.json"
            report_path.write_bytes(raw)
            all_reports.append(report)
            provenance.append(
                {
                    "run_id": run_id,
                    "artifact_id": artifact.get("id"),
                    "artifact_name": name,
                    "artifact_digest": artifact["digest"],
                    "report_sha256": hashlib.sha256(raw).hexdigest(),
                    "workload": batch["workload"],
                    "identifiers": batch["identifiers"],
                    "range_codec": batch["range_codec"],
                    "source_sha": source_sha,
                }
            )
        summary_bytes = _download_artifact_archive(
            summary_artifact, repository=repository, headers=headers
        )
        batch_summary, summary_raw = _read_json_artifact(
            summary_bytes, "v14-layout-million-summary.json"
        )
        expected_batch_schema = BATCH_SUMMARY_SCHEMA
        if (
            batch_summary.get("schema") != expected_batch_schema
            or batch_summary.get("full_matrix_certified") is not False
            or batch_summary.get("cell_count") != 2
            or batch_summary.get("required_cell_count") != 2
            or batch_summary.get("pilot") is not False
            or not isinstance(batch_summary.get("reports"), list)
            or len(batch_summary["reports"]) != 2
        ):
            raise ValueError("batch summary artifact has invalid schema or cell count")
        for batch_report in batch_summary["reports"]:
            if not isinstance(batch_report, dict):
                raise ValueError("batch summary contains an invalid report")
            batch_request = validate_request(batch_report.get("request"))
            if (
                batch_request["mode"] != "batch"
                or batch_request["workload"] != batch["workload"]
                or batch_request["identifiers"] != batch["identifiers"]
                or batch_request["range_codec"] != batch["range_codec"]
                or batch_report.get("certification_run_id") != run_id
                or batch_report.get("certification_source_sha") != source_sha
            ):
                raise ValueError("batch summary artifact provenance differs from its run")
        provenance.append(
            {
                "run_id": run_id,
                "artifact_id": summary_artifact.get("id"),
                "artifact_name": summary_artifact["name"],
                "artifact_digest": summary_artifact["digest"],
                "report_sha256": hashlib.sha256(summary_raw).hexdigest(),
                "workload": batch["workload"],
                "identifiers": batch["identifiers"],
                "range_codec": batch["range_codec"],
                "source_sha": source_sha,
            }
        )
    if len(source_shas) != 1:
        raise ValueError("full matrix batch runs use different certification source commits")
    return all_reports, provenance


def validate_screen_compatible_paths(changed_paths: Sequence[str]) -> None:
    """Allow only isolated million tooling after the screen's measured code SHA."""
    allowed = {
        MILLION_ONLY_PATH,
        MILLION_ONLY_WORKFLOW,
        PINNED_SCREEN_MARKER,
        "README.md",
        "tests/test_v14_layout_million_certification.py",
        "tests/test_local_preview_integration.py",
    }
    violations = []
    for path in changed_paths:
        if path in allowed or path.startswith("docs/"):
            continue
        violations.append(path)
    if violations:
        raise ValueError(
            "screen-dependent market/storage/builder code changed after full screen: "
            + ", ".join(sorted(violations))
        )


def validate_screen_marker(marker: object) -> None:
    if not isinstance(marker, dict) or set(marker) != {
        "schema",
        "base_code_sha",
        "request_id",
        "repeats",
        "checkpoint_layouts",
    }:
        raise ValueError("pinned full-screen marker has missing or unknown fields")
    if (
        marker.get("schema") != "marketworld-v14-checkpoint-layout-full-screen-request-v1"
        or marker.get("base_code_sha") != SCREEN_PROOF["benchmark_source_sha"]
        or marker.get("request_id") != SCREEN_PROOF["request_id"]
        or marker.get("repeats") != 2
        or marker.get("checkpoint_layouts") != ["default", "lab-reservation-history-v1"]
    ):
        raise ValueError("current full-screen marker differs from the pinned prerequisite")


def validate_screen_source_compatibility(
    *,
    current_sha: str,
    repository_root: Path,
) -> None:
    """Require the pinned screen to be an ancestor with unchanged measured code."""
    if not re.fullmatch(r"[0-9a-f]{40}", current_sha):
        raise ValueError("current certification source SHA must be a full Git SHA")
    screen_sha = SCREEN_PROOF["benchmark_source_sha"]
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository_root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if head != current_sha:
        raise ValueError("million certification must use the exact clean GitHub source commit")
    ancestor = subprocess.run(
        ["git", "merge-base", "--is-ancestor", screen_sha, current_sha],
        cwd=repository_root,
        check=False,
        capture_output=True,
        text=True,
    )
    if ancestor.returncode != 0:
        raise ValueError("pinned full-layout screen source is not an ancestor")
    changed = subprocess.run(
        ["git", "diff", "--name-only", screen_sha, current_sha],
        cwd=repository_root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    validate_screen_compatible_paths(changed)
    marker = json.loads((repository_root / PINNED_SCREEN_MARKER).read_text(encoding="utf-8"))
    validate_screen_marker(marker)


def validate_pinned_screen_run_from_github(*, repository: str, token: str) -> None:
    """Fetch GitHub run/workflow/artifact metadata before downloading the proof JSON."""
    if not repository or not token:
        raise ValueError("GitHub repository and token are required to validate the screen run")

    api = f"https://api.github.com/repos/{repository}"
    run = _github_json(f"{api}/actions/runs/{SCREEN_PROOF['run_id']}", token)
    workflow = _github_json(f"{api}/actions/workflows/online-storage-workload-screen.yml", token)
    artifact_payload = _github_json(
        f"{api}/actions/runs/{SCREEN_PROOF['run_id']}/artifacts?per_page=100", token
    )
    validate_screen_run_metadata(run, workflow, artifact_payload.get("artifacts"))


def make_request(
    *,
    mode: str,
    workload: str,
    identifiers: str,
    range_codec: str,
    repetition: int,
) -> dict[str, Any]:
    return validate_request(
        {
            "schema": REQUEST_SCHEMA,
            "screen_run_id": SCREEN_PROOF["run_id"],
            "screen_request_id": SCREEN_PROOF["request_id"],
            "screen_source_sha": SCREEN_PROOF["benchmark_source_sha"],
            "screen_workflow_sha": SCREEN_PROOF["workflow_commit_sha"],
            "screen_summary_sha256": SCREEN_PROOF["summary_sha256"],
            "mode": mode,
            "workload": workload,
            "identifiers": identifiers,
            "range_codec": range_codec,
            "repetition": repetition,
        }
    )


def expected_actions(workload: str, pairs: int) -> int:
    if workload not in MILLION_PAIRS:
        raise ValueError("unsupported V14 layout million workload")
    if type(pairs) is not int or pairs != MILLION_PAIRS[workload]:
        raise ValueError("million certification must use the fixed pair count for its workload")
    actions, _fills = online._workload_totals(pairs, workload)
    if actions < 1_000_000:
        raise ValueError("V14 layout finalist requires at least one million durable actions")
    return actions


def _stage_peak(stages: dict[str, dict[str, Any]], names: Sequence[str], field: str) -> int:
    values = [stages[name].get(field) for name in names]
    if any(type(value) is not int or value <= 0 for value in values):
        raise ValueError(f"required worker {field} is missing")
    return max(cast_int(value) for value in values)


def cast_int(value: object) -> int:
    if type(value) is not int:
        raise ValueError("invalid integer measurement")
    return value


_PROJECTION_FIELDS = (
    "workload",
    "v8_source_file_family_bytes",
    "v8_source_sha256",
    "arms",
    "file_family_reduction_percent_vs_v8",
    "candidate_gates",
    "gates",
    "sampled_workspace_peak_bytes",
    "max_stage_peak_rss_bytes",
)


def _projection_from_stages(report: dict[str, Any]) -> dict[str, Any]:
    """Rebuild all decision fields from raw worker stage results and measurements."""
    stages = report.get("stages")
    if not isinstance(stages, dict) or set(stages) != {
        "generate-v8",
        "online-v14-default",
        "verify-v14-default",
        "online-v14-lab",
        "verify-v14-lab",
    }:
        raise ValueError("raw million stage set is incomplete or contains unknown stages")
    generated_stage = stages["generate-v8"]
    generated = generated_stage.get("result")
    if not isinstance(generated, dict) or generated_stage.get("stage") != "generate-v8":
        raise ValueError("raw V8 generation stage is invalid")
    source_sha = generated.get("source_sha256")
    if not isinstance(source_sha, str) or not _SHA256_RE.fullmatch(source_sha):
        raise ValueError("raw V8 generation stage lacks source SHA256")
    v8_bytes = cast_int(generated.get("file_family_bytes"))
    if v8_bytes <= 0:
        raise ValueError("raw V8 generation stage has invalid file-family size")
    workload = {
        "pairs": cast_int(
            report["request"].get("pairs", MILLION_PAIRS[str(report["request"]["workload"])])
        ),
        "durable_actions": expected_actions(
            str(report["request"]["workload"]),
            MILLION_PAIRS[str(report["request"]["workload"])],
        ),
        "fills": cast_int(generated.get("fills")),
        "scenario": report["request"]["workload"],
        "identifiers": report["request"]["identifiers"],
        "range_codec": report["request"]["range_codec"],
        "source_head_hash": generated.get("source_head_hash"),
        "live_state_fingerprint": generated.get("live_state_fingerprint"),
        "head_sequence": cast_int(generated.get("head_sequence")),
    }
    arms: dict[str, dict[str, Any]] = {}
    verified: dict[str, dict[str, Any]] = {}
    for name, layout in (("v14-default", "default"), ("v14-lab", "lab-reservation-history-v1")):
        online_name = f"online-{name}"
        verify_name = f"verify-{name}"
        online_stage = stages[online_name]
        verify_stage = stages[verify_name]
        if (
            online_stage.get("stage") != "online-v14"
            or verify_stage.get("stage") != "verify-v14"
            or online_stage.get("checkpoint_layout") != layout
            or verify_stage.get("checkpoint_layout") != layout
            or online_stage.get("logical_candidate") != name
            or verify_stage.get("logical_candidate") != name
        ):
            raise ValueError("raw worker stage layout/candidate annotations are inconsistent")
        online_result = online_stage.get("result")
        verify_result = verify_stage.get("result")
        if not isinstance(online_result, dict) or not isinstance(verify_result, dict):
            raise ValueError("raw online/verify result is missing")
        verify_arm = verify_result.get("arms", {}).get("v14")
        diagnostics = online_stage.get("post_restore_sqlite_storage_diagnostics")
        if not isinstance(verify_arm, dict) or not isinstance(diagnostics, dict):
            raise ValueError("raw verify arm or storage diagnostics is missing")
        rss = max(
            cast_int(online_stage.get("peak_rss_bytes")),
            cast_int(verify_stage.get("peak_rss_bytes")),
        )
        workspace = max(
            cast_int(online_stage.get("sampled_workspace_peak_bytes")),
            cast_int(verify_stage.get("sampled_workspace_peak_bytes")),
        )
        arm = dict(online_result)
        arm["sqlite_storage_diagnostics"] = diagnostics
        arm.update(
            {
                "exact_independent_v8_state_match": verify_arm.get(
                    "exact_independent_v8_state_match"
                ),
                "exact_raw_evidence_match": verify_arm.get("exact_raw_evidence_match"),
                "exact_semantic_evidence_match": verify_arm.get("exact_semantic_evidence_match"),
                "candidate_bytes_unchanged": verify_arm.get("candidate_bytes_unchanged"),
                "independent_recovery_seconds": verify_arm.get("independent_recovery_seconds"),
                "live_state_fingerprint": verify_arm.get("live_state_fingerprint"),
                "v8_source_head_hash": generated.get("source_head_hash"),
                "verified_candidate_head_hash": verify_arm.get("source_head_hash"),
                "source_bytes_unchanged": verify_result.get("source_bytes_unchanged"),
                "checkpoint_layout": layout,
                "candidate_database": f"online-{name}.sqlite3",
                "v8_source_sha256": source_sha,
                "peak_rss_bytes": rss,
                "sampled_workspace_peak_bytes": workspace,
                "candidate_chain_verified": verify_result.get("verified"),
            }
        )
        arms[name] = arm
        verified[name] = {
            **verify_arm,
            "source_bytes_unchanged": verify_result.get("source_bytes_unchanged"),
        }
    reductions = {
        name: 100.0 * (v8_bytes - cast_int(arm["retained_file_family_bytes"])) / v8_bytes
        for name, arm in arms.items()
    }
    candidate_checks = {
        name: {
            "file_family_le_20pct_of_v8": cast_int(arm["retained_file_family_bytes"]) * 5
            <= v8_bytes,
            "exact_independent_state_match": arm["exact_independent_v8_state_match"] is True,
            "evidence_equivalent": arm["exact_raw_evidence_match"] is True
            if name == "v14-default"
            else arm["exact_semantic_evidence_match"] is True,
            "candidate_chain_verified": arm["candidate_chain_verified"] is True,
            "source_unchanged": arm["source_bytes_unchanged"] is True,
            "candidate_unchanged": arm["candidate_bytes_unchanged"] is True,
            "peak_rss_le_1gb": cast_int(arm["peak_rss_bytes"])
            <= online.MAX_SAMPLED_WORKSPACE_BYTES,
            "sampled_workspace_le_1gb": cast_int(arm["sampled_workspace_peak_bytes"])
            <= online.MAX_SAMPLED_WORKSPACE_BYTES,
        }
        for name, arm in arms.items()
    }
    stage_rss = [cast_int(stage.get("peak_rss_bytes")) for stage in stages.values()]
    workspace_peak = max(
        cast_int(stage.get("sampled_workspace_peak_bytes")) for stage in stages.values()
    )
    gates = {
        **{
            f"{name}_{gate}": passed
            for name, values in candidate_checks.items()
            for gate, passed in values.items()
        },
        "v8_source_unchanged": all(
            arm.get("source_bytes_unchanged") is True for arm in arms.values()
        ),
        "same_v8_source_hash_for_both_layouts": all(
            arm.get("v8_source_sha256") == source_sha for arm in arms.values()
        ),
        "same_v8_head_and_state": all(
            _heads_match(name, arms[name], verified[name], generated)
            and verified[name].get("live_state_fingerprint")
            == generated.get("live_state_fingerprint")
            for name in arms
        ),
        "all_worker_stage_peak_rss_available": all(value > 0 for value in stage_rss),
        "all_worker_stage_peak_rss_le_1gb": all(
            value <= online.MAX_SAMPLED_WORKSPACE_BYTES for value in stage_rss
        ),
        "sampled_workspace_peak_le_1gb": workspace_peak <= online.MAX_SAMPLED_WORKSPACE_BYTES,
    }
    return {
        "workload": workload,
        "v8_source_file_family_bytes": v8_bytes,
        "v8_source_sha256": source_sha,
        "arms": arms,
        "file_family_reduction_percent_vs_v8": reductions,
        "candidate_gates": candidate_checks,
        "gates": gates,
        "sampled_workspace_peak_bytes": workspace_peak,
        "max_stage_peak_rss_bytes": max(stage_rss),
    }


def validate_report_projection(report: dict[str, Any]) -> None:
    projection = _projection_from_stages(report)
    expected_sha = hashlib.sha256(
        json.dumps(projection, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()
    if report.get("stage_projection_sha256") != expected_sha:
        raise ValueError("million report stage projection hash does not match raw stages")
    for field in _PROJECTION_FIELDS:
        if report.get(field) != projection[field]:
            raise ValueError(f"million report top-level {field} differs from raw stages")


def _move_candidate_family(root: Path, source_stem: str, destination_stem: str) -> Path:
    moved = False
    destination = root / destination_stem
    for suffix in online.FILE_FAMILY_SUFFIXES:
        source_path = root / f"{source_stem}{suffix}"
        if source_path.exists():
            source_path.replace(root / f"{destination_stem}{suffix}")
            moved = True
    if not moved:
        raise RuntimeError(f"candidate file family is missing at {source_stem}")
    return destination


def _validate_report_evidence(report: dict[str, Any], request: dict[str, Any]) -> None:
    if report.get("selected_candidates") != ["v14-default", "v14-lab"]:
        raise ValueError("million report does not contain exactly the V14 layout pair")
    if report.get("durability") != "SQLite DELETE journal / FULL synchronous":
        raise ValueError("million report durability differs from FULL/DELETE")
    if report.get("same_v8_source_used_for_both_layouts") is not True:
        raise ValueError("million report does not bind both layouts to one V8 source")
    run_id = report.get("certification_run_id")
    attempt = report.get("certification_run_attempt")
    source_sha = report.get("certification_source_sha")
    if (
        not isinstance(run_id, str)
        or not run_id.isdigit()
        or int(run_id) <= 0
        or not isinstance(attempt, str)
        or not attempt.isdigit()
        or int(attempt) <= 0
        or not isinstance(source_sha, str)
        or not re.fullmatch(r"[0-9a-f]{40}", source_sha)
    ):
        raise ValueError("million report lacks certification run/source provenance")
    workload = report.get("workload")
    if not isinstance(workload, dict):
        raise ValueError("million report workload evidence is missing")
    if (
        workload.get("scenario") != request["workload"]
        or workload.get("identifiers") != request["identifiers"]
        or workload.get("range_codec") != request["range_codec"]
        or type(workload.get("pairs")) is not int
        or type(workload.get("fills")) is not int
        or type(workload.get("durable_actions")) is not int
        or workload["durable_actions"] < 1_000_000
        or type(workload.get("head_sequence")) is not int
        or not isinstance(workload.get("source_head_hash"), str)
        or not isinstance(workload.get("live_state_fingerprint"), str)
    ):
        raise ValueError("million report workload evidence differs from its request")
    if workload["pairs"] != MILLION_PAIRS[str(workload["scenario"])]:
        raise ValueError("million report does not use the fixed workload pair count")
    actions, fills = online._workload_totals(
        int(workload["pairs"]),
        str(workload["scenario"]),
    )
    if actions != workload["durable_actions"] or fills != workload["fills"]:
        raise ValueError("million report action/fill totals differ from the requested workload")
    arms = report.get("arms")
    expected_arms = {"v14-default", "v14-lab"}
    if not isinstance(arms, dict) or set(arms) != expected_arms:
        raise ValueError("million report is missing one of the V14 layout candidates")
    candidate_gates = report.get("candidate_gates")
    required_gates = {
        "file_family_le_20pct_of_v8",
        "exact_independent_state_match",
        "evidence_equivalent",
        "candidate_chain_verified",
        "source_unchanged",
        "candidate_unchanged",
        "peak_rss_le_1gb",
        "sampled_workspace_le_1gb",
    }
    if not isinstance(candidate_gates, dict) or set(candidate_gates) != expected_arms:
        raise ValueError("million report lacks per-candidate gate details")
    v8_bytes = report.get("v8_source_file_family_bytes")
    if type(v8_bytes) is not int or v8_bytes <= 0:
        raise ValueError("million report V8 file-family size is invalid")
    peak_rss = report.get("max_stage_peak_rss_bytes")
    workspace_peak = report.get("sampled_workspace_peak_bytes")
    if (
        type(peak_rss) is not int
        or peak_rss <= 0
        or peak_rss > online.MAX_SAMPLED_WORKSPACE_BYTES
        or type(workspace_peak) is not int
        or workspace_peak < 0
        or workspace_peak > online.MAX_SAMPLED_WORKSPACE_BYTES
    ):
        raise ValueError("million report global RSS/workspace gate is invalid")
    v8_sha256 = report.get("v8_source_sha256")
    if not isinstance(v8_sha256, str) or not _SHA256_RE.fullmatch(v8_sha256):
        raise ValueError("million report immutable V8 source hash is invalid")
    for name, arm in arms.items():
        if not isinstance(arm, dict):
            raise ValueError(f"million report arm {name} is invalid")
        gates = candidate_gates.get(name)
        if not isinstance(gates, dict) or set(gates) != required_gates or not all(gates.values()):
            raise ValueError(f"million report arm {name} has failed or missing gates")
        retained = arm.get("retained_file_family_bytes")
        if type(retained) is not int or retained < 0 or retained * 5 > v8_bytes:
            raise ValueError(f"million report arm {name} fails the complete-file-family gate")
        layout = "default" if name == "v14-default" else "lab-reservation-history-v1"
        if (
            arm.get("checkpoint_layout") != layout
            or arm.get("exact_independent_v8_state_match") is not True
            or arm.get("candidate_chain_verified") is not True
            or arm.get("source_bytes_unchanged") is not True
            or arm.get("candidate_bytes_unchanged") is not True
            or arm.get("live_state_fingerprint") != workload["live_state_fingerprint"]
            or arm.get("v8_source_head_hash") != workload["source_head_hash"]
            or not isinstance(arm.get("source_head_hash"), str)
            or arm.get("v8_source_sha256") != v8_sha256
            or type(arm.get("peak_rss_bytes")) is not int
            or arm["peak_rss_bytes"] <= 0
            or arm["peak_rss_bytes"] > online.MAX_SAMPLED_WORKSPACE_BYTES
            or type(arm.get("sampled_workspace_peak_bytes")) is not int
            or arm["sampled_workspace_peak_bytes"] < 0
            or arm["sampled_workspace_peak_bytes"] > online.MAX_SAMPLED_WORKSPACE_BYTES
        ):
            raise ValueError(f"million report arm {name} fails recovery/resource evidence")
        expected_evidence = (
            arm.get("exact_raw_evidence_match") is True
            if name == "v14-default"
            else arm.get("exact_semantic_evidence_match") is True
        )
        if not expected_evidence:
            raise ValueError(f"million report arm {name} fails its required evidence comparison")
        if name == "v14-default" and arm["source_head_hash"] != workload["source_head_hash"]:
            raise ValueError("default V14 raw evidence head differs from the V8 source")


def separate_resource_usage(
    stages: dict[str, dict[str, Any]],
    arms: dict[str, dict[str, Any]],
    *,
    reference_file_family_bytes: int,
    workspace_peak_bytes: int,
) -> dict[str, Any]:
    """Report the V8 reference and the candidate engines as separate consumers.

    The reference generator is part of the pipeline but not part of the storage
    being certified; folding its resident set and file family into the candidate's
    numbers would credit the compatibility reference's cost to the layout.
    """
    reference = {
        name: int(data["peak_rss_bytes"])
        for name, data in stages.items() if name.startswith("generate-")
    }
    candidate = {
        name: int(data["peak_rss_bytes"])
        for name, data in stages.items() if not name.startswith("generate-")
    }
    return {
        "reference_peak_rss_bytes": max(reference.values(), default=0),
        "candidate_peak_rss_bytes": max(candidate.values(), default=0),
        "reference_stage_names": sorted(reference),
        "candidate_stage_names": sorted(candidate),
        "reference_file_family_bytes": int(reference_file_family_bytes),
        "candidate_retained_file_family_bytes": {
            name: int(arm["retained_file_family_bytes"]) for name, arm in arms.items()
        },
        "workspace_peak_bytes": int(workspace_peak_bytes),
        "note": (
            "The V8 reference generator is measured and reported separately from the "
            "candidate engines: its RSS and file family are properties of the "
            "compatibility reference, not of the storage being certified. Both are "
            "still gated by the same thresholds today; this block makes the split "
            "explicit so a reader does not attribute the reference's cost to a "
            "candidate."
        ),
    }


def _heads_match(
    name: str, arm: dict[str, Any], verified: dict[str, Any], generated: dict[str, Any]
) -> bool:
    # The independent reader reports the candidate chain, including its own marker.
    head = arm.get("source_head_hash")
    return (
        isinstance(head, str)
        and bool(head)
        and isinstance(generated.get("source_head_hash"), str)
        and bool(generated.get("source_head_hash"))
        and head == verified.get("source_head_hash")
        and type(arm.get("head_sequence")) is int
        and arm["head_sequence"] == generated.get("head_sequence")
        and arm_reproduces_v8_head(name, verified, generated)
    )


def arm_reproduces_v8_head(name: str, verified: dict[str, Any], generated: dict[str, Any]) -> bool:
    """Whether an arm must reproduce the V8 chain head exactly.

    The default writer has no reason to differ, so it must match byte for byte.
    The reservation-history layout deliberately changes checkpoint marker
    payloads, so once it actually writes a checkpoint its chain head differs by
    design; it is accepted when the evidence is semantically equal and the source
    is unchanged, which is the same rule the per-arm evidence gate applies. Before
    this rule existed the lab arm failed the moment it used the feature it exists
    to test, and passed only when the checkpoint was skipped.
    """
    if verified.get("source_head_hash") == generated.get("source_head_hash"):
        return True
    if name != "v14-lab":
        return False
    return (
        verified.get("exact_semantic_evidence_match") is True
        and verified.get("source_bytes_unchanged") is True
    )


def certify_pair(
    root: Path,
    *,
    request: dict[str, Any],
    pairs: int | None = None,
    screen_summary_bytes: bytes,
) -> dict[str, Any]:
    """Fail-closed million entry: attest the screen before invoking the worker chain."""
    # This isolated entry point is the only route to the lab layout at million scale.
    # It does not call the general small-scale certification entry point or skip its
    # checks; it requires the pinned full-screen artifact and verifies million shape first.
    validated = validate_request(request)
    screen = validate_screen_summary(screen_summary_bytes)
    workload = str(validated["workload"])
    pair_count = MILLION_PAIRS[workload] if pairs is None else pairs
    actions = expected_actions(workload, pair_count)
    if type(validated["repetition"]) is not int:
        raise ValueError("invalid repetition")
    current_sha = os.environ.get("GITHUB_SHA")
    repository = os.environ.get("GITHUB_REPOSITORY")
    token = os.environ.get("GITHUB_TOKEN")
    if not current_sha or not repository or not token:
        raise ValueError(
            "million pair certification requires GitHub source and pinned-screen attestation"
        )
    validate_screen_source_compatibility(
        current_sha=current_sha,
        repository_root=Path.cwd(),
    )
    validate_pinned_screen_run_from_github(repository=repository, token=token)
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)

    progress = {"stage": "generate-v8"}
    try:
        return _certify_attested_pair(
            root, validated, screen, pair_count=pair_count, actions=actions, progress=progress,
        )
    except Exception:
        # Preserve the original failure even when a full disk prevents publishing diagnostics.
        # The fixed stage label is safe to store; exception text may contain paths or data.
        try:
            _publish_pair_failure(root, validated, progress["stage"])
        except OSError:
            pass
        raise


def _publish_pair_failure(root: Path, request: dict[str, Any], stage: str) -> None:
    diagnostic = {
        "schema": FAILURE_SCHEMA,
        "status": "failed",
        "stage": stage,
        "request": request,
        "certification_source_sha": os.environ.get("GITHUB_SHA"),
        "certification_run_id": os.environ.get("GITHUB_RUN_ID"),
        "certification_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
    }
    target = root / "v14-layout-million-failure.json"
    temporary = target.with_suffix(".tmp")
    with temporary.open("x", encoding="utf-8") as output:
        output.write(json.dumps(diagnostic, sort_keys=True, allow_nan=False) + "\n")
    temporary.replace(target)


def _certify_attested_pair(
    root: Path,
    validated: dict[str, Any],
    screen: dict[str, Any],
    *,
    pair_count: int,
    actions: int,
    progress: dict[str, str],
) -> dict[str, Any]:
    workload = str(validated["workload"])
    identifiers = str(validated["identifiers"])
    codec = str(validated["range_codec"])
    stages: dict[str, dict[str, Any]] = {}
    stages["generate-v8"] = online._run_stage(
        "generate-v8",
        root,
        pair_count,
        identifiers,
        workload=workload,
    )
    progress["stage"] = "v8-source-fingerprint"
    generated = stages["generate-v8"]["result"]
    v8_path = root / "v8.sqlite3"
    v8_sha256 = online._sha256(v8_path)
    generated["source_sha256"] = v8_sha256
    arms: dict[str, dict[str, Any]] = {}
    verified: dict[str, dict[str, Any]] = {}
    for name, layout in (
        ("v14-default", "default"),
        ("v14-lab", "lab-reservation-history-v1"),
    ):
        online_stage = f"online-{name}"
        verify_stage = f"verify-{name}"
        progress["stage"] = online_stage
        stages[online_stage] = online._run_stage(
            "online-v14",
            root,
            pair_count,
            identifiers,
            locator_fanout=8,
            range_codec=codec,
            workload=workload,
            checkpoint_layout=layout,
        )
        stages[online_stage]["logical_candidate"] = name
        stages[online_stage]["checkpoint_layout"] = layout
        candidate_name = f"online-{name}.sqlite3"
        _move_candidate_family(root, "online-v14.sqlite3", candidate_name)
        _move_candidate_family(root, candidate_name, "online-v14.sqlite3")
        progress["stage"] = verify_stage
        stages[verify_stage] = online._run_stage(
            "verify-v14",
            root,
            pair_count,
            identifiers,
            workload=workload,
            checkpoint_layout=layout,
        )
        stages[verify_stage]["logical_candidate"] = name
        stages[verify_stage]["checkpoint_layout"] = layout
        progress["stage"] = f"preserve-evidence-{name}"
        arm = dict(stages[online_stage]["result"])
        check = stages[verify_stage]["result"]["arms"]["v14"]
        candidate = _move_candidate_family(root, "online-v14.sqlite3", candidate_name)
        if not candidate.is_file():
            raise RuntimeError(f"candidate {name} disappeared before diagnostics")
        if online._sha256(v8_path) != v8_sha256:
            raise RuntimeError("immutable V8 source changed between finalist layouts")
        arm["sqlite_storage_diagnostics"] = storage_diagnostics(candidate)
        stages[online_stage]["post_restore_sqlite_storage_diagnostics"] = arm[
            "sqlite_storage_diagnostics"
        ]
        arm.update(
            {
                "exact_independent_v8_state_match": check["exact_independent_v8_state_match"],
                "exact_raw_evidence_match": check["exact_raw_evidence_match"],
                "exact_semantic_evidence_match": check["exact_semantic_evidence_match"],
                "candidate_bytes_unchanged": check["candidate_bytes_unchanged"],
                "independent_recovery_seconds": check["independent_recovery_seconds"],
                "live_state_fingerprint": check["live_state_fingerprint"],
                "v8_source_head_hash": generated["source_head_hash"],
                "verified_candidate_head_hash": check["source_head_hash"],
                "source_bytes_unchanged": stages[verify_stage]["result"]["source_bytes_unchanged"],
                "checkpoint_layout": layout,
                "candidate_database": candidate.name,
                "v8_source_sha256": v8_sha256,
                "peak_rss_bytes": max(
                    cast_int(stages[online_stage]["peak_rss_bytes"]),
                    cast_int(stages[verify_stage]["peak_rss_bytes"]),
                ),
                "sampled_workspace_peak_bytes": max(
                    cast_int(stages[online_stage]["sampled_workspace_peak_bytes"]),
                    cast_int(stages[verify_stage]["sampled_workspace_peak_bytes"]),
                ),
                "candidate_chain_verified": stages[verify_stage]["result"]["verified"],
            }
        )
        arms[name] = arm
        verified[name] = {
            **check,
            "source_bytes_unchanged": stages[verify_stage]["result"]["source_bytes_unchanged"],
        }
        for stage_prefix, stage_path in (
            ("online", root / "online-v14.json"),
            ("verify", root / "verify-v14.json"),
        ):
            evidence_path = root / f"{stage_prefix}-{name}-worker.json"
            if not stage_path.is_file() or evidence_path.exists():
                raise RuntimeError(f"layout-specific {stage_prefix} worker evidence is missing")
            stage_path.replace(evidence_path)
            worker_report = json.loads(evidence_path.read_text(encoding="utf-8"))
            worker_report["checkpoint_layout"] = layout
            worker_report["logical_candidate"] = name
            evidence_path.write_text(
                json.dumps(worker_report, indent=2, sort_keys=True, allow_nan=False) + "\n",
                encoding="utf-8",
            )
        for suffix in online.FILE_FAMILY_SUFFIXES:
            candidate.with_name(candidate.name + suffix).unlink(missing_ok=True)
    progress["stage"] = "evaluate-gates"
    if online._sha256(v8_path) != v8_sha256:
        raise RuntimeError("immutable V8 source changed during V14 layout pair certification")

    # Candidate final states are checked against the one independently replayed V8 source.
    same_state = all(
        verified[name]["live_state_fingerprint"] == generated["live_state_fingerprint"]
        for name in arms
    )
    same_head = all(
        _heads_match(name, arms[name], verified[name], generated) for name in arms
    )
    v8_bytes = int(generated["file_family_bytes"])
    reductions = {
        name: 100.0 * (v8_bytes - int(arm["retained_file_family_bytes"])) / v8_bytes
        for name, arm in arms.items()
    }
    worker_stages = tuple(stages.values())
    all_worker_rss = [stage["peak_rss_bytes"] for stage in worker_stages]
    all_rss_available = all(type(value) is int and value > 0 for value in all_worker_rss)
    peak_workspace = max(int(stage["sampled_workspace_peak_bytes"]) for stage in worker_stages)
    candidate_checks = {}
    for name, arm in arms.items():
        candidate_checks[name] = {
            "file_family_le_20pct_of_v8": int(arm["retained_file_family_bytes"]) * 5 <= v8_bytes,
            "exact_independent_state_match": arm["exact_independent_v8_state_match"] is True,
            "evidence_equivalent": (
                arm["exact_raw_evidence_match"] is True
                if name == "v14-default"
                else arm["exact_semantic_evidence_match"] is True
            ),
            "candidate_chain_verified": arm["candidate_chain_verified"] is True,
            "source_unchanged": arm["source_bytes_unchanged"] is True,
            "candidate_unchanged": arm["candidate_bytes_unchanged"] is True,
            "peak_rss_le_1gb": int(arm["peak_rss_bytes"]) <= online.MAX_SAMPLED_WORKSPACE_BYTES,
            "sampled_workspace_le_1gb": (
                int(arm["sampled_workspace_peak_bytes"]) <= online.MAX_SAMPLED_WORKSPACE_BYTES
            ),
        }
    gates = {
        **{
            f"{name}_{gate}": passed
            for name, values in candidate_checks.items()
            for gate, passed in values.items()
        },
        "v8_source_unchanged": all(
            verified[name]["source_bytes_unchanged"] is True for name in arms
        ),
        "same_v8_source_hash_for_both_layouts": all(
            arm.get("v8_source_sha256") == v8_sha256 for arm in arms.values()
        ),
        "same_v8_head_and_state": same_head and same_state,
        "all_worker_stage_peak_rss_available": all_rss_available,
        "all_worker_stage_peak_rss_le_1gb": all_rss_available
        and max(cast_int(value) for value in all_worker_rss) <= online.MAX_SAMPLED_WORKSPACE_BYTES,
        "sampled_workspace_peak_le_1gb": peak_workspace <= online.MAX_SAMPLED_WORKSPACE_BYTES,
    }
    resource_separation = separate_resource_usage(
        stages, arms,
        reference_file_family_bytes=v8_bytes,
        workspace_peak_bytes=peak_workspace,
    )
    result = {
        "schema": REPORT_SCHEMA,
        "certification_status": "passed" if all(gates.values()) else "failed",
        "resource_separation": resource_separation,
        "mode": validated["mode"],
        "request": validated,
        "screen_proof": {
            **SCREEN_PROOF,
            "lab_80pct_platform_groups": screen["lab_80pct_platform_groups"],
            "platform_group_count": screen["platform_group_count"],
            "paired_comparison_count": screen["paired_comparison_count"],
            "raw_certification_count": screen["raw_certification_count"],
        },
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "certification_source_sha": os.environ.get("GITHUB_SHA"),
        "certification_run_id": os.environ.get("GITHUB_RUN_ID"),
        "certification_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "workload": {
            "pairs": pair_count,
            "durable_actions": actions,
            "fills": int(generated["fills"]),
            "scenario": workload,
            "identifiers": identifiers,
            "range_codec": codec,
            "source_head_hash": generated["source_head_hash"],
            "live_state_fingerprint": generated["live_state_fingerprint"],
            "head_sequence": int(generated["head_sequence"]),
        },
        "v8_source_file_family_bytes": v8_bytes,
        "durability": "SQLite DELETE journal / FULL synchronous",
        "selected_candidates": ["v14-default", "v14-lab"],
        "arms": arms,
        "file_family_reduction_percent_vs_v8": reductions,
        "same_v8_source_used_for_both_layouts": True,
        "v8_source_sha256": v8_sha256,
        "candidate_gates": candidate_checks,
        "gates": gates,
        "sampled_workspace_peak_bytes": peak_workspace,
        "max_stage_peak_rss_bytes": max(cast_int(value) for value in all_worker_rss)
        if all_rss_available
        else None,
        "stages": stages,
        "pilot_is_full_matrix_certification": False if validated["mode"] == "pilot" else None,
    }
    projection = _projection_from_stages(result)
    for field in _PROJECTION_FIELDS:
        result[field] = projection[field]
    result["stage_projection_sha256"] = hashlib.sha256(
        json.dumps(projection, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()
    progress["stage"] = "publish-report"
    report_path = root / "v14-layout-million-report.json"
    report_path.write_text(
        json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    if not all(gates.values()):
        progress["stage"] = "acceptance-gates"
        failed = [key for key, value in gates.items() if not value]
        raise RuntimeError("V14 layout million gates failed: " + ", ".join(failed))
    return result



_STATISTICAL_METRIC_SPECS = (
    ("retained_file_family_bytes", "bytes", "lower_is_better"),
    ("file_family_reduction_percent_vs_v8", "percent", "higher_is_better"),
    ("write_actions_per_second", "actions/second", "higher_is_better"),
    ("write_trades_per_second", "trades/second", "higher_is_better"),
    ("online_seal_seconds", "seconds", "lower_is_better"),
    ("first_online_seal_seconds", "seconds", "lower_is_better"),
    ("final_online_seal_seconds", "seconds", "lower_is_better"),
    ("independent_recovery_seconds", "seconds", "lower_is_better"),
    ("peak_rss_bytes", "bytes", "lower_is_better"),
    ("sampled_workspace_peak_bytes", "bytes", "lower_is_better"),
    ("group_commit_latency_ms.p50", "milliseconds", "lower_is_better"),
    ("group_commit_latency_ms.p95", "milliseconds", "lower_is_better"),
    ("group_commit_latency_ms.p99", "milliseconds", "lower_is_better"),
)


def _statistical_metric_value(
    report: dict[str, Any],
    candidate: str,
    metric_name: str,
) -> object:
    if metric_name == "file_family_reduction_percent_vs_v8":
        reductions = report.get("file_family_reduction_percent_vs_v8")
        return reductions.get(candidate) if isinstance(reductions, dict) else None
    arms = report.get("arms")
    arm = arms.get(candidate) if isinstance(arms, dict) else None
    if not isinstance(arm, dict):
        return None
    if metric_name.startswith("group_commit_latency_ms."):
        latency = arm.get("group_commit_latency_ms")
        if not isinstance(latency, dict):
            return None
        return latency.get(metric_name.rsplit(".", 1)[1])
    return arm.get(metric_name)


def _collect_statistical_values(
    reports: Sequence[dict[str, Any]],
    candidate: str,
    metric_name: str,
) -> list[float] | None:
    values: list[float] = []
    for report in reports:
        value = _statistical_metric_value(report, candidate, metric_name)
        if value is None:
            return None
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(float(value))
            or value < 0
        ):
            raise ValueError(
                f"million statistical metric {metric_name} must be finite and nonnegative"
            )
        values.append(float(value))
    return values


def _describe_run_metric(values: Sequence[float]) -> dict[str, Any]:
    summary = describe_samples(values)
    # The observations are independent run-level metrics. Quantiles of two
    # run-level values are not useful and could be confused with action-level tails.
    for field in (
        "p50",
        "p95",
        "p99",
        "percentile_method",
        "p99_expected_tail_observations",
        "p99_min_tail_observations",
        "p99_status",
        "p99_policy_note",
    ):
        summary.pop(field, None)
    summary["min"] = min(values)
    summary["max"] = max(values)
    summary["sample_unit"] = "independent certification run"
    warnings = summary.get("warnings")
    if not isinstance(warnings, list):
        raise ValueError("statistical summary warnings must be a list")
    summary["warnings"] = [
        warning
        for warning in warnings
        if isinstance(warning, str) and not warning.startswith("P99 is exploratory:")
    ]
    return summary


def _statistical_metric_summary(
    reports: Sequence[dict[str, Any]],
    *,
    metric_name: str,
    unit: str,
    direction: str,
    group_key: tuple[str, str, str],
) -> dict[str, Any]:
    reference = _collect_statistical_values(reports, "v14-default", metric_name)
    candidate = _collect_statistical_values(reports, "v14-lab", metric_name)
    interpretation = (
        "Inputs are each run's group-commit percentile estimate. Statistics describe "
        "run-to-run variation in those estimates; they are not a pooled action-level "
        "latency distribution."
        if metric_name.startswith("group_commit_latency_ms.")
        else "Inputs are run-level measurements from independent certification runs."
    )
    if reference is None or candidate is None:
        return {
            "status": "unavailable",
            "unit": unit,
            "direction": direction,
            "reason": "one or more run-level observations are missing",
            "interpretation": interpretation,
        }

    reference_mean = math.fsum(reference) / len(reference)
    candidate_mean = math.fsum(candidate) / len(candidate)
    seed_material = "|".join((*group_key, metric_name))
    seed = int.from_bytes(hashlib.sha256(seed_material.encode("utf-8")).digest()[:4], "big")
    paired = paired_bootstrap_difference(
        reference,
        candidate,
        statistic="mean",
        confidence_level=0.95,
        resamples=2_000,
        seed=seed,
        min_bootstrap_resamples=1_000,
        min_tail_observations=100,
        min_independent_units=10,
    )
    difference = candidate_mean - reference_mean
    relative_change = (
        100.0 * difference / reference_mean if reference_mean != 0 else None
    )
    if difference == 0:
        point_estimate_direction = "no_change"
    elif (
        direction == "lower_is_better" and difference < 0
    ) or (
        direction == "higher_is_better" and difference > 0
    ):
        point_estimate_direction = "favorable"
    else:
        point_estimate_direction = "unfavorable"

    return {
        "status": "available",
        "unit": unit,
        "direction": direction,
        "sample_unit": "independent paired certification runs",
        "n_independent_paired_runs": len(reports),
        "arms": {
            "v14-default": _describe_run_metric(reference),
            "v14-lab": _describe_run_metric(candidate),
        },
        "paired_effect": {
            **paired,
            "relative_change_percent": relative_change,
            "relative_change_status": (
                "available" if relative_change is not None else "reference_mean_is_zero"
            ),
            "point_estimate_direction": point_estimate_direction,
            "comparison": "v14-lab - v14-default",
        },
        "interpretation": interpretation,
    }


def _build_statistical_analysis(
    reports: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for report in reports:
        request = report["request"]
        key = (
            str(request["workload"]),
            str(request["identifiers"]),
            str(request["range_codec"]),
        )
        grouped.setdefault(key, []).append(report)

    groups: list[dict[str, Any]] = []
    for key in sorted(grouped):
        selected = sorted(
            grouped[key],
            key=lambda report: int(report["request"]["repetition"]),
        )
        metrics = {
            metric_name: _statistical_metric_summary(
                selected,
                metric_name=metric_name,
                unit=unit,
                direction=direction,
                group_key=key,
            )
            for metric_name, unit, direction in _STATISTICAL_METRIC_SPECS
        }
        count = len(selected)
        warnings = []
        if count < 10:
            warnings.append(
                f"Only {count} independent paired runs are available; treat CV and "
                "bootstrap intervals as exploratory, not as a stable ranking."
            )
        groups.append(
            {
                "workload": key[0],
                "identifiers": key[1],
                "range_codec": key[2],
                "platform": "Windows",
                "n_independent_paired_runs": count,
                "analysis_status": "exploratory" if count < 10 else "review_required",
                "unit_of_analysis": (
                    "one completed run containing a matched V14 default/lab pair, "
                    "paired by repetition"
                ),
                "metrics": metrics,
                "warnings": warnings,
            }
        )

    return {
        "schema": STATISTICAL_ANALYSIS_SCHEMA,
        "method": (
            "run-level descriptive statistics (mean, median, sample standard deviation, "
            "CV, MAD and IQR) plus paired percentile bootstrap of lab-minus-default mean"
        ),
        "confidence_level": 0.95,
        "bootstrap_resamples": 2_000,
        "minimum_independent_runs_for_non_exploratory_status": 10,
        "decision_policy": (
            "No automatic layout promotion. Two repetitions are exploratory evidence; "
            "interpret them with correctness, resource and recovery gates."
        ),
        "groups": groups,
    }


def describe_gate_failures(report: dict[str, Any], required_global: Set[str]) -> str:
    """Name what actually failed, so an operator does not have to download artifacts."""
    gates = report.get("gates")
    parts: list[str] = []
    if not isinstance(gates, dict) or not gates:
        parts.append("no gates recorded")
    else:
        missing = sorted(required_global - set(gates))
        failed = sorted(key for key, value in gates.items() if value is not True)
        if missing:
            parts.append("missing gates: " + ", ".join(missing))
        if failed:
            parts.append("failed gates: " + ", ".join(failed))
    measured_keys = (
        "certification_status", "max_stage_peak_rss_bytes", "sampled_workspace_peak_bytes",
    )
    measured = {
        key: report.get(key) for key in measured_keys if report.get(key) is not None
    }
    if measured:
        parts.append("measured: " + json.dumps(measured, sort_keys=True))
    return "; ".join(parts) if parts else "no failing gate was named"


def aggregate_reports(
    reports: Sequence[dict[str, Any]],
    *,
    pilot: bool | None,
) -> dict[str, Any]:
    """Aggregate one Windows batch, the Windows pilot, or all 40 full-matrix cells."""
    if not reports:
        raise ValueError("no V14 layout million reports were supplied")
    by_key: dict[tuple[str, str, str, str, int], dict[str, Any]] = {}
    expected_proof = SCREEN_PROOF
    required_global_gates = {
        "v8_source_unchanged",
        "same_v8_source_hash_for_both_layouts",
        "same_v8_head_and_state",
        "all_worker_stage_peak_rss_available",
        "all_worker_stage_peak_rss_le_1gb",
        "sampled_workspace_peak_le_1gb",
    }
    for report in reports:
        if not isinstance(report, dict) or report.get("schema") != REPORT_SCHEMA:
            raise ValueError("unsupported V14 layout million report schema")
        proof = report.get("screen_proof")
        if not isinstance(proof, dict) or any(
            proof.get(key) != value for key, value in expected_proof.items()
        ):
            raise ValueError("report is not bound to the pinned full-layout screen")
        if any(
            proof.get(key) != expected
            for key, expected in (
                ("platform_group_count", 20),
                ("paired_comparison_count", 40),
                ("raw_certification_count", 80),
                ("lab_80pct_platform_groups", 20),
            )
        ):
            raise ValueError("million report has incomplete full-layout screen counts")
        gates = report.get("gates")
        if (
            report.get("certification_status") != "passed"
            or not isinstance(gates, dict)
            or not gates
            or not required_global_gates.issubset(gates)
            or any(gates[key] is not True for key in required_global_gates)
            or not all(gates.values())
        ):
            raise ValueError(
                "million report has failed or missing acceptance gates ("
                + describe_gate_failures(report, required_global_gates) + ")"
            )
        request = validate_request(report.get("request"))
        if report.get("mode") != request["mode"]:
            raise ValueError("million report mode differs from its request")
        expected_mode = "pilot" if pilot is True else "batch"
        if request["mode"] != expected_mode:
            raise ValueError("aggregation mode cannot mix pilot and batch reports")
        validate_report_projection(report)
        _validate_report_evidence(report, request)
        dimensions = (
            str(request["workload"]),
            str(request["identifiers"]),
            str(request["range_codec"]),
        )
        platform_name = str(report.get("platform", ""))
        if not platform_name.casefold().startswith("windows"):
            raise ValueError("million report platform is not Windows")
        platform_key = "Windows"
        key: tuple[str, str, str, str, int] = (
            *dimensions,
            platform_key,
            int(request["repetition"]),
        )
        if key in by_key:
            raise ValueError(f"duplicate million report cell: {key}")
        by_key[key] = report

    source_shas = {report["certification_source_sha"] for report in by_key.values()}
    if len(source_shas) != 1:
        raise ValueError("million matrix reports use different certification source commits")

    def validate_input_identity(selected_reports: Sequence[dict[str, Any]]) -> None:
        fingerprints = set()
        for selected_report in selected_reports:
            workload = selected_report["workload"]
            fingerprints.add(
                (
                    workload["pairs"],
                    workload["durable_actions"],
                    workload["fills"],
                    workload["head_sequence"],
                    workload["source_head_hash"],
                    workload["live_state_fingerprint"],
                )
            )
        if len(fingerprints) != 1:
            raise ValueError("Windows/repeat reports do not use identical source data")

    def validate_batch_provenance(selected_reports: Sequence[dict[str, Any]]) -> None:
        provenance = {
            (
                report["certification_source_sha"],
                report["certification_run_id"],
                report["certification_run_attempt"],
            )
            for report in selected_reports
        }
        if len(provenance) != 1:
            raise ValueError("Windows/repeat cells do not belong to one certification run")

    expected_batch = (
        {("resting", "long", "zstd-5", plat, repeat) for plat in PLATFORMS for repeat in REPEATS}
        if pilot is True
        else None
    )
    if pilot is None:
        batch_dimensions = {key[:3] for key in by_key}
        if len(batch_dimensions) != 1:
            raise ValueError("batch aggregation requires exactly one workload/ID/codec")
        selected = next(iter(batch_dimensions))
        expected_batch = {(*selected, plat, repeat) for plat in PLATFORMS for repeat in REPEATS}
    if expected_batch is not None:
        if set(by_key) != expected_batch:
            label = "pilot" if pilot else "batch"
            raise ValueError(f"{label} summary requires exactly Windows × two repeats")
        validate_input_identity(list(by_key.values()))
        validate_batch_provenance(list(by_key.values()))
        is_pilot = pilot is True
        return {
            "schema": (
                PILOT_SUMMARY_SCHEMA
                if is_pilot
                else BATCH_SUMMARY_SCHEMA
            ),
            "pilot": is_pilot,
            "full_matrix_certified": False,
            "cell_count": 2,
            "required_cell_count": 2,
            "reports": [by_key[key] for key in sorted(by_key)],
            "statistical_analysis": _build_statistical_analysis(
                [by_key[key] for key in sorted(by_key)]
            ),
        }
    expected = {
        (workload, identifiers, codec, plat, repeat)
        for workload in WORKLOADS
        for identifiers in IDENTIFIERS
        for codec in CODECS
        for plat in PLATFORMS
        for repeat in REPEATS
    }
    missing = expected - set(by_key)
    extra = set(by_key) - expected
    if missing or extra:
        raise ValueError(
            f"full million matrix incomplete: missing={len(missing)}, extra={len(extra)}"
        )
    for workload in WORKLOADS:
        for identifiers in IDENTIFIERS:
            selected_reports = [
                report
                for key, report in by_key.items()
                if key[0] == workload and key[1] == identifiers
            ]
            if len(selected_reports) != len(CODECS) * len(PLATFORMS) * len(REPEATS):
                raise ValueError("full matrix lacks a complete workload/ID source group")
            validate_input_identity(selected_reports)
            for codec in CODECS:
                batch_reports = [
                    report
                    for key, report in by_key.items()
                    if key[:3] == (workload, identifiers, codec)
                ]
                validate_batch_provenance(batch_reports)
    return {
        "schema": FULL_SUMMARY_SCHEMA,
        "pilot": False,
        "full_matrix_certified": True,
        "cell_count": 40,
        "required_cell_count": 40,
        "certification_source_sha": next(iter(source_shas)),
        "screen_proof": {
            **SCREEN_PROOF,
            "platform_group_count": 20,
            "paired_comparison_count": 40,
            "raw_certification_count": 80,
            "lab_80pct_platform_groups": 20,
        },
        "workload_count": 5,
        "identifier_profiles": 2,
        "codec_profiles": 2,
        "platforms": list(PLATFORMS),
        "repeats_per_platform": 2,
        "reports": [by_key[key] for key in sorted(by_key)],
        "statistical_analysis": _build_statistical_analysis(
            [by_key[key] for key in sorted(by_key)]
        ),
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", type=Path)
    parser.add_argument("--screen-summary", type=Path)
    parser.add_argument("--workdir", type=Path)
    parser.add_argument("--pairs", type=int)
    parser.add_argument("--aggregate-input", type=Path)
    parser.add_argument("--aggregate-mode", choices=("pilot", "batch", "full"))
    parser.add_argument("--aggregate-output", type=Path)
    parser.add_argument("--full-aggregate-request", type=Path)
    parser.add_argument("--github-repository")
    args = parser.parse_args(argv)
    if args.aggregate_input is not None:
        if args.aggregate_mode is None or args.aggregate_output is None:
            parser.error("aggregate mode and output are required with --aggregate-input")
        reports = [
            json.loads(path.read_text(encoding="utf-8"))
            for path in sorted(args.aggregate_input.rglob("v14-layout-million-report.json"))
        ]
        summary = aggregate_reports(
            reports,
            pilot=True
            if args.aggregate_mode == "pilot"
            else None
            if args.aggregate_mode == "batch"
            else False,
        )
        args.aggregate_output.write_text(
            json.dumps(summary, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        return
    if args.full_aggregate_request is not None:
        if args.aggregate_output is None or not args.github_repository:
            parser.error("full aggregation requires --aggregate-output and --github-repository")
        token = os.environ.get("GITHUB_TOKEN")
        if not token:
            parser.error("full aggregation requires GITHUB_TOKEN")
        request = json.loads(args.full_aggregate_request.read_text(encoding="utf-8"))
        reports, provenance = fetch_full_matrix_reports(
            request,
            repository=args.github_repository,
            token=token,
            expected_source_sha=os.environ.get("GITHUB_SHA", ""),
            output_dir=args.aggregate_output.parent / "verified-batch-reports",
        )
        summary = aggregate_reports(reports, pilot=False)
        summary["artifact_provenance"] = provenance
        args.aggregate_output.write_text(
            json.dumps(summary, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        return
    if args.request is None or args.screen_summary is None or args.workdir is None:
        parser.error("request, screen summary and workdir are required for certification")
    request = json.loads(args.request.read_text(encoding="utf-8"))
    certify_pair(
        args.workdir,
        request=request,
        pairs=args.pairs,
        screen_summary_bytes=args.screen_summary.read_bytes(),
    )


if __name__ == "__main__":
    main()
