import sqlite3
from contextvars import copy_context
from pathlib import Path
from threading import Thread

import pytest

import marketworld.storage.stage_profile as stage_profile
from marketworld.api.admission import ActionAdmission
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.stage_profile import StageProfiler, profile_stage


def test_stage_profile_accumulates_time_and_byte_counts(tmp_path: Path) -> None:
    profiler = StageProfiler(tmp_path, sample_interval_seconds=0.01)

    with profiler:
        with profile_stage("event_block_encoding") as first:
            assert first is not None
            first.input_bytes = 100
            first.output_bytes = 40
        with profile_stage("event_block_encoding") as second:
            assert second is not None
            second.input_bytes = 50
            second.output_bytes = 20

    report = profiler.report()
    stage = report["event_block_encoding"]
    assert stage["calls"] == 2
    assert stage["wall_seconds"] >= 0
    assert stage["cpu_seconds"] >= 0
    assert stage["input_bytes"] == 150
    assert stage["output_bytes"] == 60


def test_stage_profile_is_a_noop_without_an_active_collector() -> None:
    with profile_stage("unprofiled") as sample:
        assert sample is None


def test_stage_profile_reset_clears_idle_phase_and_rejects_active_stage(
    tmp_path: Path,
) -> None:
    profiler = StageProfiler(tmp_path, sample_interval_seconds=60)
    with profiler:
        with profile_stage("warmup"):
            pass
        profiler.reset()
        assert profiler.report() == {}
        with profile_stage("measurement"):
            with pytest.raises(RuntimeError, match="stage is active"):
                profiler.reset()
        assert profiler.report()["measurement"]["calls"] == 1


def test_explicit_admission_context_profiles_only_transactions_after_reset(
    tmp_path: Path,
) -> None:
    store = SQLiteStore(":memory:")
    store._connection.execute("CREATE TABLE profile_admission (value INTEGER)")
    profiler = StageProfiler(tmp_path, sample_interval_seconds=60)

    def insert_value(value: int) -> int:
        with store.transaction() as connection:
            connection.execute("INSERT INTO profile_admission VALUES (?)", (value,))
        return value

    with profiler:
        admission = ActionAdmission[int](
            lambda operations: [operation() for operation in operations],
            group_size=1, wait_seconds=0,
            worker_context=copy_context(),
        )
        try:
            assert admission.submit(lambda: insert_value(1)) == 1
            profiler.reset()
            assert admission.submit(lambda: insert_value(2)) == 2
        finally:
            admission.close()

    report = profiler.report()
    for name in (
        "sqlite_store_lock_wait",
        "sqlite_begin_immediate",
        "sqlite_transaction_body",
        "sqlite_commit_sync",
    ):
        assert report[name]["calls"] == 1
    rows = store._connection.execute(
        "SELECT value FROM profile_admission ORDER BY value"
    ).fetchall()
    assert [row[0] for row in rows] == [1, 2]
    store.close()


def test_short_profiled_calls_do_not_sample_rss_per_call(
    tmp_path: Path, monkeypatch,
) -> None:
    rss_reads = 0

    def read_rss() -> int:
        nonlocal rss_reads
        rss_reads += 1
        return 1024

    monkeypatch.setattr(stage_profile, "_current_rss_bytes", read_rss)
    profiler = StageProfiler(tmp_path, sample_interval_seconds=60)
    with profiler:
        for _ in range(1000):
            with profile_stage("sqlite_commit_sync"):
                pass

    stage = profiler.report()["sqlite_commit_sync"]
    assert stage["calls"] == 1000
    assert rss_reads == 1
    assert stage["resource_samples"] == 1
    assert stage["sampled_peak_rss_bytes"] == 1024


def test_sqlite_transaction_profile_separates_wait_begin_body_and_commit(
    tmp_path: Path,
) -> None:
    store = SQLiteStore(tmp_path / "profile.sqlite3")
    profiler = StageProfiler(tmp_path, sample_interval_seconds=60)
    try:
        with profiler:
            with store.transaction() as connection:
                connection.execute("CREATE TABLE profile_probe (value INTEGER)")
            with store.transaction() as connection:
                connection.execute("INSERT INTO profile_probe VALUES (?)", (7,))

        report = profiler.report()
        for name in (
            "sqlite_store_lock_wait",
            "sqlite_begin_immediate",
            "sqlite_transaction_body",
            "sqlite_commit_sync",
        ):
            assert report[name]["calls"] == 2
            assert report[name]["wall_seconds"] >= 0
            assert report[name]["cpu_seconds"] >= 0
        rows = store._connection.execute("SELECT value FROM profile_probe").fetchall()
        assert [row[0] for row in rows] == [7]
    finally:
        store.close()


@pytest.mark.parametrize("profiling_enabled", (False, True))
def test_sqlite_transaction_body_failure_rolls_back_and_remains_usable(
    tmp_path: Path, profiling_enabled: bool,
) -> None:
    store = SQLiteStore(tmp_path / f"rollback-{profiling_enabled}.sqlite3")
    profiler = StageProfiler(tmp_path, sample_interval_seconds=60)
    try:
        store._connection.execute("CREATE TABLE rollback_probe (value INTEGER)")

        def fail_after_write() -> None:
            with store.transaction() as connection:
                connection.execute("INSERT INTO rollback_probe VALUES (1)")
                raise RuntimeError("expected transaction abort")

        if profiling_enabled:
            with profiler:
                with pytest.raises(RuntimeError, match="expected transaction abort"):
                    fail_after_write()
                with store.transaction() as connection:
                    connection.execute("INSERT INTO rollback_probe VALUES (2)")
        else:
            with pytest.raises(RuntimeError, match="expected transaction abort"):
                fail_after_write()
            with store.transaction() as connection:
                connection.execute("INSERT INTO rollback_probe VALUES (2)")

        rows = store._connection.execute(
            "SELECT value FROM rollback_probe ORDER BY value"
        ).fetchall()
        assert [row[0] for row in rows] == [2]
    finally:
        store.close()


@pytest.mark.parametrize("profiling_enabled", (False, True))
def test_sqlite_begin_failure_releases_lock_for_another_thread(
    tmp_path: Path, profiling_enabled: bool,
) -> None:
    store = SQLiteStore(tmp_path / f"begin-failure-{profiling_enabled}.sqlite3")
    profiler = StageProfiler(tmp_path, sample_interval_seconds=60)
    errors: list[BaseException] = []

    def transact_from_other_thread() -> None:
        try:
            with store.transaction() as connection:
                connection.execute("SELECT 1")
        except BaseException as error:
            errors.append(error)

    try:
        store._connection.execute("BEGIN")
        if profiling_enabled:
            with profiler:
                with pytest.raises(sqlite3.OperationalError):
                    with store.transaction():
                        pass
        else:
            with pytest.raises(sqlite3.OperationalError):
                with store.transaction():
                    pass
        store._connection.rollback()

        thread = Thread(target=transact_from_other_thread)
        thread.start()
        thread.join(timeout=5)
        assert not thread.is_alive(), "transaction lock remained held after BEGIN failed"
        assert errors == []
    finally:
        store.close()
