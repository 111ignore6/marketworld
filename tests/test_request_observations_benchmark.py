from collections import Counter

import pytest

import marketworld.benchmarks.request_observations as benchmark
from marketworld.benchmarks.request_observations import (
    MAX_TOTAL_REQUESTS,
    OBSERVATION_FILE_LIMIT_BYTES,
    _arm_drop_reason,
    _compare_pair,
    _count_jsonl_records,
    _cpu_percent_for_window,
    _drop_reason,
    _start_worker,
    _stop_worker,
    _wait_for_observation_lines,
    balanced_orders,
    percentile,
    run_benchmark,
)


def test_percentile_uses_nearest_rank() -> None:
    assert percentile([50, 10, 40, 20, 30], 50) == 30
    assert percentile([50, 10, 40, 20, 30], 95) == 50


def test_balanced_orders_are_reproducible_and_balanced() -> None:
    orders = balanced_orders(7, 41)

    assert orders == balanced_orders(7, 41)
    counts = Counter(orders)
    assert abs(counts[("off", "on")] - counts[("on", "off")]) == 1


def test_benchmark_rejects_load_over_safety_cap(tmp_path) -> None:
    with pytest.raises(ValueError, match="safety cap"):
        run_benchmark(tmp_path / "new", requests=10_000, pairs=6)

    assert not (tmp_path / "new").exists()


def test_benchmark_preserves_nonempty_output_directory(tmp_path) -> None:
    output = tmp_path / "existing"
    output.mkdir()
    original = output / "keep.json"
    original.write_text("user data", encoding="utf-8")

    with pytest.raises(ValueError, match="new or empty"):
        run_benchmark(output, requests=1, pairs=1)

    assert original.read_text(encoding="utf-8") == "user data"


def test_total_request_limit_constant_is_conservative() -> None:
    assert MAX_TOTAL_REQUESTS == 100_000


def test_pair_gate_requires_equal_status_sequence_and_body_hash() -> None:
    baseline = {
        "status": "completed",
        "input": {"sha256": "input"},
        "observations": {
            "http_status_sequence": [200, 200],
            "response_body_sha256": "body",
            "response_body_bytes": 12,
        },
    }
    candidate = {
        "status": "completed",
        "input": {"sha256": "input"},
        "observations": {
            "http_status_sequence": [200, 200],
            "response_body_sha256": "body",
            "response_body_bytes": 12,
        },
    }

    assert _compare_pair(baseline, candidate) == ("valid", "responses matched")
    candidate["observations"]["response_body_sha256"] = "different"
    assert _compare_pair(baseline, candidate)[0] == "invalid"
    candidate["status"] = "incomplete"
    assert _compare_pair(baseline, candidate)[0] == "incomplete"


def test_drop_reason_uses_measured_file_state_only(tmp_path) -> None:
    assert _drop_reason(10, 10, 0) is None
    assert _drop_reason(10, 9, 100) == "unclassified_append_or_capacity_failure"
    assert _drop_reason(10, 9, OBSERVATION_FILE_LIMIT_BYTES - 1024) == (
        "probable_file_size_limit"
    )
    assert _arm_drop_reason(False, 10, 0, 0) is None
    assert not _wait_for_observation_lines(
        tmp_path / "missing.jsonl", 1, 0.01
    )


def test_partial_jsonl_tail_is_not_counted_as_a_written_record(tmp_path) -> None:
    output = tmp_path / "requests.jsonl"
    partial = b'{"incomplete":'
    output.write_bytes(b'{"complete":true}\n' + partial)

    complete, partial_bytes = _count_jsonl_records(output)

    assert complete == 1
    assert partial_bytes == len(partial)
    assert 2 - complete == 1  # one expected sample remains dropped


def test_cpu_percent_uses_its_recorded_window_not_flush_tail() -> None:
    cpu_ns = 250_000_000
    cpu_window_wall_ns = 1_250_000_000
    response_elapsed_ns = 1_000_000_000
    flush_tail_ns = 5_000_000_000

    cpu_percent = _cpu_percent_for_window(cpu_ns, cpu_window_wall_ns)

    assert cpu_percent == 20.0
    assert cpu_percent != 100 * cpu_ns / response_elapsed_ns
    assert cpu_percent != 100 * cpu_ns / (response_elapsed_ns + flush_tail_ns)


def test_dirty_worktree_cannot_start_formal_measurement(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(benchmark, "_git_identity", lambda: {
        "commit_sha": "abc", "branch": "task", "worktree_clean": False,
    })

    with pytest.raises(ValueError, match="clean Git worktree"):
        run_benchmark(tmp_path / "new", requests=1, pairs=1, warmup=0)

    assert not (tmp_path / "new").exists()


def test_stop_worker_kills_after_terminate_timeout() -> None:
    class StuckWorker:
        alive = True
        terminate_calls = 0
        kill_calls = 0
        wait_calls = 0

        def poll(self):
            return None if self.alive else 0

        def terminate(self):
            self.terminate_calls += 1

        def wait(self, timeout):
            del timeout
            self.wait_calls += 1
            if self.wait_calls == 1:
                raise benchmark.subprocess.TimeoutExpired("server", 5)
            return 0

        def kill(self):
            self.kill_calls += 1
            self.alive = False

    process = StuckWorker()

    _stop_worker(process)  # type: ignore[arg-type]

    assert process.terminate_calls == 1
    assert process.kill_calls == 1
    assert process.wait_calls == 2


def test_start_worker_preserves_startup_exception_during_cleanup(tmp_path, monkeypatch) -> None:
    class StuckWorker:
        alive = True
        waits = 0

        @property
        def pid(self):
            return 123

        def poll(self):
            return None if self.alive else 0

        def terminate(self):
            return None

        def wait(self, timeout):
            del timeout
            self.waits += 1
            if self.waits == 1:
                raise benchmark.subprocess.TimeoutExpired("server", 5)
            return 0

        def kill(self):
            self.alive = False

    process = StuckWorker()
    startup_error = RuntimeError("startup evidence")
    monkeypatch.setattr(benchmark, "_free_loopback_port", lambda: 12345)
    monkeypatch.setattr(benchmark.subprocess, "Popen", lambda *_args, **_kwargs: process)
    monkeypatch.setattr(benchmark, "_wait_for_server", lambda *_args: (_ for _ in ()).throw(
        startup_error
    ))

    with pytest.raises(RuntimeError) as raised:
        _start_worker(False, tmp_path)

    assert raised.value is startup_error
    assert process.alive is False


def test_cleanup_failure_adds_safe_note_without_replacing_original() -> None:
    class UnstoppableWorker:
        def poll(self):
            return None

        def terminate(self):
            return None

        def wait(self, timeout):
            raise benchmark.subprocess.TimeoutExpired("server", timeout)

        def kill(self):
            raise PermissionError("OS-specific detail must not be exposed")

    original = RuntimeError("primary startup failure")
    benchmark._stop_worker_preserving_error(
        UnstoppableWorker(), original,  # type: ignore[arg-type]
    )

    assert str(original) == "primary startup failure"
    assert original.__notes__ == [
        "Uvicorn worker cleanup failed after terminate/kill escalation; "
        "inspect the preserved server log and process state."
    ]


@pytest.mark.integration
def test_real_loopback_observation_worker_smoke(tmp_path) -> None:
    import http.client
    import json

    run_dir = tmp_path / "one-request"
    run_dir.mkdir()
    process, port, observation_file, _ = _start_worker(True, run_dir)
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "/api/v1/protocol")
        response = connection.getresponse()
        body = response.read()
        assert _wait_for_observation_lines(observation_file, 1)
    finally:
        connection.close()
        _stop_worker(process)

    assert response.status == 200
    assert json.loads(body)["protocol_version"] == "1.1"
    assert observation_file is not None
    rows = [json.loads(line) for line in observation_file.read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["route"] == "/api/v1/protocol"
