import pytest

from marketworld.evaluation.metrics import (
    EvaluationInputError,
    EquityPoint,
    evaluate_equity_curve,
)


def test_evaluation_calculates_independent_return_and_risk_dimensions() -> None:
    result = evaluate_equity_curve(
        [
            EquityPoint(0, 10_000),
            EquityPoint(1, 11_000),
            EquityPoint(2, 9_900),
            EquityPoint(3, 10_890),
        ]
    )
    assert result.total_return == pytest.approx(0.089)
    assert result.maximum_drawdown == pytest.approx(0.10)
    assert result.positive_period_ratio == pytest.approx(2 / 3)
    assert result.period_volatility > 0
    assert result.downside_deviation > 0
    assert result.metric_version == "marketworld-equity-v1"


def test_monotonic_curve_has_zero_drawdown_and_downside_deviation() -> None:
    result = evaluate_equity_curve(
        [EquityPoint(0, 100), EquityPoint(1, 110), EquityPoint(2, 121)]
    )
    assert result.maximum_drawdown == 0
    assert result.downside_deviation == 0
    assert result.positive_period_ratio == 1


def test_terminal_zero_equity_is_a_total_loss() -> None:
    result = evaluate_equity_curve([EquityPoint(0, 100), EquityPoint(10, 0)])
    assert result.total_return == -1
    assert result.maximum_drawdown == 1


def test_rejects_non_increasing_ticks() -> None:
    with pytest.raises(EvaluationInputError, match="strictly increasing"):
        evaluate_equity_curve([EquityPoint(1, 100), EquityPoint(1, 110)])


def test_rejects_zero_initial_equity() -> None:
    with pytest.raises(EvaluationInputError, match="initial equity"):
        evaluate_equity_curve([EquityPoint(0, 0), EquityPoint(1, 10)])


def test_rejects_return_after_zero_equity() -> None:
    with pytest.raises(EvaluationInputError, match="after equity reaches zero"):
        evaluate_equity_curve(
            [EquityPoint(0, 100), EquityPoint(1, 0), EquityPoint(2, 10)]
        )
