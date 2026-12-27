"""Bounded actual committed progress; registry state and market evidence stay authoritative."""
from __future__ import annotations

import json
import os
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from marketworld.control.api import control_app
from marketworld.control.artifacts import ArtifactManager, ArtifactNotFound
from marketworld.control.cli import _worker_spec
from marketworld.control.economic_progress import (
    MAX_PROGRESS_BYTES,
    PROGRESS_ENV,
    PROGRESS_NAME,
    PROGRESS_TEMP_NAME,
    STALE_AFTER_SECONDS,
    EconomicProgressSnapshot,
    EconomicProgressWriter,
    economic_progress,
)
from marketworld.control.economics import EconomicSettings, economic_worker_spec, register_economic
from marketworld.control.registry import RunRegistry, RunState, UnknownTransition
from marketworld.control.worker import Supervisor
from marketworld.scenarios.economic_trial import RUN_ID, cash_baseline, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.storage.hybrid_recovery import _HybridReadStore

AUTH = {"Authorization": "Bearer economic-progress-test-operator"}


def _read(root: Path) -> EconomicProgressSnapshot:
    return EconomicProgressSnapshot.model_validate_json((root / PROGRESS_NAME).read_bytes())


def test_throttle_phase_edges_stride_and_terminal_invariants(tmp_path: Path) -> None:
    clock = [100.0]
    writer = EconomicProgressWriter(
        tmp_path, history_planned=3, market_planned=8, decision_stride=4,
        clock=lambda: clock[0],
    )
    assert writer.sample("initializing")
    assert _read(tmp_path).sample_seq == 1
    assert writer.sample("history", history_completed=1)  # phase edge
    clock[0] += 0.2
    assert not writer.sample("history", history_completed=2)
    assert _read(tmp_path).history_completed == 1
    clock[0] += 1.0
    assert writer.sample("history", history_completed=3)
    snap = _read(tmp_path)
    assert snap.history_completed == 3 and snap.sample_seq == 3
    assert snap.elapsed_ms >= 1100
    assert writer.sample("preparing")
    assert writer.sample("waiting_for_entrant")
    assert writer.sample("market")
    assert not writer.sample("market", market_completed=1, decisions_completed=1)
    with pytest.raises(ValueError, match="cadence"):
        writer.sample("market", market_completed=2, decisions_completed=2)
    clock[0] += 1.0
    assert writer.sample("market", market_completed=4, decisions_completed=1)
    assert _read(tmp_path).market_completed == 4
    with pytest.raises(ValueError, match="cadence"):
        writer.sample("market", market_completed=3, decisions_completed=1)
    assert not writer.sample("market", market_completed=8, decisions_completed=2)
    assert writer.sample("finalizing")
    assert writer.sample("sealing")
    assert writer.sample("verifying")
    assert writer.sample("report_written")
    terminal = _read(tmp_path)
    assert terminal.market_completed == 8 and terminal.decisions_completed == 2
    with pytest.raises(ValueError, match="terminal progress"):
        writer.sample("market")
    assert (tmp_path / PROGRESS_NAME).stat().st_size < MAX_PROGRESS_BYTES
    assert not (tmp_path / PROGRESS_TEMP_NAME).exists()


def test_atomic_reader_and_failed_replace_keeps_previous_complete_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [0.0]
    writer = EconomicProgressWriter(
        tmp_path, history_planned=0, market_planned=128, decision_stride=1,
        clock=lambda: now[0],
    )
    writer.sample("initializing")
    writer.sample("preparing")
    writer.sample("market")
    original = (tmp_path / PROGRESS_NAME).read_bytes()
    replace = Path.replace

    def blocked(self: Path, target: Path):
        if self.name == PROGRESS_TEMP_NAME:
            raise PermissionError("injected sharing conflict")
        return replace(self, target)

    monkeypatch.setattr(Path, "replace", blocked)
    now[0] = 2.0
    assert not writer.sample("market", market_completed=1, decisions_completed=1)
    assert (tmp_path / PROGRESS_NAME).read_bytes() == original
    assert not (tmp_path / PROGRESS_TEMP_NAME).exists()
    monkeypatch.setattr(Path, "replace", replace)
    now[0] = 2.2
    assert not writer.sample("market", market_completed=2, decisions_completed=2)
    stop = threading.Event()
    seen: list[int] = []
    errors: list[BaseException] = []

    def reader() -> None:
        try:
            while not stop.is_set():
                seen.append(_read(tmp_path).market_completed)
                time.sleep(0.0005)
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=reader)
    thread.start()
    try:
        for number in range(3, 129):
            now[0] += 1.01
            writer.sample("market", market_completed=number, decisions_completed=number)
    finally:
        stop.set()
        thread.join(timeout=5)
    # Windows replacement can legitimately fail while a reader has the old
    # file open. Important terminal edges here are tested after the reader ends.
    assert writer.sample("finalizing")
    assert writer.sample("report_written")
    assert not thread.is_alive()
    assert not errors and seen
    assert seen == sorted(seen)
    assert _read(tmp_path).market_completed == 128
    assert _read(tmp_path).phase == "report_written"


def test_registry_view_missing_legacy_interrupt_cancel_stale_and_attempt_authority(
    tmp_path: Path,
) -> None:
    with RunRegistry(tmp_path / "registry") as registry:
        run = register_economic(
            registry, request_id="progress", settings=EconomicSettings(
                seed=42, profile="phase4", history_mode="reference",
            ),
        )
        blank = economic_progress(registry, run.run_id)
        assert blank.state is RunState.QUEUED and blank.phase is None and blank.stale
        world = Path(run.workspace) / "world"
        world.mkdir()
        writer = EconomicProgressWriter(
            world, history_planned=0, market_planned=180, decision_stride=1,
        )
        assert writer.sample("initializing")
        # Queued sample (even a file placed in workspace) cannot claim activity.
        assert economic_progress(registry, run.run_id).phase is None
        registry.transition(run.run_id, "start")
        registry.heartbeat(run.run_id, owner_pid=os.getpid())
        writer.sample("preparing")
        writer.sample("market")
        view = economic_progress(registry, run.run_id)
        assert view.state is RunState.RUNNING and view.phase == "market" and not view.stale
        assert view.history_planned == 0 and view.market_planned == view.decisions_planned == 180
        assert "worker_pid" not in view.model_dump()
        assert economic_progress(
            registry, run.run_id, clock=lambda: time.time() + STALE_AFTER_SECONDS + 10,
        ).stale
        registry.heartbeat(run.run_id, owner_pid=os.getpid() + 1)
        assert economic_progress(registry, run.run_id).phase is None
        registry.heartbeat(run.run_id, owner_pid=os.getpid())
        # Typed economic transport deadlines cannot be paused or resumed.
        with pytest.raises(UnknownTransition):
            registry.transition(run.run_id, "pause")
        assert registry.mark_interrupted(run.run_id, failure_code="test-worker-gone")
        interrupted = economic_progress(registry, run.run_id)
        assert interrupted.state is RunState.INTERRUPTED and interrupted.stale
        assert interrupted.market_completed == 0
        registry.transition(run.run_id, "cancel")
        cancelled = economic_progress(registry, run.run_id)
        assert cancelled.state is RunState.CANCELLED and cancelled.stale
        assert cancelled.phase != "report_written" and cancelled.market_completed != 180
        (world / PROGRESS_NAME).unlink()
        assert economic_progress(registry, run.run_id).market_completed is None
        (world / PROGRESS_NAME).write_bytes(b"x" * (MAX_PROGRESS_BYTES + 1))
        assert economic_progress(registry, run.run_id).phase is None
        malformed = writer._snapshot.model_dump()
        malformed["private_secret"] = "never return this"
        (world / PROGRESS_NAME).write_text(json.dumps(malformed))
        assert economic_progress(registry, run.run_id).phase is None


def test_actual_typed_worker_progress_and_private_artifact_scope(tmp_path: Path) -> None:
    with RunRegistry(tmp_path / "registry") as registry:
        with TestClient(control_app(
            registry, token=AUTH["Authorization"][7:],
            supervisor=Supervisor(registry, spec_for=_worker_spec(None)),
        )) as client:
            registered = client.post("/control/runs/economic", headers=AUTH, json={
                "request_id": "actual-progress",
                "settings": {
                    "seed": 42, "profile": "phase4", "history_mode": "continuous-v1",
                    "public_information_http": False, "public_statements_http": False,
                    "entrant": "cash", "max_wall_seconds": 180,
                },
            })
            assert registered.status_code == 201, registered.text
            run_id = registered.json()["run_id"]
            record = registry.get(run_id)
            assert economic_worker_spec(record).environment[PROGRESS_ENV] == "1"
            observed = []
            deadline = time.monotonic() + 190
            while not registry.get(run_id).terminal:
                assert time.monotonic() < deadline
                sample = economic_progress(registry, run_id)
                if sample.sample_seq is not None:
                    observed.append(sample)
                time.sleep(0.05)
            record = registry.get(run_id)
            assert record.state is RunState.COMPLETED
            final = economic_progress(registry, run_id)
            assert final.state is RunState.COMPLETED and final.phase == "report_written"
            assert not final.stale
            assert final.history_completed == final.history_planned == 120
            assert final.market_completed == final.market_planned == 180
            assert final.decisions_completed == final.decisions_planned == 180
            assert observed
            for name in (
                "sample_seq", "history_completed", "market_completed", "decisions_completed",
            ):
                values = [getattr(v, name) for v in observed + [final]]
                assert values == sorted(values)
            world = Path(record.workspace) / "world"
            report = json.loads((world / "report.json").read_text())
            assert report["decision_windows"] == final.decisions_completed
            assert report["recovery_verified"]
            assert "operator_progress" not in report
            artifacts = ArtifactManager(registry)
            manifest = artifacts.collect(run_id)
            assert not any("economic-progress" in entry["path"] for entry in manifest["artifacts"])
            assert artifacts.verify(run_id) == []
            with pytest.raises(ArtifactNotFound):
                artifacts.open_artifact(run_id, f"world/{PROGRESS_NAME}")
            with pytest.raises(ArtifactNotFound):
                artifacts.open_artifact(run_id, f"world/{PROGRESS_TEMP_NAME}")


def _semantic_actions(path: Path) -> list[dict[str, Any]]:
    with closing(_HybridReadStore(path)) as store:
        return [
            {k: row[k] for k in (
                "sequence", "tick", "event_type", "participant_id", "action_id",
                "payload", "accepted", "response", "trades",
            )}
            for row in store.iter_timeline(RUN_ID, include_trades=True)
            if row["event_type"] in ("submit_order", "cancel_order")
        ]


def test_operator_sampling_preserves_real_commit_state_score_and_default(tmp_path: Path) -> None:
    cfg = WorldConfig(42, firms=5, background_traders=5)
    old = tmp_path / "ordinary"
    sampled = tmp_path / "sampled"
    reference = run_economic_trial(cfg, old, cash_baseline, maker_policy="inventory-v1")
    actual = run_economic_trial(
        cfg, sampled, cash_baseline, maker_policy="inventory-v1", operator_progress=True,
    )
    assert not (old / PROGRESS_NAME).exists()
    assert _read(sampled).phase == "report_written"
    assert set(reference) == set(actual)
    for key in (
        "state_fingerprint", "independent_metrics", "terminal_liquidation",
        "public_projection_sha256", "decision_windows", "background_submitted",
        "background_cancelled", "background_fills_on_actions", "checkpoint_skipped",
    ):
        assert reference[key] == actual[key]
    assert _semantic_actions(old / "market.sqlite3") == _semantic_actions(
        sampled / "market.sqlite3"
    )


def test_graceful_failure_retains_last_actual_sample_without_fake_terminal(tmp_path: Path) -> None:
    root = tmp_path / "failed"

    def abort(request):
        if request["round"] == 4:
            raise RuntimeError("entrant failure")
        return cash_baseline(request)

    with pytest.raises(RuntimeError, match="entrant failure"):
        run_economic_trial(WorldConfig(42, firms=5, background_traders=5), root, abort,
                           operator_progress=True)
    snapshot = _read(root)
    assert snapshot.phase == "failed"
    assert snapshot.market_completed == snapshot.decisions_completed == 3
    assert not (root / "report.json").exists()


def test_actual_http_worker_cancel_keeps_stale_noncompleted_sample(tmp_path: Path) -> None:
    with RunRegistry(tmp_path / "registry") as registry:
        with TestClient(control_app(
            registry, token=AUTH["Authorization"][7:],
            supervisor=Supervisor(registry, spec_for=_worker_spec(None)),
        )) as client:
            registered = client.post("/control/runs/economic", headers=AUTH, json={
                "request_id": "progress-cancel",
                "settings": {
                    "seed": 42, "profile": "phase4", "history_mode": "reference",
                    "public_information_http": False, "public_statements_http": False,
                    "entrant": "http", "max_wall_seconds": 120,
                    "http_ready_timeout_seconds": 60.0,
                },
            })
            assert registered.status_code == 201, registered.text
            run_id = registered.json()["run_id"]
            deadline = time.monotonic() + 30
            while True:
                view = economic_progress(registry, run_id)
                assert not registry.get(run_id).terminal and time.monotonic() < deadline
                if view.phase == "waiting_for_entrant":
                    break
                time.sleep(0.05)
            world = Path(registry.get(run_id).workspace) / "world"
            assert view.market_completed == view.decisions_completed == 0
            snapshot = json.loads((world / PROGRESS_NAME).read_text())
            assert set(snapshot) == set(EconomicProgressSnapshot.model_fields)
            cancelled = client.post(
                f"/control/runs/{run_id}/actions", headers=AUTH, json={"action": "cancel"},
            )
            assert cancelled.status_code == 200, cancelled.text
            result = economic_progress(registry, run_id)
            assert result.state is RunState.CANCELLED and result.stale
            assert result.phase != "report_written"
            assert result.market_completed in (None, 0)
            assert not (world / "report.json").exists()
