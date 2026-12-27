"""Open a fresh local economic world with a trusted bundled participant."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import secrets
import sys
from pathlib import Path

from marketworld.scenarios.economic_trial import main as run_trial

SCENARIOS = ("normal", "speculation", "supply_crisis", "information_noise", "transition")


def trial_args(
    app: Path, output: Path, *, interpreter: Path, profile: str,
    scenario: str, seed: int, network: bool, real_hour: bool,
) -> list[str]:
    """Construct argv directly; never ask CMD or a shell to parse entrant JSON."""
    if profile not in ("standard", "phase4") or scenario not in SCENARIOS:
        raise ValueError("unsupported quickstart profile or scenario")
    script = app / "entrants" / (
        "economic_intraday_probe.py" if real_hour else "economic_information_probe.py"
    )
    required = [script, app / "entrants/economic_execution_probe.py", interpreter]
    if real_hour:
        required.append(app / "entrants/economic_information_probe.py")
    if not all(path.is_file() for path in required):
        raise ValueError("bundled runtime or trusted participant is missing")
    if output.exists() or output.is_symlink():
        raise ValueError("choose a fresh output directory")
    args = [
        "--output", str(output.resolve()), "--profile", profile, "--scenario", scenario,
        "--seed", str(seed), "--history-mode", "continuous-v1",
        "--maker-policy", "inventory-v1", "--liquidity-profile", "notional-v1",
        "--maker-depth-multiplier", "1", "--background-group-traders", "64",
        "--range-codec", "zstd-9",
        "--public-info-http", "--public-statements-http",
        "--entrant-command", json.dumps([str(interpreter), "-I", "-S", str(script)]),
        "--max-rss-mib", "1024", "--max-workspace-mib", "1024",
        "--max-wall-seconds", "4500" if real_hour else "600",
        "--timing-mode", "paced-intraday" if real_hour else "fast-forward",
    ]
    if real_hour:
        args += ["--decision-timeout", "2"]
    if network:
        args += ["--world-model", "economic-network-accounting-v2"]
    return args


def launch(
    app: Path, output: Path, *, interpreter: Path, profile: str, scenario: str,
    seed: int, network: bool, real_hour: bool,
) -> int:
    argv = trial_args(
        app, output, interpreter=interpreter, profile=profile, scenario=scenario,
        seed=seed, network=network, real_hour=real_hour,
    )
    print("MarketWorld | 本地经济世界 · 可信外部参赛者", flush=True)
    print(f"模式：{'真实一小时，每5秒行情' if real_hour else '快速运行，180次决策'}", flush=True)
    print(f"企业结算：{'network-v2' if network else 'world-v1'}；场景：{scenario}", flush=True)
    print(f"私有实验目录：{output.resolve()}\n请保持窗口打开，结束后将执行独立恢复。", flush=True)
    # The backend CLI emits its full private report at the end. Keep only
    # the authoritative persisted report, plus a concise operator summary.
    with contextlib.redirect_stdout(io.StringIO()):
        run_trial(argv)
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    storage = report.get("storage_profile", {})
    checks: tuple[bool, ...] = (
        report.get("status") == "completed",
        report.get("recovery_verified") is True,
        report.get("decision_windows") == 180,
        report.get("entrant_accepted", 0) > 0,
        report.get("entrant_fills_on_actions", 0) > 0,
    )
    if real_hour:
        checks += (report.get("market_windows") == 720,)
    if not all(checks):
        print("未通过完整运行及独立恢复检查，不能作为有效评分。", file=sys.stderr)
        return 1
    print(
        "完成并通过独立恢复："
        f"{report['decision_windows']}次决策，"
        f"{report['entrant_fills_on_actions']}次参赛成交，"
        f"{storage['durable_submit_cancel_actions']}次持久化操作。"
    )
    print(f"耗时 {report['wall_seconds']:.2f} 秒；"
          f"数据库 {report['database_bytes'] / (1024 ** 2):.2f} MiB。")
    print(f"详细结果：{output / 'report.json'}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="new private experiment directory")
    parser.add_argument("--profile", choices=("standard", "phase4"), default="standard")
    parser.add_argument("--scenario", choices=SCENARIOS)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--network", action="store_true", help="explicit network accounting v2")
    parser.add_argument(
        "--real-hour", action="store_true", help="720 live quote windows/180 decisions",
    )
    options = parser.parse_args()
    output = options.output or (
        Path(os.environ["LOCALAPPDATA"]) / "MarketWorld" / "Economic" / secrets.token_hex(8)
    )
    try:
        return launch(
            Path(__file__).resolve().parent, output, interpreter=Path(sys.executable),
            profile=options.profile, scenario=options.scenario or (
                "supply_crisis" if options.network else "information_noise"
            ),
            seed=options.seed, network=options.network, real_hour=options.real_hour,
        )
    except KeyboardInterrupt:
        print("已停止，未完成实验不能作为有效评分。", file=sys.stderr)
        return 130
    except Exception as exc:
        # Do not leak arbitrary private entrant or error content to the console.
        print(
            f"运行失败（{type(exc).__name__}）。请检查私有实验目录内 failure.json。",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
