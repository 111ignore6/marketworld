"""Self-contained operator report rendered from a completed, replayed V10 database."""

from contextlib import closing
from html import escape
from pathlib import Path

from marketworld.evaluation.audit import audit_metrics
from marketworld.evaluation.metrics import EquityPoint, EvaluationResult
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import RunStatus
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.storage.hybrid_recovery import _HybridReadStore

STYLE = """
*{box-sizing:border-box}
body{background:#f3f5f4;color:#162f37;font:15px/1.65 "Microsoft YaHei",sans-serif;
margin:0;font-variant-numeric:tabular-nums}
main{max-width:1080px;margin:auto;padding:36px 26px}
header{border-top:4px solid #127765;padding:20px 0}
header b{letter-spacing:2px;color:#127765}
h1{margin:5px 0;font-size:30px}
h2{font-size:20px;margin:0;overflow-wrap:anywhere}
section{background:white;margin:0 0 20px;border:1px solid #d9e1df;padding:22px;
border-radius:10px;break-inside:avoid}
p,small{color:#52676c;margin:4px 0 12px}
small{font-size:13px}
dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px;
margin:20px 0 0;border-top:1px solid #e1e8e6;padding-top:14px}
dt{font-size:14px;color:#52676c}
dd{font:bold 20px/1.6 Consolas,monospace;margin:0}
.chart{overflow:auto}
svg{display:block;width:100%;min-width:540px}
text{font:14px Consolas,monospace;fill:#52676c}
code{overflow-wrap:anywhere;font-size:13px}
@media print{body{background:white}main{padding:0}section{border-radius:0}}
"""


def _indices(points: list[EquityPoint]) -> list[int]:
    """Keep chronological bucket extremes for display. The score uses every point."""
    if len(points) <= 1024:
        return list(range(len(points)))
    step = (len(points) + 510) // 511
    indexes = {0, len(points) - 1}
    for start in range(0, len(points), step):
        group = range(start, min(start + step, len(points)))
        indexes.add(min(group, key=lambda i: points[i].equity_minor))
        indexes.add(max(group, key=lambda i: points[i].equity_minor))
    return sorted(indexes)


def _chart(points: list[EquityPoint]) -> str:
    start = points[0].equity_minor
    lo = min(p.equity_minor for p in points)
    hi = max(p.equity_minor for p in points)
    if lo == hi:
        hi += 1
        lo -= 1
    path = []
    for i in _indices(points):
        x = 112 + 814 * i / (len(points) - 1)
        y = 180 - 156 * (points[i].equity_minor - lo) / (hi - lo)
        path.append(f"{x:.2f},{y:.2f}")
    guides = []
    for i in range(5):
        y = 24 + i * 39
        value = ((hi - start) * 4 - i * (hi - lo)) / (4 * start)
        guides.append(
            f'<path d="M112 {y}H926" stroke="#dce5e3"/>'
            f'<text x="100" y="{y + 5}" text-anchor="end">{value:.4%}</text>'
        )
    zero = 180 - 156 * (start - lo) / (hi - lo)
    return f"""<div class="chart"><svg viewBox="0 0 950 220" role="img"
aria-label="相对初始权益的累计收益率随逻辑时间变化">
{''.join(guides)}
<path d="M112 {zero:.2f}H926" stroke="#718f95" stroke-dasharray="5 4"/>
<polyline points="{' '.join(path)}" stroke="#087e70" stroke-width="2" fill="none"/>
<text x="112" y="207">tick {points[0].tick}</text>
<text x="926" y="207" text-anchor="end">tick {points[-1].tick}</text>
</svg></div>"""


def _panel(name: str, points: list[EquityPoint], scores: EvaluationResult) -> str:
    audit_metrics(points, scores)
    metrics = (
        ("总收益率", scores.total_return), ("最大回撤", scores.maximum_drawdown),
        ("周期波动率", scores.period_volatility), ("下行偏差", scores.downside_deviation),
        ("正收益周期占比", scores.positive_period_ratio),
    )
    rows = "".join(
        f"<div><dt>{label}</dt><dd>{value:.4%}</dd></div>" for label, value in metrics
    )
    return f"""<section><h2>{escape(name)}</h2>
<p>累计收益率 · 每 {scores.period_ticks} tick 采样，共 {len(points):,} 个观测值</p>
{_chart(points)}
<small>初始权益 {scores.initial_equity_minor:,} · 期末权益 {scores.final_equity_minor:,}
（最小货币单位）</small><dl>{rows}</dl></section>"""


def write_report(database: Path, output: Path) -> dict[str, object]:
    """Read authoritative samples, never trust a supplied score or report file."""
    if output.suffix.lower() != ".html":
        raise ValueError("report output must end in .html")
    with closing(_HybridReadStore(database.resolve(strict=True))) as store:
        records = store.list_runs()
        if len(records) != 1:
            raise ValueError("expected a single experiment")
        run_id = str(records[0]["run_id"])
        run = RunManager(store).get_run(run_id)
        if run.status is not RunStatus.COMPLETED or not run._participant_ids:
            raise ValueError("report requires a completed experiment with participants")
        panels = []
        for name in sorted(run._participant_ids):
            points = [s.point for s in run.equity_samples(name)]
            panels.append(_panel(name, points, run.evaluate_participant(name)))
        head = store.timeline_head_sequence(run_id)
        fingerprint = stream_state_fingerprint(run)
    document = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>MarketWorld · 实验报告</title><style>{STYLE}</style><main>
<header><b>MARKETWORLD / 实验报告</b><h1>{escape(run_id)}</h1>
数据库恢复与指标复算通过 · {len(panels)} 名参与者 · 时间线序号 {head:,}</header>
{''.join(panels)}
<footer>状态指纹 SHA-256<br><code>{fingerprint}</code>
<p>按全部权益样本计算，周期指标未年化。各图纵轴独立，虚线表示零收益。超过 1,024 个观测值时，
曲线按时间分段保留极值和首尾点。仅供实验管理者查看。</p></footer>
</main></html>"""
    with output.open("x", encoding="utf-8") as stream:
        stream.write(document)
    return {"run_id": run_id, "head_sequence": head, "state_fingerprint": fingerprint,
            "participants": len(panels), "output": str(output)}
