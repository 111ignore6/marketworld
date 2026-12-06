"""Bounded FIFO action admission; the gateway owns the only market writer."""

from __future__ import annotations

from collections import Counter, deque
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from contextvars import Context
from dataclasses import dataclass
from threading import Condition, Thread
from time import monotonic, perf_counter_ns
from typing import Generic, TypeVar

from marketworld.storage.sqlite import StorageError

_T = TypeVar("_T")


class AdmissionFull(RuntimeError):
    """No queue slot was granted; the request was not executed."""


@dataclass(slots=True)
class _Pending(Generic[_T]):  # noqa: UP046
    operation: Callable[[], _T]
    result: Future[_T]
    admitted_ns: int


class ActionAdmission(Generic[_T]):  # noqa: UP046
    """One draining worker, bounded waiting queue, no speculative acknowledgements.

    execute must return outcomes only after the enclosing transaction commits.
    Unexpected exceptions fail the entire in-flight group; the gateway fences
    its manager. No retry happens automatically.
    """

    def __init__(
        self, execute: Callable[[Sequence[Callable[[], _T]]], Sequence[_T | Exception]],
        *, group_size: int = 32, capacity: int = 256, wait_seconds: float = 0.0,
        worker_context: Context | None = None,
    ) -> None:
        if not 1 <= group_size <= capacity <= 1024 or not 0 <= wait_seconds <= 0.05:
            raise ValueError("invalid admission bounds")
        self._execute = execute
        self._group_size = group_size
        self._capacity = capacity
        self._wait = wait_seconds
        self._condition = Condition()
        self._queue: deque[_Pending[_T]] = deque()
        self._closed = False
        self._groups = 0
        self._group_attempts = 0
        self._group_commits = 0
        self._groups_by_size: Counter[int] = Counter()
        self._actions = 0
        self._largest_group = 0
        self._rejected = 0
        self._queue_wait_ns = 0
        self._execution_ns = 0
        if worker_context is None:
            self._thread = Thread(
                target=self._run, name="marketworld-admission", daemon=True,
            )
        else:
            self._thread = Thread(
                target=worker_context.run, args=(self._run,),
                name="marketworld-admission", daemon=True,
            )
        self._thread.start()

    def enqueue(self, operation: Callable[[], _T]) -> Future[_T]:
        result: Future[_T] = Future()
        with self._condition:
            if self._closed:
                raise StorageError("action admission closed")
            if len(self._queue) >= self._capacity:
                self._rejected += 1
                raise AdmissionFull("action queue full; retry with the same idempotency key")
            # Admitted actions execute even if the HTTP waiter is cancelled.
            result.set_running_or_notify_cancel()
            self._queue.append(_Pending(operation, result, perf_counter_ns()))
            self._condition.notify()
        return result

    def submit(self, operation: Callable[[], _T]) -> _T:
        return self.enqueue(operation).result()

    def stats(self) -> dict[str, object]:
        with self._condition:
            return {
                "groups": self._groups, "actions": self._actions,
                "group_attempts": self._group_attempts,
                "group_commits": self._group_commits,
                "groups_by_size": {
                    str(size): count for size, count in sorted(self._groups_by_size.items())
                },
                "largest_group": self._largest_group, "queue_depth": len(self._queue),
                "queue_rejections": self._rejected,
                "queue_wait_ns": self._queue_wait_ns,
                "worker_execution_ns": self._execution_ns,
            }

    def _run(self) -> None:
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._queue or self._closed)
                if not self._queue:
                    return
                deadline = monotonic() + self._wait
                while len(self._queue) < self._group_size and not self._closed:
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        break
                    self._condition.wait(remaining)
                batch = [
                    self._queue.popleft()
                    for _ in range(min(self._group_size, len(self._queue)))
                ]
            started = perf_counter_ns()
            with self._condition:
                self._group_attempts += 1
            try:
                outcomes = tuple(self._execute([item.operation for item in batch]))
                if len(outcomes) != len(batch):
                    raise StorageError("invalid action group outcome")
            except BaseException:
                # Do not expose internals, or a receipt from a rolled-back group.
                outcomes = tuple(StorageError("action group unavailable") for _ in batch)
            else:
                with self._condition:
                    self._queue_wait_ns += sum(started - item.admitted_ns for item in batch)
                    self._execution_ns += perf_counter_ns() - started
                    self._groups += 1
                    self._group_commits += 1
                    self._groups_by_size[len(batch)] += 1
                    self._actions += len(batch)
                    self._largest_group = max(self._largest_group, len(batch))
            for item, outcome in zip(batch, outcomes, strict=True):
                if isinstance(outcome, Exception):
                    item.result.set_exception(outcome)
                else:
                    item.result.set_result(outcome)

    def close(self) -> None:
        # Stop admitting; drain work already granted a queue slot.
        with self._condition:
            self._closed = True
            self._condition.notify_all()
        self._thread.join()
