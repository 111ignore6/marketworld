import pytest

from marketworld.evaluation.metrics import (
    EquityPoint,
    EvaluationInputError,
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
    assert result.period_ticks == 1
    assert result.metric_version == "marketworld-equity-v1"


def test_monotonic_curve_has_zero_drawdown_and_downside_deviation() -> None:
    result = evaluate_equity_curve(
        [EquityPoint(0, 100), EquityPoint(2, 110), EquityPoint(4, 121)]
    )
    assert result.maximum_drawdown == 0
    assert result.downside_deviation == 0
    assert result.positive_period_ratio == 1
    assert result.period_ticks == 2


def test_terminal_zero_equity_is_a_total_loss() -> None:
    result = evaluate_equity_curve([EquityPoint(0, 100), EquityPoint(10, 0)])
    assert result.total_return == -1
    assert result.maximum_drawdown == 1


def test_rejects_non_increasing_ticks() -> None:
    with pytest.raises(EvaluationInputError, match="strictly increasing"):
        evaluate_equity_curve([EquityPoint(1, 100), EquityPoint(1, 110)])


def test_rejects_irregular_observation_intervals() -> None:
    with pytest.raises(EvaluationInputError, match="equally spaced"):
        evaluate_equity_curve(
            [EquityPoint(0, 100), EquityPoint(1, 110), EquityPoint(3, 120)]
        )


def test_rejects_non_integer_equity_values() -> None:
    with pytest.raises(ValueError, match="integer"):
        EquityPoint(0, 100.5)  # type: ignore[arg-type]


def test_rejects_zero_initial_equity() -> None:
    with pytest.raises(EvaluationInputError, match="initial equity"):
        evaluate_equity_curve([EquityPoint(0, 0), EquityPoint(1, 10)])


def test_rejects_return_after_zero_equity() -> None:
    with pytest.raises(EvaluationInputError, match="after equity reaches zero"):
        evaluate_equity_curve(
            [EquityPoint(0, 100), EquityPoint(1, 0), EquityPoint(2, 10)]
        )


@pytest.mark.parametrize("field", [
    "total_return", "maximum_drawdown", "period_volatility",
    "downside_deviation", "positive_period_ratio", "period_count",
])
def test_decimal_audit_detects_individual_score_changes(field: str) -> None:
    from dataclasses import replace

    from marketworld.evaluation.audit import audit_metrics

    points = [EquityPoint(i * 15, n) for i, n in enumerate((100, 130, 95, 101, 0))]
    score = evaluate_equity_curve(points)
    audit_metrics(points, score)
    with pytest.raises(ValueError, match="differs|metadata"):
        audit_metrics(points, replace(score, **{field: getattr(score, field) + 1}))


def test_decimal_audit_rejects_invalid_grids_and_undefined_returns() -> None:
    from marketworld.evaluation.audit import audit_metrics

    points = [EquityPoint(i, n) for i, n in enumerate((100, 90, 120))]
    score = evaluate_equity_curve(points)
    with pytest.raises(ValueError, match="grid"):
        audit_metrics([*points[:2], EquityPoint(4, 120)], score)
    with pytest.raises(ValueError, match="undefined"):
        audit_metrics([points[0], EquityPoint(1, 0), points[2]], score)


def test_offline_equity_plot_preserves_extremes_and_escapes_labels() -> None:
    from marketworld.evaluation.html_report import _indices, _panel

    points = [EquityPoint(i, 100) for i in range(5000)]
    points[101] = EquityPoint(101, 50)
    points[102] = EquityPoint(102, 200)
    indexes = _indices(points)
    assert {0, 101, 102, 4999} <= set(indexes)
    assert len(indexes) <= 1024
    assert indexes == sorted(set(indexes))
    panel = _panel("<script>", points, evaluate_equity_curve(points))
    assert "&lt;script&gt;" in panel and "<script>" not in panel
    flat = [EquityPoint(0, 1), EquityPoint(1, 1)]
    assert "0.0000%" in _panel("flat", flat, evaluate_equity_curve(flat))
