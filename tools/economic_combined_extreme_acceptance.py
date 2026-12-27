"""Fixed-budget combined equity-history / larger-group actual economic extreme trial."""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import Any

MIB = 1024 * 1024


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


def run(output: Path, *, local_smoke: bool = False) -> int:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    world = output / "world"
    target_profile = "phase4" if local_smoke else "extreme"
    companies, background, windows = (12, 50, 180) if local_smoke else (100, 1000, 360)
    probe = Path(__file__).resolve().parents[1] / "examples/entrants/economic_execution_probe.py"
    command = json.dumps([sys.executable, "-I", "-S", str(probe)])
    args = [
        sys.executable, "-IB", "-X", "utf8", "-m", "marketworld.scenarios.economic_trial",
        "--output", str(world), "--profile", target_profile, "--scenario", "supply_crisis",
        "--seed", "42", "--experimental-background-group-traders", "256",
        "--experimental-equity-checkpoints",
        "--maker-depth-multiplier", "4", "--history-mode", "reference",
        "--liquidity-profile", "legacy", "--timing-mode", "fast-forward",
        "--maker-policy", "inventory-v1", "--range-codec", "zstd-9",
        "--entrant-command", command, "--max-wall-seconds", "900",
        "--max-rss-mib", "1024", "--max-workspace-mib", "1024",
    ]
    outcome: dict[str, Any] = {
        "profile": target_profile, "companies": companies, "background_traders": background,
        "formal_windows": windows, "local_smoke": local_smoke,
        "background_group_traders": 256, "checkpoint_layout": "lab-equity-history-v1",
        "experimental_large_background_groups": True,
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
    outcome["outer_elapsed_seconds"] = time.perf_counter() - started
    if (world / "report.json").is_file() and outcome.get("process_exit_code") == 0:
        report = json.loads((world / "report.json").read_text(encoding="utf-8"))
        cadence = report.get("experimental_checkpoint_cadence", {})
        storage = report.get("storage_profile", {})
        budget = report.get("observed_resource_budget", {})
        acceptance = {
            "complete": (report["status"] == "completed"
                         and report["decision_windows"] == windows
                         and report["companies"] == companies
                         and report["background_traders"] == background),
            "recovery": report["recovery_verified"] is True,
            "no_checkpoint_skip": (
                report["checkpoint_skipped"] is False
                and cadence.get("terminal_written") is True
                and cadence.get("due_automatic", 0) > 0
                and cadence.get("committed_automatic") == cadence.get("due_automatic")
            ),
            "configuration": (
                report.get("checkpoint_layout") == "lab-equity-history-v1"
                and report.get("experimental_large_background_groups") is True
                and report["background_group_traders"] == 256
                and report["experimental_durability"] == {
                    "synchronous": "FULL", "journal_mode": "delete",
                }
                and report["history_mode"] == "reference"
                and report["liquidity_profile"] == "legacy"
                and report["maker_policy"] == "inventory-v1"
                and report["maker_depth_multiplier"] == 4
                and report["range_codec"] == "zstd-9"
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
        }
        outcome["acceptance_checks"] = acceptance
        outcome["status"] = "completed_recovered" if all(acceptance.values()) else (
            "incomplete_or_not_recovered"
        )
        outcome["completed_report"] = {key: report[key] for key in (
            "status", "decision_windows", "wall_seconds", "storage_profile",
            "terminal_compaction", "recovery_verified", "background_submitted",
            "background_cancelled", "background_fills_on_actions", "entrant_actions",
            "entrant_fills_on_actions", "two_sided_instrument_windows", "instrument_windows",
            "state_fingerprint", "resource_samples", "observed_resource_budget", "timing",
            "checkpoint_skipped", "experimental_checkpoint_cadence", "checkpoint_layout",
            "experimental_large_background_groups", "background_group_traders",
            "experimental_durability",
            "evaluation_error", "independent_metrics", "terminal_liquidation",
        )}
        outcome["million_actions_verified"] = (
            outcome["status"] == "completed_recovered"
            and not local_smoke
            and report["storage_profile"]["durable_submit_cancel_actions"] >= 1_000_000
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
    if local_smoke and outcome["status"] == "completed_recovered":
        outcome["status"] = "local_smoke_verified"
    save()
    print(json.dumps(outcome, indent=2, allow_nan=False))
    return 0 if outcome["status"] in ("completed_recovered", "local_smoke_verified") else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--local-smoke", action="store_true",
                        help="phase4 full local regression; not native extreme acceptance")
    args = parser.parse_args()
    raise SystemExit(run(args.output, local_smoke=args.local_smoke))
