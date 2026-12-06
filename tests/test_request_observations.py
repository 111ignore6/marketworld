import asyncio
import json
import multiprocessing
import threading
from pathlib import Path

import marketworld.api.request_observations as observations
from marketworld.api.request_observations import RequestObservationMiddleware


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


def _append_from_process(path: str, count: int) -> None:
    middleware = RequestObservationMiddleware(_unused_app, Path(path))
    for index in range(count):
        middleware._append({"process_record": index, "outcome": "success"})


def test_request_observation_cross_process_appends_are_complete(tmp_path) -> None:
    output = tmp_path / "requests.jsonl"
    context = multiprocessing.get_context("spawn")
    workers = [
        context.Process(target=_append_from_process, args=(str(output), 8))
        for _ in range(2)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=15)

    assert all(worker.exitcode == 0 for worker in workers)
    rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 16


def test_request_observation_respects_file_size_limit(tmp_path, monkeypatch) -> None:
    output = tmp_path / "requests.jsonl"
    monkeypatch.setattr(observations, "MAX_FILE_BYTES", 1)
    client_app = observations.RequestObservationMiddleware(_unused_app, output)
    client_app._append({"sample": "small"})

    assert output.exists()
    assert output.stat().st_size == 0


def test_request_observation_drops_when_bounded_writer_is_saturated(tmp_path) -> None:
    output = tmp_path / "requests.jsonl"
    middleware = RequestObservationMiddleware(_protocol_response, output)
    held_slots = []
    for _ in range(observations.MAX_CONCURRENT_WRITES):
        assert observations._WRITER_SLOTS.acquire(blocking=False)
        held_slots.append(True)
    sent = []

    async def run_request() -> None:
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        await middleware({"type": "http", "method": "GET"}, receive, send)

    try:
        asyncio.run(run_request())
    finally:
        for _ in held_slots:
            observations._WRITER_SLOTS.release()

    assert sent[0]["status"] == 200
    assert not output.exists()


def test_middleware_instances_share_the_same_path_lock(tmp_path) -> None:
    path = tmp_path / "requests.jsonl"
    first = RequestObservationMiddleware(_unused_app, path)
    second = RequestObservationMiddleware(_unused_app, path.parent / "." / path.name)

    assert first._file_lock is second._file_lock


def test_writer_slot_is_held_until_thread_finishes_after_repeated_cancel(tmp_path) -> None:
    output = tmp_path / "requests.jsonl"
    middleware = RequestObservationMiddleware(_protocol_response, output)
    release_writer = threading.Event()
    all_writers_started = threading.Event()
    writer_count = 0
    count_lock = threading.Lock()

    def blocking_append(_record) -> None:
        nonlocal writer_count
        with count_lock:
            writer_count += 1
            if writer_count == observations.MAX_CONCURRENT_WRITES:
                all_writers_started.set()
        release_writer.wait(timeout=5)

    middleware._append = blocking_append
    sent = []

    async def run_many() -> None:
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        scope = {"type": "http", "method": "GET"}
        requests = [
            asyncio.create_task(middleware(scope, receive, send))
            for _ in range(observations.MAX_CONCURRENT_WRITES)
        ]
        assert await asyncio.to_thread(all_writers_started.wait, 2)
        assert observations._WRITER_SLOTS._value == 0

        for request in requests:
            request.cancel()
            request.cancel()
        await asyncio.gather(*requests, return_exceptions=True)

        # Repeated cancellation of request tasks must not return writer slots.
        assert observations._WRITER_SLOTS._value == 0
        await middleware(scope, receive, send)
        assert writer_count == observations.MAX_CONCURRENT_WRITES
        release_writer.set()
        for _ in range(100):
            if observations._WRITER_SLOTS._value == observations.MAX_CONCURRENT_WRITES:
                break
            await asyncio.sleep(0.01)
        assert observations._WRITER_SLOTS._value == observations.MAX_CONCURRENT_WRITES

    try:
        asyncio.run(run_many())
    finally:
        release_writer.set()

    assert sent


def test_request_observation_records_cancellation_without_response(tmp_path) -> None:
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

    record = json.loads(output.read_text(encoding="utf-8"))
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

    record = json.loads(output.read_text(encoding="utf-8"))
    assert record["status_code"] == 200
    assert record["outcome"] == "failed"
    assert record["response_completed"] is False


def test_writer_non_oserror_does_not_change_asgi_response(tmp_path, caplog) -> None:
    output = tmp_path / "requests.jsonl"
    middleware = RequestObservationMiddleware(_protocol_response, output)
    sent = []

    def broken_writer(_record) -> None:
        raise RuntimeError("private writer failure")

    middleware._append = broken_writer

    async def run_request() -> None:
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        await middleware({"type": "http", "method": "GET"}, receive, send)

    asyncio.run(run_request())

    assert sent[0]["status"] == 200
    assert "Request observation append failed" in caplog.text
    assert "private writer failure" not in caplog.text
    assert observations._WRITER_SLOTS._value == observations.MAX_CONCURRENT_WRITES
