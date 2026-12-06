"""Pure validation tests for the real-Uvicorn admission benchmark."""

import os
import shutil
import sqlite3
from pathlib import Path

import pytest

import marketworld.benchmarks.uvicorn_admission_compare as benchmark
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

    with pytest.raises(RuntimeError, match="nonnumeric metric"):
        _safe_profile_report({
            "sqlite_commit_sync": {**valid_metrics, "wall_seconds": "secret"},
        })


def _receipt_fixture(action_id: str = "submit-000001", revision: int = 1):
    return {
        "action_id": action_id,
        "run_id": benchmark.RUN,
        "participant_id": "buyer",
        "action_type": "submit_order",
        "accepted": True,
        "accepted_tick": 0,
        "market_revision": revision,
        "trades": [],
        "cancelled_order_id": None,
        "remaining_quantity": None,
        "released_cash_minor": None,
        "error_code": None,
        "error_message": None,
    }


def _timeline_fixture(
    path: Path, receipt: dict[str, object],
    stored_response: str | bytes = '{"market_revision":1}',
) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "CREATE TABLE timeline (run_id TEXT, action_id TEXT, participant_id TEXT, "
            "tick INTEGER, event_type TEXT, accepted INTEGER, sequence INTEGER, "
            "response_json TEXT, previous_hash BLOB, event_hash BLOB)"
        )
        connection.execute(
            "CREATE TABLE action_trades (run_id TEXT, sequence INTEGER, trade_index INTEGER)"
        )
        connection.execute(
            "INSERT INTO timeline VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (benchmark.RUN, receipt["action_id"], receipt["participant_id"], 0,
             "submit_order", 1, 7, stored_response, b"p" * 32, b"e" * 32),
        )
        connection.commit()
    finally:
        connection.close()


def test_timeline_evidence_requires_per_key_http_receipt_match(tmp_path) -> None:
    path = tmp_path / "timeline.sqlite3"
    receipt = _receipt_fixture()
    _timeline_fixture(path, receipt)

    count, digest = _timeline_evidence(path, {str(receipt["action_id"]): receipt})

    assert count == 1
    assert len(digest) == 64


def test_timeline_evidence_decodes_compact_v10_revision_receipt(tmp_path) -> None:
    path = tmp_path / "compact-timeline.sqlite3"
    receipt = _receipt_fixture()
    _timeline_fixture(path, receipt, stored_response=b"\x01\x01")

    count, digest = _timeline_evidence(path, {str(receipt["action_id"]): receipt})

    assert count == 1
    assert len(digest) == 64


def test_timeline_evidence_rejects_mismatched_http_receipt(tmp_path) -> None:
    path = tmp_path / "timeline.sqlite3"
    durable_receipt = _receipt_fixture()
    _timeline_fixture(path, durable_receipt, stored_response=b"\x01\x01")
    http_receipt = _receipt_fixture(revision=2)

    with pytest.raises(RuntimeError, match="differs from its per-key HTTP receipt"):
        _timeline_evidence(path, {str(http_receipt["action_id"]): http_receipt})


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

    def fake_start(_db, _profile, *, arm, port, workdir):
        del arm, port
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
