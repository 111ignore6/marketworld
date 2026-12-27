"""Separate predeclared 600-window million-action engineering trial."""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.runs.checkpoint import EQUITY_HISTORY_CHECKPOINT_COMPRESSION
from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.economic_trial import TrialBudget, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.process_decider import ProcessDecider

MIB = 1024 * 1024
EXTENDED_WINDOWS = 600
MIN_ACTIONS = 1_000_000
BUDGET = TrialBudget(wall_seconds=900)


class ExtendedMillionWorldConfig(WorldConfig):
    """Only the fixed 100-day diagnostic may use this separate admission path."""

    def __post_init__(self) -> None:
        if (
            any(type(value) is not int for value in (
                self.seed, self.firms, self.background_traders,
                self.trading_days, self.real_seconds,
            ))
            or (
                self.seed, self.scenario, self.firms, self.background_traders,
                self.trading_days, self.real_seconds,
            ) != (42, "supply_crisis", 100, 1000, 100, 12_000)
        ):
            raise ValueError("extended diagnostic requires the exact declared 100-day workload")
        # Validate every unchanged field using the normal 60-day admission
        # contract. No new dataclass fields, no mutation of standard profiles.
        WorldConfig(**{**asdict(self), "trading_days": 60, "real_seconds": 7200})


def experiment_config(local_smoke: bool = False) -> WorldConfig:
    if local_smoke:
        return WorldConfig(42, "supply_crisis", firms=12, background_traders=50)
    return ExtendedMillionWorldConfig(
        42, "supply_crisis", firms=100, background_traders=1000,
        trading_days=100, real_seconds=12_000,
    )


def worker(output: Path, local_smoke: bool) -> None:
    # Same genuine external participant and trusted subprocess setup as the
    # original combined extreme CLI. Only the immutable horizon is extended.
    probe = Path(__file__).resolve().parents[1] / "examples/entrants/economic_execution_probe.py"
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="economic-entrant-", dir=output.parent) as agent:
        with ProcessDecider(
            [sys.executable, "-I", "-S", str(probe)], Path(agent), 30.0,
            env=_agent_environment(Path(agent), {}),
        ) as decide:
            report = run_economic_trial(
                experiment_config(local_smoke), output, decide,
                background_group_traders=256, experimental_large_background_groups=True,
                budget=BUDGET, maker_depth_multiplier=4, maker_policy="inventory-v1",
                liquidity_profile="legacy", history_mode="reference", range_codec="zstd-9",
                checkpoint_layout=EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
                experimental_verified_count_fusion=True, experimental_phase_progress=True,
            )
    print(json.dumps(report, indent=2, allow_nan=False))


def hot_evidence(database: Path) -> dict[str, Any]:
    """Read hot rows only; a partial count is not a complete recovered score."""
    if not database.is_file():
        return {"status": "database_missing"}
    try:
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
                return {"status": "sqlite_quick_check_failed"}
            return {
                "status": "read_only_quick_check_ok",
                "database_bytes": database.stat().st_size,
                "hot_submit_cancel_rows": db.execute(
                    "SELECT COUNT(*) FROM timeline WHERE event_type IN "
                    "('submit_order','cancel_order')"
                ).fetchone()[0],
                "sealed_prefix_sequence": db.execute(
                    "SELECT last_sequence FROM sealed_prefix"
                ).fetchone()[0],
                "committed_head_sequence": db.execute(
                    "SELECT head_sequence FROM runs"
                ).fetchone()[0],
                "scope": "hot durable rows only; excludes sealed actions; not independent recovery",
            }
    except (sqlite3.Error, TypeError, IndexError) as exc:
        return {"status": "unavailable", "error_type": type(exc).__name__}


def acceptance_checks(
    report: dict[str, Any], config: WorldConfig, *, local_smoke: bool,
) -> dict[str, bool]:
    companies, background, windows = (
        config.firms, config.background_traders, config.trading_days * config.windows_per_day,
    )
    cadence = report.get("experimental_checkpoint_cadence", {})
    storage = report.get("storage_profile", {})
    budget = report.get("observed_resource_budget", {})
    return {
        "complete": (report["status"] == "completed"
                     and report["decision_windows"] == windows
                     and report["companies"] == companies
                     and report["background_traders"] == background
                     and report["trade_days"] == config.trading_days),
        "recovery": report["recovery_verified"] is True,
        "independent_score": (
            report["evaluation_error"] is None
            and isinstance(report["independent_metrics"], dict)
            and report["independent_metrics"].get("observation_count") == windows + 2
            and report["independent_metrics"].get("start_tick") == 0
            and report["independent_metrics"].get("end_tick") == windows + 1
        ),
        "no_checkpoint_skip": (
            report["checkpoint_skipped"] is False
            and cadence.get("terminal_written") is True
            and cadence.get("due_automatic", 0) > 0
            and cadence.get("committed_automatic") == cadence.get("due_automatic")
        ),
        "configuration": (
            report.get("checkpoint_layout") == "lab-equity-history-v1"
            and report.get("experimental_large_background_groups") is True
            and report.get("experimental_verified_count_fusion") is True
            and report["background_group_traders"] == 256
            and report["experimental_durability"] == {
                "synchronous": "FULL", "journal_mode": "delete",
            }
            and report["history_mode"] == "reference"
            and report["liquidity_profile"] == "legacy"
            and report["maker_policy"] == "inventory-v1"
            and report["maker_depth_multiplier"] == 4
            and report["range_codec"] == "zstd-9"
            and report["scenario"] == "supply_crisis"
            and report["background_uses_public_sentiment"] is True
            and report["formal_tick_offset"] == 0
            and report["timing"]["mode"] == "fast-forward"
            and report["instrument_windows"] == windows * companies
        ),
        "fixed_limits": (
            budget == {"wall_seconds": 900, "rss_bytes": 1024 * MIB,
                       "workspace_bytes": 1024 * MIB}
            and report["wall_seconds"] <= 900
            and storage.get("sampled_peak_rss_bytes", 1024 * MIB + 1) <= 1024 * MIB
            and storage["sampled_peak_workspace_bytes"] <= 1024 * MIB
        ),
        "actual_external_trader": (
            report["timing"]["transport"] == "process"
            and report["entrant_actions"] > 0 and report["entrant_fills_on_actions"] > 0
        ),
        "counts": storage["durable_submit_cancel_actions"] == (
            report["background_submitted"] + report["background_cancelled"]
            + report["entrant_actions"]
        ),
        "terminal_compaction": report["terminal_compaction"]["fully_reclaimed"] is True,
        "million_actions": local_smoke or (
            type(storage["durable_submit_cancel_actions"]) is int
            and storage["durable_submit_cancel_actions"] >= MIN_ACTIONS
        ),
    }


def partial_logged_windows(path: Path) -> dict[str, Any]:
    """Bounded completed-window log lower bound, not an independent durable count."""
    count = 0
    try:
        with path.open("rb") as stream:
            for _ in range(EXTENDED_WINDOWS):
                line = stream.readline(4097)
                if not line or len(line) > 4096 or not line.endswith(b"\n"):
                    break
                event = json.loads(line)
                if event.get("round") != count + 1:
                    break
                count += 1
    except (OSError, ValueError, AttributeError):
        pass
    return {
        "consecutive_logged_completed_windows": count,
        "scope": "operator log lower bound only; may be buffered; not independent recovery",
    }


_PHASE_NAMES = {
    "initializing", "matching_started", "matching_window_milestone", "terminal_finalize_started",
    "matching_committed", "seal_started", "seal_verified", "compaction_started",
    "compaction_finished", "independent_replay_started", "independent_replay_matched",
    "final_report_ready",
}
_PHASE_COUNTER_FIELDS = {
    "completed_windows", "execution_receipt_submit_cancel_actions", "execution_receipt_fills",
    "checkpoint_due_automatic", "checkpoint_committed_automatic",
    "committed_hot_submit_cancel_actions", "committed_head_sequence", "genesis_only_prefix",
    "sealed_through", "sealed_head_sequence", "sealed_blocks",
}
_PHASE_BOOLEAN_FIELDS = {"checkpoint_terminal_written", "fully_reclaimed"}
_PHASE_SCOPE = "execution diagnostics only; not a completed independent trial report"
_COUNT_SCOPE = (
    "read-only committed hot SQL rows, matched to live receipts; "
    "independent replay not yet completed"
)


def public_phase_progress(path: Path) -> dict[str, Any]:
    """Publish only the explicit numeric phase evidence, never arbitrary private text."""
    if path.is_symlink():
        raise ValueError("phase progress path must not be a symbolic link")
    with path.open("rb") as stream:
        payload = stream.read(64 * 1024 + 1)
    if len(payload) > 64 * 1024:
        raise ValueError("phase progress exceeds bound")
    data = json.loads(payload)
    if (
        not isinstance(data, dict) or data.get("schema") != "economic-phase-progress-v1"
        or data.get("scope") != _PHASE_SCOPE or not isinstance(data.get("milestones"), list)
        or not 1 <= len(data["milestones"]) <= 64
    ):
        raise ValueError("unexpected phase progress schema")
    milestones = []
    for item in data["milestones"]:
        if not isinstance(item, dict) or item.get("phase") not in _PHASE_NAMES:
            raise ValueError("invalid phase milestone")
        elapsed = item.get("elapsed_seconds")
        if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0:
            raise ValueError("invalid phase elapsed time")
        result = {"phase": item["phase"], "elapsed_seconds": elapsed}
        for name in sorted(_PHASE_COUNTER_FIELDS):
            if name in item:
                value = item[name]
                if type(value) is not int or value < 0:
                    raise ValueError("invalid phase counter")
                result[name] = value
        for name in sorted(_PHASE_BOOLEAN_FIELDS):
            if name in item:
                if type(item[name]) is not bool:
                    raise ValueError("invalid phase boolean")
                result[name] = item[name]
        if item.get("count_scope") == _COUNT_SCOPE:
            result["count_scope"] = _COUNT_SCOPE
        milestones.append(result)
    return {"schema": "economic-phase-progress-v1", "scope": _PHASE_SCOPE,
            "milestones": milestones}


def run(output: Path, *, local_smoke: bool = False) -> int:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    world = output / "world"
    config = experiment_config(local_smoke)
    target_profile = "phase4-smoke" if local_smoke else "extended-million-fused-v1"
    companies, background, windows = (
        config.firms, config.background_traders, config.trading_days * config.windows_per_day,
    )
    args = [
        sys.executable, "-IB", "-X", "utf8", str(Path(__file__).resolve()),
        "--worker", "--output", str(world), *(["--local-smoke"] if local_smoke else []),
    ]
    outcome: dict[str, Any] = {
        "profile": target_profile, "companies": companies, "background_traders": background,
        "formal_windows": windows, "trade_days": config.trading_days,
        "nominal_seconds_if_paced": config.real_seconds, "timing_mode": "fast-forward",
        "required_durable_actions": None if local_smoke else MIN_ACTIONS,
        "local_smoke": local_smoke,
        "background_group_traders": 256, "checkpoint_layout": "lab-equity-history-v1",
        "experimental_large_background_groups": True,
        "experimental_verified_count_fusion": True,
        "history_mode": "reference", "liquidity_profile": "legacy",
        "native_windows": sys.platform == "win32", "entrant": "execution-probe",
        "scenario": "supply_crisis", "engineering_seed": 42,
        "maker_policy": "inventory-v1", "maker_depth_multiplier": 4, "range_codec": "zstd-9",
        "wall_limit_seconds": 900, "workspace_limit_bytes": 1024 * MIB,
        "rss_limit_bytes": 1024 * MIB, "status": "not_completed",
        "million_actions_verified": False,
    }
    started = time.perf_counter()
    public = output / "public-evidence.json"

    def save() -> None:
        temporary = public.with_suffix(".tmp")
        temporary.write_text(json.dumps(outcome, indent=2, allow_nan=False), encoding="utf-8")
        temporary.replace(public)

    save()
    if not local_smoke and sys.platform != "win32":
        outcome["status"] = "unsupported_runtime"
        save()
        return 1
    with (output / "stdout.private.log").open("wb") as stdout, (
        output / "stderr.private.log"
    ).open("wb") as stderr:
        try:
            result = subprocess.run(args, stdout=stdout, stderr=stderr, timeout=960)
            outcome["process_exit_code"] = result.returncode
        except subprocess.TimeoutExpired:
            outcome["status"] = "outer_process_timeout"
        except OSError as exc:
            outcome["status"] = "worker_spawn_failed"
            outcome["error_type"] = type(exc).__name__
    outcome["outer_elapsed_seconds"] = time.perf_counter() - started
    try:
        if (world / "report.json").is_file() and outcome.get("process_exit_code") == 0:
            report = json.loads((world / "report.json").read_text(encoding="utf-8"))
            acceptance = acceptance_checks(report, config, local_smoke=local_smoke)
            outcome["acceptance_checks"] = acceptance
            if all(acceptance.values()):
                outcome["status"] = "completed_recovered"
            elif (not acceptance["million_actions"]
                  and all(value for key, value in acceptance.items() if key != "million_actions")):
                outcome["status"] = "completed_below_million_target"
            else:
                outcome["status"] = "incomplete_or_not_recovered"
            outcome["completed_report"] = {key: report[key] for key in (
                "status", "trade_days", "decision_windows", "wall_seconds", "storage_profile",
                "terminal_compaction", "recovery_verified", "background_submitted",
                "background_cancelled", "background_fills_on_actions", "entrant_actions",
                "entrant_fills_on_actions", "two_sided_instrument_windows", "instrument_windows",
                "state_fingerprint", "resource_samples", "observed_resource_budget", "timing",
                "checkpoint_skipped", "experimental_checkpoint_cadence", "checkpoint_layout",
                "experimental_large_background_groups", "background_group_traders",
                "experimental_durability", "experimental_verified_count_fusion",
                "evaluation_error", "independent_metrics", "terminal_liquidation",
            )}
            outcome["million_actions_verified"] = (
                outcome["status"] == "completed_recovered"
                and not local_smoke
                and report["storage_profile"]["durable_submit_cancel_actions"] >= MIN_ACTIONS
            )
        elif (world / "failure.json").is_file():
            failure = json.loads((world / "failure.json").read_text(encoding="utf-8"))
            outcome["status"] = "trial_failed"
            outcome["failure_report"] = {key: failure[key] for key in (
                "status", "error_type", "completed_windows", "totals", "wall_seconds",
                "resource_samples", "observed_resource_budget", "budget_exceeded",
                "experimental_checkpoint_cadence", "experimental_large_background_groups", "timing",
                "timing_failure",
            ) if key in failure}
            outcome["partial_hot_evidence"] = hot_evidence(world / "market.sqlite3")
        else:
            outcome["partial_hot_evidence"] = hot_evidence(world / "market.sqlite3")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        outcome["status"] = "operator_summary_unreadable"
        outcome["error_type"] = type(exc).__name__
        outcome["million_actions_verified"] = False
        outcome["partial_hot_evidence"] = hot_evidence(world / "market.sqlite3")
    if outcome["status"] not in ("completed_recovered", "completed_below_million_target"):
        outcome["partial_window_log"] = partial_logged_windows(
            world / "public-window-evidence.jsonl",
        )
    try:
        progress_path = world / "phase-progress.json"
        if progress_path.is_file():
            outcome["phase_progress"] = public_phase_progress(progress_path)
    except (OSError, ValueError, AttributeError, TypeError, OverflowError):
        outcome["phase_progress_status"] = "unreadable"
    if local_smoke and outcome["status"] == "completed_recovered":
        outcome["status"] = "local_smoke_verified"
    save()
    print(json.dumps(outcome, indent=2, allow_nan=False))
    return 0 if outcome["status"] in ("completed_recovered", "local_smoke_verified") else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--local-smoke", action="store_true",
                        help="phase4 full local regression; not million-action acceptance")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(args.output, args.local_smoke)
    else:
        raise SystemExit(run(args.output, local_smoke=args.local_smoke))
