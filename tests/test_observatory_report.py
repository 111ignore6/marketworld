from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from marketworld.benchmarks.observatory_report import (
    SCHEMA,
    build_observatory_report,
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
