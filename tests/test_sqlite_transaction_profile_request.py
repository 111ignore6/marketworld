import json
from pathlib import Path

import pytest

from marketworld.benchmarks.request_observations import (
    SCHEMA_SQLITE_TRANSACTION_PROFILE,
    balanced_transaction_profile_orders,
)
from marketworld.benchmarks.sqlite_transaction_profile_request import (
    EXPECTED,
    MARKER_PATH,
    SAFE_BRANCH,
    _contains_absolute_path,
    build_incomplete_profile_artifact,
    build_profile_artifact,
    validate_push_request,
    validate_resource_gate,
)


def _request() -> dict[str, object]:
    return {
        **EXPECTED,
        "request_id": "sqlite-profile-20261207",
        "base_code_sha": "a" * 40,
    }


def _run(block: str, arm: str, order: int, sha: str) -> dict[str, object]:
    validation = {
        "independent_recovery": True,
        "hash_chain_verified": True,
        "state_fingerprint": "1" * 64,
        "ledger_fingerprint": "2" * 64,
        "head_sequence": 214,
        "market_revision": 214,
        "evidence_head_sha256": "3" * 64,
        "durability": {"journal_mode": "delete", "synchronous": 2},
        "trade_count": 0,
        "active_benchmark_orders": 0,
        "buyer_cash_minor_matches_fixture": True,
        "buyer_reservations_zero": True,
        "buyer_positions_zero": True,
    }
    stages = (
        {
            name: {
                "calls": 100,
                "wall_seconds": 0.1,
                "cpu_seconds": 0.05,
                "input_bytes": 10,
                "output_bytes": 10,
            }
            for name in (
                "sqlite_store_lock_wait",
                "sqlite_begin_immediate",
                "sqlite_transaction_body",
                "sqlite_commit_sync",
            )
        }
        if arm == "profile-on"
        else None
    )
    return {
        "schema_version": SCHEMA_SQLITE_TRANSACTION_PROFILE,
        "run_id": f"{block}-{arm}-private-run-id",
        "pair_block_id": block,
        "arm": arm,
        "arm_order": order,
        "status": "completed",
        "identity": {
            "commit_sha": sha,
            "worktree_clean": True,
            "python_version": "3.12.10",
        },
        "input": {
            "measured_cycles": 100,
            "warmup_cycles": 7,
            "measured_requests": 300,
            "warmup_requests": 21,
            "durability": {"journal_mode": "delete", "synchronous": 2},
            "sha256": "4" * 64,
            "initial_database_sha256": "5" * 64,
            "initial_database_bytes": 4096,
        },
        "observations": {
            "http_status_sequence": [200] * 300,
            "response_body_sha256": "6" * 64,
            "response_body_bytes": 256,
            "response_trace_sha256": "7" * 64,
            "latency_ns_by_type": {
                name: {
                    "n_observations": 100,
                    "p50_ns": 10,
                    "p95_ns": 10,
                    "p99_ns": 10,
                    "tail_status": "insufficient_tail_samples",
                    "latency_ns": [10] * 100,
                }
                for name in ("observation", "submit_order", "cancel_order")
            },
            "elapsed_seconds": 1.0,
            "throughput_requests_per_second": 300.0,
        },
        "validation": validation,
        "instrumentation": {
            "observations_enabled": False,
            "sqlite_transaction_stage_profile": {
                "enabled": arm == "profile-on",
                "stages": stages,
            },
        },
        "resources": {
            "server_cpu_seconds": 0.5,
            "peak_rss_sampled_bytes": 1000,
            "database_file_family_after_bytes": 500,
        },
        "shutdown": {"worker_shutdown_complete": True},
        "private_request_payload": "must not enter allowlisted artifact",
    }


def _report() -> dict[str, object]:
    sha = "a" * 40
    orders = balanced_transaction_profile_orders(3, EXPECTED["randomization_seed"])
    runs = [
        _run(f"pair-{block:02d}", arm, order, sha)
        for block, order_pair in enumerate(orders, start=1)
        for order, arm in enumerate(order_pair, start=1)
    ]
    return {
        "schema_version": SCHEMA_SQLITE_TRANSACTION_PROFILE,
        "status": "completed",
        "identity": {
            "commit_sha": sha,
            "worktree_clean": True,
            "python_version": "3.12.10",
            "dependency_fingerprint_sha256": "8" * 64,
        },
        "experiment": {
            "workload": "authenticated V10 observation/order/cancel loopback trace",
            "arms": ["profile-off", "profile-on"],
            "pair_orders": [list(order) for order in orders],
            "cycles_per_arm_per_pair": 100,
            "warmup_cycles_per_arm": 7,
            "randomization_seed": 20261206,
            "observation_writer": "disabled for both arms",
            "durability": {"journal_mode": "delete", "synchronous": 2},
            "profile_scope": "stage metrics reset after warmup; measured transactions only",
            "interpretation": (
                "instrumentation-overhead diagnostic; profile-on latencies are not baseline data"
            ),
            "byte_semantics": (
                "stage input/output bytes are logical payload counters, not physical writes"
            ),
            "limitations": [
                (
                    "stage-level RSS and workspace are not reported; RSS is sampled per worker, "
                    "and workspace is sampled for the full output and fixture directories"
                ),
                (
                    "the profiler's first sample per stage adds synchronous RSS/workspace sampling "
                    "outside that stage's timer but inside request latency"
                ),
            ],
        },
        "runs": runs,
        "pair_validation": [
            {"pair_block_id": f"pair-{i:02d}", "status": "valid", "reason": "responses matched"}
            for i in range(1, 4)
        ],
        "resource_gates": {
            "preflight": {
                "status": "pass",
                "total_memory_bytes": 16 * 1024**3,
                "available_memory_bytes": 8 * 1024**3,
                "output_filesystem_free_bytes": 8 * 1024**3,
                "scratch_filesystem_free_bytes": 8 * 1024**3,
                "required_available_memory_bytes": 4 * 1024**3,
                "required_free_bytes_per_filesystem": 5 * 1024**3,
            },
            "workspace": {
                "status": "pass",
                "peak_sampled_bytes": 1000,
                "sample_count": 6,
                "sampling_errors": 0,
                "limit_bytes": 1_000_000_000,
            },
            "sampled_server_rss": {
                "status": "pass",
                "observations": [1000] * 6,
                "limit_bytes": 1_000_000_000,
            },
            "database_file_family": {
                "status": "pass",
                "observations": [500] * 6,
                "limit_bytes": 1_000_000_000,
            },
            "independent_recovery": {"status": "pass"},
            "graceful_shutdown": {"status": "pass"},
            "paired_semantic_equivalence": {"status": "pass"},
        },
    }


def test_marker_router_accepts_only_single_marker_commit_pinned_to_parent() -> None:
    assert validate_push_request(
        _request(),
        before_sha="a" * 40,
        event_sha="b" * 40,
        event_parent_sha="a" * 40,
        event_ref=SAFE_BRANCH,
        changed_paths={MARKER_PATH},
    ) == {
        "request_id": "sqlite-profile-20261207",
        "benchmark_source_sha": "a" * 40,
    }


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"event_parent_sha": "c" * 40}, "single commit directly"),
        ({"event_ref": "refs/heads/main"}, "dedicated benchmark branch"),
        ({"changed_paths": {MARKER_PATH, "README.md"}}, "only the request marker"),
    ],
)
def test_marker_router_rejects_unpinned_or_non_marker_push(kwargs, message) -> None:
    params = {
        "before_sha": "a" * 40,
        "event_sha": "b" * 40,
        "event_parent_sha": "a" * 40,
        "event_ref": SAFE_BRANCH,
        "changed_paths": {MARKER_PATH},
    }
    params.update(kwargs)
    with pytest.raises(ValueError, match=message):
        validate_push_request(_request(), **params)


def test_resource_gate_requires_ram_and_both_filesystems() -> None:
    validate_resource_gate(
        {
            "status": "pass",
            "available_memory_bytes": 4 * 1024**3,
            "output_filesystem_free_bytes": 5 * 1024**3,
            "temp_filesystem_free_bytes": 5 * 1024**3,
        }
    )
    for field in ("output_filesystem_free_bytes", "temp_filesystem_free_bytes"):
        gate = {
            "status": "pass",
            "available_memory_bytes": 16 * 1024**3,
            "output_filesystem_free_bytes": 8 * 1024**3,
            "temp_filesystem_free_bytes": 8 * 1024**3,
        }
        gate[field] = None
        with pytest.raises(ValueError, match=field):
            validate_resource_gate(gate)


def test_successful_report_is_recovery_verified_and_strictly_filtered() -> None:
    report = _report()
    report["host_path"] = "C:\\Users\\runner\\private"
    artifact = build_profile_artifact(
        report,
        request_id="sqlite-profile-20261207",
        expected_sha="a" * 40,
    )
    serialized = json.dumps(artifact)
    assert artifact["status"] == "completed"
    assert len(artifact["runs"]) == 6
    assert "must not enter allowlisted artifact" not in serialized
    assert "private" not in serialized
    assert "C:\\Users\\runner\\private" not in serialized
    assert all(run["validation"]["independent_recovery"] for run in artifact["runs"])
    assert not _contains_absolute_path(artifact)
    assert all(
        type(value) is int
        for run in artifact["runs"]
        for metrics in run["measurements"]["latency_ns_by_type"].values()
        for value in metrics["latency_ns"]
    )


def test_profile_validator_rejects_missing_stage_counts_and_response_difference() -> None:
    missing_stage = _report()
    profile_on = next(run for run in missing_stage["runs"] if run["arm"] == "profile-on")
    profile_on["instrumentation"]["sqlite_transaction_stage_profile"]["stages"][
        "sqlite_commit_sync"
    ]["calls"] = 0
    with pytest.raises(ValueError, match="invalid"):
        build_profile_artifact(
            missing_stage,
            request_id="sqlite-profile-20261207",
            expected_sha="a" * 40,
        )

    different_response = _report()
    different_response["runs"][1]["observations"]["response_body_sha256"] = "f" * 64
    with pytest.raises(ValueError, match="response or recovered state differs"):
        build_profile_artifact(
            different_response,
            request_id="sqlite-profile-20261207",
            expected_sha="a" * 40,
        )


@pytest.mark.parametrize(
    "tamper",
    (
        "sample_type",
        "sample_percentile",
        "sample_count",
        "tail_status",
        "pair_id",
        "stage_nan",
        "fingerprint",
        "throughput",
    ),
)
def test_allowlisted_artifact_rejects_modified_latency_samples_or_pair_ids(tamper: str) -> None:
    report = _report()
    if tamper == "sample_type":
        report["runs"][0]["observations"]["latency_ns_by_type"]["observation"]["latency_ns"][0] = (
            "10"
        )
    elif tamper == "sample_percentile":
        report["runs"][0]["observations"]["latency_ns_by_type"]["observation"]["p95_ns"] = 11
    elif tamper == "sample_count":
        report["runs"][0]["observations"]["latency_ns_by_type"]["observation"]["n_observations"] = (
            100.0
        )
    elif tamper == "tail_status":
        report["runs"][0]["observations"]["latency_ns_by_type"]["observation"]["tail_status"] = (
            "C:\\private\\payload"
        )
    elif tamper == "pair_id":
        report["pair_validation"][1]["pair_block_id"] = "pair-01"
    elif tamper == "stage_nan":
        profile_on = next(run for run in report["runs"] if run["arm"] == "profile-on")
        profile_on["instrumentation"]["sqlite_transaction_stage_profile"]["stages"][
            "sqlite_commit_sync"
        ]["wall_seconds"] = float("nan")
    else:
        if tamper == "fingerprint":
            report["runs"][0]["validation"]["state_fingerprint"] = "not-a-sha"
        else:
            report["runs"][0]["observations"]["throughput_requests_per_second"] = 299.0
    with pytest.raises(ValueError):
        build_profile_artifact(
            report,
            request_id="sqlite-profile-20261207",
            expected_sha="a" * 40,
        )


@pytest.mark.parametrize(
    "value",
    (
        r"C:\Users\runner\data",
        "D:/runner/data",
        "/home/runner/data",
        r"\\host\share\data",
        r"\\host\share",
    ),
)
def test_absolute_path_filter_recognizes_windows_unix_and_unc_paths(value: str) -> None:
    assert _contains_absolute_path({"nested": [value]})
    assert not _contains_absolute_path({"relative": "run-records/pair-01.json"})


def test_incomplete_artifact_contains_only_fixed_safe_failure_fields() -> None:
    artifact = build_incomplete_profile_artifact(
        {"runs": [{"status": "failed", "failure_reason": "sensitive-token"}]},
        request_id="sqlite-profile-20261207",
        expected_sha="a" * 40,
        failure_code="report_validation_failed",
    )
    assert artifact["status"] == "incomplete"
    assert artifact["run_status_counts"] == {"failed": 1}
    assert "sensitive-token" not in json.dumps(artifact)
    assert set(artifact) == {
        "schema_version",
        "request_id",
        "status",
        "identity",
        "failure_code",
        "run_count",
        "run_status_counts",
        "artifact_allowlist",
    }


def test_workflow_is_marker_only_windows_gated_and_uploads_allowlist() -> None:
    workflow = Path(".github/workflows/sqlite-transaction-profile.yml").read_text(
        encoding="utf-8",
    )
    assert f'"{MARKER_PATH}"' in workflow
    assert "workflow_dispatch" not in workflow
    assert "runs-on: windows-latest" in workflow
    assert "event_parent_sha=parent_sha" in workflow
    assert "ref: ${{ needs.route-marker.outputs.benchmark_source_sha }}" in workflow
    assert "--cycles 100 --warmup-cycles 7" in workflow
    assert "--pairs 3 --seed 20261206 --rss-sample-interval-ms 250" in workflow
    assert "sqlite-profile-integration.xml" in workflow
    assert "real Windows V10 profile integration was missing or skipped" in workflow
    assert "$pytestStatus = $LASTEXITCODE" in workflow
    assert "if ($pytestStatus -ne 0)" in workflow
    assert 'suite.attrib.get("failures"' in workflow
    assert 'suite.attrib.get("errors"' in workflow
    assert "required allowlisted profile-report.json artifact is missing" in workflow
    assert "completed profile artifact is missing required allowlisted files" in workflow
    assert "if-no-files-found: error" in workflow
    assert "output_temp_same_drive" in workflow
    assert "tempfile.gettempdir()" in workflow
    windows_job = workflow.split("  windows-profile:", maxsplit=1)[1]
    assert "    env:\n      PROFILE_OUTPUT:" not in windows_job
    assert workflow.count("PROFILE_OUTPUT: ${{ runner.temp }}") == 2
    assert workflow.count("PROFILE_ARTIFACT: ${{ runner.temp }}") == 2
    assert "profile-report.json" in workflow
    assert "runs" in workflow
    assert "resource-check.json" in workflow
    assert "server.log" not in workflow
    assert "*.sqlite3" not in workflow
