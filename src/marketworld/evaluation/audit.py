"""Independent decimal cross-check of v1 metrics from recovered integer equity."""

from collections.abc import Sequence
from decimal import Decimal, localcontext
from math import isclose

from marketworld.evaluation.metrics import EquityPoint, EvaluationResult


def audit_metrics(points: Sequence[EquityPoint], result: EvaluationResult) -> None:
    """Check sample metadata exactly and five reported binary64 ratios independently."""
    if len(points) < 2 or points[0].equity_minor <= 0:
        raise ValueError("undefined equity curve")
    interval = points[1].tick - points[0].tick
    if interval <= 0 or any(
        point.tick != points[0].tick + index * interval for index, point in enumerate(points)
    ):
        raise ValueError("invalid observation grid")
    if (
        result.metric_version != "marketworld-equity-v1"
        or result.start_tick != points[0].tick or result.end_tick != points[-1].tick
        or result.period_ticks != interval or result.observation_count != len(points)
        or result.period_count != len(points) - 1
        or result.initial_equity_minor != points[0].equity_minor
        or result.final_equity_minor != points[-1].equity_minor
    ):
        raise ValueError("equity metadata mismatch")
    with localcontext() as context:
        context.prec = 50
        start = Decimal(points[0].equity_minor)
        previous = peak = start
        drawdown = mean = m2 = downside = Decimal(0)
        gains = 0
        for count in range(1, len(points)):
            if not previous:
                raise ValueError("undefined equity curve")
            point = points[count]
            current = Decimal(point.equity_minor)
            change = (current - previous) / previous
            gains += current > previous
            if change < 0:
                downside += change * change
            peak = max(peak, current)
            drawdown = max(drawdown, (peak - current) / peak)
            delta = change - mean
            mean += delta / count
            m2 += delta * (change - mean)
            previous = current
        periods = len(points) - 1
        checks = {
            "total_return": (previous - start) / start,
            "maximum_drawdown": drawdown,
            "period_volatility": (m2 / periods).sqrt(),
            "downside_deviation": (downside / periods).sqrt(),
            "positive_period_ratio": Decimal(gains) / periods,
        }
        for name, expected in checks.items():
            actual = getattr(result, name)
            if not isclose(actual, float(expected), rel_tol=1e-12, abs_tol=2e-16):
                raise ValueError(f"independent equity calculation differs for {name}")
