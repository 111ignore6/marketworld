"""Launch a verified local trial from the extracted Windows distribution."""

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from marketworld.demo import run_demo
from marketworld.doctor import run_checks, summarise
from marketworld.evaluation.html_report import write_report


def launch(root: Path, *, open_report: bool) -> int:
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=root))
    print(f"实验目录  {folder}", flush=True)
    checks = summarise(run_checks(data_root=folder))
    (folder / "doctor.json").write_text(json.dumps(checks, indent=2), encoding="utf-8")
    if not checks["ok"]:
        print("环境检查失败，请查看实验目录中的 doctor.json。", file=sys.stderr)
        return 1
    trial = folder / "trial"
    print("正在运行两名本地参赛者，随后将核验回执和恢复结果。", flush=True)
    report = run_demo(trial, engine="v14-lab")
    if report.get("recovery_verified") is not True:
        raise RuntimeError("Recovery verification failed")
    html = folder / "report.html"
    write_report(trial / "market.sqlite3", html)
    print(f"已核验 {report['receipt_count_verified']} 份回执，成交 {report['fills']} 笔。")
    print(f"离线报告  {html}", flush=True)
    if open_report:
        try:
            os.startfile(html)
        except OSError:
            print("未能打开默认浏览器，请手动打开上面的报告文件。", file=sys.stderr)
            return 3
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    base = Path(os.environ["LOCALAPPDATA"]) / "MarketWorld" / "Trials"
    sys.exit(launch(base, open_report=not args.no_open))
