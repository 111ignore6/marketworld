from __future__ import annotations

import math

import pytest

from marketworld.benchmarks.statistical_observatory import (
    bootstrap_ci,
    coefficient_of_variation,
    describe_samples,
    paired_bootstrap_difference,
)


def test_description_reports_descriptive_and_robust_statistics() -> None:
    result = describe_samples([1, 2, 3, 4])

    assert result["n"] == 4
    assert result["mean"] == pytest.approx(2.5)
    assert result["median"] == pytest.approx(2.5)
    assert result["sample_stddev"] == pytest.approx(math.sqrt(5 / 3))
    assert result["mad"] == pytest.approx(1.0)
    assert result["iqr"] == pytest.approx(1.5)
    # Nearest-rank P50 uses ceil(p*n), so it is distinct from median for even n.
    assert result["p50"] == 2.0
    assert result["p95"] == 4.0
    assert result["p99"] == 4.0
    assert result["max"] == 4.0
    assert result["percentile_method"] == "nearest-rank: ceil(p*n), one-based rank"


def test_mad_and_iqr_remain_robust_to_a_large_outlier() -> None:
    result = describe_samples([1, 1, 1, 1, 1_000])

    assert result["median"] == 1.0
    assert result["mad"] == 0.0
    assert result["iqr"] == 0.0
    assert result["sample_stddev"] > 400


def test_empty_description_is_json_safe_and_explicit() -> None:
    result = describe_samples([])

    assert result["n"] == 0
    assert result["mean"] is None
    assert result["p99"] is None
    assert result["p99_status"] == "unavailable"
    assert result["warnings"] == ["No observations were supplied."]


def test_single_sample_has_no_sample_standard_deviation_or_cv() -> None:
    result = describe_samples([5])

    assert result["sample_stddev"] is None
    assert result["cv"] is None
    assert result["cv_status"] == "unavailable"
    assert any("at least two" in str(warning) for warning in result["warnings"])


def test_cv_uses_sample_standard_deviation_for_nonnegative_ratio_data() -> None:
    assert coefficient_of_variation([1, 2, 3]) == pytest.approx(0.5)
    assert describe_samples([1, 2, 3])["cv"] == pytest.approx(0.5)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ([-1, 1], "negative or signed"),
        ([0, 0], "near zero"),
        ([1e-15, 2e-15], "near zero"),
        ([1], "at least two"),
    ],
)
def test_cv_rejects_signed_near_zero_or_insufficient_samples(
    values: list[float], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        coefficient_of_variation(values)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_non_finite_observation_is_rejected_with_its_index(value: float) -> None:
    with pytest.raises(ValueError, match=r"samples\[1\].*finite"):
        describe_samples([1.0, value])


def test_non_numeric_observation_is_rejected_with_its_index() -> None:
    with pytest.raises(TypeError, match=r"samples\[1\].*integer or float"):
        describe_samples([1.0, "2"])  # type: ignore[list-item]


def test_p99_reports_expected_tail_count_and_under_sampling() -> None:
    result = describe_samples(list(range(395)))

    assert result["p99_expected_tail_observations"] == pytest.approx(3.95)
    assert result["p99_min_tail_observations"] == 100
    assert result["p99_status"] == "under_sampled"
    assert any("P99 is exploratory" in str(warning) for warning in result["warnings"])


def test_p99_threshold_is_configurable_and_not_called_reliable() -> None:
    result = describe_samples(list(range(100)), min_tail_observations=1)

    assert result["p99_status"] == "minimum_tail_count_met"
    assert not any("reliable" in str(warning).lower() for warning in result["warnings"])


@pytest.mark.parametrize("threshold", [1.5, True, 0, -1])
def test_description_rejects_non_positive_integer_p99_threshold(
    threshold: object,
) -> None:
    with pytest.raises(ValueError, match="min_tail_observations must be a positive integer"):
        describe_samples([1, 2], min_tail_observations=threshold)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        (
            {"cv_absolute_mean_epsilon": float("nan")},
            "absolute_mean_epsilon must be finite and nonnegative",
        ),
        (
            {"cv_relative_mean_epsilon": -1.0},
            "relative_mean_epsilon must be finite and nonnegative",
        ),
        (
            {"cv_absolute_mean_epsilon": True},
            "absolute_mean_epsilon must be finite and nonnegative",
        ),
    ],
)
def test_description_rejects_invalid_cv_threshold_configuration(
    kwargs: dict[str, object], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        describe_samples([1, 2], **kwargs)  # type: ignore[arg-type]


def test_bootstrap_ci_is_reproducible_and_warns_for_small_resample_count() -> None:
    first = bootstrap_ci([1, 2, 3, 4, 5], resamples=200, seed=19)
    second = bootstrap_ci([1, 2, 3, 4, 5], resamples=200, seed=19)

    assert first == second
    assert first["estimate"] == 3.0
    assert first["lower"] <= first["estimate"] <= first["upper"]
    assert any("below the diagnostic policy threshold" in str(w) for w in first["warnings"])


def test_bootstrap_flags_few_independent_observations_even_with_many_resamples() -> None:
    result = bootstrap_ci([10, 12], resamples=2_000, min_bootstrap_resamples=1_000)
    warnings = [str(warning) for warning in result["warnings"]]

    assert result["independent_units"] == 2
    assert result["resamples"] == 2_000
    assert result["min_independent_units_policy"] == 10
    assert any(warning.startswith("small_sample_exploratory:") for warning in warnings)
    assert any("2 independent observations" in warning for warning in warnings)
    assert any("resamples (2000) do not increase" in warning for warning in warnings)
    assert any(warning.startswith("very_weak_evidence:") for warning in warnings)


def test_small_sample_threshold_is_configurable_and_three_units_avoid_weak_label() -> None:
    result = bootstrap_ci(
        [1, 2, 3],
        resamples=20,
        min_bootstrap_resamples=20,
        min_tail_observations=1,
        min_independent_units=3,
    )

    warnings = [str(warning) for warning in result["warnings"]]
    assert result["min_independent_units_policy"] == 3
    assert not any(warning.startswith("small_sample_exploratory:") for warning in warnings)
    assert not any(warning.startswith("very_weak_evidence:") for warning in warnings)


def test_bootstrap_supports_p95_and_marks_sparse_tail() -> None:
    result = bootstrap_ci(
        list(range(400)),
        statistic="p95",
        resamples=20,
        min_bootstrap_resamples=20,
        min_tail_observations=100,
    )

    assert result["statistic"] == "p95"
    assert result["estimate"] == 379.0
    assert any("expected upper-tail observations" in str(w) for w in result["warnings"])


def test_bootstrap_rejects_empty_and_single_observation_samples() -> None:
    with pytest.raises(ValueError, match="at least two"):
        bootstrap_ci([])
    with pytest.raises(ValueError, match="at least two"):
        bootstrap_ci([1])


def test_paired_bootstrap_difference_preserves_pairing_and_direction() -> None:
    result = paired_bootstrap_difference(
        [1, 2, 3, 4],
        [2, 3, 4, 5],
        statistic="p95",
        resamples=100,
        seed=7,
        min_bootstrap_resamples=100,
        min_tail_observations=1,
    )

    assert result["comparison"] == "candidate - reference"
    assert result["paired_units"] == 4
    assert result["estimate"] == 1.0
    assert result["lower"] == 1.0
    assert result["upper"] == 1.0


def test_paired_ci_warns_about_two_independent_units_not_resample_count() -> None:
    result = paired_bootstrap_difference(
        [10, 20],
        [11, 22],
        statistic="mean",
        resamples=2_000,
        min_bootstrap_resamples=1_000,
        seed=3,
    )
    warnings = [str(warning) for warning in result["warnings"]]

    assert result["paired_units"] == 2
    assert result["independent_units"] == 2
    assert result["resamples"] == 2_000
    assert any(warning.startswith("small_sample_exploratory:") for warning in warnings)
    assert any("2 independent paired units" in warning for warning in warnings)
    assert any("very weak evidence" in warning for warning in warnings)


def test_paired_bootstrap_rejects_unequal_or_too_short_inputs() -> None:
    with pytest.raises(ValueError, match="equal-length"):
        paired_bootstrap_difference([1, 2], [2])
    with pytest.raises(ValueError, match="at least two paired"):
        paired_bootstrap_difference([1], [2])


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"confidence_level": 1.0}, "strictly between"),
        ({"resamples": 0}, "resamples must be a positive integer"),
        ({"min_bootstrap_resamples": 0}, "min_bootstrap_resamples must be a positive integer"),
        ({"min_independent_units": 0}, "min_independent_units must be a positive integer"),
        ({"min_tail_observations": 0}, "min_tail_observations must be a positive integer"),
        ({"seed": 1.5}, "seed must be an integer"),
    ],
)
def test_bootstrap_rejects_invalid_policy_options(
    kwargs: dict[str, object], message: str
) -> None:
    with pytest.raises((TypeError, ValueError), match=message):
        bootstrap_ci([1, 2], **kwargs)  # type: ignore[arg-type]
