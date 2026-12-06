from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from marketworld.benchmarks.observatory_report import (
    SCHEMA,
    build_observatory_report,
    build_online_storage_certification_report,
    load_screen_input,
    main,
)


def _sample(repeat: int, *, actions_per_second: float, latency_offset: float) -> dict[str, Any]:
    return {
        "repeat": repeat,
        "actions_per_second": actions_per_second,
        "trades_per_second": actions_per_second / 2,
        "write_seconds": 100.0 / actions_per_second,
        "seal_seconds": 8.0,
        "recovery_seconds": 3.0,
        "file_family_bytes": 1_000_000.0,
        "file_family_reduction_percent_vs_v8": 82.5,
        "cumulative_locator_bytes_encoded": 50_000.0,
        "online_stage_peak_rss_bytes": 200_000_000,
        "online_stage_workspace_bytes": 100_000_000,
        "group_commit_latency_ms": {
            "p50": 10.0 + latency_offset,
            "p95": 20.0 + latency_offset,
            "p99": 30.0 + latency_offset,
            "samples": 395,
        },
    }


def _payload() -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "code_commit": "a" * 40,
        "workflow_run_id": 987654,
        "workflow_run_url": "https://example.invalid/actions/runs/987654",
        "sample_count": 2,
        "sample_protocol": "100k durable test actions; SQLite DELETE/FULL",
        "measurement_semantics": "run-level summaries",
        "reports": [
            {
                "platform": "Linux",
                "workload": "matched",
                "identifiers": "short",
                "codec": "zstd-5",
                "actions": 100_000,
                "fills": 50_000,
                "source_head_hash": "b" * 64,
                "repeat_order": [1, 2],
                "arms": {
                    "v14": {
                        "samples": [
                            _sample(1, actions_per_second=100.0, latency_offset=0.0),
                            _sample(2, actions_per_second=110.0, latency_offset=2.0),
                        ]
                    },
                    "v16": {
                        "samples": [
                            _sample(1, actions_per_second=120.0, latency_offset=-1.0),
                            _sample(2, actions_per_second=130.0, latency_offset=1.0),
                        ]
                    },
                },
            }
        ],
    }


def _v9_profile(run: int) -> dict[str, Any]:
    source_hash = "c" * 64
    live_fingerprint = "d" * 64

    def profiled_stage(*, wall: float, cpu: float) -> dict[str, Any]:
        return {
            "calls": 1,
            "wall_seconds": wall,
            "cpu_seconds": cpu,
            "input_bytes": 1000 * run,
            "output_bytes": 500 * run,
            "sampled_peak_rss_bytes": 20_000_000 + run,
            "sampled_peak_workspace_bytes": 3_000_000 + run,
            "sampled_peak_sqlite_sidecar_bytes": 0,
            "resource_samples": 4,
        }

    arm = {
        "independent_recovery_seconds": 1.0 + run / 10,
        "write_seconds": 2.0 + run / 10,
        "write_actions_per_second": 5000.0 + run,
        "write_trades_per_second": 2500.0 + run,
        "retained_file_family_bytes": 1200 + run,
        "file_family": {"online-v14.sqlite3": 1200 + run},
        "source_head_hash": source_hash,
        "live_state_fingerprint": live_fingerprint,
        "online_write_verified": True,
        "online_seal_verified": True,
        "exact_raw_evidence_match": True,
        "exact_semantic_evidence_match": True,
        "exact_metadata_match": True,
        "exact_independent_v8_state_match": None,
        "candidate_bytes_unchanged": True,
        "source_bytes_unchanged": True,
    }

    def stage(name: str, *, result: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
        return {
            "stage": name,
            "worker_seconds": 3.0 + run / 10,
            "subprocess_wall_seconds": 3.5 + run / 10,
            "peak_rss_bytes": 25_000_000 + run,
            "sampled_workspace_peak_bytes": 4_000_000 + run,
            "profile_stages": profile,
            "result": result,
        }

    workload = {
        "durable_actions": 10000,
        "fills": 5000,
        "head_sequence": 10007,
        "identifiers": "long",
        "live_state_fingerprint": live_fingerprint,
        "order_identifiers": "sha256-128bit-hex",
        "pairs": 5000,
        "scenario": "matched",
        "source_head_hash": source_hash,
    }
    return {
        "report_version": 9,
        "platform": "Windows-10-test",
        "python": "3.13.0",
        "sqlite": "3.51.1",
        "range_codec": "zstd-5",
        "range_block_version": 5,
        "selected_arms": ["v14"],
        "checkpoint_layouts": {"v14": "default"},
        "github_sha": None,
        "certification_mode": "online_storage_certification",
        "stage_profile": {
            "schema_version": 1,
            "timing_semantics": "nested stages overlap; CPU is current-thread time",
            "resource_peak_semantics": "sampled lower bound",
            "resource_sample_interval_seconds": 0.1,
        },
        "workload": workload,
        "arms": {"v14": arm},
        "stages": {
            "online-v14": stage(
                "online-v14",
                result={"file_family": {"online-v14.sqlite3": 1200 + run}},
                profile={
                    "sqlite_write": profiled_stage(wall=1.0 + run / 10, cpu=0.8 + run / 10)
                },
            ),
            "verify-v14": stage(
                "verify-v14",
                result={},
                profile={
                    "independent_recovery": profiled_stage(
                        wall=1.2 + run / 10, cpu=0.9 + run / 10
                    ),
                    "hash_verification": profiled_stage(
                        wall=0.3 + run / 10, cpu=0.2 + run / 10
                    ),
                },
            ),
        },
        "max_stage_peak_rss_bytes": 30_000_000 + run,
        "sampled_workspace_peak_bytes": 5_000_000 + run,
    }


def test_report_summarizes_each_arm_and_paired_run_differences() -> None:
    result = build_observatory_report(_payload(), seed=31)

    assert result["source"]["schema"] == SCHEMA
    assert result["source"]["commit"] == "a" * 40
    assert result["source"]["workflow_run_id"] == 987654
    assert result["source"]["durability"] == {
        "database": "SQLite",
        "journal_mode": "DELETE",
        "synchronous": "FULL",
        "evidence_field": "sample_protocol",
        "evidence_scope": "artifact-level protocol declaration",
        "per_cell_structured_field_available": False,
    }
    assert result["analysis"]["pairing_unit"] == (
        "screen repeat ID; one value per whole benchmark run"
    )
    assert result["analysis"]["comparability_requirements"][
        "repeat_id_pairing_alone_is_sufficient"
    ] is False
    assert len(result["groups"]) == 1

    group = result["groups"][0]
    assert (group["platform"], group["workload"], group["identifiers"]) == (
        "Linux",
        "matched",
        "short",
    )
    assert (group["codec"], group["actions"], group["fills"]) == (
        "zstd-5",
        100_000,
        50_000,
    )
    assert group["source_head_hash"] == "b" * 64
    v14 = group["arms"]["v14"]["metrics"]["actions_per_second"]
    assert v14["description"]["n"] == 2
    assert v14["description"]["mean"] == 105.0
    assert v14["bootstrap_ci"]["mean"]["sample_size"] == 2
    assert v14["observations_by_repeat"] == {"1": 100.0, "2": 110.0}

    paired_mean = group["paired_differences"]["actions_per_second"]["bootstrap_ci"][
        "mean"
    ]
    assert paired_mean["comparison"] == "candidate - reference"
    assert paired_mean["estimate"] == 20.0
    assert paired_mean["lower"] == 20.0
    assert paired_mean["upper"] == 20.0
    assert group["paired_differences"]["actions_per_second"]["paired_repeat_ids"] == [
        1,
        2,
    ]
    json.dumps(result, allow_nan=False)


def test_group_commit_percentiles_remain_run_level_aggregates() -> None:
    result = build_observatory_report(_payload(), seed=4)
    metric = result["groups"][0]["arms"]["v14"]["metrics"]
    p99 = metric["group_commit_latency_ms.p99"]

    assert p99["measurement_level"] == (
        "within-run percentile values summarized across benchmark repeats"
    )
    assert p99["raw_latency_values_available"] is False
    assert p99["description"]["n"] == 2
    assert p99["observations_by_repeat"] == {"1": 30.0, "2": 32.0}
    diagnostic = p99["per_run_p99_tail_diagnostic"]
    assert diagnostic["operation_samples_per_run"] == {"1": 395, "2": 395}
    assert diagnostic["minimum_expected_upper_tail_observations"] == 3.95
    assert diagnostic["status"] == "exploratory"
    assert "about 3.95" in diagnostic["warning"]
    assert "cannot be recomputed" in diagnostic["threshold_note"]


def test_raw_group_commit_observations_recompute_percentiles_and_keep_statuses() -> None:
    payload = _payload()
    for arm in payload["reports"][0]["arms"].values():
        for sample in arm["samples"]:
            sample["group_commit_latency_ms"] = {
                "p50": 1.0,
                "p95": 3.0,
                "p99": 3.0,
                "samples": 2,
                "observations": [
                    {"status": "success", "latency_ms": 1.0},
                    {"status": "success", "latency_ms": 3.0},
                    {"status": "failed", "latency_ms": 4.0, "failure_type": "OSError"},
                    {"status": "missing", "latency_ms": None},
                ],
            }

    result = build_observatory_report(payload, seed=4)
    p99 = result["groups"][0]["arms"]["v14"]["metrics"][
        "group_commit_latency_ms.p99"
    ]["group_commit_raw_observations"]
    assert p99["available"] is True
    assert p99["measurement_unit"] == "group_commit_acknowledgement"
    assert p99["sample_count"] == 4
    assert p99["failed_count"] == 2
    assert p99["missing_count"] == 2
    assert p99["p50_ms"] == 1.0
    assert p99["p95_ms"] == 3.0
    assert p99["p99_ms"] == 3.0
    assert p99["status"] == "raw_observations_include_failures_or_missing"


def test_raw_latency_success_count_must_match_legacy_samples_field() -> None:
    payload = _payload()
    sample = payload["reports"][0]["arms"]["v14"]["samples"][0]
    sample["group_commit_latency_ms"]["observations"] = [
        {"status": "success", "latency_ms": 1.0},
    ]

    with pytest.raises(ValueError, match="must equal successful raw observations"):
        build_observatory_report(payload)


def test_json_and_zip_inputs_are_loaded_without_extracting(tmp_path: Path) -> None:
    payload = _payload()
    json_path = tmp_path / "screen.json"
    json_path.write_text(json.dumps(payload), encoding="utf-8")
    assert load_screen_input(json_path) == payload

    zip_path = tmp_path / "screen.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("metadata.json", json.dumps({"schema": "other"}))
        archive.writestr("reports/screen.json", json.dumps(payload))
    assert load_screen_input(zip_path) == payload
    assert not (tmp_path / "reports").exists()


def test_cli_writes_json_report_when_output_is_given(tmp_path: Path) -> None:
    input_path = tmp_path / "input.json"
    output_path = tmp_path / "report.json"
    input_path.write_text(json.dumps(_payload()), encoding="utf-8")

    status = main(
        [
            "--input",
            str(input_path),
            "--output",
            str(output_path),
            "--reference-arm",
            "v14",
            "--candidate-arm",
            "v16",
            "--seed",
            "5",
        ]
    )

    assert status == 0
    saved = json.loads(output_path.read_text(encoding="utf-8"))
    assert saved["analysis"]["seed"] == 5


def test_cli_refuses_to_overwrite_existing_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_path = tmp_path / "input.json"
    output_path = tmp_path / "report.json"
    input_path.write_text(json.dumps(_payload()), encoding="utf-8")
    original = b"existing report bytes\x00\r\n"
    output_path.write_bytes(original)

    status = main(["--input", str(input_path), "--output", str(output_path)])

    assert status == 2
    assert output_path.read_bytes() == original
    assert "output already exists" in capsys.readouterr().err


def test_missing_repeat_pair_fails_instead_of_dropping_a_run() -> None:
    payload = _payload()
    payload["reports"][0]["arms"]["v16"]["samples"].pop()

    with pytest.raises(ValueError, match="repeat IDs are not paired"):
        build_observatory_report(payload)


def test_duplicate_repeat_id_fails_instead_of_overwriting_a_run() -> None:
    payload = _payload()
    duplicate = dict(payload["reports"][0]["arms"]["v14"]["samples"][0])
    payload["reports"][0]["arms"]["v14"]["samples"].append(duplicate)

    with pytest.raises(ValueError, match="duplicates run ID 1"):
        build_observatory_report(payload)


def test_duplicate_cell_and_count_mismatch_are_rejected() -> None:
    payload = _payload()
    payload["reports"].append(payload["reports"][0])
    with pytest.raises(ValueError, match="duplicate report cell"):
        build_observatory_report(payload)

    payload = _payload()
    payload["sample_count"] = 3
    with pytest.raises(ValueError, match="sample_count does not match"):
        build_observatory_report(payload)


@pytest.mark.parametrize("source_hash", [None, "b" * 63, "z" * 64])
def test_missing_or_invalid_source_head_hash_is_rejected(source_hash: object) -> None:
    payload = _payload()
    payload["reports"][0]["source_head_hash"] = source_hash

    with pytest.raises(ValueError, match="source_head_hash"):
        build_observatory_report(payload)


def test_source_head_hash_must_match_across_configuration_cells() -> None:
    payload = _payload()
    second_cell = dict(payload["reports"][0])
    second_cell["platform"] = "Windows"
    second_cell["source_head_hash"] = "c" * 64
    payload["reports"].append(second_cell)

    with pytest.raises(ValueError, match="source_head_hash differs"):
        build_observatory_report(payload)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("code_commit", "abc123", "full 40- or 64-character"),
        ("workflow_run_id", None, "workflow_run_id"),
        ("workflow_run_url", "https://example.invalid/run/987654", "workflow_run_url"),
        ("measurement_semantics", "", "measurement_semantics"),
        ("sample_protocol", "100k durable actions without a mode", "sample_protocol"),
        (
            "sample_protocol",
            "SQLite DELETE/FULL and SQLite WAL/NORMAL",
            "exactly one consistent SQLite",
        ),
    ],
)
def test_missing_or_conflicting_source_and_durability_metadata_is_rejected(
    field: str, value: object, message: str,
) -> None:
    payload = _payload()
    payload[field] = value

    with pytest.raises(ValueError, match=message):
        build_observatory_report(payload)


def test_invalid_schema_and_arm_names_are_rejected() -> None:
    payload = _payload()
    payload["schema"] = "other"
    with pytest.raises(ValueError, match="input schema must be"):
        build_observatory_report(payload)

    with pytest.raises(ValueError, match="arms.missing"):
        build_observatory_report(_payload(), candidate_arm="missing")


def test_v9_profiles_summarize_recovery_stages_resources_and_files() -> None:
    profiles = [_v9_profile(1), _v9_profile(2), _v9_profile(3)]
    profiles[0]["notes"] = ["SQLite DELETE/FULL"]
    profiles[1]["arms"]["v14"]["exact_raw_evidence_match"] = False
    result = build_online_storage_certification_report(profiles, seed=17)

    assert result["schema"] == "marketworld-online-storage-certification-observatory-v1"
    assert result["source"]["report_count"] == 3
    assert result["analysis"]["source_code_sha_status"] == "missing_structured_sha"
    assert "cannot authenticate the code revision" in result["analysis"]["source_code_sha_note"]
    assert result["analysis"]["durability_status"] == "not_structured_in_v9"
    assert "Free-text notes are not parsed" in result["analysis"]["durability_note"]
    assert "DELETE/FULL" not in result["analysis"]["durability_note"]
    assert "Only 3 independent reports" in result["analysis"]["small_sample_warning"]
    assert "do not sum" in result["analysis"]["timing_note"]
    arm = result["arms"]["v14"]
    metrics = arm["metrics"]
    assert metrics["independent_recovery_seconds"]["description"]["n"] == 3
    assert metrics["recovery_profile_cpu_seconds"]["observations_by_report"] == {
        "1": 1.0,
        "2": 1.1,
        "3": 1.2,
    }
    assert metrics["online_worker_seconds"]["description"]["mean"] == pytest.approx(3.2)
    assert metrics["verify_peak_rss_bytes"]["description"]["max"] == 25_000_003
    assert metrics["write_actions_per_second"]["description"]["mean"] == pytest.approx(5002)
    hash_wall = arm["profile_stages"]["verify"]["hash_verification"]["wall_seconds"]
    assert hash_wall["description"]["n"] == 3
    assert arm["file_family"]["members"]["online-v14.sqlite3"]["description"]["mean"] == 1202
    assert arm["verification_observations"][0]["exact_independent_v8_state_match"] is None
    assert arm["verification_observations"][1]["exact_raw_evidence_match"] is False
    assert result["observations"]["v14"][1]["report_index"] == 2
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda report: report.update(platform="Linux"), "platform"),
        (lambda report: report.update(python="3.12.0"), "python"),
        (lambda report: report.update(sqlite="3.50.0"), "sqlite"),
        (lambda report: report.update(range_codec="zstd-19"), "range_codec"),
        (
            lambda report: (
                report.update(selected_arms=["v16"]),
                report.update(checkpoint_layouts={"v16": "default"}),
            ),
            "selected_arms",
        ),
        (
            lambda report: report["workload"].update(identifiers="short"),
            "workload",
        ),
        (
            lambda report: report["workload"].update(source_head_hash="e" * 64),
            "workload",
        ),
    ],
)
def test_v9_profiles_reject_mixed_samples(mutate: Any, expected: str) -> None:
    first = _v9_profile(1)
    second = _v9_profile(2)
    mutate(second)

    with pytest.raises(ValueError, match=expected):
        build_online_storage_certification_report([first, second])


def test_v9_profiles_reject_missing_fields_and_incomplete_stage_profiles() -> None:
    missing_environment = _v9_profile(1)
    del missing_environment["sqlite"]
    with pytest.raises(ValueError, match="profiles\\[0\\].sqlite is required"):
        build_online_storage_certification_report(
            [missing_environment, _v9_profile(2)]
        )

    missing_measurement = _v9_profile(1)
    del missing_measurement["stages"]["verify-v14"]["profile_stages"][
        "independent_recovery"
    ]["cpu_seconds"]
    with pytest.raises(ValueError, match="cpu_seconds is required"):
        build_online_storage_certification_report(
            [missing_measurement, _v9_profile(2)]
        )


def test_v9_input_mapping_rejects_paths_and_only_accepts_basenames() -> None:
    profiles = [_v9_profile(1), _v9_profile(2)]

    with pytest.raises(ValueError, match="basename without a directory path"):
        build_online_storage_certification_report(
            profiles,
            input_basenames=[r"C:\\private\\baseline-1.json", "baseline-2.json"],
        )

    result = build_online_storage_certification_report(
        profiles,
        input_basenames=["baseline-1.json", "baseline-2.json"],
    )
    assert result["source"]["input_reports"] == [
        {"report_index": 1, "basename": "baseline-1.json"},
        {"report_index": 2, "basename": "baseline-2.json"},
    ]


def test_v9_cli_reads_multiple_raw_profiles(tmp_path: Path) -> None:
    profile_paths = [tmp_path / f"profile-{run}.json" for run in (1, 2)]
    for run, path in enumerate(profile_paths, start=1):
        path.write_text(json.dumps(_v9_profile(run)), encoding="utf-8")
    output_path = tmp_path / "aggregate.json"

    status = main(
        [
            "--profiles",
            str(profile_paths[0]),
            str(profile_paths[1]),
            "--output",
            str(output_path),
            "--seed",
            "23",
        ]
    )

    assert status == 0
    result = json.loads(output_path.read_text(encoding="utf-8"))
    assert result["analysis"]["seed"] == 23
    assert result["source"]["report_count"] == 2
    assert result["source"]["input_reports"] == [
        {"report_index": 1, "basename": "profile-1.json"},
        {"report_index": 2, "basename": "profile-2.json"},
    ]
    assert all(
        Path(item["basename"]).name == item["basename"]
        for item in result["source"]["input_reports"]
    )
