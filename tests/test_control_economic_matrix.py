"""Bounded typed registration and actual independent economic matrix replay."""
from __future__ import annotations

import json
import os
import time
from hashlib import sha256
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marketworld.control.api import control_app
from marketworld.control.cli import _worker_spec
from marketworld.control.economic_matrix import PLAN_SNAPSHOT
from marketworld.control.registry import RunRegistry, RunState
from marketworld.control.worker import Supervisor
from marketworld.scenarios.baseline_matrix import plan_baseline_matrix

AUTH = {"Authorization": "Bearer economic-matrix-operator-test"}


def _plan(tmp_path: Path, *, standard: bool = False) -> tuple[Path, dict]:
    script = Path(__file__).resolve().parents[1] / "examples/entrants/economic_baseline.py"
    data = plan_baseline_matrix(
        [42], policy_seed_root=123, entrant_script=script,
        firms=20 if standard else 5, background_traders=100 if standard else 5,
        maker_policy="inventory-v1", liquidity_profile="notional-v1", history_mode="continuous-v1",
    )
    data["trial_settings"]["max_wall_seconds"] = 180
    data["trial_settings"]["range_codec"] = "zstd-9"
    data["trial_settings"]["background_group_traders"] = 64
    committed = {k: v for k, v in data.items() if k != "plan_sha256"}
    data["plan_sha256"] = sha256(json.dumps(
        committed, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()
    path = tmp_path / "operator-plan.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path, data


def _payload(path: Path, data: dict, key: str, strategies: list[str]) -> dict:
    return {
        "request_id": key, "plan_path": str(path),
        "expected_plan_sha256": data["plan_sha256"], "pair_ids": ["normal-pair-01"],
        "strategies": strategies,
    }


def test_matrix_registration_auth_bounds_and_terminal_overlap(tmp_path: Path):
    plan, data = _plan(tmp_path)
    with RunRegistry(tmp_path / "registry") as registry:
        with TestClient(control_app(registry, token=AUTH["Authorization"][7:])) as client:
            endpoint = "/control/runs/economic-matrix"
            payload = _payload(plan, data, "matrix", ["cash", "equal-weight"])
            assert client.post(endpoint, json=payload).status_code == 401
            bad = dict(payload, expected_plan_sha256="0" * 64)
            assert client.post(endpoint, headers=AUTH, json=bad).status_code == 400
            excess = dict(
                payload,
                pair_ids=["normal-pair-01", "speculation-pair-01", "supply_crisis-pair-01"],
                strategies=data["strategies"],
            )
            assert client.post(endpoint, headers=AUTH, json=excess).status_code == 400
            response = client.post(endpoint, headers=AUTH, json=payload)
            assert response.status_code == 201, response.text
            run = response.json()["run_id"]
            assert client.post(endpoint, headers=AUTH, json=payload).status_code == 200
            progress = client.get(
                f"/control/runs/{run}/economic-matrix-status", headers=AUTH,
            ).json()
            assert progress["worker_reported_counts"] == {"pending": 2}
            assert progress["planned_trials"] == 35 and progress["selected_trials"] == 2
            assert "seed" not in json.dumps(progress)
            assert client.post(endpoint + "/evaluate", headers=AUTH,
                               json={"run_ids": [run]}).status_code == 400
            registry.transition(run, "start")
            assert client.post(f"/control/runs/{run}/actions", headers=AUTH,
                               json={"action": "pause"}).status_code == 409
            registry.transition(run, "cancel")
            partial = client.post(endpoint + "/evaluate", headers=AUTH,
                                  json={"run_ids": [run]}).json()
            assert partial["counts"]["missing"] == 35
            assert partial["registered_selected_trials"] == 2
            assert partial["unadmitted_group_ids"] == [run]
            second = client.post(endpoint, headers=AUTH,
                                 json=_payload(plan, data, "overlap", ["cash"])).json()["run_id"]
            registry.transition(second, "cancel")
            assert client.post(endpoint + "/evaluate", headers=AUTH,
                               json={"run_ids": [run, second]}).status_code == 400


@pytest.mark.integration
def test_real_worker_committed_groups_independently_aggregate(tmp_path: Path):
    plan, data = _plan(tmp_path)
    with RunRegistry(tmp_path / "registry") as registry:
        supervisor = Supervisor(registry, spec_for=_worker_spec(None))
        with TestClient(control_app(registry, token=AUTH["Authorization"][7:],
                                    supervisor=supervisor)) as client:
            endpoint = "/control/runs/economic-matrix"
            created = client.post(endpoint, headers=AUTH,
                                  json=_payload(plan, data, "actual", ["cash", "equal-weight"]))
            assert created.status_code == 201, created.text
            run = created.json()["run_id"]
            deadline = time.monotonic() + 180
            while not registry.get(run).terminal:
                if time.monotonic() > deadline:
                    pytest.fail("actual matrix group did not finish")
                time.sleep(.1)
            record = registry.get(run)
            assert record.state is RunState.COMPLETED, record.failure_code
            assert (Path(record.workspace) / PLAN_SNAPSHOT).is_file()
            # Archive survives disappearance of original private plan.
            plan.unlink()
            progress = client.get(
                f"/control/runs/{run}/economic-matrix-status", headers=AUTH,
            ).json()
            assert progress["worker_reported_counts"] == {"reported_scored": 2}
            result = client.post(endpoint + "/evaluate", headers=AUTH, json={"run_ids": [run]})
            assert result.status_code == 200, result.text
            result = result.json()
            assert result["claimed_trials"] == 2
            assert result["counts"] == {
                "scored": 2, "unscored": 0, "failed": 0, "missing": 33, "invalid_evidence": 0,
            }
            assert not result["matrix_complete"]
            assert result["registered_selected_trials"] == 2
            assert len(result["trials"]) == 35
            # Changing a receipt never turns it into a verified successful score.
            receipt = (Path(record.workspace) / "economic-matrix" /
                       "normal-pair-01-cash" / "receipt.json")
            data = json.loads(receipt.read_text())
            data["database_sha256"] = "0" * 64
            receipt.write_text(json.dumps(data), encoding="utf-8")
            changed = client.post(endpoint + "/evaluate", headers=AUTH,
                                  json={"run_ids": [run]}).json()
            assert changed["counts"]["invalid_evidence"] == 1
            assert changed["counts"]["scored"] == 1


@pytest.mark.integration
@pytest.mark.skipif(
    os.environ.get("MW_MATRIX_CONTROL_NATIVE_STANDARD") != "1",
    reason="explicit original-scale independent group acceptance",
)
def test_original_standard_two_disjoint_control_groups(tmp_path: Path):
    """Distinct from the prior failed two-arm group/300s test; each group ≤300s."""
    plan, data = _plan(tmp_path, standard=True)
    with RunRegistry(tmp_path / "registry") as registry:
        supervisor = Supervisor(registry, spec_for=_worker_spec(None), max_parallel=1)
        with TestClient(control_app(registry, token=AUTH["Authorization"][7:],
                                    supervisor=supervisor)) as client:
            endpoint = "/control/runs/economic-matrix"
            runs = []
            for strategy in ("cash", "equal-weight"):
                started = time.monotonic()
                created = client.post(
                    endpoint, headers=AUTH, json=_payload(plan, data, strategy, [strategy]),
                )
                assert created.status_code == 201, created.text
                run = created.json()["run_id"]
                runs.append(run)
                deadline = started + 300
                try:
                    while not registry.get(run).terminal:
                        if time.monotonic() > deadline:
                            progress = client.get(
                                f"/control/runs/{run}/economic-matrix-status", headers=AUTH,
                            ).json()
                            pytest.fail(f"single native group timeout: {progress}")
                        time.sleep(.2)
                    record = registry.get(run)
                    assert record.state is RunState.COMPLETED, record.failure_code
                    progress = client.get(
                        f"/control/runs/{run}/economic-matrix-status", headers=AUTH,
                    ).json()
                    assert progress["worker_reported_counts"] == {"reported_scored": 1}
                finally:
                    if not registry.get(run).terminal:
                        client.post(f"/control/runs/{run}/actions", headers=AUTH,
                                    json={"action": "cancel"})
                print(json.dumps({"strategy": strategy,
                                  "group_wall_seconds": time.monotonic() - started}))
            plan.unlink()
            verified = client.post(
                endpoint + "/evaluate", headers=AUTH, json={"run_ids": runs},
            )
            assert verified.status_code == 200, verified.text
            result = verified.json()
            assert result["claimed_trials"] == 2 and result["counts"]["scored"] == 2
            assert result["counts"]["missing"] == 33 and not result["matrix_complete"]
            print(json.dumps({"planned_trials": result["planned_trials"],
                              "counts": result["counts"]}))
