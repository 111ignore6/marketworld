from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

import marketworld.benchmarks.online_storage_certification as online_certification
from marketworld.benchmarks.online_storage_certification import _workload_totals
from marketworld.benchmarks.v14_checkpoint_layout_request import FULL_SCREEN_CASES
from marketworld.benchmarks.v14_layout_million_certification import (
    FAILURE_SCHEMA,
    FULL_AGGREGATE_REQUEST_SCHEMA,
    FULL_SUMMARY_SCHEMA,
    PILOT_SUMMARY_SCHEMA,
    REPORT_SCHEMA,
    SCREEN_PROOF,
    STATISTICAL_ANALYSIS_SCHEMA,
    _artifact_blob_request,
    _github_json,
    _NoRedirect,
    _projection_from_stages,
    aggregate_reports,
    certify_pair,
    make_request,
    validate_full_aggregate_request,
    validate_full_batch_run_metadata,
    validate_pinned_screen_run_from_github,
    validate_request,
    validate_screen_compatible_paths,
    validate_screen_marker,
    validate_screen_run_metadata,
    validate_screen_summary,
)


def _screen_summary(
    *,
    lab_groups: int = 20,
    default_groups: int = 13,
) -> tuple[bytes, dict[str, str]]:
    groups = []
    cells = [(case, "Windows") for case in FULL_SCREEN_CASES]
    for index, (case_item, platform) in enumerate(cells):
        groups.append(
            {
                "case_id": case_item["case_id"],
                "platform": platform,
                "default_clears_80pct": index < default_groups,
                "lab_clears_80pct": index < lab_groups,
            }
        )
    certification_report = {
        "exact_semantic_evidence_match": True,
        "source_bytes_unchanged": True,
        "arms": {
            "v14": {
                "exact_independent_v8_state_match": True,
                "source_bytes_unchanged": True,
            }
        },
    }
    cases = [
        {
            "case_id": case_item["case_id"],
            "platforms": [
                {
                    "platform": "Windows-2025Server",
                    "comparisons": [
                        {
                            "repetition": repetition,
                            "certifications": {
                                "default": {"report": copy.deepcopy(certification_report)},
                                "lab": {"report": copy.deepcopy(certification_report)},
                            },
                        }
                        for repetition in (1, 2)
                    ],
                }
            ],
        }
        for case_item in FULL_SCREEN_CASES
    ]
    summary = {
        "schema": SCREEN_PROOF["summary_schema"],
        "benchmark_source_sha": SCREEN_PROOF["benchmark_source_sha"],
        "workflow_commit_sha": SCREEN_PROOF["workflow_commit_sha"],
        "request_id": SCREEN_PROOF["request_id"],
        "platforms": ["windows"],
        "case_count": 20,
        "sample_count": 40,
        "platform_group_count": 20,
        "expected_platform_group_count": 20,
        "repeat_count_per_platform_group": 2,
        "paired_comparison_count": 40,
        "expected_paired_comparison_count": 40,
        "raw_certification_count": 80,
        "expected_raw_certification_count": 80,
        "default_80pct_platform_groups": default_groups,
        "lab_80pct_platform_groups": lab_groups,
        "layout_screen_by_group": groups,
        "cases": cases,
    }
    payload = (json.dumps(summary, sort_keys=True) + "\n").encode()
    proof = {**SCREEN_PROOF, "summary_sha256": hashlib.sha256(payload).hexdigest()}
    return payload, proof


def _report(
    *,
    workload: str,
    identifiers: str,
    codec: str,
    platform: str,
    repetition: int,
    mode: str = "batch",
) -> dict[str, Any]:
    request = make_request(
        mode=mode,
        workload=workload,
        identifiers=identifiers,
        range_codec=codec,
        repetition=repetition,
    )
    candidate_pass = {
        "file_family_le_20pct_of_v8": True,
        "exact_independent_state_match": True,
        "evidence_equivalent": True,
        "candidate_chain_verified": True,
        "source_unchanged": True,
        "candidate_unchanged": True,
        "peak_rss_le_1gb": True,
        "sampled_workspace_le_1gb": True,
    }
    pairs = {
        "matched": 500_000,
        "resting": 1_000_000,
        "cancel": 500_000,
        "multi": 500_000,
        "mixed": 571_429,
    }[workload]
    actions, fills = _workload_totals(pairs, workload)
    report: dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "certification_status": "passed",
        "mode": mode,
        "request": request,
        "screen_proof": {
            **SCREEN_PROOF,
            "lab_80pct_platform_groups": 20,
            "platform_group_count": 20,
            "paired_comparison_count": 40,
            "raw_certification_count": 80,
        },
        "platform": f"{platform} test-runner",
        "certification_source_sha": "a" * 40,
        "certification_run_id": "123456789",
        "certification_run_attempt": "1",
        "selected_candidates": ["v14-default", "v14-lab"],
        "durability": "SQLite DELETE journal / FULL synchronous",
        "same_v8_source_used_for_both_layouts": True,
        "v8_source_file_family_bytes": 1000,
        "v8_source_sha256": "b" * 64,
        "max_stage_peak_rss_bytes": 1000,
        "sampled_workspace_peak_bytes": 2000,
        "workload": {
            "pairs": pairs,
            "fills": fills,
            "scenario": workload,
            "identifiers": identifiers,
            "range_codec": codec,
            "durable_actions": actions,
            "head_sequence": actions + 3,
            "source_head_hash": "source-head",
            "v8_source_sha256": "b" * 64,
            "live_state_fingerprint": "state-fingerprint",
        },
        "arms": {
            "v14-default": {
                "retained_file_family_bytes": 200,
                "checkpoint_layout": "default",
                "exact_independent_v8_state_match": True,
                "candidate_chain_verified": True,
                "source_bytes_unchanged": True,
                "live_state_fingerprint": "state-fingerprint",
                "source_head_hash": "source-head",
                "v8_source_head_hash": "source-head",
                "v8_source_sha256": "b" * 64,
                "peak_rss_bytes": 1000,
                "sampled_workspace_peak_bytes": 2000,
                "exact_raw_evidence_match": True,
            },
            "v14-lab": {
                "retained_file_family_bytes": 200,
                "checkpoint_layout": "lab-reservation-history-v1",
                "exact_independent_v8_state_match": True,
                "candidate_chain_verified": True,
                "source_bytes_unchanged": True,
                "live_state_fingerprint": "state-fingerprint",
                "source_head_hash": "lab-head",
                "v8_source_head_hash": "source-head",
                "v8_source_sha256": "b" * 64,
                "peak_rss_bytes": 1000,
                "sampled_workspace_peak_bytes": 2000,
                "exact_semantic_evidence_match": True,
            },
        },
        "candidate_gates": {
            "v14-default": dict(candidate_pass),
            "v14-lab": dict(candidate_pass),
        },
        "gates": {
            "v8_source_unchanged": True,
            "same_v8_source_hash_for_both_layouts": True,
            "same_v8_head_and_state": True,
            "all_worker_stage_peak_rss_available": True,
            "all_worker_stage_peak_rss_le_1gb": True,
            "sampled_workspace_peak_le_1gb": True,
        },
    }
    stages: dict[str, Any] = {
        "generate-v8": {
            "stage": "generate-v8",
            "peak_rss_bytes": 1000,
            "sampled_workspace_peak_bytes": 2000,
            "result": {
                "source_sha256": "b" * 64,
                "file_family_bytes": 1000,
                "fills": fills,
                "source_head_hash": "source-head",
                "live_state_fingerprint": "state-fingerprint",
                "head_sequence": actions + 3,
            },
        },
    }
    for name, layout in (("v14-default", "default"), ("v14-lab", "lab-reservation-history-v1")):
        arm = report["arms"][name]
        stage_online = f"online-{name}"
        stage_verify = f"verify-{name}"
        stages[stage_online] = {
            "stage": "online-v14",
            "logical_candidate": name,
            "checkpoint_layout": layout,
            "peak_rss_bytes": 1000,
            "sampled_workspace_peak_bytes": 2000,
            "result": {
                "retained_file_family_bytes": 200,
                "source_head_hash": "source-head",
                "head_sequence": actions + 3,
            },
            "post_restore_sqlite_storage_diagnostics": {"file_family_bytes": 200},
        }
        stages[stage_verify] = {
            "stage": "verify-v14",
            "logical_candidate": name,
            "checkpoint_layout": layout,
            "peak_rss_bytes": 1000,
            "sampled_workspace_peak_bytes": 2000,
            "result": {
                "verified": True,
                "source_bytes_unchanged": True,
                "arms": {
                    "v14": {
                        "exact_independent_v8_state_match": True,
                        "exact_raw_evidence_match": arm.get("exact_raw_evidence_match", False),
                        "exact_semantic_evidence_match": arm.get(
                            "exact_semantic_evidence_match", False
                        ),
                        "candidate_bytes_unchanged": True,
                        "independent_recovery_seconds": 1.0,
                        "live_state_fingerprint": "state-fingerprint",
                        "source_head_hash": "source-head",
                    }
                },
            },
        }
    report["stages"] = stages
    projection = _projection_from_stages(report)
    report.update(projection)
    report["stage_projection_sha256"] = hashlib.sha256(
        json.dumps(projection, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()
    return report



def _refresh_report_projection(report: dict[str, Any]) -> None:
    projection = _projection_from_stages(report)
    report.update(projection)
    report["stage_projection_sha256"] = hashlib.sha256(
        json.dumps(
            projection,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


def test_pinned_screen_summary_requires_exact_schema_counts_and_all_lab_groups() -> None:
    payload, proof = _screen_summary()
    summary = validate_screen_summary(payload, proof=proof)
    assert summary["platform_group_count"] == 20

    bad_schema = json.loads(payload)
    bad_schema["schema"] = "marketworld-v14-checkpoint-layout-summary-v1"
    bad_payload = (json.dumps(bad_schema, sort_keys=True) + "\n").encode()
    bad_proof = {**proof, "summary_sha256": hashlib.sha256(bad_payload).hexdigest()}
    with pytest.raises(ValueError, match="full-layout summary schema"):
        validate_screen_summary(bad_payload, proof=bad_proof)

    with pytest.raises(ValueError, match="SHA256"):
        validate_screen_summary(payload, proof={**proof, "summary_sha256": "0" * 64})

    deficient, deficient_proof = _screen_summary(lab_groups=19)
    with pytest.raises(ValueError, match="lab_80pct_platform_groups"):
        validate_screen_summary(deficient, proof=deficient_proof)

    deficient_default, deficient_default_proof = _screen_summary(default_groups=12)
    with pytest.raises(ValueError, match="default_80pct_platform_groups"):
        validate_screen_summary(deficient_default, proof=deficient_default_proof)


def test_pinned_screen_summary_rejects_missing_duplicate_and_unknown_cells() -> None:
    payload, proof = _screen_summary()
    summary = json.loads(payload)
    summary["layout_screen_by_group"].pop()
    changed = (json.dumps(summary, sort_keys=True) + "\n").encode()
    changed_proof = {
        **proof,
        "summary_sha256": hashlib.sha256(changed).hexdigest(),
    }
    with pytest.raises(ValueError, match="20 Windows groups"):
        validate_screen_summary(changed, proof=changed_proof)

    summary = json.loads(payload)
    summary["layout_screen_by_group"][-1] = copy.deepcopy(summary["layout_screen_by_group"][0])
    changed = (json.dumps(summary, sort_keys=True) + "\n").encode()
    changed_proof = {
        **proof,
        "summary_sha256": hashlib.sha256(changed).hexdigest(),
    }
    with pytest.raises(ValueError, match="duplicated"):
        validate_screen_summary(changed, proof=changed_proof)


def test_pinned_screen_summary_rejects_linux_or_mixed_platform_proofs() -> None:
    payload, proof = _screen_summary()
    summary = json.loads(payload)
    summary["platforms"] = ["linux", "windows"]
    changed = (json.dumps(summary, sort_keys=True) + "\n").encode()
    changed_proof = {**proof, "summary_sha256": hashlib.sha256(changed).hexdigest()}
    with pytest.raises(ValueError, match="Windows-only"):
        validate_screen_summary(changed, proof=changed_proof)

    summary = json.loads(payload)
    summary["layout_screen_by_group"][0]["platform"] = "Linux"
    changed = (json.dumps(summary, sort_keys=True) + "\n").encode()
    changed_proof = {**proof, "summary_sha256": hashlib.sha256(changed).hexdigest()}
    with pytest.raises(ValueError, match="platform must be Windows"):
        validate_screen_summary(changed, proof=changed_proof)


def test_pinned_screen_summary_rejects_semantic_or_source_integrity_failures() -> None:
    payload, proof = _screen_summary()
    summary = json.loads(payload)
    summary["cases"][0]["platforms"][0]["comparisons"][0]["certifications"]["lab"][
        "report"
    ]["exact_semantic_evidence_match"] = False
    changed = (json.dumps(summary, sort_keys=True) + "\n").encode()
    changed_proof = {**proof, "summary_sha256": hashlib.sha256(changed).hexdigest()}
    with pytest.raises(ValueError, match="semantic evidence"):
        validate_screen_summary(changed, proof=changed_proof)

    summary = json.loads(payload)
    summary["cases"][0]["platforms"][0]["comparisons"][0]["certifications"]["default"][
        "report"
    ]["source_bytes_unchanged"] = False
    changed = (json.dumps(summary, sort_keys=True) + "\n").encode()
    changed_proof = {**proof, "summary_sha256": hashlib.sha256(changed).hexdigest()}
    with pytest.raises(ValueError, match="source bytes changed"):
        validate_screen_summary(changed, proof=changed_proof)


def test_request_is_pinned_and_pilot_dimensions_are_fixed() -> None:
    request = make_request(
        mode="pilot",
        workload="resting",
        identifiers="long",
        range_codec="zstd-5",
        repetition=1,
    )
    assert validate_request(request) == request

    with pytest.raises(ValueError, match="screen_run_id"):
        validate_request({**request, "screen_run_id": "47534931917"})
    with pytest.raises(ValueError, match="fixed to long/resting/Zstd 5"):
        make_request(
            mode="pilot",
            workload="matched",
            identifiers="long",
            range_codec="zstd-5",
            repetition=1,
        )
    batch = make_request(
        mode="batch",
        workload="mixed",
        identifiers="short",
        range_codec="zstd-19",
        repetition=2,
    )
    assert batch["mode"] == "batch"


def test_screen_artifact_provenance_rejects_old_or_partial_workflow_runs() -> None:
    run = {
        "id": int(SCREEN_PROOF["run_id"]),
        "name": "online-storage-workload-screen",
        "event": "push",
        "head_branch": "work/next-stage-observatory",
        "head_sha": SCREEN_PROOF["workflow_commit_sha"],
        "status": "completed",
        "conclusion": "success",
        "workflow_id": 71,
    }
    workflow = {
        "id": 71,
        "path": ".github/workflows/online-storage-workload-screen.yml",
    }
    artifacts = [
        {
            "id": int(SCREEN_PROOF["artifact_id"]),
            "name": "v14-checkpoint-layout-cases-summary",
            "expired": False,
            "digest": SCREEN_PROOF["artifact_digest"],
        }
    ]
    validate_screen_run_metadata(run, workflow, artifacts)

    with pytest.raises(ValueError, match="successful full-layout screen"):
        validate_screen_run_metadata(
            {**run, "id": 47534931917},
            workflow,
            artifacts,
        )
    with pytest.raises(ValueError, match="successful full-layout screen"):
        validate_screen_run_metadata(
            {**run, "event": "workflow_dispatch"},
            workflow,
            artifacts,
        )
    with pytest.raises(ValueError, match="successful full-layout screen"):
        validate_screen_run_metadata(
            {**run, "conclusion": "failure"},
            workflow,
            artifacts,
        )
    with pytest.raises(ValueError, match="aggregate summary artifact"):
        validate_screen_run_metadata(run, workflow, [])
    with pytest.raises(ValueError, match="artifact ID or digest"):
        validate_screen_run_metadata(
            run,
            workflow,
            [{**artifacts[0], "digest": "sha256:" + "0" * 64}],
        )
    with pytest.raises(ValueError, match="unique unexpired"):
        validate_screen_run_metadata(run, workflow, [*artifacts, artifacts[0]])


def test_screen_source_path_allowlist_preserves_measured_code() -> None:
    validate_screen_compatible_paths(
        [
            "src/marketworld/benchmarks/v14_layout_million_certification.py",
            ".github/workflows/v14-layout-million-certification.yml",
            ".github/benchmark-requests/v14-checkpoint-layout-full-screen.json",
            "tests/test_v14_layout_million_certification.py",
            "tests/test_local_preview_integration.py",
            "README.md",
            "docs/storage-next.md",
        ]
    )
    for changed in (
        "src/marketworld/storage/hybrid_direct.py",
        "src/marketworld/benchmarks/online_storage_certification.py",
        "src/marketworld/benchmarks/v14_checkpoint_layout_compare.py",
        ".github/workflows/online-storage-workload-screen.yml",
        "pyproject.toml",
        ".github/benchmark-requests/online-storage-certification.txt",
    ):
        with pytest.raises(ValueError, match="changed after full screen"):
            validate_screen_compatible_paths([changed])


def test_screen_marker_is_pinned_exactly() -> None:
    validate_screen_marker(
        {
            "schema": "marketworld-v14-checkpoint-layout-full-screen-request-v1",
            "base_code_sha": SCREEN_PROOF["benchmark_source_sha"],
            "request_id": SCREEN_PROOF["request_id"],
            "repeats": 2,
            "checkpoint_layouts": ["default", "lab-reservation-history-v1"],
        }
    )
    with pytest.raises(ValueError, match="unknown fields"):
        validate_screen_marker({"request_id": SCREEN_PROOF["request_id"], "extra": True})
    with pytest.raises(ValueError, match="differs from the pinned"):
        validate_screen_marker(
            {
                "schema": "marketworld-v14-checkpoint-layout-full-screen-request-v1",
                "base_code_sha": SCREEN_PROOF["benchmark_source_sha"],
                "request_id": "old-focused-case",
                "repeats": 2,
                "checkpoint_layouts": ["default", "lab-reservation-history-v1"],
            }
        )


def test_pair_runner_generates_one_v8_then_sequentially_runs_both_layouts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import marketworld.benchmarks.v14_layout_million_certification as million

    request = make_request(
        mode="pilot",
        workload="resting",
        identifiers="long",
        range_codec="zstd-5",
        repetition=1,
    )
    screen = {
        "lab_80pct_platform_groups": 20,
        "platform_group_count": 20,
        "paired_comparison_count": 40,
        "raw_certification_count": 80,
    }
    monkeypatch.setattr(million, "validate_screen_summary", lambda _payload: screen)
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    monkeypatch.setenv("GITHUB_REPOSITORY", "111ignore6/marketworld")
    monkeypatch.setenv("GITHUB_TOKEN", "test-token-never-persisted")
    monkeypatch.setenv("GITHUB_RUN_ID", "987654321")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setattr(million, "validate_screen_source_compatibility", lambda **_kwargs: None)
    monkeypatch.setattr(million, "validate_pinned_screen_run_from_github", lambda **_kwargs: None)
    calls: list[tuple[str, str]] = []

    def fake_stage(
        stage: str,
        root: Path,
        pairs: int,
        identifiers: str,
        *,
        locator_fanout: int = 8,
        range_codec: str = "zstd-19",
        workload: str = "matched",
        checkpoint_layout: str = "default",
    ) -> dict[str, Any]:
        del locator_fanout, range_codec, workload
        calls.append((stage, checkpoint_layout))
        if stage == "generate-v8":
            (root / "v8.sqlite3").write_bytes(b"one-reference-source")
            return {
                "stage": stage,
                "peak_rss_bytes": 1000,
                "sampled_workspace_peak_bytes": 2000,
                "result": {
                    "durable_actions": 1_000_000,
                    "fills": 0,
                    "head_sequence": pairs + 3,
                    "file_family_bytes": 1000,
                    "source_head_hash": "source-head",
                    "live_state_fingerprint": "state-fingerprint",
                },
            }
        if stage == "online-v14":
            (root / "online-v14.sqlite3").write_bytes(b"layout-candidate")
            (root / "online-v14.json").write_text(
                json.dumps({"stage": stage, "peak_rss_bytes": 1000}),
                encoding="utf-8",
            )
            return {
                "stage": stage,
                "peak_rss_bytes": 1000,
                "sampled_workspace_peak_bytes": 2000,
                "result": {
                    "retained_file_family_bytes": 200,
                    "head_sequence": pairs + 3,
                    "source_head_hash": (
                        "source-head" if checkpoint_layout == "default" else "lab-head"
                    ),
                },
            }
        if stage == "verify-v14":
            assert (root / "online-v14.sqlite3").is_file()
            (root / "verify-v14.json").write_text(
                json.dumps({"stage": stage, "peak_rss_bytes": 1000}),
                encoding="utf-8",
            )
            is_default = checkpoint_layout == "default"
            return {
                "stage": stage,
                "peak_rss_bytes": 1000,
                "sampled_workspace_peak_bytes": 2000,
                "result": {
                    "verified": True,
                    "source_bytes_unchanged": True,
                    "arms": {
                        "v14": {
                            "exact_independent_v8_state_match": True,
                            "exact_raw_evidence_match": is_default,
                            "exact_semantic_evidence_match": True,
                            "candidate_bytes_unchanged": True,
                            "independent_recovery_seconds": 1.0,
                            "live_state_fingerprint": "state-fingerprint",
                            "source_head_hash": "source-head" if is_default else "lab-head",
                        },
                    },
                },
            }
        raise AssertionError(f"unexpected worker stage {stage}")

    monkeypatch.setattr(online_certification, "_run_stage", fake_stage)
    monkeypatch.setattr(million, "storage_diagnostics", lambda _path: {"file_family_bytes": 200})
    report = certify_pair(
        tmp_path / "pair",
        request=request,
        screen_summary_bytes=b"pinned-summary",
    )
    assert calls == [
        ("generate-v8", "default"),
        ("online-v14", "default"),
        ("verify-v14", "default"),
        ("online-v14", "lab-reservation-history-v1"),
        ("verify-v14", "lab-reservation-history-v1"),
    ]
    assert report["gates"]["same_v8_head_and_state"] is True
    assert report["same_v8_source_used_for_both_layouts"] is True
    assert report["arms"]["v14-default"]["v8_source_sha256"] == report["v8_source_sha256"]
    assert report["arms"]["v14-lab"]["v8_source_sha256"] == report["v8_source_sha256"]
    root = tmp_path / "pair"
    for layout in ("v14-default", "v14-lab"):
        assert (root / f"online-{layout}-worker.json").is_file()
        assert (root / f"verify-{layout}-worker.json").is_file()
    assert not (root / "online-v14.sqlite3").exists()
    assert not (root / "v14-layout-million-failure.json").exists()
    for path in root.glob("*.json"):
        assert "test-token-never-persisted" not in path.read_text(encoding="utf-8")


def test_attested_worker_failure_retains_only_safe_identity_and_stage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.benchmarks import v14_layout_million_certification as million

    request = make_request(mode="pilot", repetition=2, **million.PILOT_DIMENSIONS)
    monkeypatch.setattr(million, "validate_screen_summary", lambda _payload: {})
    monkeypatch.setattr(million, "validate_screen_source_compatibility", lambda **_kwargs: None)
    monkeypatch.setattr(million, "validate_pinned_screen_run_from_github", lambda **_kwargs: None)
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    monkeypatch.setenv("GITHUB_REPOSITORY", "111ignore6/marketworld")
    monkeypatch.setenv("GITHUB_TOKEN", "secret-example")
    monkeypatch.setenv("GITHUB_RUN_ID", "9876")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "3")
    failure = RuntimeError("sensitive /tmp/location secret-example")

    def fail(stage: str, *_args: object, **_kwargs: object) -> dict[str, Any]:
        assert stage == "generate-v8"
        raise failure

    monkeypatch.setattr(online_certification, "_run_stage", fail)
    workdir = tmp_path / "failed"
    with pytest.raises(RuntimeError) as caught:
        certify_pair(workdir, request=request, screen_summary_bytes=b"attested")
    assert caught.value is failure
    diagnostic = (workdir / "v14-layout-million-failure.json").read_text(encoding="utf-8")
    assert json.loads(diagnostic) == {
        "schema": FAILURE_SCHEMA,
        "status": "failed",
        "stage": "generate-v8",
        "request": request,
        "certification_source_sha": "a" * 40,
        "certification_run_id": "9876",
        "certification_run_attempt": "3",
    }
    assert "secret-example" not in diagnostic
    assert "/tmp/location" not in diagnostic
    assert not (workdir / "v14-layout-million-report.json").exists()
    assert not (workdir / "v14-layout-million-failure.tmp").exists()

    def disk_full(*_args: object) -> None:
        raise OSError("simulated full disk")

    monkeypatch.setattr(million, "_publish_pair_failure", disk_full)
    with pytest.raises(RuntimeError) as caught:
        certify_pair(tmp_path / "full-disk", request=request, screen_summary_bytes=b"attested")
    assert caught.value is failure


def test_pair_runner_rejects_missing_github_attestation_before_workdir_or_workers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import marketworld.benchmarks.v14_layout_million_certification as million

    request = make_request(
        mode="pilot",
        workload="resting",
        identifiers="long",
        range_codec="zstd-5",
        repetition=1,
    )
    monkeypatch.setattr(
        million,
        "validate_screen_summary",
        lambda _payload: {
            "lab_80pct_platform_groups": 20,
            "platform_group_count": 20,
            "paired_comparison_count": 40,
            "raw_certification_count": 80,
        },
    )
    monkeypatch.setattr(
        online_certification,
        "_run_stage",
        lambda *_args, **_kwargs: pytest.fail("worker must not start before attestation"),
    )
    for key in ("GITHUB_SHA", "GITHUB_REPOSITORY", "GITHUB_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    workdir = tmp_path / "unauthorized-pair"
    with pytest.raises(ValueError, match="requires GitHub source and pinned-screen attestation"):
        certify_pair(workdir, request=request, screen_summary_bytes=b"validated-screen")
    assert not workdir.exists()


def test_pair_runner_rejects_wrong_screen_hash_before_workdir_or_workers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = make_request(
        mode="pilot",
        workload="resting",
        identifiers="long",
        range_codec="zstd-5",
        repetition=1,
    )
    monkeypatch.setattr(
        online_certification,
        "_run_stage",
        lambda *_args, **_kwargs: pytest.fail("worker must not start with a wrong screen"),
    )
    workdir = tmp_path / "wrong-screen-pair"
    with pytest.raises(ValueError, match="summary SHA256"):
        certify_pair(workdir, request=request, screen_summary_bytes=b"not-the-pinned-screen")
    assert not workdir.exists()


def test_pilot_and_batch_aggregators_fail_closed_on_missing_or_duplicate_cells() -> None:
    pilot_reports = [
        _report(
            workload="resting",
            identifiers="long",
            codec="zstd-5",
            platform=platform,
            repetition=repetition,
            mode="pilot",
        )
        for platform in ("Windows",)
        for repetition in (1, 2)
    ]
    summary = aggregate_reports(pilot_reports, pilot=True)
    assert summary["schema"] == PILOT_SUMMARY_SCHEMA
    assert summary["full_matrix_certified"] is False
    with pytest.raises(ValueError, match="exactly Windows"):
        aggregate_reports(pilot_reports[:-1], pilot=True)
    batch_marked_pilot = copy.deepcopy(pilot_reports)
    batch_marked_pilot[0]["mode"] = "batch"
    with pytest.raises(ValueError, match="mode differs from its request"):
        aggregate_reports(batch_marked_pilot, pilot=True)
    with pytest.raises(ValueError, match="duplicate million report cell"):
        aggregate_reports([*pilot_reports, pilot_reports[0]], pilot=True)

    batch_reports = [
        _report(
            workload="mixed",
            identifiers="short",
            codec="zstd-19",
            platform=platform,
            repetition=repetition,
        )
        for platform in ("Windows",)
        for repetition in (1, 2)
    ]
    batch_summary = aggregate_reports(batch_reports, pilot=None)
    assert batch_summary["full_matrix_certified"] is False
    with pytest.raises(ValueError, match="full million matrix incomplete"):
        aggregate_reports(batch_reports, pilot=False)


def test_batch_binds_lab_checkpoint_to_independent_reader() -> None:
    reports = [
        _report(
            workload="matched", identifiers="long", codec="zstd-5",
            platform="Windows", repetition=rep,
        )
        for rep in (1, 2)
    ]
    for report in reports:
        stages = report["stages"]
        writer = stages["online-v14-lab"]["result"]
        reader = stages["verify-v14-lab"]["result"]["arms"]["v14"]
        writer["source_head_hash"] = reader["source_head_hash"] = "checkpoint-head"
        reader["exact_raw_evidence_match"] = False
        _refresh_report_projection(report)
        arm = report["arms"]["v14-lab"]
        assert arm["v8_source_head_hash"] == "source-head"
        assert arm["verified_candidate_head_hash"] == "checkpoint-head"
    aggregate_reports(reports, pilot=None)
    writer["head_sequence"] += 1
    assert not _projection_from_stages(report)["gates"]["same_v8_head_and_state"]
    writer["head_sequence"] -= 1
    reader["source_head_hash"] = "unrelated"
    _refresh_report_projection(report)
    assert not report["gates"]["same_v8_head_and_state"]
    with pytest.raises(ValueError):
        aggregate_reports(reports, pilot=None)


@pytest.mark.parametrize("name", ["v14-default", "v14-lab"])
@pytest.mark.parametrize("unchanged", [False, None])
def test_aggregation_rechecks_candidate_bytes(name: str, unchanged: bool | None) -> None:
    reports = [
        _report(
            workload="matched", identifiers="long", codec="zstd-5",
            platform="Windows", repetition=rep,
        )
        for rep in (1, 2)
    ]
    report = reports[0]
    verify = report["stages"][f"verify-{name}"]["result"]
    assert verify["verified"] is True
    arm = verify["arms"]["v14"]
    if unchanged is None:
        del arm["candidate_bytes_unchanged"]
    else:
        arm["candidate_bytes_unchanged"] = unchanged
    _refresh_report_projection(report)
    assert report["gates"][f"{name}_candidate_unchanged"] is False
    with pytest.raises(ValueError, match="failed or missing acceptance gates"):
        aggregate_reports(reports, pilot=None)


def test_million_aggregator_rejects_linux_reports() -> None:
    linux_report = _report(
        workload="resting",
        identifiers="long",
        codec="zstd-5",
        platform="Linux",
        repetition=1,
        mode="pilot",
    )
    windows_report = _report(
        workload="resting",
        identifiers="long",
        codec="zstd-5",
        platform="Windows",
        repetition=2,
        mode="pilot",
    )
    with pytest.raises(ValueError, match="platform is not Windows"):
        aggregate_reports([linux_report, windows_report], pilot=True)


def test_full_matrix_aggregator_requires_all_40_windows_repeat_cells() -> None:
    reports = [
        _report(
            workload=workload,
            identifiers=identifiers,
            codec=codec,
            platform=platform,
            repetition=repetition,
        )
        for workload in ("matched", "resting", "cancel", "multi", "mixed")
        for identifiers in ("short", "long")
        for codec in ("zstd-5", "zstd-19")
        for platform in ("Windows",)
        for repetition in (1, 2)
    ]
    summary = aggregate_reports(reports, pilot=False)
    assert summary["schema"] == FULL_SUMMARY_SCHEMA
    assert summary["cell_count"] == summary["required_cell_count"] == 40
    assert len(summary["statistical_analysis"]["groups"]) == 20
    assert all(
        group["n_independent_paired_runs"] == 2
        and group["analysis_status"] == "exploratory"
        for group in summary["statistical_analysis"]["groups"]
    )
    with pytest.raises(ValueError, match="full million matrix incomplete"):
        aggregate_reports(reports[:-1], pilot=False)

    pilot_mixed = copy.deepcopy(reports)
    pilot_index = next(
        index
        for index, report in enumerate(pilot_mixed)
        if report["request"]["workload"] == "resting"  # type: ignore[index]
        and report["request"]["identifiers"] == "long"  # type: ignore[index]
        and report["request"]["range_codec"] == "zstd-5"  # type: ignore[index]
    )
    request = pilot_mixed[pilot_index]["request"]
    pilot_request = make_request(
        mode="pilot",
        workload="resting",
        identifiers="long",
        range_codec="zstd-5",
        repetition=request["repetition"],  # type: ignore[index]
    )
    pilot_mixed[pilot_index]["request"] = pilot_request
    pilot_mixed[pilot_index]["mode"] = "pilot"
    with pytest.raises(ValueError, match="cannot mix pilot and batch"):
        aggregate_reports(pilot_mixed, pilot=False)

    different_source = copy.deepcopy(reports)
    different_source[1]["workload"]["source_head_hash"] = "different-source"  # type: ignore[index]
    different_source[1]["arms"]["v14-default"]["source_head_hash"] = "different-source"  # type: ignore[index]
    different_source[1]["arms"]["v14-lab"]["source_head_hash"] = "different-source"  # type: ignore[index]
    different_source[1]["arms"]["v14-default"]["v8_source_head_hash"] = "different-source"  # type: ignore[index]
    different_source[1]["arms"]["v14-lab"]["v8_source_head_hash"] = "different-source"  # type: ignore[index]
    with pytest.raises(ValueError, match="top-level workload differs from raw stages"):
        aggregate_reports(different_source, pilot=False)

    tampered = copy.deepcopy(reports[0])
    tampered["screen_proof"]["summary_sha256"] = "0" * 64  # type: ignore[index]
    with pytest.raises(ValueError, match="pinned full-layout screen"):
        aggregate_reports([tampered, *reports[1:]], pilot=False)

    top_level_tampered = copy.deepcopy(reports[0])
    top_level_tampered["arms"]["v14-default"]["retained_file_family_bytes"] = 201  # type: ignore[index]
    with pytest.raises(ValueError, match="top-level arms differs from raw stages"):
        aggregate_reports([top_level_tampered], pilot=False)

    raw_tampered = copy.deepcopy(reports[0])
    raw_tampered["stages"]["online-v14-default"]["result"]["retained_file_family_bytes"] = 201  # type: ignore[index]
    with pytest.raises(ValueError, match="projection hash"):
        aggregate_reports([raw_tampered], pilot=False)



def test_million_summary_reports_run_level_cv_and_paired_effects() -> None:
    reports = [
        _report(
            workload="resting",
            identifiers="long",
            codec="zstd-5",
            platform="Windows",
            repetition=repetition,
            mode="pilot",
        )
        for repetition in (1, 2)
    ]
    for report in reports:
        repetition = int(report["request"]["repetition"])
        stages = report["stages"]
        for candidate, is_lab in (("v14-default", False), ("v14-lab", True)):
            offset = 1 if is_lab else 0
            online_stage = stages[f"online-{candidate}"]
            online_stage["peak_rss_bytes"] = 1_000 + repetition * 10 + offset * 100
            online_stage["sampled_workspace_peak_bytes"] = (
                2_000 + repetition * 10 + offset * 100
            )
            online_stage["result"].update(
                {
                    "retained_file_family_bytes": (
                        200 - repetition * 2 - offset * 18
                    ),
                    "write_actions_per_second": (
                        100_000 + repetition * 100 + offset * 1_000
                    ),
                    "write_trades_per_second": 0.0,
                    "online_seal_seconds": (
                        4.0 + repetition * 0.1 + offset * 0.2
                    ),
                    "first_online_seal_seconds": (
                        2.0 + repetition * 0.05 + offset * 0.1
                    ),
                    "final_online_seal_seconds": (
                        2.0 + repetition * 0.05 + offset * 0.1
                    ),
                    "group_commit_latency_ms": {
                        "p50": 0.20 + repetition * 0.01 + offset * 0.02,
                        "p95": 0.50 + repetition * 0.02 + offset * 0.05,
                        "p99": 1.00 + repetition * 0.05 + offset * 0.10,
                        "samples": 100,
                    },
                }
            )
            verify_stage = stages[f"verify-{candidate}"]
            verify_stage["peak_rss_bytes"] = 1_000 + repetition * 10 + offset * 100
            verify_stage["sampled_workspace_peak_bytes"] = (
                2_000 + repetition * 10 + offset * 100
            )
            verify_stage["result"]["arms"]["v14"][
                "independent_recovery_seconds"
            ] = 3.0 + repetition * 0.1 + offset * 0.2
        _refresh_report_projection(report)

    summary = aggregate_reports(reports, pilot=True)
    analysis = summary["statistical_analysis"]
    assert analysis["schema"] == STATISTICAL_ANALYSIS_SCHEMA
    assert len(analysis["groups"]) == 1
    group = analysis["groups"][0]
    assert group["n_independent_paired_runs"] == 2
    assert group["analysis_status"] == "exploratory"

    size = group["metrics"]["retained_file_family_bytes"]
    assert size["arms"]["v14-lab"]["mean"] < size["arms"]["v14-default"]["mean"]
    assert size["paired_effect"]["estimate"] < 0
    assert any(
        "small_sample_exploratory" in warning
        for warning in size["paired_effect"]["warnings"]
    )

    trades = group["metrics"]["write_trades_per_second"]
    assert trades["arms"]["v14-default"]["cv"] is None
    assert trades["arms"]["v14-default"]["cv_status"] == "unavailable"

    latency = group["metrics"]["group_commit_latency_ms.p99"]
    assert "not a pooled action-level" in latency["interpretation"]


def test_million_workflow_pins_current_screen_artifact_and_filename() -> None:
    workflow = Path(".github/workflows/v14-layout-million-certification.yml").read_text(
        encoding="utf-8"
    )
    from marketworld.benchmarks.v14_layout_million_certification import SCREEN_PROOF

    # Derived, not frozen: the workflow and the certifier are two places that must
    # hold the same pin, and a hardcoded copy here only drifts from both.
    assert f"SCREEN_SHA: {SCREEN_PROOF['benchmark_source_sha']}" in workflow
    assert f"run-id: {SCREEN_PROOF['run_id']}" in workflow
    assert f'EXPECTED_RUN_ID: "{SCREEN_PROOF["run_id"]}"' in workflow
    assert f'EXPECTED_ARTIFACT_ID: "{SCREEN_PROOF["artifact_id"]}"' in workflow
    assert f'EXPECTED_SCREEN_SHA: {SCREEN_PROOF["benchmark_source_sha"]}' in workflow
    assert f'EXPECTED_SUMMARY_SHA256: {SCREEN_PROOF["summary_sha256"]}' in workflow
    assert f"EXPECTED_ARTIFACT_DIGEST: {SCREEN_PROOF['artifact_digest']}" in workflow
    assert (
        "SUMMARY: ${{ runner.temp }}/pinned-v14-layout-screen/"
        "marketworld-v14-layout-summary.json"
    ) in workflow
    assert "/pinned-v14-layout-screen/v14-layout-summary.json" not in workflow
    assert "47594940234" not in workflow
    assert "ff9987eb5d62c19443acf3e3d80963b2045efb6a" not in workflow
    assert "branch-guard:" in workflow
    assert "needs: branch-guard" in workflow
    assert 'REF: ${{ github.ref }}' in workflow
    assert 'refs/heads/work/next-stage-observatory' in workflow


def test_million_certification_performance_matrix_is_windows_only() -> None:
    workflow = Path(".github/workflows/v14-layout-million-certification.yml").read_text(
        encoding="utf-8"
    )
    assert "os: [windows-latest]" in workflow
    assert "ubuntu-latest" not in workflow
    assert "runs-on: windows-latest" in workflow


def test_full_aggregate_request_requires_exact_20_unique_batches() -> None:
    dimensions = [
        (workload, identifier, codec)
        for workload in ("matched", "resting", "cancel", "multi", "mixed")
        for identifier in ("short", "long")
        for codec in ("zstd-5", "zstd-19")
    ]
    request = {
        "schema": FULL_AGGREGATE_REQUEST_SCHEMA,
        "batches": [
            {"workload": w, "identifiers": i, "range_codec": c, "run_id": str(1000 + index)}
            for index, (w, i, c) in enumerate(dimensions)
        ],
    }
    assert len(validate_full_aggregate_request(request)) == 20
    with pytest.raises(ValueError, match="20 batch run"):
        validate_full_aggregate_request(
            {"schema": FULL_AGGREGATE_REQUEST_SCHEMA, "batches": request["batches"][:-1]}
        )
    duplicate = copy.deepcopy(request)
    duplicate["batches"][1]["run_id"] = duplicate["batches"][0]["run_id"]  # type: ignore[index]
    with pytest.raises(ValueError, match="run ids must be unique"):
        validate_full_aggregate_request(duplicate)


def test_full_batch_metadata_requires_successful_run_and_four_digest_bound_artifacts() -> None:
    run = {
        "id": 4321,
        "event": "workflow_dispatch",
        "status": "completed",
        "conclusion": "success",
        "head_sha": "a" * 40,
        "head_branch": "work/next-stage-observatory",
        "workflow_id": 7,
    }
    workflow = {"id": 7, "path": ".github/workflows/v14-layout-million-certification.yml"}
    artifacts = [
        {
            "id": index,
            "name": f"v14-layout-million-{os_name}-r{repeat}",
            "expired": False,
            "digest": "sha256:" + str(index).zfill(64),
        }
        for index, (os_name, repeat) in enumerate(
            (
                (os_name, repeat)
                for os_name in ("windows-latest",)
                for repeat in (1, 2)
            ),
            start=1,
        )
    ]
    artifacts.append(
        {
            "id": 99,
            "name": "v14-layout-million-summary",
            "expired": False,
            "digest": "sha256:" + "f" * 64,
        }
    )
    report_artifacts, summary_artifact = validate_full_batch_run_metadata(
        run,
        workflow,
        artifacts,
        run_id="4321",
        source_sha="a" * 40,
        expected_source_sha="a" * 40,
    )
    assert len(report_artifacts) == 2
    assert summary_artifact["name"] == "v14-layout-million-summary"
    with pytest.raises(ValueError, match="successful matching workflow"):
        validate_full_batch_run_metadata(
            {**run, "conclusion": "failure"},
            workflow,
            artifacts,
            run_id="4321",
            source_sha="a" * 40,
            expected_source_sha="a" * 40,
        )
    with pytest.raises(ValueError, match="exactly two Windows"):
        validate_full_batch_run_metadata(
            run,
            workflow,
            artifacts[:-2],
            run_id="4321",
            source_sha="a" * 40,
            expected_source_sha="a" * 40,
        )
    with pytest.raises(ValueError, match="unexpected report artifact"):
        validate_full_batch_run_metadata(
            run,
            workflow,
            [
                *artifacts,
                {
                    "id": 100,
                    "name": "v14-layout-million-unexpected",
                    "expired": False,
                    "digest": "sha256:" + "e" * 64,
                },
            ],
            run_id="4321",
            source_sha="a" * 40,
            expected_source_sha="a" * 40,
        )
    with pytest.raises(ValueError, match="successful matching workflow"):
        validate_full_batch_run_metadata(
            run,
            workflow,
            artifacts,
            run_id="4321",
            source_sha="a" * 40,
            expected_source_sha="b" * 40,
        )


def test_artifact_second_request_has_no_token_and_redirect_is_not_followed_automatically() -> None:
    request = _artifact_blob_request(
        "https://release-assets.githubusercontent.com/signed/archive.zip"
    )
    assert request.get_header("Authorization") is None
    assert request.get_header("Accept") == "application/octet-stream"
    assert (
        _NoRedirect().redirect_request(
            request, None, 302, "Found", {}, "https://objects.githubusercontent.com/archive"
        )
        is None
    )
    with pytest.raises(ValueError, match="HTTPS"):
        _artifact_blob_request("http://objects.githubusercontent.com/insecure")
    with pytest.raises(ValueError, match="trusted HTTPS blob"):
        _artifact_blob_request("https://attacker.example/steal")


def test_authenticated_screen_api_redirect_fails_closed_without_second_host_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import urllib.error
    import urllib.request

    calls: list[urllib.request.Request] = []

    class RedirectingOpener:
        def open(self, request: urllib.request.Request, *, timeout: int) -> Any:
            calls.append(request)
            raise urllib.error.HTTPError(
                request.full_url,
                302,
                "Found",
                {"Location": "https://attacker.example/collect"},
                None,
            )

    def build_opener(handler: Any) -> RedirectingOpener:
        assert isinstance(handler, _NoRedirect)
        return RedirectingOpener()

    monkeypatch.setattr(urllib.request, "build_opener", build_opener)
    with pytest.raises(urllib.error.HTTPError):
        validate_pinned_screen_run_from_github(repository="owner/repo", token="secret-test-token")
    assert len(calls) == 1
    assert calls[0].full_url.startswith("https://api.github.com/repos/owner/repo/")
    assert calls[0].get_header("Authorization") == "Bearer secret-test-token"


@pytest.mark.parametrize(
    "url",
    [
        "http://api.github.com/repos/owner/repo",
        "https://attacker.example/repos/owner/repo",
        "https://user@api.github.com/repos/owner/repo",
        "https://user:password@api.github.com/repos/owner/repo",
        "https://api.github.com:444/repos/owner/repo",
    ],
)
def test_authenticated_github_api_rejects_unsafe_authority_before_network(url: str) -> None:
    with pytest.raises(ValueError, match="authenticated GitHub API"):
        _github_json(url, "secret-test-token")


def test_workflow_has_single_explicit_non_full_summarize_gate() -> None:
    import re

    workflow = (
        Path(__file__).parents[1] / ".github/workflows/v14-layout-million-certification.yml"
    ).read_text(encoding="utf-8")
    match = re.search(
        r"(?ms)^  summarize:\n(?P<body>.*?)(?=^  [a-z][a-z0-9-]*:\n|\Z)",
        workflow,
    )
    assert match is not None
    conditions = re.findall(r"(?m)^    if: (.+)$", match.group("body"))
    assert conditions == ["always() && inputs.mode != 'full-aggregate'"]


def test_aggregation_rejects_failed_or_missing_gates() -> None:
    reports = [
        _report(
            workload="resting",
            identifiers="long",
            codec="zstd-5",
            platform=platform,
            repetition=repetition,
            mode="pilot",
        )
        for platform in ("Windows",)
        for repetition in (1, 2)
    ]
    reports[0]["gates"] = {}
    with pytest.raises(ValueError, match="failed or missing acceptance gates"):
        aggregate_reports(reports, pilot=True)


def test_workflow_uploads_failure_diagnostics_outside_acceptance_artifacts() -> None:
    workflow = Path(".github/workflows/v14-layout-million-certification.yml").read_text(
        encoding="utf-8"
    )
    attest = workflow.index("name: v14-layout-diagnostics-")
    assert "if: failure()" in workflow[attest - 80 : attest]
    assert "attempt-${{ github.run_attempt }}" in workflow[attest : attest + 150]
    assert "v14-layout-million/*-failure.json" in workflow[attest : attest + 280]
    assert "pattern: v14-layout-million-*" in workflow[attest:]


def test_gate_failure_description_names_the_gates() -> None:
    from marketworld.benchmarks.v14_layout_million_certification import (
        describe_gate_failures,
    )

    described = describe_gate_failures(
        {
            "certification_status": "failed",
            "gates": {"v14-default_peak_rss_le_1gb": False, "chain_ok": True},
            "max_stage_peak_rss_bytes": 2775080960,
        },
        {"v14-default_peak_rss_le_1gb", "chain_ok", "workspace_ok"},
    )

    assert "failed gates: v14-default_peak_rss_le_1gb" in described
    assert "missing gates: workspace_ok" in described
    assert "2775080960" in described
    assert "chain_ok" not in described.split("failed gates:")[1].split(";")[0]


def test_gate_failure_description_handles_an_empty_gate_map() -> None:
    from marketworld.benchmarks.v14_layout_million_certification import (
        describe_gate_failures,
    )

    assert describe_gate_failures({"gates": {}}, {"a"}) == "no gates recorded"


def test_the_head_gate_requires_the_default_writer_to_match_exactly() -> None:
    from marketworld.benchmarks.v14_layout_million_certification import (
        arm_reproduces_v8_head,
    )

    generated = {"source_head_hash": "aaa"}

    assert arm_reproduces_v8_head("v14-default", {"source_head_hash": "aaa"}, generated)
    assert not arm_reproduces_v8_head(
        "v14-default",
        {
            "source_head_hash": "bbb",
            "exact_semantic_evidence_match": True,
            "source_bytes_unchanged": True,
        },
        generated,
    )


def test_the_lab_head_may_differ_only_with_semantic_evidence() -> None:
    from marketworld.benchmarks.v14_layout_million_certification import (
        arm_reproduces_v8_head,
    )

    generated = {"source_head_hash": "aaa"}
    differing = {"source_head_hash": "bbb"}

    assert arm_reproduces_v8_head("v14-lab", {"source_head_hash": "aaa"}, generated)
    assert arm_reproduces_v8_head(
        "v14-lab",
        {**differing, "exact_semantic_evidence_match": True, "source_bytes_unchanged": True},
        generated,
    )
    assert not arm_reproduces_v8_head(
        "v14-lab",
        {**differing, "exact_semantic_evidence_match": False, "source_bytes_unchanged": True},
        generated,
    )
    assert not arm_reproduces_v8_head(
        "v14-lab",
        {**differing, "exact_semantic_evidence_match": True, "source_bytes_unchanged": False},
        generated,
    )


def test_the_reference_is_reported_apart_from_the_candidates() -> None:
    from marketworld.benchmarks.v14_layout_million_certification import (
        separate_resource_usage,
    )

    stages = {
        "generate-v8": {"peak_rss_bytes": 1_227_000_000},
        "online-v14-default": {"peak_rss_bytes": 827_000_000},
        "online-v14-lab": {"peak_rss_bytes": 833_000_000},
        "verify-v14-default": {"peak_rss_bytes": 267_000_000},
        "verify-v14-lab": {"peak_rss_bytes": 267_000_000},
    }
    arms = {
        "v14-default": {"retained_file_family_bytes": 124_833_792},
        "v14-lab": {"retained_file_family_bytes": 90_415_104},
    }

    separation = separate_resource_usage(
        stages, arms, reference_file_family_bytes=669_798_400,
        workspace_peak_bytes=1_031_000_000,
    )

    assert separation["reference_peak_rss_bytes"] == 1_227_000_000
    assert separation["candidate_peak_rss_bytes"] == 833_000_000
    assert separation["reference_stage_names"] == ["generate-v8"]
    assert "generate-v8" not in separation["candidate_stage_names"]
    assert separation["candidate_retained_file_family_bytes"]["v14-lab"] == 90_415_104
    assert separation["workspace_peak_bytes"] == 1_031_000_000


@pytest.mark.parametrize("unchanged,semantic,expected", [
    (True, True, True), (False, True, False), (True, False, False),
])
def test_long_matched_projection_keeps_source_check_and_workspace_failure(
    unchanged: bool, semantic: bool, expected: bool,
) -> None:
    # Reproduce the independent failures in Windows batch 48976024604.
    report = _report(
        workload="matched", identifiers="long", codec="zstd-5",
        platform="Windows", repetition=1,
    )
    stages = report["stages"]
    stages["online-v14-default"]["sampled_workspace_peak_bytes"] = 1_031_210_251
    verify = stages["verify-v14-lab"]["result"]
    verify["source_bytes_unchanged"] = unchanged
    verify["arms"]["v14"].update(
        source_head_hash="different-checkpoint-head",
        exact_raw_evidence_match=False,
        exact_semantic_evidence_match=semantic,
    )
    stages["online-v14-lab"]["result"]["source_head_hash"] = "different-checkpoint-head"
    gates = _projection_from_stages(report)["gates"]
    assert gates["same_v8_head_and_state"] is expected
    assert gates["v14-lab_source_unchanged"] is unchanged
    assert gates["sampled_workspace_peak_le_1gb"] is False
    assert gates["v14-default_sampled_workspace_le_1gb"] is False
    stages["verify-v14-default"]["result"]["arms"]["v14"]["source_head_hash"] = "wrong"
    assert not _projection_from_stages(report)["gates"]["same_v8_head_and_state"]


def test_diagnostic_replay_preserves_failed_attempts(tmp_path: Path) -> None:
    from marketworld.benchmarks.million_diagnostics import diagnose
    from marketworld.benchmarks.v14_layout_million_certification import FAILURE_SCHEMA

    report = _report(
        workload="matched", identifiers="long", codec="zstd-5",
        platform="Windows", repetition=1,
    )
    report["certification_status"] = "failed"
    report["gates"]["historical_failure"] = False
    for name in ("v14-default", "v14-lab"):
        report["stages"][f"online-{name}"]["result"].update(
            group_commit_latency_ms={"p95": 10, "p99": 20}, write_actions_per_second=9000,
        )
    report["stages"]["online-v14-default"]["sampled_workspace_peak_bytes"] = 1_000_000_001
    payload = json.dumps(report)
    path = tmp_path / "v14-layout-million-report.json"
    path.write_text(payload)
    failure = {
        "schema": FAILURE_SCHEMA,
        "stage": "acceptance-gates",
        "request": report["request"],
        "certification_source_sha": report["certification_source_sha"],
        "certification_run_id": report["certification_run_id"],
        "certification_run_attempt": "1",
    }
    marker = tmp_path / "v14-layout-million-failure.json"
    marker.write_text(json.dumps(failure))
    row, = diagnose([tmp_path])
    assert row["original_failed_gates"] == ["historical_failure"]
    assert "sampled_workspace_peak_le_1gb" in row["recomputed_failed_gates"]
    assert row["failure_stage"] == "acceptance-gates"
    assert row["measurements"]["v14-lab"]["p99_ms"] == 20
    assert path.read_text() == payload
    failure["certification_run_attempt"] = "2"
    marker.write_text(json.dumps(failure))
    first, second = diagnose([tmp_path])
    assert "failure_stage" not in first and "measurements" not in second
    with pytest.raises(ValueError, match="duplicate"):
        diagnose([tmp_path, tmp_path])
    failure["certification_run_attempt"] = "1"
    failure["certification_source_sha"] = "f" * 40
    marker.write_text(json.dumps(failure))
    with pytest.raises(ValueError, match="inconsistent"):
        diagnose([tmp_path])
