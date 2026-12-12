"""Registry and lifecycle rules for the multi-run control plane."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from marketworld.control.registry import (
    InvalidRequest,
    RequestConflict,
    RunNotFound,
    RunRegistry,
    RunState,
    UnknownTransition,
    fingerprint_config,
)


class FakeClock:
    def __init__(self, start: float = 1_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture()
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture()
def registry(tmp_path: Path, clock: FakeClock) -> RunRegistry:
    instance = RunRegistry(tmp_path, clock=clock)
    try:
        yield instance
    finally:
        instance.close()


def _create(registry: RunRegistry, request_id: str = "req-1") -> str:
    record = registry.create(request_id=request_id, config={"scenario": "default", "seed": 7})
    return record.run_id


def test_create_directory_and_initial_state(registry: RunRegistry) -> None:
    record = registry.create(request_id="req-1", config={"scenario": "default"}, label="demo")

    assert record.state is RunState.QUEUED
    assert record.terminal is False
    assert record.config == {"scenario": "default"}
    assert record.label == "demo"
    assert Path(record.workspace).is_dir()
    assert Path(record.workspace).name == record.run_id


def test_create_is_idempotent_for_the_same_fingerprint(registry: RunRegistry) -> None:
    first = registry.create(request_id="req-1", config={"seed": 1, "scenario": "default"})
    second = registry.create(request_id="req-1", config={"scenario": "default", "seed": 1})

    assert first.run_id == second.run_id
    assert first.config_fingerprint == second.config_fingerprint


def test_create_rejects_reusing_a_request_id_with_new_configuration(registry: RunRegistry) -> None:
    registry.create(request_id="req-1", config={"seed": 1})

    with pytest.raises(RequestConflict):
        registry.create(request_id="req-1", config={"seed": 2})


@pytest.mark.parametrize("request_id", ["", "-leading", "has space", "x" * 129])
def test_create_rejects_malformed_request_ids(registry: RunRegistry, request_id: str) -> None:
    with pytest.raises(InvalidRequest):
        registry.create(request_id=request_id, config={"seed": 1})


def test_transition_walks_the_lifecycle_and_populates_timestamps(
    registry: RunRegistry, clock: FakeClock,
) -> None:
    run_id = _create(registry)
    clock.advance(5)

    running = registry.transition(run_id, "start")
    assert running.state is RunState.RUNNING
    assert running.started_at is not None
    assert running.heartbeat_at is not None

    clock.advance(5)
    paused = registry.transition(run_id, "pause")
    assert paused.state is RunState.PAUSED

    resumed = registry.transition(run_id, "resume")
    assert resumed.state is RunState.RUNNING

    clock.advance(5)
    completed = registry.transition(run_id, "complete")
    assert completed.state is RunState.COMPLETED
    assert completed.terminal is True
    assert completed.finished_at is not None


def test_illegal_transition_is_rejected_with_the_current_state(registry: RunRegistry) -> None:
    run_id = _create(registry)
    registry.transition(run_id, "start")

    with pytest.raises(UnknownTransition) as error:
        registry.transition(run_id, "start")
    assert "running" in str(error.value)


def test_terminal_runs_reject_further_actions(registry: RunRegistry) -> None:
    run_id = _create(registry)
    registry.transition(run_id, "start")
    registry.transition(run_id, "complete")

    for action in ("cancel", "fail", "pause"):
        with pytest.raises(UnknownTransition):
            registry.transition(run_id, action)


def test_queued_run_can_fail_before_it_starts(registry: RunRegistry) -> None:
    run_id = _create(registry)

    failed = registry.transition(run_id, "fail", failure_code="worker_spec_invalid")

    assert failed.state is RunState.FAILED
    assert failed.failure_code == "worker_spec_invalid"


def test_unknown_action_and_run_are_reported(registry: RunRegistry) -> None:
    run_id = _create(registry)
    with pytest.raises(UnknownTransition):
        registry.transition(run_id, "explode")
    with pytest.raises(RunNotFound):
        registry.transition("run-missing", "start")
    with pytest.raises(RunNotFound):
        registry.get("run-missing")


def test_concurrent_start_allows_exactly_one_winner(registry: RunRegistry) -> None:
    run_id = _create(registry)
    barrier = threading.Barrier(4)
    outcomes: list[str] = []
    lock = threading.Lock()

    def attempt() -> None:
        barrier.wait(timeout=5)
        try:
            registry.transition(run_id, "start")
        except UnknownTransition:
            outcome = "rejected"
        else:
            outcome = "started"
        with lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=attempt) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert outcomes.count("started") == 1
    assert outcomes.count("rejected") == 3
    assert registry.get(run_id).state is RunState.RUNNING


def test_events_are_append_only_and_ordered(registry: RunRegistry, clock: FakeClock) -> None:
    run_id = _create(registry)
    registry.transition(run_id, "start")
    clock.advance(1)
    registry.transition(run_id, "cancel")

    events = registry.events(run_id)
    assert [event.kind for event in events] == ["created", "transition:start", "transition:cancel"]
    assert [event.sequence for event in events] == sorted(event.sequence for event in events)
    assert events[-1].detail == {"from": "running", "to": "cancelled"}


def test_recovery_marks_only_stale_running_runs(registry: RunRegistry, clock: FakeClock) -> None:
    stale = _create(registry, "req-stale")
    fresh = _create(registry, "req-fresh")
    registry.transition(stale, "start")
    clock.advance(120)
    registry.transition(fresh, "start")
    clock.advance(1)

    recovered = registry.recover(stale_after_seconds=60)

    assert [record.run_id for record in recovered] == [stale]
    assert registry.get(stale).state is RunState.INTERRUPTED
    assert registry.get(stale).failure_code == "worker_heartbeat_lost"
    assert registry.get(fresh).state is RunState.RUNNING


def test_stale_runs_lists_without_mutating(registry: RunRegistry, clock: FakeClock) -> None:
    run_id = _create(registry)
    registry.transition(run_id, "start")
    clock.advance(120)

    stale = registry.stale_runs(stale_after_seconds=60)

    assert [record.run_id for record in stale] == [run_id]
    assert registry.get(run_id).state is RunState.RUNNING
    assert registry.recover(stale_after_seconds=60)[0].state is RunState.INTERRUPTED


def test_heartbeat_keeps_a_run_alive(registry: RunRegistry, clock: FakeClock) -> None:
    run_id = _create(registry)
    registry.transition(run_id, "start")
    clock.advance(50)
    registry.heartbeat(run_id)
    clock.advance(50)

    assert registry.recover(stale_after_seconds=60) == []
    assert registry.get(run_id).state is RunState.RUNNING


def test_heartbeat_rejects_terminal_runs(registry: RunRegistry) -> None:
    run_id = _create(registry)
    registry.transition(run_id, "start")
    registry.transition(run_id, "complete")

    with pytest.raises(UnknownTransition):
        registry.heartbeat(run_id)


def test_interrupted_run_can_resume_or_cancel(registry: RunRegistry, clock: FakeClock) -> None:
    run_id = _create(registry)
    registry.transition(run_id, "start")
    clock.advance(120)
    registry.recover(stale_after_seconds=60)

    # Resuming an interrupted run returns it to the queue: its worker is gone, so
    # RUNNING would describe a process that does not exist.
    resumed = registry.transition(run_id, "resume")
    assert resumed.state is RunState.QUEUED
    assert registry.transition(run_id, "cancel").state is RunState.CANCELLED


def test_list_filters_states_and_respects_limit(registry: RunRegistry) -> None:
    first = _create(registry, "req-a")
    second = _create(registry, "req-b")
    registry.transition(first, "start")

    running = registry.list_runs(states=frozenset({RunState.RUNNING}))
    assert [record.run_id for record in running] == [first]
    assert len(registry.list_runs(limit=1)) == 1
    assert len(registry.list_runs()) == 2
    assert registry.counts() == {"queued": 1, "running": 1}
    assert second in {record.run_id for record in registry.list_runs()}


def test_runs_do_not_share_workspaces(registry: RunRegistry) -> None:
    first = registry.get(_create(registry, "req-a"))
    second = registry.get(_create(registry, "req-b"))

    assert first.workspace != second.workspace
    assert fingerprint_config(first.config) == first.config_fingerprint


def test_registry_state_survives_reopen(tmp_path: Path, clock: FakeClock) -> None:
    with RunRegistry(tmp_path, clock=clock) as first_session:
        run_id = first_session.create(request_id="req-1", config={"seed": 3}).run_id
        first_session.transition(run_id, "start")

    with RunRegistry(tmp_path, clock=clock) as second_session:
        record = second_session.get(run_id)
        assert record.state is RunState.RUNNING
        assert [event.kind for event in second_session.events(run_id)] == [
            "created", "transition:start",
        ]


def test_action_retry_returns_original_receipt_after_restart(tmp_path: Path) -> None:
    with RunRegistry(tmp_path) as registry:
        run_id = _create(registry)
        started = registry.transition(run_id, "start", request_id="start-1")
        registry.transition(run_id, "pause", request_id="pause-1")
        head = registry.verify_audit_chain()
    with RunRegistry(tmp_path) as reopened:
        assert reopened.transition(run_id, "start", request_id="start-1") == started
        assert reopened.get(run_id).state is RunState.PAUSED
        with pytest.raises(RequestConflict):
            reopened.transition(run_id, "resume", request_id="start-1")
        assert reopened.verify_audit_chain() == head


def test_paused_worker_without_heartbeat_is_recoverable(
    registry: RunRegistry, clock: FakeClock,
) -> None:
    run_id = _create(registry)
    registry.transition(run_id, "start")
    registry.transition(run_id, "pause")
    clock.advance(20)
    assert [r.run_id for r in registry.stale_runs(stale_after_seconds=10)] == [run_id]
    assert registry.recover(stale_after_seconds=10)[0].state is RunState.INTERRUPTED
    assert registry.events(run_id)[-1].detail["from"] == "paused"
    assert registry.transition(run_id, "resume").state is RunState.QUEUED


def test_dispatch_order_uses_creation_order_for_ties(registry: RunRegistry) -> None:
    records = [registry.create(request_id=f"q{i}", config={}) for i in range(8)]
    for record in records:
        assert registry.next_queued() == record
        registry.transition(record.run_id, "cancel")
    assert registry.next_queued() is None


def test_action_index_migration_preserves_audit_and_rejects_future_versions(
    tmp_path: Path,
) -> None:
    import sqlite3

    from marketworld.control.registry import ControlError

    with RunRegistry(tmp_path) as registry:
        run_id = _create(registry)
        head = registry.verify_audit_chain()
    db = sqlite3.connect(tmp_path / "control.sqlite3", isolation_level=None)
    try:
        db.execute("DROP INDEX action_requests")
        db.execute("PRAGMA user_version = 2")
        with RunRegistry(tmp_path) as upgraded:
            assert upgraded.verify_audit_chain() == head
            first = upgraded.transition(run_id, "start", request_id="request")
            assert upgraded.transition(run_id, "start", request_id="request") == first
        db.execute("PRAGMA user_version = 99")
        with pytest.raises(ControlError, match="unsupported registry"):
            RunRegistry(tmp_path)
        assert db.execute("PRAGMA user_version").fetchone()[0] == 99
    finally:
        db.close()
