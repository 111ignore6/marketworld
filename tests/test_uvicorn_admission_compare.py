"""Pure validation tests for the real-Uvicorn admission benchmark."""

import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import marketworld.benchmarks.uvicorn_admission_compare as benchmark
from marketworld.api.app import create_app
from marketworld.benchmarks.uvicorn_admission_compare import (
    ARM_SETTINGS,
    _arm_order,
    _micro_smoke_gate_result,
    _micro_smoke_resource_failure,
    _run_arm,
    _safe_profile_report,
    _stop_server,
    _timeline_evidence,
    _validate_group_counters,
    compare,
)
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest, initialize_v10


def test_admission_arm_order_is_balanced_across_three_blocks() -> None:
    orders = [_arm_order(index) for index in range(3)]

    assert set(orders[0]) == set(ARM_SETTINGS)
    assert [order[0] for order in orders] == ["single", "greedy", "grouped"]
    assert [order[1] for order in orders] == ["greedy", "grouped", "single"]


def test_group_counter_gate_requires_exact_attempt_commit_and_histogram_totals() -> None:
    _validate_group_counters({
        "group_attempts": 2,
        "group_commits": 2,
        "groups": 2,
        "groups_by_size": {"2": 1, "4": 1},
        "actions": 6,
        "queue_depth": 0,
        "queue_rejections": 0,
    }, expected_actions=6)

    with pytest.raises(RuntimeError, match="counters are inconsistent"):
        _validate_group_counters({
            "group_attempts": 3,
            "group_commits": 2,
            "groups": 2,
            "groups_by_size": {"2": 1, "4": 1},
            "actions": 6,
            "queue_depth": 0,
            "queue_rejections": 0,
        }, expected_actions=6)


def test_benchmark_rejects_unsafe_parameters_before_creating_output(tmp_path) -> None:
    output = tmp_path / "no-output"

    with pytest.raises(ValueError, match="bounded benchmark limits"):
        compare(output, pairs=0)

    assert not output.exists()


def test_micro_smoke_resource_gate_preserves_four_gib_and_five_gib_thresholds() -> None:
    memory = benchmark.MICRO_SMOKE_MIN_MEMORY_BYTES
    disk = benchmark.MICRO_SMOKE_MIN_DISK_BYTES

    assert _micro_smoke_resource_failure(memory, disk) is None
    assert _micro_smoke_resource_failure(None, disk) == (
        "available RAM could not be verified"
    )
    assert _micro_smoke_resource_failure(memory - 1, disk) is not None
    assert _micro_smoke_resource_failure(memory, None) == (
        "free disk space could not be verified"
    )
    assert _micro_smoke_resource_failure(memory, disk - 1) is not None


def test_http_request_accepts_empty_no_content_response(monkeypatch) -> None:
    class Response:
        status = 204

        @staticmethod
        def read() -> bytes:
            return b""

    class Connection:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        @staticmethod
        def request(*_args, **_kwargs) -> None:
            pass

        @staticmethod
        def getresponse() -> Response:
            return Response()

        @staticmethod
        def close() -> None:
            pass

    monkeypatch.setattr(benchmark.http.client, "HTTPConnection", Connection)

    assert benchmark._request(1, "POST", "/reset", token="test") == (204, {})


def test_http_request_rejects_nonempty_no_content_response(monkeypatch) -> None:
    class Response:
        status = 204

        @staticmethod
        def read() -> bytes:
            return b"{}"

    class Connection:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        @staticmethod
        def request(*_args, **_kwargs) -> None:
            pass

        @staticmethod
        def getresponse() -> Response:
            return Response()

        @staticmethod
        def close() -> None:
            pass

    monkeypatch.setattr(benchmark.http.client, "HTTPConnection", Connection)

    with pytest.raises(RuntimeError, match="body for HTTP 204"):
        benchmark._request(1, "POST", "/reset", token="test")


def test_required_micro_smoke_fails_closed_on_unknown_or_low_resources() -> None:
    memory = benchmark.MICRO_SMOKE_MIN_MEMORY_BYTES
    disk = benchmark.MICRO_SMOKE_MIN_DISK_BYTES

    for available_memory, free_disk in ((None, disk), (memory, None), (memory - 1, disk),
                                        (memory, disk - 1)):
        with pytest.raises(RuntimeError, match="could not be verified|below"):
            _micro_smoke_gate_result(
                available_memory, free_disk, required=True,
            )
    assert _micro_smoke_gate_result(memory, disk, required=True) is None
    assert _micro_smoke_gate_result(None, disk, required=False) == (
        "available RAM could not be verified"
    )


@pytest.mark.integration
def test_real_uvicorn_three_arm_micro_smoke_respects_resource_gate(tmp_path) -> None:
    from marketworld.benchmarks.request_observations import _memory_bytes

    _total_memory, available_memory = _memory_bytes()
    try:
        free_disk = shutil.disk_usage(tmp_path).free
    except OSError:
        free_disk = None
    required = os.environ.get("MARKETWORLD_UVICORN_SMOKE_REQUIRED") == "1"
    try:
        gate_failure = _micro_smoke_gate_result(
            available_memory, free_disk, required=required,
        )
    except RuntimeError as exc:
        pytest.fail("real-Uvicorn micro-smoke resource gate failed: " + str(exc))
    if gate_failure is not None:
        message = "real-Uvicorn micro-smoke resource gate failed: " + gate_failure
        pytest.skip(message)

    output = tmp_path / "uvicorn-micro-smoke"
    report = compare(output, pairs=2, workers=2, repeats=3)

    assert report["exact_final_semantic_state"] is True
    assert len(report["samples"]) == 3
    for arm in ARM_SETTINGS:
        assert len(report["samples"][arm]) == 3
        for sample in report["samples"][arm]:
            assert sample["profile_enabled"] is False
            assert sample["timeline_action_count"] == 4
            assert sample["recovery"]["verified"] is True
            assert sample["recovery"]["hash_chain_verified"] is True
            assert sample["admission"]["group_attempts"] == (
                sample["admission"]["group_commits"]
            )
    for sample in report["profile_diagnostic"]["samples"].values():
        assert sample["profile_enabled"] is True
        assert sample["profile_sqlite_commit_calls"] == sample["admission"]["group_commits"]
        assert sample["recovery"]["verified"] is True
    assert (output / "uvicorn-admission-report.json").is_file()
    assert not list(output.rglob("candidate.sqlite3*"))
    assert not list(output.rglob("server.log"))
    assert not list(output.rglob("arm-failure.json"))


def test_profile_output_rejects_private_or_unknown_fields() -> None:
    valid_metrics = {
        "calls": 1,
        "wall_seconds": 0.1,
        "cpu_seconds": 0.05,
        "input_bytes": 0,
        "output_bytes": 0,
        "sampled_peak_rss_bytes": 123,
        "sampled_peak_workspace_bytes": 456,
        "sampled_peak_sqlite_sidecar_bytes": 0,
        "resource_samples": 1,
    }
    assert _safe_profile_report({"sqlite_commit_sync": valid_metrics}) == {
        "sqlite_commit_sync": valid_metrics,
    }
    assert _safe_profile_report({"sqlite_write": valid_metrics}) == {
        "sqlite_write": valid_metrics,
    }

    with pytest.raises(RuntimeError) as raised:
        _safe_profile_report({
            "sqlite_commit_sync": {**valid_metrics, "wall_seconds": "secret"},
        })
    assert isinstance(raised.value, benchmark._ProfileWriteFailure)
    assert raised.value.subreason == "metric_type"

    with pytest.raises(benchmark._ProfileWriteFailure) as bad_stage:
        _safe_profile_report({"private-stage-name": valid_metrics})
    assert bad_stage.value.subreason == "stage_schema"

    with pytest.raises(benchmark._ProfileWriteFailure) as bad_fields:
        _safe_profile_report({"sqlite_write": {"private-field": 1}})
    assert bad_fields.value.subreason == "metric_fields"


def test_profile_report_serialization_and_write_failures_use_fixed_codes(tmp_path: Path) -> None:
    metrics = {
        "sqlite_write": {
            "calls": 1, "wall_seconds": 0.1, "cpu_seconds": 0.05,
            "input_bytes": 1, "output_bytes": 1,
            "sampled_peak_rss_bytes": None,
            "sampled_peak_workspace_bytes": 0,
            "sampled_peak_sqlite_sidecar_bytes": 0, "resource_samples": 1,
        },
    }

    class Profiler:
        def __init__(self, report):
            self.value = report

        def report(self):
            if isinstance(self.value, BaseException):
                raise self.value
            return self.value

    with pytest.raises(benchmark._ProfileWriteFailure) as encoding_error:
        benchmark._write_profile_report(
            tmp_path / "nan.json",
            Profiler({"sqlite_write": {
                **metrics["sqlite_write"], "wall_seconds": float("nan"),
            }}),  # type: ignore[arg-type]
        )
    assert encoding_error.value.subreason == "json_encoding"

    destination = tmp_path / "profile-directory"
    destination.mkdir()
    with pytest.raises(benchmark._ProfileWriteFailure) as file_error:
        benchmark._write_profile_report(
            destination, Profiler(metrics),  # type: ignore[arg-type]
        )
    assert file_error.value.subreason == "file_write"

    with pytest.raises(benchmark._ProfileWriteFailure) as report_error:
        benchmark._write_profile_report(
            tmp_path / "unreachable.json",
            Profiler(RuntimeError("private message / path")),  # type: ignore[arg-type]
        )
    assert report_error.value.subreason == "report_generation"


def _real_v10_action_fixture(tmp_path: Path) -> tuple[
    Path, dict[str, dict[str, object]],
]:
    path = tmp_path / "real-v10.sqlite3"
    manifest = InitManifest.model_validate({
        "run_id": benchmark.RUN,
        "seed": 42,
        "duration_ticks": 10,
        "instruments": [{
            "instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100,
        }],
        "participants": [{"participant_id": "buyer", "cash_minor": 10000}],
    })
    initialized = initialize_v10(
        path, manifest, participant_tokens={"buyer": "A" * 43},
    )
    tokens = initialized["participant_tokens"]
    assert isinstance(tokens, dict)
    with TestClient(create_app(v10_path=path)) as client:
        submit_response = client.post(
            f"/api/v1/runs/{benchmark.RUN}/orders",
            headers={
                "Authorization": f"Bearer {tokens['buyer']}",
                "Idempotency-Key": "v4-action",
            },
            json={
                "order_id": "v4-action", "instrument_id": "ACME", "side": "buy",
                "price_ticks": 100, "quantity": 1,
            },
        )
        submit_receipt = submit_response.json()
        cancel_response = client.post(
            f"/api/v1/runs/{benchmark.RUN}/orders/v4-action/cancel",
            headers={
                "Authorization": f"Bearer {tokens['buyer']}",
                "Idempotency-Key": "v4-cancel",
            },
            json={},
        )
    assert submit_response.status_code == cancel_response.status_code == 200
    return path, {"v4-action": submit_receipt, "v4-cancel": cancel_response.json()}


def test_timeline_evidence_matches_real_v10_action_receipts(tmp_path: Path) -> None:
    path, receipts = _real_v10_action_fixture(tmp_path)
    assert recover_hybrid(path)["verified"] is True

    count, digest = _timeline_evidence(path, receipts)

    assert count == 2
    assert len(digest) == 64
    with sqlite3.connect(path) as connection:

        submit_row = connection.execute(
            "SELECT response_json, previous_hash FROM timeline "
            "WHERE run_id=? AND action_id='v4-action'", (benchmark.RUN,),
        ).fetchone()
        cancel_row = connection.execute(
            "SELECT response_json FROM timeline WHERE run_id=? AND action_id='v4-cancel'",
            (benchmark.RUN,),
        ).fetchone()
        assert isinstance(submit_row[0], bytes)
        assert submit_row[1] is None
        assert isinstance(cancel_row[0], str)


def test_timeline_evidence_rejects_mismatched_real_v10_receipt(tmp_path: Path) -> None:
    path, receipts = _real_v10_action_fixture(tmp_path)
    receipts["v4-action"] = {**receipts["v4-action"], "market_revision": 99}

    with pytest.raises(RuntimeError, match="differs from its per-key HTTP receipt"):
        _timeline_evidence(path, receipts)


def test_real_v10_v4_recovery_rejects_tampered_action_hash(tmp_path: Path) -> None:
    path, receipts = _real_v10_action_fixture(tmp_path)
    assert recover_hybrid(path)["verified"] is True
    _timeline_evidence(path, receipts)
    with sqlite3.connect(path) as connection:
        action_sequence = connection.execute(
            "SELECT sequence FROM timeline WHERE run_id=? AND action_id='v4-action'",
            (benchmark.RUN,),
        ).fetchone()[0]
    timeline_store = benchmark._HybridReadStore(path)
    try:
        record = timeline_store.timeline_record(benchmark.RUN, action_sequence)
        assert record is not None
        assert isinstance(record["previous_hash"], bytes)
    finally:
        timeline_store.close()
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE timeline SET event_hash=zeroblob(32) WHERE run_id=? AND sequence=?",
            (benchmark.RUN, action_sequence),
        )
        connection.commit()
    with pytest.raises(StorageError, match="hash chain"):
        recover_hybrid(path)


def test_stop_server_reaps_child_after_broken_pipe() -> None:
    class BrokenPipeInput:
        def write(self, _value: str) -> None:
            raise BrokenPipeError

        def flush(self) -> None:
            return None

    class ExitedWorker:
        stdin = BrokenPipeInput()
        returncode = None
        waits = 0

        def poll(self):
            return self.returncode

        def wait(self, timeout):
            del timeout
            self.waits += 1
            self.returncode = 0
            return 0

        def terminate(self):
            raise AssertionError("already exited child should not need terminate")

        def kill(self):
            raise AssertionError("already exited child should not need kill")

    worker = ExitedWorker()
    _stop_server(worker)  # type: ignore[arg-type]
    assert worker.waits == 1


def test_worker_failure_diagnostic_contains_only_allowlisted_metadata(tmp_path: Path) -> None:
    marker = tmp_path / "failure.json"
    secret = "synthetic-private-token-and-path"
    benchmark._safe_worker_failure(
        marker, "profile_write", RuntimeError(secret),
    )

    serialized = marker.read_text(encoding="ascii")
    assert secret not in serialized
    assert benchmark._read_safe_worker_failure(marker) == {
        "stage": "profile_write", "exception_type": "RuntimeError",
        "subreason": "unspecified",
    }

    marker.write_text(
        '{"schema":"marketworld-uvicorn-worker-failure-v2",'
        '"stage":[],"exception_type":"RuntimeError",'
        '"subreason":"unspecified"}', encoding="ascii",
    )
    assert benchmark._read_safe_worker_failure(marker) is None


def test_unknown_worker_failure_subreason_fails_closed(tmp_path: Path) -> None:
    marker = tmp_path / "failure.json"
    benchmark._safe_worker_failure(
        marker, "profile_write", benchmark._ProfileWriteFailure("secret-subreason"),
    )
    assert benchmark._read_safe_worker_failure(marker) == {
        "stage": "profile_write", "exception_type": "RuntimeError",
        "subreason": "unspecified",
    }

    marker.write_text(
        '{"schema":"marketworld-uvicorn-worker-failure-v2",'
        '"stage":"profile_write","exception_type":"RuntimeError",'
        '"subreason":"private-value"}', encoding="ascii",
    )
    assert benchmark._read_safe_worker_failure(marker) is None


def test_v1_worker_marker_uses_generic_failure_semantics(tmp_path: Path) -> None:
    marker = tmp_path / "failure.json"
    marker.write_text(
        '{"schema":"marketworld-uvicorn-worker-failure-v1",'
        '"stage":"profile_write","exception_type":"RuntimeError"}',
        encoding="ascii",
    )
    assert benchmark._read_safe_worker_failure(marker) is None

    class FailedWorker:
        stdin = None
        returncode = None

        def poll(self):
            return None

        def wait(self, timeout):
            del timeout
            self.returncode = 1
            return 1

    with pytest.raises(RuntimeError) as raised:
        _stop_server(FailedWorker(), marker)  # type: ignore[arg-type]
    assert str(raised.value) == "Uvicorn worker exited unsuccessfully"


def test_stop_server_surfaces_only_safe_worker_failure_metadata(tmp_path: Path) -> None:
    marker = tmp_path / "failure.json"
    benchmark._safe_worker_failure(
        marker, "profile_write", benchmark._ProfileWriteFailure("stage_schema"),
    )

    class FailedWorker:
        stdin = None
        returncode = None

        def poll(self):
            return None

        def wait(self, timeout):
            del timeout
            self.returncode = 1
            return 1

    with pytest.raises(RuntimeError) as raised:
        _stop_server(FailedWorker(), marker)  # type: ignore[arg-type]
    assert str(raised.value) == (
        "Uvicorn worker exited unsuccessfully "
        "(stage=profile_write, exception_type=RuntimeError, subreason=stage_schema)"
    )


def test_stop_server_escalates_and_reports_final_wait_timeout() -> None:
    class UnreapableWorker:
        stdin = None
        returncode = None
        waits: list[float] = []
        terminates = 0
        kills = 0

        def poll(self):
            return self.returncode

        def wait(self, timeout):
            self.waits.append(timeout)
            raise subprocess.TimeoutExpired("D:/private/temporary/worker", timeout)

        def terminate(self):
            self.terminates += 1

        def kill(self):
            self.kills += 1

    worker = UnreapableWorker()
    with pytest.raises(RuntimeError) as raised:
        _stop_server(worker)  # type: ignore[arg-type]

    assert str(raised.value) == (
        "Uvicorn worker could not be reaped after terminate/kill (TimeoutExpired)"
    )
    assert "D:/private" not in str(raised.value)
    assert worker.waits == [15, 5, 5]
    assert worker.terminates == 1
    assert worker.kills == 1
    assert worker.poll() is None

def test_live_worker_is_retried_when_initial_stop_cannot_reap(
    tmp_path: Path, monkeypatch,
) -> None:
    source = tmp_path / "source.db"
    source.write_bytes(b"synthetic source")
    root = tmp_path / "samples"
    root.mkdir()

    class LiveWorker:
        def poll(self):
            return None

    worker = LiveWorker()
    monkeypatch.setattr(benchmark, "_start_server", lambda *_args, **_kwargs: worker)
    monkeypatch.setattr(benchmark, "_wait_ready", lambda *_args: None)

    def request(_port, method, path, **_kwargs):
        if path == "/__benchmark__/durability":
            return 200, {"journal_mode": "delete", "synchronous": 2}
        if path == "/__benchmark__/reset":
            return 204, {}
        return 200, {}

    monkeypatch.setattr(benchmark, "_request", request)
    monkeypatch.setattr(benchmark, "_exercise_pair", lambda *_args: ({}, 1, 2))
    monkeypatch.setattr(benchmark, "_status", lambda *_args: {"admission": {}})
    monkeypatch.setattr(benchmark, "_validate_group_counters", lambda *_args: None)
    stop_calls = []

    def fail_stop(process, failure_marker=None):
        del failure_marker
        stop_calls.append(process)
        raise subprocess.TimeoutExpired("synthetic-worker", 5)

    monkeypatch.setattr(benchmark, "_stop_server", fail_stop)
    with pytest.raises(subprocess.TimeoutExpired) as raised:
        benchmark._run_arm(root, source, "private-token", "single", 1, 1)

    assert stop_calls == [worker, worker]
    assert any(
        "cleanup failed to reap worker (TimeoutExpired)" in note
        for note in getattr(raised.value, "__notes__", [])
    )


def test_arm_failure_preserves_main_error_and_cleans_fixture_and_log(tmp_path, monkeypatch) -> None:
    source = tmp_path / "source.db"
    source.write_bytes(b"minimal fixture for startup failure")
    root = tmp_path / "samples"
    root.mkdir()
    worker_dir: dict[str, Path] = {}

    class BrokenPipeInput:
        def write(self, _value: str) -> None:
            raise BrokenPipeError

        def flush(self) -> None:
            return None

    class ExitedWorker:
        stdin = BrokenPipeInput()
        returncode = None
        waits = 0

        def poll(self):
            return self.returncode

        def wait(self, timeout):
            del timeout
            self.waits += 1
            self.returncode = 1
            return 1

        def terminate(self):
            return None

        def kill(self):
            return None

    worker = ExitedWorker()

    def fake_start(_db, _profile, *, arm, port, workdir, failure_marker):
        del arm, port, failure_marker
        worker_dir["path"] = workdir
        (workdir / "server.log").write_text("private synthetic server text")
        return worker

    main_error = RuntimeError("synthetic request failure")
    monkeypatch.setattr(benchmark, "_start_server", fake_start)
    monkeypatch.setattr(benchmark, "_wait_ready", lambda *_args: None)
    monkeypatch.setattr(
        benchmark, "_request", lambda *_args, **_kwargs: (_ for _ in ()).throw(main_error),
    )

    with pytest.raises(RuntimeError) as raised:
        _run_arm(root, source, "synthetic-token", "single", 1, 1)

    assert raised.value is main_error
    assert worker.waits == 1
    arm_dir = worker_dir["path"]
    assert not list(arm_dir.glob("candidate.sqlite3*"))
    assert not (arm_dir / "server.log").exists()
    failure = (arm_dir / "arm-failure.json").read_text(encoding="utf-8")
    assert "synthetic request failure" not in failure
    assert "synthetic-token" not in failure
