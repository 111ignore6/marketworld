"""Pruning finished workspaces: what it deletes, what it refuses, what it records."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from marketworld.control.artifacts import ArtifactManager
from marketworld.control.cli import main
from marketworld.control.registry import InvalidRequest, RunRegistry, RunState


@pytest.fixture()
def registry(tmp_path: Path) -> Iterator[RunRegistry]:
    instance = RunRegistry(tmp_path / "control")
    try:
        yield instance
    finally:
        instance.close()


def _finished_run(registry: RunRegistry, request_id: str = "run-1") -> str:
    record = registry.create(request_id=request_id, config={"seed": 1})
    workspace = Path(record.workspace)
    (workspace / "report.json").write_text("{}", encoding="utf-8")
    registry.transition(record.run_id, "start")
    registry.transition(record.run_id, "complete")
    return record.run_id


def test_prune_removes_a_finished_workspace_and_records_it(registry: RunRegistry) -> None:
    run_id = _finished_run(registry)
    workspace = Path(registry.get(run_id).workspace)
    assert workspace.is_dir()

    result = ArtifactManager(registry).prune(run_id)

    assert result["removed"] is True
    assert result["freed_bytes"] >= 2
    assert not workspace.exists()
    assert registry.get(run_id).state is RunState.COMPLETED
    kinds = [event.kind for event in registry.events(run_id)]
    assert kinds[-1] == "pruned"
    assert "sequence" not in str(kinds)


def test_prune_refuses_a_run_that_is_still_going(registry: RunRegistry) -> None:
    record = registry.create(request_id="run-1", config={})
    registry.transition(record.run_id, "start")

    with pytest.raises(InvalidRequest):
        ArtifactManager(registry).prune(record.run_id)

    assert Path(record.workspace).is_dir()


def test_prune_refuses_a_workspace_outside_the_runs_directory(registry: RunRegistry) -> None:
    run_id = _finished_run(registry)
    database = Path(registry.runs_dir).parent / "control.sqlite3"
    connection = sqlite3.connect(database)
    try:
        connection.execute(
            "UPDATE runs SET workspace = ? WHERE run_id = ?", ("C:/elsewhere", run_id),
        )
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(InvalidRequest):
        ArtifactManager(registry).prune(run_id)


def test_candidates_only_include_finished_runs(registry: RunRegistry) -> None:
    finished = _finished_run(registry, "finished")
    still_running = registry.create(request_id="running", config={})
    registry.transition(still_running.run_id, "start")

    later = ArtifactManager(registry, clock=lambda: time.time() + 3600)
    candidates = later.cleanup_candidates(older_than_seconds=60.0)

    assert candidates == [finished]


def test_the_cli_lists_before_it_deletes(
    registry: RunRegistry, capsys: pytest.CaptureFixture[str], tmp_path: Path,
) -> None:
    run_id = _finished_run(registry)
    workspace = Path(registry.get(run_id).workspace)
    root = str(tmp_path / "control")
    time.sleep(1.1)  # the retention window is evaluated against the wall clock

    assert main(["--root", root, "prune", "--older-than-seconds", "1"]) == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["applied"] is False
    assert dry["candidates"] == 1
    assert dry["runs"][0]["removed"] is False
    assert workspace.is_dir()

    assert main(["--root", root, "prune", "--older-than-seconds", "1", "--apply"]) == 0
    applied = json.loads(capsys.readouterr().out)
    assert applied["applied"] is True
    assert applied["runs"][0]["removed"] is True
    assert applied["freed_bytes"] > 0
    assert not workspace.exists()
