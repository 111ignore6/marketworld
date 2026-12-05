from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

import marketworld.benchmarks.v14_checkpoint_layout_compare as paired

BASE_SHA = "1" * 40
WORKFLOW_SHA = "2" * 40
REQUEST_ID = "MW-V14-LAYOUT-PAIR-TEST"
PLATFORM_LINUX = "Linux-test"
FINGERPRINT = "a" * 64
SOURCE_HEAD = "b" * 64


def _certification(
    layout: str, *, repetition: int, platform_name: str = PLATFORM_LINUX
) -> dict[str, Any]:
    retained = 1_600 if layout == "default" else 1_500
    reduction = 100.0 * (2_000 - retained) / 2_000
    raw_match = layout == "default"
    semantic_match = True
    family = {"online-v14.sqlite3": retained}
    diag = {
        "file_family_bytes": family.copy(),
        "sqlite_page_count": 4,
        "sqlite_page_size": 4096,
        "sqlite_freelist_pages": 0,
        "sqlite_object_page_bytes": {"table:timeline": retained - 100},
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
        "initial_build_seconds": 1.0 + repetition / 100,
        "online_seal_seconds": 2.0 + repetition / 100,
        "independent_recovery_seconds": 3.0 + repetition / 100,
    }
    return {
        "selected_arms": ["v14"],
        "checkpoint_layouts": {"v14": layout},
        "range_codec": "zstd-5",
        "github_sha": WORKFLOW_SHA,
        "platform": platform_name,
        "python": "3.12.test",
        "sqlite": "3.test",
        "workload": {
            "pairs": 100_000,
            "durable_actions": 100_000,
            "fills": 0,
            "scenario": "resting",
            "identifiers": "long",
            "order_identifiers": "sha256-128bit-hex",
            "source_head_hash": SOURCE_HEAD,
            "live_state_fingerprint": FINGERPRINT,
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


def _comparison(repetition: int, platform_name: str = PLATFORM_LINUX) -> dict[str, Any]:
    order = ("default", paired.LAB_LAYOUT) if repetition == 1 else (paired.LAB_LAYOUT, "default")
    return paired.compare_layout_reports(
        _certification("default", repetition=repetition, platform_name=platform_name),
        _certification(paired.LAB_LAYOUT, repetition=repetition, platform_name=platform_name),
        repetition=repetition,
        layout_order=order,
        benchmark_source_sha=BASE_SHA,
        workflow_commit_sha=WORKFLOW_SHA,
        request_id=REQUEST_ID,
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


@pytest.mark.parametrize("mutation", ["fanout", "semantic", "recovery", "source", "diagnostics"])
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
    else:
        lab["arms"]["v14"]["sqlite_storage_diagnostics"]["sqlite_object_page_bytes"] = None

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
    def platform_summary(name: str) -> dict[str, Any]:
        return paired.summarize_repetitions(
            [_comparison(1, name), _comparison(2, name)],
            platform_name=name,
            benchmark_source_sha=BASE_SHA,
            workflow_commit_sha=WORKFLOW_SHA,
            request_id=REQUEST_ID,
        )

    valid = paired.aggregate_platform_reports(
        [platform_summary("Linux test"), platform_summary("Windows test")]
    )
    assert valid["sample_count"] == 4

    tampered = platform_summary("Windows test")
    tampered["comparisons"][1]["delta_lab_minus_default"]["online_seal_seconds"] += 1
    with pytest.raises(ValueError, match="projection"):
        paired.aggregate_platform_reports([platform_summary("Linux test"), tampered])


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
        ): ".github/benchmark-requests/v14-checkpoint-layout-pair.json\n",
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
