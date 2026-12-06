"""Concurrent admission, durability, bounded overload and shutdown."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from threading import Event
from time import monotonic, sleep

import pytest

from marketworld.api.admission import ActionAdmission, AdmissionFull
from marketworld.storage.sqlite import StorageError


def test_admission_worker_uses_only_explicit_copied_context() -> None:
    trace_id: ContextVar[str] = ContextVar("test-admission-trace", default="missing")
    trace_id.set("profile-worker-context")
    worker_context = copy_context()

    admission = ActionAdmission[str](
        lambda operations: [operation() for operation in operations],
        group_size=1, wait_seconds=0, worker_context=worker_context,
    )
    try:
        assert admission.submit(lambda: trace_id.get()) == "profile-worker-context"
    finally:
        admission.close()


def test_admission_capacity_and_drain() -> None:
    started, release = Event(), Event()

    def execute(operations):
        started.set()
        assert release.wait(5)
        return [operation() for operation in operations]

    admission = ActionAdmission[int](execute, group_size=1, capacity=1, wait_seconds=0)
    with ThreadPoolExecutor(max_workers=3) as pool:
        try:
            first = pool.submit(admission.submit, lambda: 1)
            assert started.wait(5)
            second = pool.submit(admission.submit, lambda: 2)
            deadline = monotonic() + 5
            while admission.stats()["queue_depth"] != 1 and monotonic() < deadline:
                sleep(0.001)
            assert admission.stats()["queue_depth"] == 1
            with pytest.raises(AdmissionFull):
                admission.submit(lambda: 3)
            closing = pool.submit(admission.close)
            assert not first.done()
            assert not second.done()
        finally:
            release.set()
            admission.close()
        assert closing.result(timeout=5) is None
        assert first.result(timeout=5) == 1
        assert second.result(timeout=5) == 2
    assert admission.stats()["queue_rejections"] == 1
    with pytest.raises(StorageError):
        admission.submit(lambda: 4)


def test_greedy_groups_waiting_actions_in_fifo_order() -> None:
    started, release = Event(), Event()
    batches = []

    def execute(operations):
        if not batches:
            started.set()
            assert release.wait(5)
        values = [operation() for operation in operations]
        batches.append(values)
        return values

    # No artificial wait: actions already queued while the writer is busy
    # are collected together in their exact admission order.
    admission = ActionAdmission[int](execute, group_size=4, capacity=4)
    with ThreadPoolExecutor(max_workers=3) as pool:
        try:
            first = pool.submit(admission.submit, lambda: 0)
            assert started.wait(5)
            pending = []
            for i in (1, 2):
                pending.append(pool.submit(admission.submit, lambda value=i: value))
                deadline = monotonic() + 5
                while admission.stats()["queue_depth"] != i and monotonic() < deadline:
                    sleep(0.001)
                assert admission.stats()["queue_depth"] == i
            release.set()
            assert first.result(timeout=5) == 0
            assert [future.result(timeout=5) for future in pending] == [1, 2]
        finally:
            release.set()
            admission.close()
    assert batches == [[0], [1, 2]]
    assert admission.stats()["groups"] == 2
    assert admission.stats()["largest_group"] == 2
    assert admission.stats()["group_attempts"] == 2
    assert admission.stats()["group_commits"] == 2
    assert admission.stats()["groups_by_size"] == {"1": 1, "2": 1}


def test_failed_group_is_counted_as_attempt_without_counting_a_commit() -> None:
    def fail(_operations):
        raise RuntimeError("simulated transaction failure")

    admission = ActionAdmission[int](fail, group_size=1, wait_seconds=0)
    try:
        with pytest.raises(StorageError, match="action group unavailable"):
            admission.submit(lambda: 1)
    finally:
        admission.close()

    stats = admission.stats()
    assert stats["group_attempts"] == 1
    assert stats["group_commits"] == 0
    assert stats["groups"] == 0
    assert stats["groups_by_size"] == {}


def test_cancelled_async_waiter_does_not_cancel_admitted_action() -> None:
    started, release = Event(), Event()

    def execute(operations):
        started.set()
        assert release.wait(5)
        return [operation() for operation in operations]

    admission = ActionAdmission[int](execute)
    future = admission.enqueue(lambda: 42)

    async def cancel_waiter():
        wrapped = asyncio.wrap_future(future)
        wrapped.cancel()
        with pytest.raises(asyncio.CancelledError):
            await wrapped
        await asyncio.sleep(0)

    try:
        assert started.wait(5)
        asyncio.run(cancel_waiter())
        assert not future.cancelled()
    finally:
        release.set()
        admission.close()
    assert future.result(timeout=5) == 42
    assert admission.stats()["actions"] == 1
