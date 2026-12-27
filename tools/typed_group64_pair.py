"""Actual typed economic control pair: historical 16 vs versioned default 64.

Both 12/50 continuous arms keep the same 180s trial and 190s polling guard.
Two fresh registries, same runner, reference first, both independently
attempted. Failure remains unscored; only paired completed evidence can
support parity. No database, token, raw logs or private rows are published.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import signal
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from marketworld.control.api import control_app
from marketworld.control.cli import _worker_spec
from marketworld.control.registry import RunRegistry, RunState
from marketworld.control.worker import Supervisor
from marketworld.storage.hybrid_recovery import _HybridReadStore

AUTH = {"Authorization": "Bearer typed-group-pair-local-operator"}
TRIAL_GUARD = 180
POLL_GUARD = 190
ARM_GUARD = 310  # separate bounded typed independent evaluation and evidence proof


def _sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _bounded_json(path: Path) -> dict[str, Any]:
    with path.open("rb") as stream:
        raw = stream.read(8 * 1024**2 + 1)
    if len(raw) > 8 * 1024**2:
        raise ValueError("operator evidence exceeds bound")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("invalid operator evidence")
    return value


def _numbers(value: Any, keys: tuple[str, ...]) -> dict:
    if not isinstance(value, dict):
        return {}
    return {
        key: value[key] for key in keys if key in value and type(value[key]) in (float, int)
        and math.isfinite(value[key]) and value[key] >= 0
    }


def _stage_summary(report: dict[str, Any]) -> dict:
    stages = report.get("resource_samples", {})
    if not isinstance(stages, dict):
        return {}
    return {
        name: _numbers(stages[name], (
            "calls", "wall_seconds", "cpu_seconds", "sampled_peak_rss_bytes",
            "sampled_peak_workspace_bytes", "resource_samples",
        )) for name in (
            "continuous_traded_prehistory", "matching_and_decisions",
            "sqlite_commit_sync", "sqlite_transaction_body", "sqlite_write",
            "seal_and_independent_replay",
        ) if name in stages
    }


def _failure_summary(world: Path) -> dict:
    path = world / "failure.json"
    if not path.is_file():
        return {"failure_report_present": False}
    try:
        data = _bounded_json(path)
    except (OSError, ValueError):
        return {"failure_report_present": True, "failure_report_readable": False}
    result: dict[str, Any] = {
        "failure_report_present": True,
        **_numbers(data, ("elapsed_seconds", "wall_seconds", "completed_windows")),
        "resource_stages": _stage_summary(data),
    }
    kind = data.get("error_type")
    result["error_type"] = kind if kind in (
        "TrialBudgetExceeded", "DecisionTimeout", "RuntimeError", "ValueError", "StorageError",
        "OperationalError", "PermissionError", "OSError",
    ) else "other"
    budget = data.get("budget_exceeded")
    if isinstance(budget, dict):
        result["budget_exceeded"] = _numbers(budget, ("observed", "limit"))
        if budget.get("resource") in ("wall_seconds", "rss_bytes", "workspace_bytes"):
            result["budget_exceeded"]["resource"] = budget["resource"]
    return result


def _proof(world: Path, result: dict, group: int) -> dict:
    report = _bounded_json(world / "report.json")
    db = world / "market.sqlite3"
    before, report_before = _sha(db), _sha(world / "report.json")
    history = report["traded_prehistory"]
    if (
        report["status"] != "completed" or report["recovery_verified"] is not True
        or report["background_group_traders"] != group
        or report["decision_windows"] != 180 or report["formal_tick_offset"] != 120
        or report["companies"] != 12 or report["background_traders"] != 50
        or report["history_mode"] != "continuous-v1" or history["history_days"] != 120
        or report["observed_resource_budget"]["wall_seconds"] != TRIAL_GUARD
        or report["wall_seconds"] > TRIAL_GUARD or report["checkpoint_skipped"] is not False
        or result["state_fingerprint"] != report["state_fingerprint"]
        or result["database_sha256"] != before or result["report_sha256"] != report_before
        or result["independent_metrics"]["observation_count"] != 182
        or result["independent_metrics"]["total_return"] != 0
        or report["public_information_http"]["published_financial_statements"] != 12 * 148
    ):
        raise RuntimeError("typed proof prerequisites differ")
    actions = fills = 0
    action_sha = hashlib.sha256()
    checkpoints = []
    with closing(_HybridReadStore(db)) as store:
        for row in store.iter_timeline("economic-trial", include_trades=True):
            if row["event_type"] in ("submit_order", "cancel_order"):
                selected = {key: row[key] for key in (
                    "sequence", "tick", "event_type", "participant_id", "action_id",
                    "request_hash", "payload", "accepted", "response", "trades",
                )}
                action_sha.update(json.dumps(
                    selected, sort_keys=True, separators=(",", ":"),
                ).encode("utf-8"))
                actions += 1
                fills += len(selected["trades"])
            elif row["event_type"] == "checkpoint_created":
                checkpoints.append([
                    row["sequence"], row["tick"], row["payload"]["compression"],
                ])
    if (
        not checkpoints or actions != report["storage_profile"]["durable_submit_cancel_actions"]
        or actions != history["actions"] + report["background_submitted"]
        + report["background_cancelled"] + report["entrant_actions"]
        or fills != history["trade_count"] + report["background_fills_on_actions"]
        + report["entrant_fills_on_actions"]
        or _sha(db) != before or _sha(world / "report.json") != report_before
    ):
        raise RuntimeError("typed recovered action/count evidence differs")
    return {
        "status": "independently_verified", "group": group,
        "matching_durability_guard": {"synchronous": "FULL", "journal_mode": "delete"},
        "wall_seconds": report["wall_seconds"], "stages": _stage_summary(report),
        "database_sha256": before, "database_bytes": db.stat().st_size,
        "report_sha256": report_before, "actual_actions": actions, "actual_fills": fills,
        "action_receipt_sha256": action_sha.hexdigest(),
        "checkpoint_count": len(checkpoints), "checkpoint_cadence": checkpoints,
        "state_fingerprint": result["state_fingerprint"],
        "metrics": result["independent_metrics"],
        "terminal_liquidation": result["terminal_liquidation"],
        "history_boundary_state": history["boundary_state_fingerprint"],
        "history_bars_sha256": history["public_bars_sha256"],
        "public_projection_sha256": report["public_projection_sha256"],
        "financial_statement_release_sha256": report["public_information_http"][
            "financial_statement_release_sha256"
        ],
    }


def run_arm(output: Path, group: int) -> dict:
    output.mkdir(exist_ok=False)
    with RunRegistry(output / "r") as registry:
        supervisor = Supervisor(registry, spec_for=_worker_spec(None), max_parallel=1)
        with TestClient(control_app(
            registry, token=AUTH["Authorization"][7:], supervisor=supervisor,
        )) as client:
            settings: dict[str, Any] = {
                "seed": 42, "profile": "phase4", "history_mode": "continuous-v1",
                "public_information_http": True, "public_statements_http": True,
                "entrant": "cash", "max_wall_seconds": TRIAL_GUARD,
            }
            # The candidate exercises the new *omitted* default; reference
            # explicitly keeps the historical compatible grouping.
            if group == 16:
                settings["background_group_traders"] = 16
            started = time.monotonic()
            registered = client.post("/control/runs/economic", headers=AUTH, json={
                "request_id": f"pair-{group}", "settings": settings,
            })
            if registered.status_code != 201:
                raise RuntimeError("typed pair registration failed")
            run_id = registered.json()["run_id"]
            if registry.get(run_id).config["settings"]["background_group_traders"] != group:
                raise RuntimeError("resolved typed group differs")
            deadline = time.monotonic() + POLL_GUARD
            timed_out = False
            while not registry.get(run_id).terminal:
                if time.monotonic() > deadline:
                    timed_out = True
                    client.post(
                        f"/control/runs/{run_id}/actions", headers=AUTH, json={"action": "cancel"},
                    )
                    break
                time.sleep(.1)
            record = registry.get(run_id)
            world = Path(record.workspace) / "world"
            result = {
                "group": group, "control_state": record.state.value,
                "failure_code": record.failure_code, "outer_poll_timeout": timed_out,
                "supervised_wall_seconds": time.monotonic() - started,
            }
            if timed_out or record.state is not RunState.COMPLETED:
                return {**result, "status": "failed", **_failure_summary(world)}
            evaluated = client.get(
                f"/control/runs/{run_id}/economic-evaluation", headers=AUTH,
            )
            if evaluated.status_code != 200:
                return {**result, "status": "independent_typed_evaluation_rejected"}
            return {**result, **_proof(world, evaluated.json(), group)}


def launch_arm(output: Path, group: int) -> dict:
    """Bound the typed host/proof process itself; a stuck reference cannot block candidate."""
    started = time.monotonic()
    command = [
        sys.executable, "-IB", "-X", "utf8", str(Path(__file__).resolve()),
        "--output", str(output), "--worker", "--group", str(group),
    ]
    child = subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, shell=False, start_new_session=os.name != "nt",
    )
    timed_out = False
    cleaned = True
    try:
        child.wait(timeout=ARM_GUARD)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            if os.name == "nt":
                killed = subprocess.run(
                    ["taskkill", "/PID", str(child.pid), "/T", "/F"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=10,
                )
                cleaned = killed.returncode == 0
            else:
                os.killpg(child.pid, signal.SIGKILL)
            child.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            cleaned = False
    process = {
        "returncode": child.poll(), "outer_timeout": timed_out,
        "cleanup_completed": cleaned, "wall_seconds": time.monotonic() - started,
    }
    if timed_out or child.poll() != 0 or not cleaned:
        return {"status": "arm_outer_failed", "group": group, "arm_process": process}
    try:
        evidence = _bounded_json(output / "arm.json")
    except (OSError, ValueError):
        return {"status": "arm_evidence_missing", "group": group, "arm_process": process}
    if evidence.get("group") != group:
        raise RuntimeError("arm evidence group differs")
    return {**evidence, "arm_process": process}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--local-smoke", action="store_true", help="source Linux actual pair")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--group", choices=(16, 64), type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        if args.group is None:
            parser.error("worker group required")
        output = args.output.resolve()
        try:
            evidence = run_arm(output, args.group)
        except Exception as exc:  # noqa: BLE001 - never echo private worker output
            evidence = {"status": "arm_failed", "group": args.group,
                        "error_type": type(exc).__name__}
        with (output / "arm.json").open("x", encoding="utf-8") as stream:
            json.dump(evidence, stream, indent=2, allow_nan=False)
        return 0
    if os.name != "nt" and not args.local_smoke:
        parser.error("native typed pair acceptance requires Windows")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    public = output / "public-evidence.json"
    result: dict[str, Any] = {
        "status": "not_completed", "native_windows": os.name == "nt",
        "trial_wall_guard_seconds": TRIAL_GUARD, "poll_guard_seconds": POLL_GUARD,
        "arm_and_independent_proof_guard_seconds": ARM_GUARD,
        "arm_order": [16, 64], "arms": [],
    }

    def save() -> None:
        temporary = public.with_suffix(".tmp")
        temporary.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
        temporary.replace(public)

    save()
    for group in (16, 64):
        try:
            arm = launch_arm(output / str(group), group)
        except Exception as exc:  # noqa: BLE001 - never echo private worker output
            arm = {"status": "arm_failed", "group": group, "error_type": type(exc).__name__}
        result["arms"].append(arm)
        save()
    reference, candidate = result["arms"]
    result["candidate_verified"] = candidate["status"] == "independently_verified"
    if not all(arm["status"] == "independently_verified" for arm in result["arms"]):
        result["status"] = "incomplete_pair"
        save()
        return 1
    comparable = (
        "actual_actions", "actual_fills", "action_receipt_sha256", "checkpoint_count",
        "checkpoint_cadence", "state_fingerprint", "metrics", "terminal_liquidation",
        "history_boundary_state", "history_bars_sha256", "public_projection_sha256",
        "financial_statement_release_sha256", "matching_durability_guard",
    )
    result["semantic_parity"] = {key: reference[key] == candidate[key] for key in comparable}
    result["commit_count_reduction"] = (
        candidate["stages"]["sqlite_commit_sync"]["calls"]
        < reference["stages"]["sqlite_commit_sync"]["calls"]
    )
    result["status"] = (
        "verified_pair"
        if all(result["semantic_parity"].values()) and result["commit_count_reduction"]
        else "pair_parity_or_commit_count_failed"
    )
    save()
    return 0 if result["status"] == "verified_pair" else 1


if __name__ == "__main__":
    raise SystemExit(main())
