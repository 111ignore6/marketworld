"""Actual bounded continuous-v3 matrix dispatch in the extracted Windows package."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if os.name != "nt":
        raise SystemExit("Windows package required")
    app, output = args.app.resolve(strict=True), args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    runtime = app / "runtime/python.exe"
    seed_plan = output / "private-plan.json"
    dispatch = output / "配对 试验"
    env = dict(os.environ)
    system_root = os.environ["SystemRoot"]
    env["PATH"] = system_root + "\\System32;" + system_root
    env["PYTHONHOME"] = str(output / "missing-python-home")
    env["LOCALAPPDATA"] = str(output / "用户 数据")
    entry = [str(runtime), "-IB", "-X", "utf8", "-m"]
    subprocess.run([
        *entry, "marketworld.scenarios.baseline_matrix", "--world-seeds", "7",
        "--policy-seed-root", "789", "--entrant-script",
        str(app / "entrants/economic_baseline.py"), "--interpreter", str(runtime),
        "--firms", "5", "--background-traders", "10", "--maker-policy", "inventory-v1",
        "--liquidity-profile", "notional-v1", "--history-mode", "continuous-v1",
        "--output", str(seed_plan),
    ], env=env, check=True, capture_output=True, timeout=20)
    plan = json.loads(seed_plan.read_text(encoding="utf-8"))
    assert plan["plan_version"] == 3 and plan["trial_count"] == 35
    subprocess.run([
        *entry, "marketworld.scenarios.economic_matrix_dispatch",
        "--plan", str(seed_plan), "--expected-plan-sha256", plan["plan_sha256"],
        "dispatch", "--root", str(dispatch), "--pair-id", "normal-pair-01",
        "--strategy", "cash", "--strategy", "equal-weight", "--max-trials", "2",
    ], env=env, check=True, capture_output=True, timeout=240)
    public = json.loads((dispatch / "public-aggregate.json").read_text(encoding="utf-8"))
    assert public["claimed_counts"] == {
        "scored": 2, "unscored": 0, "failed": 0, "missing": 0, "invalid_evidence": 0,
    }
    assert public["counts"]["missing"] == 33 and not public["matrix_complete"]
    independently_matched = [c for c in public["contrasts"] if c["matched_scored_pairs"]]
    assert len(independently_matched) == 1
    assert independently_matched[0]["strategy"] == "equal-weight"
    assert independently_matched[0]["reference"] == "cash"
    summary = {
        "status": "passed", "plan_version": 3, "liquidity_profile": "notional-v1",
        "history_mode": "continuous-v1",
        "planned_trials": 35, "claimed_counts": public["claimed_counts"],
        "unselected_missing": 33, "matched_contrasts": independently_matched,
    }
    (output / "acceptance.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
