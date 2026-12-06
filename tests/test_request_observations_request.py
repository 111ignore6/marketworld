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


def test_fixed_marker_has_no_operator_supplied_load_fields() -> None:
    assert set(EXPECTED) == {
        "schema", "requests_per_arm_per_pair", "pairs", "warmup_requests_per_arm",
        "randomization_seed", "rss_sample_interval_ms",
    }
