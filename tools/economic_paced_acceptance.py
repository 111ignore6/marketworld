"""Full original 180-window accelerated Windows timing acceptance."""

import argparse
import json
import subprocess
import sys
from pathlib import Path


def main(output: Path) -> int:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    world = output / "world"
    probe = Path(__file__).resolve().parents[1] / "examples/entrants/economic_information_probe.py"
    command = json.dumps([sys.executable, "-I", "-S", str(probe)])
    args = [
        sys.executable, "-IB", "-X", "utf8", "-m", "marketworld.scenarios.economic_trial",
        "--output", str(world), "--profile", "standard", "--scenario", "information_noise",
        "--seed", "42", "--background-group-traders", "64", "--maker-depth-multiplier", "4",
        "--maker-policy", "inventory-v1", "--range-codec", "zstd-9", "--public-info-http",
        "--entrant-command", command, "--timing-mode", "paced-accelerated",
        "--decision-timeout", "1", "--max-wall-seconds", "600",
        "--max-rss-mib", "1024", "--max-workspace-mib", "1024",
    ]
    evidence = {"status": "incomplete", "nominal_formal_seconds": 360,
                "window_period_seconds": 2, "decision_budget_seconds": 1}
    with (output / "stdout.private.log").open("wb") as stdout, (
        output / "stderr.private.log"
    ).open("wb") as stderr:
        try:
            result = subprocess.run(args, stdout=stdout, stderr=stderr, timeout=660)
            evidence["process_exit_code"] = result.returncode
        except subprocess.TimeoutExpired:
            evidence["status"] = "outer_process_timeout"
    if (world / "report.json").is_file() and evidence.get("process_exit_code") == 0:
        report = json.loads((world / "report.json").read_text(encoding="utf-8"))
        evidence["report"] = {k: report[k] for k in (
            "status", "companies", "background_traders", "decision_windows", "timing", "paced",
            "public_information_http", "storage_profile", "recovery_verified", "wall_seconds",
            "background_submitted", "background_cancelled", "entrant_actions", "entrant_accepted",
            "entrant_fills_on_actions",
        )}
        timing = report["timing"]
        if (
            report["recovery_verified"] is True and report["decision_windows"] == 180
            and report["paced"] is True and timing["mode"] == "paced-accelerated"
            and timing["schedule"]["schedule_finished"] is True
            and 360 <= timing["schedule"]["observed_formal_seconds"] <= 360.05
        ):
            evidence["status"] = "completed_recovered"
        else:
            evidence["status"] = "timing_or_recovery_gate_failed"
    elif (world / "failure.json").is_file():
        failure = json.loads((world / "failure.json").read_text(encoding="utf-8"))
        evidence["status"] = "trial_failed"
        evidence["failure"] = {k: failure[k] for k in (
            "status", "error_type", "completed_windows", "wall_seconds", "timing",
            "timing_failure", "budget_exceeded", "resource_samples", "totals",
        ) if k in failure}
    (output / "public-evidence.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(json.dumps(evidence, indent=2))
    return 0 if evidence["status"] == "completed_recovered" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    raise SystemExit(main(parser.parse_args().output))
