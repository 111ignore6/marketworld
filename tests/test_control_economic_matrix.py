"""Bounded typed registration and actual independent economic matrix replay."""
from __future__ import annotations

import json
import math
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


def test_matrix_openapi_declares_independent_result_types(tmp_path: Path):
    with RunRegistry(tmp_path / "registry") as registry:
        schema = control_app(registry, token=AUTH["Authorization"][7:]).openapi()
    endpoint = schema["paths"]["/control/runs/economic-matrix/evaluate"]["post"]
    response = endpoint["responses"]["200"]["content"]["application/json"]["schema"]
    assert response == {"$ref": "#/components/schemas/EconomicMatrixEvaluation"}
    properties = schema["components"]["schemas"]["MatrixDimensions"]["properties"]
    assert {
        "economic_return", "risk", "liquidity", "operational_reliability",
        "cross_scenario_robustness",
    } <= set(properties)
    snapshot = Path(__file__).resolve().parents[1] / "docs" / "control-openapi-v1.json"
    assert schema == json.loads(snapshot.read_text(encoding="utf-8"))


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
                    progress = client.get(
                        f"/control/runs/{run}/economic-matrix-status", headers=AUTH,
                    )
                    counts = (
                        progress.json().get("worker_reported_counts", {})
                        if progress.status_code == 200 else {}
                    )
                    client.post(f"/control/runs/{run}/actions", headers=AUTH,
                                json={"action": "cancel"})
                    record = registry.get(run)
                    slots = Path(record.workspace) / "economic-matrix"
                    sanitized = {}
                    for strategy in ("cash", "equal-weight"):
                        slot = slots / f"normal-pair-01-{strategy}"
                        try:
                            sanitized[strategy] = {
                                "world": _safe_world_evidence(slot / "world"),
                                "dispatch": _safe_dispatch_summary(slot),
                            }
                        except OSError:
                            sanitized[strategy] = {"diagnostic": "concurrent file unavailable"}
                    pytest.fail(json.dumps({
                        "error": "actual matrix group did not finish within 180 seconds",
                        "reported_counts": counts, "control_state": record.state.value,
                        "failure_code": record.failure_code, "evidence": sanitized,
                    }))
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


# Numeric-only evidence: never print worker logs, paths, tokens, seeds,
# untrusted exception text or full private manifests.
_STAGE_NAMES = (
    "world_and_genesis", "traded_prehistory", "continuous_traded_prehistory",
    "matching_and_decisions", "seal_and_independent_replay",
    "checkpoint_prefix_restore", "state_replay", "hash_verification",
    "sqlite_commit_sync", "sqlite_transaction_body", "sqlite_write",
    "terminal_incremental_vacuum", "compression.zstd-9",
)
_STAGE_FIELDS = (
    "calls", "wall_seconds", "cpu_seconds", "sampled_peak_rss_bytes",
    "sampled_peak_workspace_bytes", "sampled_peak_sqlite_sidecar_bytes",
    "resource_samples", "input_bytes", "output_bytes",
)
_TIMING_FIELDS = (
    "process_spawn_seconds", "preformal_setup_seconds", "formal_window_seconds",
    "elapsed_since_formal_start_including_failure_cleanup",
    "terminal_finalize_seconds", "seal_and_independent_replay_seconds",
    "completed_decision_wall_seconds", "decision_budget_seconds",
)
_ERROR_TYPES = (
    "TrialBudgetExceeded", "DecisionTimeout", "RuntimeError", "ValueError",
    "OSError", "FileNotFoundError", "PermissionError", "OperationalError",
    "IntegrityError", "TimeoutError", "BrokenPipeError", "ProtocolError",
)


def _numeric_fields(value: object, names: tuple[str, ...]) -> dict:
    if not isinstance(value, dict):
        return {}
    return {
        name: value[name] for name in names if name in value
        and type(value[name]) in (int, float) and math.isfinite(value[name])
        and value[name] >= 0
    }


def _safe_world_evidence(world: Path) -> dict:
    evidence = {}
    for name in ("failure.json", "report.json", "market-manifest.json", "world-config.json"):
        path = world / name
        if not path.is_file() or path.is_symlink():
            continue
        with path.open("rb") as stream:
            raw = stream.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            evidence[name] = {"too_large": True}
            continue
        item = {"sha256": sha256(raw).hexdigest(), "bytes": len(raw)}
        evidence[name] = item
        if name not in ("failure.json", "report.json"):
            continue
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            item["invalid_json"] = True
            continue
        if not isinstance(data, dict):
            item["invalid_json"] = True
            continue
        item.update(_numeric_fields(data, (
            "completed_windows", "wall_seconds", "decision_windows", "database_bytes",
            "window_p95_ms", "window_p99_ms",
        )))
        if name == "failure.json":
            item["error_type"] = (
                data["error_type"] if data.get("error_type") in _ERROR_TYPES else "other"
            )
        item["totals"] = _numeric_fields(data.get("totals", data), (
            "background_submitted", "background_cancelled", "background_fills",
            "entrant_actions", "entrant_accepted", "entrant_fills",
        ))
        timing_failure = data.get("timing_failure")
        if isinstance(timing_failure, dict):
            item["timing_failure"] = _numeric_fields(timing_failure, (
                "window", "decision_budget_seconds", "observed_seconds_including_timeout_cleanup",
            ))
            if timing_failure.get("stage") == "external_decision_timeout":
                item["timing_failure"]["stage"] = "external_decision_timeout"
        timing = data.get("timing")
        item["timing"] = _numeric_fields(timing, _TIMING_FIELDS)
        budget = data.get("budget_exceeded")
        if isinstance(budget, dict):
            item["budget_exceeded"] = _numeric_fields(budget, ("observed", "limit"))
            resource = budget.get("resource")
            if resource in ("wall_seconds", "rss_bytes", "workspace_bytes"):
                item["budget_exceeded"]["resource"] = resource
        stages = data.get("resource_samples")
        if isinstance(stages, dict):
            item["stages"] = {
                stage: _numeric_fields(stages[stage], _STAGE_FIELDS)
                for stage in _STAGE_NAMES if stage in stages
            }
        item["phase"] = (
            "completed" if name == "report.json" else
            "seal_or_post_formal" if "seal_and_independent_replay" in item.get("stages", {}) else
            "formal_or_continuous_history"
            if "matching_and_decisions" in item.get("stages", {}) else
            "genesis_or_preformal"
        )
    return evidence


def _safe_dispatch_summary(slot: Path) -> dict:
    # Distinguish a trial failure from a completed trial whose retained evidence
    # was rejected by the dispatcher's independent aggregate.
    summary = {}
    for path in (slot / "receipt.json", slot.parent / "public-aggregate.json"):
        if not path.is_file() or path.is_symlink():
            continue
        with path.open("rb") as stream:
            raw = stream.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            continue
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            continue
        if not isinstance(data, dict):
            continue
        item = {"sha256": sha256(raw).hexdigest()}
        status = data.get("status")
        if status in ("failed", "scored", "unscored"):
            item["status"] = status
        item["claimed_counts"] = _numeric_fields(data.get("claimed_counts"), (
            "failed", "scored", "unscored", "missing", "invalid_evidence",
        ))
        summary[path.name] = item
    return summary


def _run_standard_group(client, registry, path, data, strategy):
    endpoint = "/control/runs/economic-matrix"
    started = time.monotonic()
    created = client.post(endpoint, headers=AUTH, json=_payload(path, data, strategy, [strategy]))
    assert created.status_code == 201
    run = created.json()["run_id"]
    deadline = started + 300
    try:
        while not registry.get(run).terminal:
            if time.monotonic() > deadline:
                pytest.fail("single native group timeout")
            time.sleep(.2)
        record = registry.get(run)
        assert record.state is RunState.COMPLETED, record.failure_code
        progress = client.get(f"/control/runs/{run}/economic-matrix-status", headers=AUTH).json()
        assert progress["worker_reported_counts"] == {"reported_scored": 1}
    finally:
        if not registry.get(run).terminal:
            client.post(f"/control/runs/{run}/actions", headers=AUTH, json={"action": "cancel"})
        record = registry.get(run)
        world = Path(record.workspace) / "economic-matrix" / f"normal-pair-01-{strategy}" / "world"
        resources = registry.latest_resources(run)
        print(json.dumps({
            "strategy": strategy, "group_wall_seconds": time.monotonic() - started,
            "control_state": record.state.value, "failure_code": record.failure_code,
            "plan_sha256": data["plan_sha256"],
            "entrant_sha256": data["trials"][0]["entrant_sha256"],
            "max_wall_seconds": data["trial_settings"]["max_wall_seconds"],
            "world_path_characters": len(str(world)),
            "supervisor_resources": _numeric_fields(resources[1], (
                "peak_rss_bytes", "cpu_seconds", "samples", "peak_workspace_bytes",
            )) if resources else {},
            "world_evidence": _safe_world_evidence(world),
            "dispatch_evidence": _safe_dispatch_summary(world.parent),
        }), flush=True)
    return run


def _assert_group_evaluation(client, plan, runs, expected):
    plan.unlink()
    verified = client.post("/control/runs/economic-matrix/evaluate", headers=AUTH,
                           json={"run_ids": runs})
    assert verified.status_code == 200, verified.text
    result = verified.json()
    assert result["claimed_trials"] == expected and result["counts"]["scored"] == expected
    assert result["counts"]["missing"] == 35 - expected and not result["matrix_complete"]
    print(json.dumps({"planned_trials": result["planned_trials"], "counts": result["counts"]}))


@pytest.mark.integration
@pytest.mark.skipif(
    os.environ.get("MW_MATRIX_CONTROL_NATIVE_STANDARD") != "1",
    reason="explicit original-scale independent group acceptance",
)
def test_original_standard_two_disjoint_control_groups(tmp_path_factory):
    """Keep the original combined acceptance, including both arms and joint replay."""
    tmp_path = tmp_path_factory.mktemp("mc")
    plan, data = _plan(tmp_path, standard=True)
    with RunRegistry(tmp_path / "r") as registry:
        supervisor = Supervisor(registry, spec_for=_worker_spec(None), max_parallel=1)
        with TestClient(control_app(registry, token=AUTH["Authorization"][7:],
                                    supervisor=supervisor)) as client:
            runs = [_run_standard_group(client, registry, plan, data, strategy)
                    for strategy in ("cash", "equal-weight")]
            _assert_group_evaluation(client, plan, runs, 2)


@pytest.mark.integration
@pytest.mark.parametrize("strategy", ("cash", "equal-weight"))
def test_original_standard_isolated_control_group(tmp_path_factory, strategy):
    """One arm per fresh native job; still require actual independent replay."""
    if os.environ.get("MW_MATRIX_CONTROL_ISOLATED_STRATEGY") != strategy:
        pytest.skip("explicit isolated original-scale acceptance arm")
    tmp_path = tmp_path_factory.mktemp("mc")
    plan, data = _plan(tmp_path, standard=True)
    with RunRegistry(tmp_path / "r") as registry:
        supervisor = Supervisor(registry, spec_for=_worker_spec(None), max_parallel=1)
        with TestClient(control_app(registry, token=AUTH["Authorization"][7:],
                                    supervisor=supervisor)) as client:
            run = _run_standard_group(client, registry, plan, data, strategy)
            _assert_group_evaluation(client, plan, [run], 1)


def test_safe_world_evidence_does_not_copy_private_text(tmp_path):
    sensitive = "private-token-123"
    (tmp_path / "failure.json").write_text(json.dumps({
        "error_type": sensitive, "wall_seconds": 181, "completed_windows": 55,
        "message": sensitive, "budget_exceeded": {"resource": "wall_seconds", "observed": 181,
        "limit": 180, "secret": sensitive},
        "timing": {"process_spawn_seconds": .1, "transport": sensitive},
        "resource_samples": {
            sensitive: {"wall_seconds": 5},
            "matching_and_decisions": {"wall_seconds": 180, "cpu_seconds": 10, "secret": sensitive},
        },
    }), encoding="utf-8")
    result = _safe_world_evidence(tmp_path)
    failure = result["failure.json"]
    assert sensitive not in json.dumps(result)
    assert failure["error_type"] == "other"
    assert failure["phase"] == "formal_or_continuous_history"
    assert failure["budget_exceeded"] == {"resource": "wall_seconds", "observed": 181, "limit": 180}
    assert failure["stages"]["matching_and_decisions"] == {"wall_seconds": 180, "cpu_seconds": 10}
    slot = tmp_path / "slot"
    slot.mkdir()
    (slot / "receipt.json").write_text(json.dumps({"status": "failed", "secret": sensitive}))
    (tmp_path / "public-aggregate.json").write_text(json.dumps({
        "claimed_counts": {"failed": 1, "other": sensitive}, "secret": sensitive,
    }))
    summary = _safe_dispatch_summary(slot)
    assert sensitive not in json.dumps(summary)
    assert summary["receipt.json"]["status"] == "failed"
    assert summary["public-aggregate.json"]["claimed_counts"] == {"failed": 1}
