"""Authenticated bounded latest-market reads without scanning live DB history."""
from __future__ import annotations

import json
import time
from hashlib import sha256
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marketworld.control.api import control_app
from marketworld.control.artifacts import ArtifactManager
from marketworld.control.cli import _worker_spec
from marketworld.control.economic_series import economic_series
from marketworld.control.registry import RunRegistry, RunState
from marketworld.control.worker import Supervisor

TOKEN = "intraday-operator-credential"
AUTH = {"Authorization": "Bearer " + TOKEN}


def _row(window: int, quote_count: int = 12) -> dict:
    return {
        "market_window": window, "logical_tick": window + 120,
        "market_revision": window * 7,
        "quotes": [{
            "instrument_id": f"F{i+1:02}", "name": f"F{i+1:02}",
            "revision": window * 7, "best_bid": [99, 3], "best_ask": [101, 5],
            "last_price_ticks": 100, "open_price_ticks": 100,
            "high_price_ticks": 100, "low_price_ticks": 100,
            "cumulative_volume": window * 4, "cumulative_turnover_minor": window * 400,
            "last_trade_tick": window + 120, "trading_halted": False, "halt_reason": None,
        } for i in range(quote_count)],
    }


def _encode(row: dict) -> bytes:
    return json.dumps(row, separators=(",", ":"), sort_keys=True).encode() + b"\n"


def _register(client: TestClient, request_id: str, mode: str = "paced-intraday") -> str:
    created = client.post("/control/runs/economic", headers=AUTH, json={
        "request_id": request_id, "settings": {
            "seed": 42, "profile": "phase4", "timing_mode": mode,
        },
    })
    assert created.status_code == 201, created.text
    return created.json()["run_id"]


def test_latest_live_tape_is_authenticated_bounded_and_partial_safe(tmp_path: Path):
    with RunRegistry(tmp_path / "registry") as registry:
        with TestClient(control_app(registry, token=TOKEN)) as client:
            run = _register(client, "intraday")
            route = f"/control/runs/{run}/economic-market"
            assert client.get(route).status_code == 401
            empty = client.get(route, headers=AUTH)
            assert empty.status_code == 200 and empty.json()["snapshot"] is None
            assert empty.headers["cache-control"] == "no-store"
            registry.transition(run, "start")
            world = Path(registry.get(run).workspace) / "world"
            world.mkdir()
            tape = world / "public-market-tape.jsonl"
            # Earlier malformed bytes are not scanned if a later complete cohort exists.
            # This is deliberately a diagnostic live read, not tape/ledger certification.
            tape.write_bytes((_encode(_row(1)) * 150) + _encode(_row(2)) + b'{"partial":')
            last = client.get(route, headers=AUTH)
            assert last.status_code == 200, last.text
            result = last.json()
            assert result["run_state"] == "running"
            assert result["latest_window"] == 2 and result["snapshot"] == _row(2)
            assert not result["verified_completed_artifact"]
            assert client.get(route + "?after_window=2", headers=AUTH).json()["snapshot"] is None
            assert client.get(route + "?after_window=721", headers=AUTH).status_code == 422
            tape.write_bytes(_encode(_row(3)))
            assert client.get(route, headers=AUTH).json()["latest_window"] == 3
            malformed = _row(4)
            malformed["quotes"][0]["participant_token"] = "do-not-leak"
            tape.write_bytes(_encode(malformed))
            response = client.get(route, headers=AUTH)
            assert response.status_code == 400 and "do-not-leak" not in response.text
            tape.write_bytes(_encode(_row(3)))
            registry.transition(run, "fail")
            partial = client.get(route, headers=AUTH).json()
            assert partial["run_state"] == "failed" and not partial["verified_completed_artifact"]
            other = _register(client, "other")
            assert client.get(f"/control/runs/{other}/economic-market", headers=AUTH).json()[
                "latest_window"
            ] == 0
            six = _register(client, "legacy", "fast-forward")
            legacy = client.get(f"/control/runs/{six}/economic-market", headers=AUTH)
            assert legacy.status_code == 400


def test_completed_tape_requires_artifact_hash_and_final_cohort(tmp_path: Path):
    with RunRegistry(tmp_path / "registry") as registry:
        with TestClient(control_app(registry, token=TOKEN)) as client:
            run = _register(client, "complete")
            route = f"/control/runs/{run}/economic-market"
            registry.transition(run, "start")
            world = Path(registry.get(run).workspace) / "world"
            world.mkdir()
            tape = world / "public-market-tape.jsonl"
            tape.write_bytes(_encode(_row(720)))
            registry.transition(run, "complete")
            ArtifactManager(registry).collect(run)
            # Resolving/collecting an artifact alone cannot certify its content.
            assert client.get(route, headers=AUTH).status_code == 400
            report = world / "report.json"
            def commit_report() -> None:
                report.write_text(json.dumps({
                    "status": "completed", "recovery_verified": True, "market_windows": 720,
                    "decision_windows": 180,
                    "market_quote_tape_sha256": sha256(tape.read_bytes()).hexdigest(),
                }), encoding="utf-8")
            commit_report()
            assert client.get(route, headers=AUTH).json()["verified_completed_artifact"]
            mutated = _row(720)
            mutated["quotes"][0]["best_bid"] = [98, 3]
            tape.write_bytes(_encode(mutated))
            ArtifactManager(registry).collect(run)
            assert client.get(route, headers=AUTH).status_code == 400
            tape.write_bytes(_encode(_row(719)))
            commit_report()
            # Even a rewritten digest and manifest cannot pass a missing final cohort.
            ArtifactManager(registry).collect(run)
            assert client.get(route, headers=AUTH).status_code == 400

@pytest.mark.integration
def test_real_worker_live_market_poll_and_cancel(tmp_path: Path):
    """Actual cadence, operator read path and process cancellation (not a scored run)."""
    with RunRegistry(tmp_path / "registry") as registry:
        supervisor = Supervisor(registry, spec_for=_worker_spec(None))
        with TestClient(control_app(registry, token=TOKEN, supervisor=supervisor)) as client:
            run = _register(client, "live-actual")
            route = f"/control/runs/{run}/economic-market"
            deadline = time.monotonic() + 110
            observed = []
            last = 0
            try:
                while len(observed) < 3:
                    if time.monotonic() > deadline or registry.get(run).terminal:
                        record = registry.get(run)
                        failure_path = Path(record.workspace) / "world/failure.json"
                        failure: dict = {}
                        if failure_path.is_file() and not failure_path.is_symlink():
                            try:
                                raw = json.loads(failure_path.read_text(encoding="utf-8"))
                                if isinstance(raw, dict):
                                    failure = {key: raw[key] for key in (
                                        "completed_windows", "wall_seconds",
                                    ) if type(raw.get(key)) in (int, float)}
                                    error = raw.get("error_type")
                                    if error in (
                                        "TrialBudgetExceeded", "DecisionTimeout", "RuntimeError",
                                        "ValueError", "OSError", "OperationalError",
                                        "FileNotFoundError", "PermissionError", "TimeoutError",
                                    ):
                                        failure["error_type"] = error
                            except (OSError, ValueError):
                                failure = {"diagnostic": "failure_report_unreadable"}
                        pytest.fail(
                            "actual intraday worker did not publish three quote cohorts: "
                            f"state={record.state.value}, code={record.failure_code}, "
                            f"observed={len(observed)}, last={last}, "
                            f"deadline_elapsed={time.monotonic() > deadline}, metrics={failure}"
                        )
                    response = client.get(route + f"?after_window={last}", headers=AUTH)
                    assert response.status_code == 200, response.text
                    data = response.json()
                    if data["snapshot"] is not None:
                        snapshot = data["snapshot"]
                        assert snapshot["market_window"] == last + 1
                        assert snapshot["logical_tick"] == 120 + snapshot["market_window"]
                        assert len(snapshot["quotes"]) == 12
                        observed.append((time.monotonic(), snapshot))
                        last = snapshot["market_window"]
                    time.sleep(0.1)
                assert observed[2][0] - observed[0][0] > 9
                assert observed[2][1]["market_revision"] > observed[0][1]["market_revision"]
                series = economic_series(registry, run, "F01", "intraday-quotes", limit=2)
                assert [point.market_window for point in series.quotes] == [1, 2]
                assert series.quotes[0].quote.model_dump() == observed[0][1]["quotes"][0]
                assert series.has_more and series.next_cursor == 2
                next_page = economic_series(registry, run, "F01", "intraday-quotes", after=2)
                assert next_page.quotes[0].market_window == 3
                assert next_page.verification == "unverified"
                bars = economic_series(registry, run, "F01", "prehistory-traded")
                assert bars.available_points == 120 and len(bars.bars) == 120
                assert any(bar.trade_count > 0 for bar in bars.bars)
            finally:
                if not registry.get(run).terminal:
                    client.post(f"/control/runs/{run}/actions", headers=AUTH,
                                json={"action": "cancel"})
            assert registry.get(run).state is RunState.CANCELLED
            final = client.get(route, headers=AUTH).json()
            assert final["run_state"] == "cancelled"
            assert not final["verified_completed_artifact"]
            assert not (Path(registry.get(run).workspace) / "world/report.json").exists()


def test_resource_scan_tolerates_vanished_child_not_missing_root(tmp_path: Path, monkeypatch):
    import os

    from marketworld.control.resources import workspace_size

    sub = tmp_path / "temporary"
    sub.mkdir()
    (tmp_path / "retained").write_bytes(b"1234")
    original = os.scandir

    def scandir(path):
        if Path(path) == sub:
            sub.rmdir()
        return original(path)

    monkeypatch.setattr(os, "scandir", scandir)
    assert workspace_size(tmp_path) == 4
    with pytest.raises(FileNotFoundError):
        workspace_size(tmp_path / "missing-root")
