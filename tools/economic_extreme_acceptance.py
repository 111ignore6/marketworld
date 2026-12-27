"""Fixed-budget economic extreme trial; preserve evidence on failure."""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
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


def run(output: Path) -> int:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    world = output / "world"
    probe = Path(__file__).resolve().parents[1] / "examples/entrants/economic_execution_probe.py"
    command = json.dumps([sys.executable, "-I", "-S", str(probe)])
    args = [
        sys.executable, "-IB", "-X", "utf8", "-m", "marketworld.scenarios.economic_trial",
        "--output", str(world), "--profile", "extreme", "--scenario", "supply_crisis",
        "--seed", "42", "--background-group-traders", "64", "--maker-depth-multiplier", "4",
        "--maker-policy", "inventory-v1", "--range-codec", "zstd-9",
        "--entrant-command", command, "--max-wall-seconds", "900",
        "--max-rss-mib", "1024", "--max-workspace-mib", "1024",
    ]
    outcome: dict[str, Any] = {
        "profile": "extreme", "companies": 100, "background_traders": 1000,
        "formal_windows": 360, "scenario": "supply_crisis", "engineering_seed": 42,
        "maker_policy": "inventory-v1", "maker_depth_multiplier": 4, "range_codec": "zstd-9",
        "wall_limit_seconds": 900, "workspace_limit_bytes": 1024 * MIB,
        "rss_limit_bytes": 1024 * MIB, "status": "not_completed",
        "million_actions_verified": False,
    }
    with (output / "stdout.private.log").open("wb") as stdout, (
        output / "stderr.private.log"
    ).open("wb") as stderr:
        try:
            result = subprocess.run(args, stdout=stdout, stderr=stderr, timeout=960)
            outcome["process_exit_code"] = result.returncode
        except subprocess.TimeoutExpired:
            outcome["status"] = "outer_process_timeout"
    if (world / "report.json").is_file() and outcome.get("process_exit_code") == 0:
        report = json.loads((world / "report.json").read_text(encoding="utf-8"))
        outcome["status"] = (
            "completed_recovered"
            if report["recovery_verified"] and report["decision_windows"] == 360
            else "incomplete_or_not_recovered"
        )
        outcome["completed_report"] = {key: report[key] for key in (
            "status", "decision_windows", "wall_seconds", "storage_profile",
            "terminal_compaction", "recovery_verified", "background_submitted",
            "background_cancelled", "background_fills_on_actions", "entrant_actions",
            "entrant_fills_on_actions", "two_sided_instrument_windows", "instrument_windows",
            "state_fingerprint", "resource_samples",
        )}
        outcome["million_actions_verified"] = (
            outcome["status"] == "completed_recovered"
            and report["storage_profile"]["durable_submit_cancel_actions"] >= 1_000_000
        )
    elif (world / "failure.json").is_file():
        failure = json.loads((world / "failure.json").read_text(encoding="utf-8"))
        outcome["status"] = "trial_failed"
        outcome["failure_report"] = {key: failure[key] for key in (
            "status", "error_type", "completed_windows", "totals", "wall_seconds",
            "resource_samples", "observed_resource_budget", "budget_exceeded",
        ) if key in failure}
        outcome["partial_hot_evidence"] = hot_evidence(world / "market.sqlite3")
    else:
        outcome["partial_hot_evidence"] = hot_evidence(world / "market.sqlite3")
    (output / "public-evidence.json").write_text(
        json.dumps(outcome, indent=2, allow_nan=False), encoding="utf-8",
    )
    print(json.dumps(outcome, indent=2, allow_nan=False))
    return 0 if outcome["status"] == "completed_recovered" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    raise SystemExit(run(parser.parse_args().output))
