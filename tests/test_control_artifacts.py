"""Artifact collection, verification and download rules."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from marketworld.control.api import build_control_router
from marketworld.control.artifacts import (
    MANIFEST_NAME,
    ArtifactError,
    ArtifactManager,
    ArtifactNotFound,
)
from marketworld.control.registry import RunRegistry, RunState


class FakeClock:
    def __init__(self, start: float = 5_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture()
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture()
def registry(tmp_path: Path, clock: FakeClock) -> Iterator[RunRegistry]:
    instance = RunRegistry(tmp_path, clock=clock)
    try:
        yield instance
    finally:
        instance.close()


@pytest.fixture()
def manager(registry: RunRegistry, clock: FakeClock) -> ArtifactManager:
    return ArtifactManager(registry, clock=clock)


def _run_with_files(registry: RunRegistry, request_id: str = "req-1") -> str:
    record = registry.create(request_id=request_id, config={"scenario": "default"})
    workspace = Path(record.workspace)
    (workspace / "report.json").write_text('{"fills": 3}\n', encoding="utf-8")
    (workspace / "nested").mkdir()
    (workspace / "nested" / "trades.csv").write_text("price\n101\n", encoding="utf-8")
    return record.run_id


def test_collect_records_every_regular_file(
    registry: RunRegistry, manager: ArtifactManager
) -> None:
    run_id = _run_with_files(registry)

    manifest = manager.collect(run_id)

    assert manifest["schema"]
    assert manifest["run_id"] == run_id
    names = {entry["path"] for entry in manifest["artifacts"]}
    assert names == {"report.json", "nested/trades.csv"}
    assert manifest["artifact_count"] == 2
    assert manifest["total_bytes"] > 0
    stored = manager.read_manifest(run_id)
    assert stored == manifest


def test_verify_is_clean_for_untouched_artifacts(
    registry: RunRegistry, manager: ArtifactManager,
) -> None:
    run_id = _run_with_files(registry)
    manager.collect(run_id)

    assert manager.verify(run_id) == []


def test_verify_reports_modification_and_new_files(
    registry: RunRegistry, manager: ArtifactManager,
) -> None:
    run_id = _run_with_files(registry)
    manager.collect(run_id)
    record = registry.get(run_id)
    workspace = Path(record.workspace)
    (workspace / "report.json").write_text('{"fills": 4}\n', encoding="utf-8")
    (workspace / "late.log").write_text("unexpected\n", encoding="utf-8")

    problems = manager.verify(run_id)

    assert any("report.json" in problem for problem in problems)
    assert any("late.log" in problem for problem in problems)


def test_verify_reports_a_deleted_artifact(
    registry: RunRegistry, manager: ArtifactManager,
) -> None:
    run_id = _run_with_files(registry)
    manager.collect(run_id)
    record = registry.get(run_id)
    (Path(record.workspace) / "nested" / "trades.csv").unlink()

    assert any("missing" in problem for problem in manager.verify(run_id))


def test_manifest_is_atomic_and_excludes_itself(
    registry: RunRegistry, manager: ArtifactManager,
) -> None:
    run_id = _run_with_files(registry)
    manager.collect(run_id)
    manager.collect(run_id)

    manifest = manager.read_manifest(run_id)
    assert MANIFEST_NAME not in {entry["path"] for entry in manifest["artifacts"]}


@pytest.mark.parametrize("name", ["../control.sqlite3", "/etc/passwd", "nested/../../escape"])
def test_open_artifact_rejects_traversal(
    registry: RunRegistry, manager: ArtifactManager, name: str,
) -> None:
    run_id = _run_with_files(registry)
    manager.collect(run_id)

    with pytest.raises(ArtifactError):
        manager.open_artifact(run_id, name)


def test_open_artifact_returns_workspace_files(
    registry: RunRegistry, manager: ArtifactManager,
) -> None:
    run_id = _run_with_files(registry)
    manager.collect(run_id)

    path = manager.open_artifact(run_id, "nested/trades.csv")
    assert path.read_text(encoding="utf-8").startswith("price")


def test_missing_manifest_and_unknown_run_are_reported(
    registry: RunRegistry, manager: ArtifactManager,
) -> None:
    record = registry.create(request_id="req-empty", config={})

    with pytest.raises(ArtifactNotFound):
        manager.read_manifest(record.run_id)
    with pytest.raises(ArtifactNotFound):
        manager.collect("run-absent")


def test_cleanup_candidates_require_terminal_and_old_runs(
    registry: RunRegistry, manager: ArtifactManager, clock: FakeClock,
) -> None:
    old_done = registry.create(request_id="req-old", config={}).run_id
    registry.transition(old_done, "start")
    registry.transition(old_done, "complete")
    fresh_done = registry.create(request_id="req-fresh", config={}).run_id
    registry.transition(fresh_done, "start")
    registry.transition(fresh_done, "complete")
    still_running = registry.create(request_id="req-running", config={}).run_id
    registry.transition(still_running, "start")

    clock.advance(600)
    candidates = manager.cleanup_candidates(older_than_seconds=300)

    assert old_done in candidates
    assert still_running not in candidates


def test_http_artifact_routes(registry: RunRegistry) -> None:
    app = FastAPI()
    app.include_router(build_control_router(registry))
    run_id = _run_with_files(registry)

    with TestClient(app) as client:
        assert client.get(f"/control/runs/{run_id}/artifacts").status_code == 404
        created = client.post(f"/control/runs/{run_id}/artifacts")
        assert created.status_code == 201, created.text
        assert created.json()["artifact_count"] == 2

        manifest = client.get(f"/control/runs/{run_id}/artifacts")
        assert manifest.status_code == 200

        download = client.get(f"/control/runs/{run_id}/artifacts/report.json")
        assert download.status_code == 200
        assert "fills" in download.text

        escaped = client.get(f"/control/runs/{run_id}/artifacts/..%2Fcontrol.sqlite3")
        assert escaped.status_code in {400, 404}


def test_artifacts_of_terminal_runs_remain_readable(
    registry: RunRegistry, manager: ArtifactManager,
) -> None:
    run_id = _run_with_files(registry)
    registry.transition(run_id, "start")
    registry.transition(run_id, "complete")
    manager.collect(run_id)

    assert registry.get(run_id).state is RunState.COMPLETED
    assert manager.verify(run_id) == []


def test_economic_active_artifacts_defer_live_and_disappearing_files(
    registry: RunRegistry, manager: ArtifactManager, monkeypatch,
) -> None:
    import marketworld.control.artifacts as module

    record = registry.create(request_id="economic-active", config={"kind": "economic-v1"})
    workspace = Path(record.workspace)
    world = workspace / "world"
    world.mkdir()
    for name in ("market.sqlite3", "market.sqlite3-journal", "public-market-tape.jsonl",
                 "world-config.json", "vanishing.json", "private-network-ledger.jsonl",
                 "phase-progress.json", "phase-progress.tmp"):
        (world / name).write_bytes(b"fixture")
    (workspace / "operator-session.private.json").write_text("credential", encoding="utf-8")
    registry.transition(record.run_id, "start")
    original = module._sha256_of

    def disappear(path):
        if path.name == "vanishing.json":
            path.unlink()
            raise FileNotFoundError("transient")
        return original(path)

    monkeypatch.setattr(module, "_sha256_of", disappear)
    manifest = manager.collect(record.run_id)
    assert manifest["snapshot_scope"] == "active-stable-files-only"
    assert manifest["deferred_artifact_count"] == 4
    assert {item["path"] for item in manifest["artifacts"]} == {"world/world-config.json"}
    assert manager.verify(record.run_id) == [
        "active diagnostic manifest requires terminal recollection",
    ]
    for name in ("market.sqlite3", "market.sqlite3-journal", "private-network-ledger.jsonl",
                 "phase-progress.json", "phase-progress.tmp"):
        with pytest.raises(ArtifactNotFound):
            manager.open_artifact(record.run_id, f"world/{name}")
    registry.transition(record.run_id, "complete")
    monkeypatch.setattr(module, "_sha256_of", original)
    final = manager.collect(record.run_id)
    assert "snapshot_scope" not in final and manager.verify(record.run_id) == []
    assert "world/market.sqlite3" in {entry["path"] for entry in final["artifacts"]}
    for name in ("private-network-ledger.jsonl", "phase-progress.json", "phase-progress.tmp"):
        assert f"world/{name}" not in {entry["path"] for entry in final["artifacts"]}
        with pytest.raises(ArtifactNotFound):
            manager.open_artifact(record.run_id, f"world/{name}")


def test_economic_active_artifacts_do_not_hide_access_denied(
    registry: RunRegistry, manager: ArtifactManager, monkeypatch,
) -> None:
    import marketworld.control.artifacts as module

    record = registry.create(request_id="economic-denied", config={"kind": "economic-v1"})
    workspace = Path(record.workspace)
    (workspace / "stable.json").write_text("{}", encoding="utf-8")
    registry.transition(record.run_id, "start")

    def denied(_path):
        raise PermissionError("persistent access denied")

    monkeypatch.setattr(module, "_sha256_of", denied)
    with pytest.raises(ArtifactError, match="could not be read"):
        manager.collect(record.run_id)



def test_economic_active_windows_sharing_violation_is_deferred(
    registry: RunRegistry, manager: ArtifactManager, monkeypatch,
) -> None:
    import marketworld.control.artifacts as module

    record = registry.create(request_id="economic-sharing", config={"kind": "economic-v1"})
    workspace = Path(record.workspace)
    (workspace / "publishing.json").write_text("{}", encoding="utf-8")
    registry.transition(record.run_id, "start")

    def busy(_path):
        error = PermissionError("sharing violation")
        error.winerror = 32
        raise error

    monkeypatch.setattr(module, "_sha256_of", busy)
    manifest = manager.collect(record.run_id)
    assert manifest["deferred_artifact_count"] == 1
    assert manifest["artifacts"] == []
    registry.transition(record.run_id, "complete")
    with pytest.raises(ArtifactError, match="could not be read"):
        manager.collect(record.run_id)
