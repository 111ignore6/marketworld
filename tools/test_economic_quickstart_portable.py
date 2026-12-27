"""Exercise the actual EconomicStart.cmd with only the embedded Windows runtime."""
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
    app = args.app.resolve(strict=True)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    world = output / "经济 世界"
    env = dict(os.environ)
    root = os.environ["SystemRoot"]
    env["PATH"] = root + "\\System32;" + root
    env["PYTHONHOME"] = str(output / "missing-python-home")
    env["LOCALAPPDATA"] = str(output / "用户 数据")
    launcher = app / "EconomicStart.cmd"
    result = subprocess.run(
        f'cmd.exe /d /s /c ""{launcher}" --output "{world}""',
        env=env, capture_output=True, text=True, encoding="utf-8", timeout=660,
    )
    if result.returncode != 0:
        path = world / "failure.json"
        if path.is_file():
            failure = json.loads(path.read_text(encoding="utf-8"))
            print(json.dumps({k: failure.get(k) for k in (
                "status", "error_type", "completed_windows", "wall_seconds", "budget_exceeded",
            )}))
        raise RuntimeError(f"economic quickstart failed: {result.returncode}")
    report = json.loads((world / "report.json").read_text(encoding="utf-8"))
    assert report["companies"] == 20 and report["background_traders"] == 100
    assert report["status"] == "completed" and report["recovery_verified"] is True
    assert report["decision_windows"] == 180
    assert report["entrant_fills_on_actions"] > 0
    assert report["history_mode"] == "continuous-v1"
    assert report["public_information_http"]["published_financial_statements"] > 0
    assert report["timing"]["transport"] == "process"
    (output / "acceptance.json").write_text(json.dumps({
        "status": "passed",
        "entrypoint": "EconomicStart.cmd",
        "no_system_python_on_path": True,
        "actual_actions": report["storage_profile"]["durable_submit_cancel_actions"],
        "entrant_fills": report["entrant_fills_on_actions"],
        "database_bytes": report["database_bytes"],
        "recovery_verified": report["recovery_verified"],
        "wall_seconds": report["wall_seconds"],
    }, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
