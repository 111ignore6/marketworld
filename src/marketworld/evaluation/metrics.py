"""Versioned metrics computed from marked-to-market equity curves.

The evaluator reports independent dimensions. It does not rank participants,
normalize against a cohort, or silently combine metrics into one score.
"""

import dataclasses
import math
import statistics
import typing

MetricDirection = typing.Literal["higher_is_better", "lower_is_better"]


@dataclasses.dataclass(frozen=True, slots=True)
class EquityPoint:
    """Participant portfolio equity at one logical simulation tick."""

    tick: int
    equity_minor: int

    def __post_init__(self) -> None:
        if isinstance(self.tick, bool) or not isinstance(self.tick, int):
            raise ValueError("tick must be an integer")
        if isinstance(self.equity_minor, bool) or not isinstance(self.equity_minor, int):
            raise ValueError("equity must be an integer number of currency minor units")
        if self.tick < 0:
            raise ValueError("tick must be non-negative")
        if self.equity_minor < 0:
            raise ValueError("equity cannot be negative")


@dataclasses.dataclass(frozen=True, slots=True)
class MetricDefinition:
    metric_id: str
    version: int
    direction: MetricDirection
    unit: str
    formula: str
    interpretation: str


@dataclasses.dataclass(frozen=True, slots=True)
class EvaluationResult:
    metric_version: str
    observation_count: int
    period_count: int
    period_ticks: int
    start_tick: int
    end_tick: int
    initial_equity_minor: int
    final_equity_minor: int
    total_return: float
    maximum_drawdown: float
    period_volatility: float
    downside_deviation: float
    positive_period_ratio: float


METRIC_DEFINITIONS: tuple[MetricDefinition, ...] = (
    MetricDefinition(
        "total_return",
        1,
        "higher_is_better",
        "ratio",
        "(final_equity / initial_equity) - 1",
        "Cumulative portfolio return over the supplied observation window.",
    ),
    MetricDefinition(
        "maximum_drawdown",
        1,
        "lower_is_better",
        "ratio",
        "max_t((running_peak_t - equity_t) / running_peak_t)",
        "Largest peak-to-trough equity decline; reported as a non-negative magnitude.",
    ),
    MetricDefinition(
        "period_volatility",
        1,
        "lower_is_better",
        "ratio_per_observation",
        "population_standard_deviation(period_simple_returns)",
        "Dispersion of equally spaced per-observation simple returns; not annualized.",
    ),
    MetricDefinition(
        "downside_deviation",
        1,
        "lower_is_better",
        "ratio_per_observation",
        "sqrt(mean(min(period_return, 0)^2))",
        "Root-mean-square downside return with all periods in the denominator.",
    ),
    MetricDefinition(
        "positive_period_ratio",
        1,
        "higher_is_better",
        "ratio",
        "count(period_return > 0) / period_count",
        "Fraction of observation intervals with a strictly positive return.",
    ),
)


class EvaluationInputError(ValueError):
    """Raised when an equity curve cannot support unambiguous metric calculation."""


def evaluate_equity_curve(
    points: tuple[EquityPoint, ...] | list[EquityPoint],
) -> EvaluationResult:
    """Calculate independent return and risk metrics for one equity curve.

    Ticks must be strictly increasing and equally spaced. Initial equity must
    be positive. Volatility and downside deviation are per-observation
    statistics and are not annualized because the tick duration is not mapped
    to a real-world time unit here.
    """
    curve = tuple(points)
    if len(curve) < 2:
        raise EvaluationInputError("at least two equity observations are required")
    if curve[0].equity_minor <= 0:
        raise EvaluationInputError("initial equity must be positive")

    period_ticks = curve[1].tick - curve[0].tick
    if period_ticks <= 0:
        raise EvaluationInputError("equity observation ticks must be strictly increasing")
    if any(
        right.tick - left.tick != period_ticks
        for left, right in zip(curve, curve[1:], strict=False)
    ):
        raise EvaluationInputError("equity observation ticks must be equally spaced")

    returns: list[float] = []
    peak = curve[0].equity_minor
    maximum_drawdown = 0.0
    for previous, current in zip(curve, curve[1:], strict=False):
        if previous.equity_minor == 0:
            raise EvaluationInputError(
                "cannot calculate a subsequent simple return after equity reaches zero"
            )
        returns.append(
            (current.equity_minor - previous.equity_minor) / previous.equity_minor
        )
        peak = max(peak, current.equity_minor)
        maximum_drawdown = max(
            maximum_drawdown, (peak - current.equity_minor) / peak
        )

    volatility = statistics.pstdev(returns) if len(returns) > 1 else 0.0
    downside_squares = [min(value, 0.0) ** 2 for value in returns]
    downside_deviation = math.sqrt(math.fsum(downside_squares) / len(returns))
    positive_ratio = sum(value > 0 for value in returns) / len(returns)

    return EvaluationResult(
        metric_version="marketworld-equity-v1",
        observation_count=len(curve),
        period_count=len(returns),
        period_ticks=period_ticks,
        start_tick=curve[0].tick,
        end_tick=curve[-1].tick,
        initial_equity_minor=curve[0].equity_minor,
        final_equity_minor=curve[-1].equity_minor,
        total_return=(curve[-1].equity_minor / curve[0].equity_minor) - 1.0,
        maximum_drawdown=maximum_drawdown,
        period_volatility=volatility,
        downside_deviation=downside_deviation,
        positive_period_ratio=positive_ratio,
    )
