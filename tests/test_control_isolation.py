"""Workspace locks and free-space preflight for one run."""

from __future__ import annotations

from pathlib import Path

import pytest

from marketworld.control.isolation import (
    LOCK_NAME,
    InsufficientSpace,
    WorkspaceBusy,
    WorkspaceLock,
    free_bytes,
    require_free_space,
    run_database_path,
)


class FakeClock:
    def __init__(self, start: float = 10_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture()
def clock() -> FakeClock:
    return FakeClock()


def test_lock_is_exclusive_and_released(tmp_path: Path) -> None:
    first = WorkspaceLock(tmp_path, owner_pid=111)
    second = WorkspaceLock(tmp_path, owner_pid=222)

    first.acquire()
    with pytest.raises(WorkspaceBusy):
        second.acquire()

    first.release()
    second.acquire()
    second.release()
    assert not (tmp_path / LOCK_NAME).exists()


def test_stale_lock_is_replaced(tmp_path: Path, clock: FakeClock) -> None:
    stale = WorkspaceLock(tmp_path, clock=clock, stale_seconds=60.0, owner_pid=2147483647)
    stale.acquire()
    clock.advance(120)

    fresh = WorkspaceLock(tmp_path, clock=clock, stale_seconds=60.0)
    fresh.acquire()
    try:
        stale.release()
        assert fresh.path.exists()
    finally:
        fresh.release()


def test_recent_lock_is_not_replaced(tmp_path: Path, clock: FakeClock) -> None:
    holder = WorkspaceLock(tmp_path, clock=clock, stale_seconds=60.0)
    holder.acquire()
    clock.advance(5)
    contender = WorkspaceLock(tmp_path, clock=clock, stale_seconds=60.0)

    with pytest.raises(WorkspaceBusy):
        contender.acquire()
    holder.release()


def test_context_manager_releases_on_exception(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        with WorkspaceLock(tmp_path):
            raise RuntimeError("worker crashed")

    assert not (tmp_path / LOCK_NAME).exists()
    WorkspaceLock(tmp_path).acquire()


def test_free_space_helpers(tmp_path: Path) -> None:
    available = free_bytes(tmp_path)
    assert available > 0
    assert require_free_space(tmp_path, minimum_bytes=1) == available

    with pytest.raises(InsufficientSpace):
        require_free_space(tmp_path, minimum_bytes=available + 10**12)


def test_run_database_path_is_inside_the_workspace(tmp_path: Path) -> None:
    assert run_database_path(tmp_path).parent == tmp_path


def test_live_lock_survives_age_limit(tmp_path: Path, clock: FakeClock) -> None:
    with WorkspaceLock(tmp_path, clock=clock, stale_seconds=60):
        clock.advance(7200)
        with pytest.raises(WorkspaceBusy):
            WorkspaceLock(tmp_path, clock=clock, stale_seconds=60).acquire()
