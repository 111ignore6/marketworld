from pathlib import Path

import pytest

from marketworld.benchmarks.request_observations_request import (
    EXPECTED,
    MARKER_PATH,
    SAFE_BRANCH,
    validate_push_request,
)


def _request() -> dict[str, object]:
    return {
        **EXPECTED,
        "request_id": "obs-overhead-20261206",
        "base_code_sha": "a" * 40,
    }


def test_marker_router_accepts_only_fixed_contract_and_parent_source() -> None:
    result = validate_push_request(
        _request(),
        before_sha="a" * 40,
        event_sha="b" * 40,
        event_ref=SAFE_BRANCH,
        changed_paths={MARKER_PATH},
    )

    assert result == {
        "request_id": "obs-overhead-20261206",
        "benchmark_source_sha": "a" * 40,
    }


@pytest.mark.parametrize(
    ("changes", "branch", "mutate", "message"),
    [
        ({MARKER_PATH, "README.md"}, SAFE_BRANCH, None, "only the request marker"),
        ({".github/benchmark-requests/old-request.json", MARKER_PATH}, SAFE_BRANCH,
         None, "only the request marker"),
        ({".github/benchmark-requests/old-request.json"}, SAFE_BRANCH,
         None, "only the request marker"),
        ({MARKER_PATH}, "refs/heads/main", None, "dedicated benchmark branch"),
        ({MARKER_PATH}, SAFE_BRANCH, {"pairs": 4}, "fixed benchmark contract"),
        ({MARKER_PATH}, SAFE_BRANCH, {"base_code_sha": "c" * 40}, "commit parent"),
        ({MARKER_PATH}, SAFE_BRANCH, {"extra": "value"}, "unknown fields"),
    ],
)
def test_marker_router_rejects_unsafe_or_mutated_requests(
    changes: set[str], branch: str, mutate: dict[str, object] | None, message: str,
) -> None:
    request = _request()
    if mutate:
        request.update(mutate)

    with pytest.raises(ValueError, match=message):
        validate_push_request(
            request,
            before_sha="a" * 40,
            event_sha="b" * 40,
            event_ref=branch,
            changed_paths=changes,
        )


def test_marker_router_rejects_deleted_marker() -> None:
    with pytest.raises(ValueError, match="JSON object"):
        validate_push_request(
            None,
            before_sha="a" * 40,
            event_sha="b" * 40,
            event_ref=SAFE_BRANCH,
            changed_paths={MARKER_PATH},
        )


def test_workflow_runs_only_marker_push_and_never_uploads_server_logs() -> None:
    workflow = Path(".github/workflows/request-observations-overhead.yml").read_text(
        encoding="utf-8"
    )
    assert f'"{MARKER_PATH}"' in workflow
    assert "workflow_dispatch" not in workflow
    assert "timeout-minutes: 10" in workflow
    assert '"git", "diff", "--no-renames", "--name-only"' in workflow
    assert "--requests 500 --pairs 3 --warmup 20 --seed 20261206" in workflow
    assert "minimum_memory_bytes" in workflow
    assert "4 * 1024**3" in workflow
    assert "server.log" not in workflow
    integration_step = workflow.split("- name: Verify real loopback integration paths", 1)[1]
    assert "--junitxml=" in integration_step
    assert "real V10 integration was missing or skipped" in integration_step
    artifact_step = workflow.split("- name: Upload report and raw run records only", 1)[1]
    assert "report.json" in artifact_step
    assert "*/run.json" in artifact_step
    measurement_step = workflow.split("- name: Run fixed three-arm loopback experiment", 1)[1]
    assert "if not report_path.is_file():" in measurement_step
    assert "raise SystemExit(1)" in measurement_step
    assert "protocol_status=$?" in measurement_step
    assert '"$protocol_status"' in measurement_step
    assert 'exit "$protocol_status"' in measurement_step
    assert "protocol_bind_status=$?" in measurement_step
    assert 'exit "$protocol_bind_status"' in measurement_step
    assert "trading_status=$?" in measurement_step
    assert 'if [ "$trading_status" -ne 0 ]; then' in measurement_step
    assert 'exit "$trading_status"' in measurement_step
    assert "trading_bind_status=$?" in measurement_step
    assert 'exit "$trading_bind_status"' in measurement_step
    assert "trading benchmark did not produce report.json" in measurement_step
    assert 'raise SystemExit(1)' in measurement_step
    assert 'raise SystemExit(0 if trading_status else 1)' not in measurement_step
    assert 'raise SystemExit(0 if trading_status else 1)' not in measurement_step
    assert "--arms off synchronous batched" in measurement_step

    windows_job = workflow.split("  trading-windows:", 1)[1]
    assert "needs: route-marker" in windows_job
    assert "if: ${{ needs.route-marker.outputs.mode == 'run' }}" in windows_job
    assert "runs-on: windows-latest" in windows_job
    assert "ref: ${{ needs.route-marker.outputs.benchmark_source_sha }}" in windows_job
    assert "from marketworld.benchmarks.request_observations import _memory_bytes" in windows_job
    assert '"minimum_memory_bytes": 4 * 1024**3' in windows_job
    assert '"minimum_free_disk_bytes": 5 * 1024**3' in windows_job
    assert "Windows runner resource gate failed; benchmark was not started" in windows_job
    assert "--trading-cycles 100 --trading-warmup-cycles 7" in windows_job
    assert "--pairs 3 --seed 20261206 --rss-sample-interval-ms 250" in windows_job
    assert "--arms off synchronous batched" in windows_job
    assert "real Windows V10 integration was missing or skipped" in windows_job
    assert "len(runs) != 9" in windows_job
    assert 'pair.get("status") != "valid"' in windows_job
    assert 'gate.get("status") != "pass"' in windows_job
    assert "independent_recovery" in windows_job
    assert "hash_chain_verified" in windows_job
    assert "buyer_cash_minor_matches_fixture" in windows_job
    assert "buyer_reservations_zero" in windows_job
    assert "buyer_positions_zero" in windows_job
    assert '"state_fingerprint", "ledger_fingerprint", "evidence_head_sha256"' in windows_job
    assert 're.fullmatch(r"[0-9a-f]{64}"' in windows_job
    assert "observation_samples_dropped" in windows_job
    assert "observation_flush_complete" in windows_job
    assert "observation_shutdown_complete" in windows_job
    assert "tail_status" in windows_job
    assert "minimum_memory_bytes" in windows_job
    assert (
        "request-observations-windows-${{ needs.route-marker.outputs.request_id }}"
        in windows_job
    )
    assert "*/run.json" in windows_job
    artifact_step = windows_job.split(
        "- name: Upload Windows trading report and run records only", 1
    )[1]
    assert "report.json" in artifact_step
    assert "*/run.json" in artifact_step
    assert "integration.xml" not in artifact_step
    assert "*.sqlite3" not in windows_job
    assert "server.log" not in windows_job


def test_fixed_marker_has_no_operator_supplied_load_fields() -> None:
    assert set(EXPECTED) == {
        "schema", "requests_per_arm_per_pair", "pairs", "warmup_requests_per_arm",
        "randomization_seed", "rss_sample_interval_ms",
    }
