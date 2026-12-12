"""Run the fixed 30-session V10 HTTP workload and retain timing even on failure."""

import argparse
import hashlib
import json
import platform
from pathlib import Path
from typing import Any

from marketworld.benchmarks.recovery_memory import process_peak_rss_bytes
from marketworld.demo import _read_scenario, run_demo
from marketworld.storage.stage_profile import StageProfiler

SCENARIO_SHA256 = "63d0a9e842a6381daccb85fa26aad657430e9aad480a8c93138a3dc915c1c813"


def check_workload(report: dict[str, Any]) -> None:
    """A shortened, idle or partially verified run cannot satisfy this workload."""
    expected = {
        "scenario_sha256": SCENARIO_SHA256,
        "scenario_id": "thirty-sessions-15m-v1",
        "duration_ticks": 7215,
        "scenario_rounds": 480,
        "reference_rounds": list(range(15, 7201, 15)),
        "agent_count": 2,
        "actions": 3840,
        "receipt_count_verified": 3840,
        "fills": 960,
        "private_fill_records": 1920,
        "skipped_halted_rounds": 0,
        "recovery_verified": True,
    }
    for name, value in expected.items():
        if report.get(name) != value:
            raise ValueError(f"unexpected workload result for {name}")


def measure(scenario: Path, root: Path) -> dict[str, Any]:
    if hashlib.sha256(_read_scenario(scenario)[1]).hexdigest() != SCENARIO_SHA256:
        raise ValueError("unexpected thirty-session scenario")
    root.mkdir(exist_ok=False, parents=True)
    summary: dict[str, Any] = {
        "platform": platform.platform(), "python": platform.python_version(),
        "sessions": 30, "active_minutes_per_session": 240,
        "decision_interval_minutes": 15, "sample_interval_seconds": 0.5,
        "verified": False,
    }
    profiler = StageProfiler(root, sample_interval_seconds=0.5)
    try:
        with profiler:
            with profiler.measure("end_to_end"):
                report = run_demo(root / "world", scenario_path=scenario)
        check_workload(report)
        summary.update({name: report[name] for name in (
            "scenario_sha256", "actions", "fills", "receipt_count_verified",
            "deterministic_result_sha256", "state_fingerprint",
        )})
        summary["verified"] = True
    finally:
        summary["peak_rss_bytes"] = process_peak_rss_bytes()
        summary["profile"] = profiler.report()
        (root / "measurement.json").write_text(
            json.dumps(summary, indent=2, allow_nan=False), encoding="utf-8",
        )
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", type=Path, required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(measure(args.scenario, args.workdir), indent=2))
