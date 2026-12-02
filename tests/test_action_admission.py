"""Concurrent admission, durability, bounded overload and shutdown."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep

import pytest

from marketworld.api.admission import ActionAdmission, AdmissionFull
from marketworld.storage.sqlite import StorageError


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
