import asyncio
import json
import multiprocessing
import os
import threading
from pathlib import Path

import pytest

import marketworld.api.request_observations as observations
from marketworld.api.request_observations import (
    BoundedObservationWriter,
    RequestObservationMiddleware,
    SynchronousRequestObservationMiddleware,
)


async def _unused_app(scope, receive, send) -> None:
    del scope, receive, send


async def _protocol_response(scope, receive, send) -> None:
    del scope, receive
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


async def _cancelled_app(scope, receive, send) -> None:
    del scope, receive, send
    raise asyncio.CancelledError


async def _stream_fails_after_start(scope, receive, send) -> None:
    del scope, receive
    await send({"type": "http.response.start", "status": 200, "headers": []})
    raise RuntimeError("stream failed after response start")


async def _lifespan_app(scope, receive, send) -> None:
    del scope
    assert (await receive())["type"] == "lifespan.startup"
    await send({"type": "lifespan.startup.complete"})
    assert (await receive())["type"] == "lifespan.shutdown"
    await send({"type": "lifespan.shutdown.complete"})


def _append_from_process(path: str, count: int, worker_id: int, barrier) -> None:
    writer = BoundedObservationWriter(Path(path))
    barrier.wait(timeout=5)
    for index in range(count):
        writer.enqueue({"worker": worker_id, "process_record": index, "outcome": "success"})
    result = writer.close()
    assert result["accepted"] == count
    assert result["written"] == count
    assert result["dropped"] == result["write_error"] == 0


def _append_while_empty_sidecar_locked(path: str, contention_seen) -> None:
    # Spawned Windows-only helper; event is set only if actual native lock
    # acquisition experienced contention. A pre-lock NUL write never reaches
    # this hook and fails the regression instead of silently dropping records.
    import msvcrt

    native_locking = msvcrt.locking

    def observe_contention(fd, mode, length):
        try:
            return native_locking(fd, mode, length)
        except OSError:
            if mode == msvcrt.LK_NBLCK:
                contention_seen.set()
            raise

    msvcrt.locking = observe_contention
    try:
        writer = BoundedObservationWriter(Path(path))
        for index in range(8):
            writer.enqueue({"process_record": index})
        result = writer.close()
        assert result["accepted"] == result["written"] == 8
        assert result["dropped"] == result["write_error"] == 0
    finally:
        msvcrt.locking = native_locking


def _run_request(middleware: RequestObservationMiddleware) -> list[dict[str, object]]:
    sent: list[dict[str, object]] = []

    async def run() -> None:
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        await middleware({"type": "http", "method": "GET"}, receive, send)

    asyncio.run(run())
    return sent


def test_request_observation_cross_process_appends_are_complete(tmp_path) -> None:
    output = tmp_path / "requests.jsonl"
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    workers = [
        context.Process(target=_append_from_process, args=(str(output), 8, worker_id, barrier))
        for worker_id in range(2)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=15)

    assert all(worker.exitcode == 0 for worker in workers)
    rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 16
    assert {(row["worker"], row["process_record"]) for row in rows} == {
        (worker_id, index) for worker_id in range(2) for index in range(8)
    }


def test_cross_process_lock_does_not_write_unlocked_sentinel(tmp_path) -> None:
    sidecar = tmp_path / "new.lock"
    with observations._cross_process_lock(sidecar):
        assert sidecar.stat().st_size == 0
    assert sidecar.read_bytes() == b""
    with observations._cross_process_lock(sidecar):
        assert sidecar.stat().st_size == 0


@pytest.mark.skipif(os.name != "nt", reason="Windows mandatory byte-range lock regression")
def test_windows_empty_sidecar_lock_contender_waits_instead_of_writing(tmp_path) -> None:
    # Explicit raw native lock held on [0, 1) while sidecar remains at EOF.
    # Old code tried to initialize the byte under another process's lock.
    import msvcrt

    output = tmp_path / "requests.jsonl"
    sidecar = output.with_suffix(output.suffix + ".lock")
    descriptor = os.open(sidecar, os.O_CREAT | os.O_RDWR | os.O_BINARY, 0o600)
    context = multiprocessing.get_context("spawn")
    contention_seen = context.Event()
    worker = context.Process(
        target=_append_while_empty_sidecar_locked, args=(str(output), contention_seen),
    )
    try:
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        try:
            assert sidecar.stat().st_size == 0
            worker.start()
            observed = contention_seen.wait(timeout=8)
            assert sidecar.stat().st_size == 0
        finally:
            os.lseek(descriptor, 0, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(descriptor)
        if worker.pid is not None:
            worker.join(timeout=15)
            if worker.is_alive():
                worker.terminate()
                worker.join()
    assert observed, "contender did not reach actual native lock contention"
    assert worker.exitcode == 0
    assert sidecar.read_bytes() == b""
    rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert [row["process_record"] for row in rows] == list(range(8))


def test_request_observation_diagnostics_do_not_log_exception_contents(
    tmp_path, monkeypatch, caplog,
):
    from contextlib import contextmanager

    @contextmanager
    def failing_lock(path):
        exc = OSError(13, "private request payload and filename")
        exc.winerror = 33
        raise exc
        yield

    monkeypatch.setattr(observations, "_cross_process_lock", failing_lock)
    writer = BoundedObservationWriter(tmp_path / "requests.jsonl")
    writer.enqueue({"sample": "secret record"})
    result = writer.close()
    assert result["write_error"] == result["dropped"] == 1
    assert result["written"] == 0
    assert "error_type=PermissionError" in caplog.text
    assert "errno=13" in caplog.text and "winerror=33" in caplog.text
    assert "private request payload" not in caplog.text and "secret record" not in caplog.text


def test_request_observation_respects_file_size_limit(tmp_path, monkeypatch) -> None:
    output = tmp_path / "requests.jsonl"
    monkeypatch.setattr(observations, "MAX_FILE_BYTES", 1)
    writer = BoundedObservationWriter(output)
    writer.enqueue({"sample": "small"})

    result = writer.close()

    assert output.exists()
    assert output.stat().st_size == 0
    assert result["file_limit"] == 1
    assert result["dropped"] == 1


def test_request_observation_queue_is_bounded_and_drops_are_counted(tmp_path, monkeypatch) -> None:
    output = tmp_path / "requests.jsonl"
    monkeypatch.setattr(observations, "MAX_QUEUE_RECORDS", 1)
    writer = BoundedObservationWriter(output)
    batch_started = threading.Event()
    release_batch = threading.Event()
    append_batch = writer._append_batch

    def block_first_batch(batch: list[bytes]) -> None:
        batch_started.set()
        release_batch.wait(timeout=5)
        append_batch(batch)

    writer._append_batch = block_first_batch
    writer.enqueue({"sample": 1})
    assert batch_started.wait(2)
    writer.enqueue({"sample": 2})
    writer.enqueue({"sample": 3})
    assert writer.snapshot()["queue_full"] == 1
    release_batch.set()

    result = writer.close()

    assert result["written"] == 2
    assert result["dropped"] == 1
    assert result["queue_full"] == 1


def test_shutdown_timeout_reports_queued_drop_and_inflight_unknown(tmp_path) -> None:
    writer = BoundedObservationWriter(tmp_path / "requests.jsonl")
    append_started = threading.Event()
    release_append = threading.Event()

    def stalled_append(_batch: list[bytes]) -> None:
        append_started.set()
        release_append.wait(timeout=5)

    writer._append_batch = stalled_append
    writer.enqueue({"sample": 1})
    assert append_started.wait(2)
    writer.enqueue({"sample": 2})

    result = writer.close(timeout=0.02)
    release_append.set()
    assert writer._stopped.wait(2)

    assert result["shutdown_timeout"] == 1
    assert result["shutdown_inflight_unknown"] == 1
    assert result["dropped"] == 1


def test_writer_thread_start_failure_is_counted_without_raising(tmp_path, monkeypatch) -> None:
    def fail_start(_thread) -> None:
        raise RuntimeError("private thread failure")

    monkeypatch.setattr(threading.Thread, "start", fail_start)
    middleware = RequestObservationMiddleware(
        _protocol_response, tmp_path / "requests.jsonl",
    )

    sent = _run_request(middleware)
    result = middleware.writer.close()

    assert sent[0]["status"] == 200
    assert result["writer_start_error"] == 1
    assert result["dropped"] == 1
    assert result["accepted"] == 0


def test_control_thread_start_failure_is_counted_and_reported(tmp_path, monkeypatch) -> None:
    def fail_start(_thread) -> None:
        raise RuntimeError("private thread failure")

    monkeypatch.setattr(threading.Thread, "start", fail_start)
    writer = BoundedObservationWriter(tmp_path / "requests.jsonl")

    try:
        writer.reset()
    except RuntimeError as exc:
        assert str(exc) == "observation writer could not start"
    else:
        raise AssertionError("reset must fail when its writer cannot start")
    result = writer.close()

    assert result["writer_start_error"] == 1
    assert result["dropped"] == 0


def test_enqueue_after_close_is_classified_separately(tmp_path) -> None:
    writer = BoundedObservationWriter(tmp_path / "requests.jsonl")
    writer.close()

    writer.enqueue({"sample": 1})
    result = writer.snapshot()

    assert result["post_close_rejected"] == 1
    assert result["shutdown_timeout"] == 0
    assert result["dropped"] == 1


def test_middleware_instances_share_the_same_path_lock(tmp_path) -> None:
    path = tmp_path / "requests.jsonl"
    first = BoundedObservationWriter(path)
    second = BoundedObservationWriter(path.parent / "." / path.name)

    assert first._file_lock is second._file_lock
    first.close()
    second.close()


def test_request_cancellation_is_recorded_before_propagating(tmp_path) -> None:
    output = tmp_path / "requests.jsonl"
    middleware = RequestObservationMiddleware(_cancelled_app, output)

    async def run_request() -> None:
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            raise AssertionError(f"cancelled app unexpectedly sent {message}")

        await middleware({"type": "http", "method": "GET"}, receive, send)

    try:
        asyncio.run(run_request())
    except asyncio.CancelledError:
        pass
    else:
        raise AssertionError("request cancellation should propagate")

    middleware.writer.flush()
    record = json.loads(output.read_text(encoding="utf-8"))
    middleware.writer.close()
    assert record["outcome"] == "cancelled"
    assert record["status_code"] is None
    assert record["response_completed"] is False


def test_stream_exception_after_200_start_is_failed_and_incomplete(tmp_path) -> None:
    output = tmp_path / "requests.jsonl"
    middleware = RequestObservationMiddleware(_stream_fails_after_start, output)

    async def run_request() -> None:
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(_message):
            return None

        await middleware({"type": "http", "method": "GET"}, receive, send)

    try:
        asyncio.run(run_request())
    except RuntimeError as exc:
        assert str(exc) == "stream failed after response start"
    else:
        raise AssertionError("stream error should propagate")

    middleware.writer.flush()
    record = json.loads(output.read_text(encoding="utf-8"))
    middleware.writer.close()
    assert record["status_code"] == 200
    assert record["outcome"] == "failed"
    assert record["response_completed"] is False


def test_writer_failure_does_not_change_http_response(tmp_path, caplog) -> None:
    blocked_parent = tmp_path / "file"
    blocked_parent.write_text("not a directory", encoding="utf-8")
    middleware = RequestObservationMiddleware(
        _protocol_response, blocked_parent / "requests.jsonl",
    )

    sent = _run_request(middleware)
    result = middleware.writer.flush()
    middleware.writer.close()

    assert sent[0]["status"] == 200
    assert result["write_error"] == 1
    assert result["dropped"] == 1
    assert "Request observation append failed" in caplog.text
    assert "not a directory" not in caplog.text


def test_reset_is_a_flush_barrier_and_starts_a_clean_measurement_window(tmp_path) -> None:
    output = tmp_path / "requests.jsonl"
    writer = BoundedObservationWriter(output)
    writer.enqueue({"sample": "warmup"})

    assert writer.reset()["written"] == 0
    assert output.read_bytes() == b""
    writer.enqueue({"sample": "measured"})
    assert writer.flush()["written"] == 1
    result = writer.close()

    assert result["accepted"] == 1
    assert result["written"] == 1
    assert len(output.read_text(encoding="utf-8").splitlines()) == 1


def test_synchronous_baseline_still_writes_each_request(tmp_path) -> None:
    output = tmp_path / "requests.jsonl"
    middleware = SynchronousRequestObservationMiddleware(_protocol_response, output)
    sent = []

    async def run_request() -> None:
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        await middleware({"type": "http", "method": "GET"}, receive, send)

    asyncio.run(run_request())

    assert sent[0]["status"] == 200
    assert len(output.read_text(encoding="utf-8").splitlines()) == 1


def test_asgi_lifespan_shutdown_closes_writer_before_completion(tmp_path) -> None:
    middleware = RequestObservationMiddleware(
        _lifespan_app, tmp_path / "requests.jsonl",
    )
    events = iter((
        {"type": "lifespan.startup"},
        {"type": "lifespan.shutdown"},
    ))
    sent = []

    async def run_lifespan() -> None:
        async def receive():
            return next(events)

        async def send(message):
            sent.append((message, middleware.writer._accepting))

        await middleware({"type": "lifespan"}, receive, send)

    asyncio.run(run_lifespan())

    assert sent == [
        ({"type": "lifespan.startup.complete"}, True),
        ({"type": "lifespan.shutdown.complete"}, False),
    ]


@pytest.mark.integration
def test_benchmark_worker_reset_flush_and_lifespan_drain(tmp_path) -> None:
    import http.client

    from marketworld.benchmarks.request_observations import (
        _observation_control,
        _start_worker,
        _stop_worker,
    )

    run_dir = tmp_path / "batched-worker"
    run_dir.mkdir()
    process, port, output, _ = _start_worker(True, run_dir, "batched")
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        for _ in range(3):
            connection.request("GET", "/api/v1/protocol")
            response = connection.getresponse()
            assert response.status == 200
            response.read()
        reset_stats = _observation_control(connection, "reset", expected=3)
        assert reset_stats["written"] == 0
        assert reset_stats["barrier_expected"] == 3
        assert reset_stats["barrier_complete"] == 1
        for _ in range(5):
            connection.request("GET", "/api/v1/protocol")
            response = connection.getresponse()
            assert response.status == 200
            response.read()
        flush_stats = _observation_control(connection, "flush", expected=5)
        assert flush_stats["barrier_expected"] == 5
        assert flush_stats["barrier_complete"] == 1
        assert flush_stats["accepted"] == 5
        assert flush_stats["written"] == 5
        assert flush_stats["dropped"] == 0
    finally:
        connection.close()
        _stop_worker(process, port=port)

    assert output is not None
    rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 5
    assert all(row["route"] == "/api/v1/protocol" for row in rows)


def test_request_observation_exact_byte_cap_on_all_platforms(tmp_path, monkeypatch) -> None:
    output = tmp_path / "requests.jsonl"
    encoded = b'{"sample":"exact"}\n'
    monkeypatch.setattr(observations, "MAX_FILE_BYTES", len(encoded))
    writer = BoundedObservationWriter(output)
    writer.enqueue({"sample": "exact"})
    first = writer.flush()
    assert first["written"] == 1 and first["dropped"] == 0
    assert output.read_bytes() == encoded
    writer.enqueue({"sample": "exact"})
    result = writer.close()
    assert result["written"] == 1 and result["file_limit"] == result["dropped"] == 1
    assert output.read_bytes() == encoded
