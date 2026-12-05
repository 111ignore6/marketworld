"""Small, dependency-free statistics for reproducible performance experiments.

The module deliberately separates descriptive summaries from bootstrap work.
Callers must opt into resampling so a large raw latency vector cannot trigger
an unexpectedly expensive analysis as a side effect of computing summaries.
"""

from __future__ import annotations

import math
import random
import statistics
from collections.abc import Sequence
from typing import Literal

Statistic = Literal["mean", "median", "p95", "p99"]
_QUANTILES: dict[Statistic, float | None] = {
    "mean": None,
    "median": 0.5,
    "p95": 0.95,
    "p99": 0.99,
}
_P99 = 0.99


def _samples(values: Sequence[int | float], *, name: str = "samples") -> list[float]:
    result: list[float] = []
    for index, value in enumerate(values):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"{name}[{index}] must be an integer or float")
        converted = float(value)
        if not math.isfinite(converted):
            raise ValueError(f"{name}[{index}] must be finite")
        result.append(converted)
    return result


def _validate_cv_thresholds(
    *,
    absolute_mean_epsilon: float,
    relative_mean_epsilon: float,
) -> None:
    for name, epsilon in (
        ("absolute_mean_epsilon", absolute_mean_epsilon),
        ("relative_mean_epsilon", relative_mean_epsilon),
    ):
        if (
            isinstance(epsilon, bool)
            or not isinstance(epsilon, (int, float))
            or not math.isfinite(epsilon)
            or epsilon < 0
        ):
            raise ValueError(f"{name} must be finite and nonnegative")


def _validate_policy(
    *,
    min_tail_observations: int,
    min_bootstrap_resamples: int,
    min_independent_units: int,
) -> None:
    if (
        isinstance(min_tail_observations, bool)
        or not isinstance(min_tail_observations, int)
        or min_tail_observations < 1
    ):
        raise ValueError("min_tail_observations must be a positive integer")
    if (
        isinstance(min_bootstrap_resamples, bool)
        or not isinstance(min_bootstrap_resamples, int)
        or min_bootstrap_resamples < 1
    ):
        raise ValueError("min_bootstrap_resamples must be a positive integer")
    if (
        isinstance(min_independent_units, bool)
        or not isinstance(min_independent_units, int)
        or min_independent_units < 1
    ):
        raise ValueError("min_independent_units must be a positive integer")


def _nearest_rank(values: Sequence[float], probability: float) -> float:
    """Return the nearest-rank quantile (ceil(p*n), one-based rank)."""
    if not values:
        raise ValueError("quantile requires at least one sample")
    if not 0 <= probability <= 1:
        raise ValueError("probability must be between 0 and 1")
    ordered = sorted(values)
    rank = max(1, math.ceil(probability * len(ordered)))
    return ordered[min(rank - 1, len(ordered) - 1)]


def _linear_quantile(values: Sequence[float], probability: float) -> float:
    """Return a linearly interpolated (type-7) quantile for bootstrap limits."""
    if not values:
        raise ValueError("quantile requires at least one sample")
    if not 0 <= probability <= 1:
        raise ValueError("probability must be between 0 and 1")
    ordered = sorted(values)
    position = probability * (len(ordered) - 1)
    lower = math.floor(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] + weight * (ordered[upper] - ordered[lower])


def _estimate(values: Sequence[float], statistic: Statistic) -> float:
    if statistic == "mean":
        return math.fsum(values) / len(values)
    probability = _QUANTILES[statistic]
    if probability is None:
        raise ValueError(f"unsupported statistic: {statistic}")
    return _nearest_rank(values, probability)


def coefficient_of_variation(
    values: Sequence[int | float],
    *,
    absolute_mean_epsilon: float = 1e-12,
    relative_mean_epsilon: float = 1e-9,
) -> float:
    """Return sample standard deviation divided by mean for nonnegative data.

    This function cannot determine whether the caller's measurement scale has
    a meaningful zero. Callers should only interpret the result for ratio-scale
    metrics. Signed values and means close to zero are rejected explicitly.
    """
    _validate_cv_thresholds(
        absolute_mean_epsilon=absolute_mean_epsilon,
        relative_mean_epsilon=relative_mean_epsilon,
    )
    samples = _samples(values)
    if len(samples) < 2:
        raise ValueError("CV requires at least two finite observations")
    if any(value < 0 for value in samples):
        raise ValueError("CV is undefined for negative or signed observations")
    mean = math.fsum(samples) / len(samples)
    scale = max(samples)
    near_zero_threshold = max(absolute_mean_epsilon, relative_mean_epsilon * scale)
    if abs(mean) <= near_zero_threshold:
        raise ValueError(
            "CV is unreliable because the mean is at or near zero "
            f"(threshold={near_zero_threshold:g})"
        )
    return statistics.stdev(samples) / mean


def describe_samples(
    values: Sequence[int | float],
    *,
    min_tail_observations: int = 100,
    cv_absolute_mean_epsilon: float = 1e-12,
    cv_relative_mean_epsilon: float = 1e-9,
) -> dict[str, object]:
    """Return JSON-serializable descriptive statistics for finite observations.

    Empty input is represented with null estimates and an explanatory warning.
    P50/P95/P99 use nearest-rank quantiles. The P99 tail-count threshold is a
    diagnostic policy, not a universal statistical sufficiency theorem.
    """
    if (
        isinstance(min_tail_observations, bool)
        or not isinstance(min_tail_observations, int)
        or min_tail_observations < 1
    ):
        raise ValueError("min_tail_observations must be a positive integer")
    _validate_cv_thresholds(
        absolute_mean_epsilon=cv_absolute_mean_epsilon,
        relative_mean_epsilon=cv_relative_mean_epsilon,
    )
    samples = _samples(values)
    warnings: list[str] = []
    if not samples:
        return {
            "n": 0,
            "mean": None,
            "median": None,
            "sample_stddev": None,
            "cv": None,
            "cv_status": "unavailable",
            "cv_assumption": (
                "CV is sample standard deviation / mean and is meaningful only "
                "for ratio-scale metrics with a meaningful zero."
            ),
            "mad": None,
            "iqr": None,
            "p50": None,
            "p95": None,
            "p99": None,
            "max": None,
            "percentile_method": "nearest-rank: ceil(p*n), one-based rank",
            "p99_expected_tail_observations": 0.0,
            "p99_min_tail_observations": min_tail_observations,
            "p99_status": "unavailable",
            "p99_policy_note": (
                "The minimum expected tail count is a diagnostic policy, "
                "not a universal guarantee of quantile accuracy."
            ),
            "warnings": ["No observations were supplied."],
        }

    n = len(samples)
    mean = math.fsum(samples) / n
    median = statistics.median(samples)
    sample_stddev = statistics.stdev(samples) if n >= 2 else None
    mad = statistics.median(abs(value - median) for value in samples)
    ordered = sorted(samples)
    q1 = _linear_quantile(ordered, 0.25)
    q3 = _linear_quantile(ordered, 0.75)

    cv: float | None = None
    cv_status = "available_if_ratio_scale"
    try:
        cv = coefficient_of_variation(
            samples,
            absolute_mean_epsilon=cv_absolute_mean_epsilon,
            relative_mean_epsilon=cv_relative_mean_epsilon,
        )
    except ValueError as exc:
        cv_status = "unavailable"
        warnings.append(str(exc))

    expected_p99_tail = n * (1.0 - _P99)
    p99_status = (
        "minimum_tail_count_met"
        if expected_p99_tail >= min_tail_observations
        else "under_sampled"
    )
    if p99_status == "under_sampled":
        warnings.append(
            "P99 is exploratory: expected upper-tail observations "
            f"({expected_p99_tail:.2f}) are below the diagnostic threshold "
            f"({min_tail_observations}). Meeting this threshold is not a universal "
            "guarantee of quantile accuracy."
        )
    if n < 10:
        warnings.append("Fewer than 10 observations; spread and quantiles are unstable.")
    if sample_stddev is None:
        warnings.append("Sample standard deviation requires at least two observations.")

    return {
        "n": n,
        "mean": mean,
        "median": median,
        "sample_stddev": sample_stddev,
        "cv": cv,
        "cv_status": cv_status,
        "cv_assumption": (
            "CV is sample standard deviation / mean and is meaningful only "
            "for ratio-scale metrics with a meaningful zero."
        ),
        "mad": mad,
        "iqr": q3 - q1,
        "p50": _nearest_rank(ordered, 0.50),
        "p95": _nearest_rank(ordered, 0.95),
        "p99": _nearest_rank(ordered, 0.99),
        "max": max(samples),
        "percentile_method": "nearest-rank: ceil(p*n), one-based rank",
        "p99_expected_tail_observations": expected_p99_tail,
        "p99_min_tail_observations": min_tail_observations,
        "p99_status": p99_status,
        "p99_policy_note": (
            "The minimum expected tail count is a diagnostic policy, "
            "not a universal guarantee of quantile accuracy."
        ),
        "warnings": warnings,
    }


def _bootstrap_warnings(
    *,
    n: int,
    statistic: Statistic,
    resamples: int,
    min_bootstrap_resamples: int,
    min_tail_observations: int,
    min_independent_units: int,
    unit_label: str,
) -> list[str]:
    warnings: list[str] = []
    if n < min_independent_units:
        warnings.append(
            "small_sample_exploratory: only "
            f"{n} independent {unit_label}; below the diagnostic policy threshold "
            f"of {min_independent_units}. Bootstrap resamples ({resamples}) do not "
            f"increase the number of independent {unit_label}."
        )
    if n < 3:
        warnings.append(
            "very_weak_evidence: fewer than 3 independent "
            f"{unit_label}; this interval is based on very weak evidence, regardless "
            "of the bootstrap resample count."
        )
    if resamples < min_bootstrap_resamples:
        warnings.append(
            f"Only {resamples} bootstrap resamples; below the diagnostic policy "
            f"threshold {min_bootstrap_resamples}."
        )
    probability = _QUANTILES[statistic]
    if probability is not None and probability > 0:
        expected_tail = n * (1.0 - probability)
        if expected_tail < min_tail_observations:
            warnings.append(
                f"P{int(probability * 100)} bootstrap is exploratory: expected "
                f"upper-tail observations ({expected_tail:.2f}) are below the "
                f"diagnostic threshold ({min_tail_observations}); this threshold "
                "is not a universal guarantee of quantile accuracy."
            )
    return warnings


def _validate_bootstrap_options(
    *,
    confidence_level: float,
    resamples: int,
    min_bootstrap_resamples: int,
    min_tail_observations: int,
    min_independent_units: int,
    seed: int,
) -> None:
    if not math.isfinite(confidence_level) or not 0 < confidence_level < 1:
        raise ValueError("confidence_level must be finite and strictly between 0 and 1")
    if isinstance(resamples, bool) or not isinstance(resamples, int) or resamples < 1:
        raise ValueError("resamples must be a positive integer")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError("seed must be an integer")
    _validate_policy(
        min_tail_observations=min_tail_observations,
        min_bootstrap_resamples=min_bootstrap_resamples,
        min_independent_units=min_independent_units,
    )


def _interval(
    estimates: Sequence[float],
    *,
    estimate: float,
    sample_size: int,
    statistic: Statistic,
    confidence_level: float,
    resamples: int,
    min_bootstrap_resamples: int,
    min_tail_observations: int,
    min_independent_units: int,
    unit_label: str,
) -> dict[str, object]:
    alpha = 1.0 - confidence_level
    return {
        "estimate": estimate,
        "lower": _linear_quantile(estimates, alpha / 2.0),
        "upper": _linear_quantile(estimates, 1.0 - alpha / 2.0),
        "statistic": statistic,
        "confidence_level": confidence_level,
        "sample_size": sample_size,
        "independent_units": sample_size,
        "resamples": resamples,
        "min_independent_units_policy": min_independent_units,
        "method": "percentile bootstrap; type-7 linear interpolation for CI bounds",
        "warnings": _bootstrap_warnings(
            n=sample_size,
            statistic=statistic,
            resamples=resamples,
            min_bootstrap_resamples=min_bootstrap_resamples,
            min_tail_observations=min_tail_observations,
            min_independent_units=min_independent_units,
            unit_label=unit_label,
        ),
    }


def bootstrap_ci(
    values: Sequence[int | float],
    *,
    statistic: Statistic = "mean",
    confidence_level: float = 0.95,
    resamples: int = 2_000,
    seed: int = 0,
    min_bootstrap_resamples: int = 1_000,
    min_tail_observations: int = 100,
    min_independent_units: int = 10,
) -> dict[str, object]:
    """Estimate a percentile-bootstrap CI for one statistic.

    The input should be independent experimental units, not adjacent samples
    from the same run unless the caller intentionally models them as independent.
    Results with fewer than ``min_independent_units`` observations are marked
    exploratory. Increasing bootstrap resamples does not increase the number
    of independent observations.
    """
    samples = _samples(values)
    if len(samples) < 2:
        raise ValueError("bootstrap CI requires at least two observations")
    if statistic not in _QUANTILES:
        raise ValueError(f"unsupported statistic: {statistic}")
    _validate_bootstrap_options(
        confidence_level=confidence_level,
        resamples=resamples,
        min_bootstrap_resamples=min_bootstrap_resamples,
        min_tail_observations=min_tail_observations,
        min_independent_units=min_independent_units,
        seed=seed,
    )

    generator = random.Random(seed)
    estimates = [
        _estimate(generator.choices(samples, k=len(samples)), statistic)
        for _ in range(resamples)
    ]
    return _interval(
        estimates,
        estimate=_estimate(samples, statistic),
        sample_size=len(samples),
        statistic=statistic,
        confidence_level=confidence_level,
        resamples=resamples,
        min_bootstrap_resamples=min_bootstrap_resamples,
        min_tail_observations=min_tail_observations,
        min_independent_units=min_independent_units,
        unit_label="observations",
    )


def paired_bootstrap_difference(
    reference: Sequence[int | float],
    candidate: Sequence[int | float],
    *,
    statistic: Statistic = "mean",
    confidence_level: float = 0.95,
    resamples: int = 2_000,
    seed: int = 0,
    min_bootstrap_resamples: int = 1_000,
    min_tail_observations: int = 100,
    min_independent_units: int = 10,
) -> dict[str, object]:
    """Return a paired CI for ``statistic(candidate) - statistic(reference)``.

    Each bootstrap draw resamples aligned experimental units, preserving the
    pairing between candidate and reference. It does not treat observations
    within one run as independent replicates unless supplied that way.
    The small-sample policy counts paired experimental units, not the number
    of bootstrap draws.
    """
    reference_samples = _samples(reference, name="reference")
    candidate_samples = _samples(candidate, name="candidate")
    if len(reference_samples) != len(candidate_samples):
        raise ValueError("paired bootstrap requires equal-length inputs")
    if len(reference_samples) < 2:
        raise ValueError("paired bootstrap requires at least two paired observations")
    if statistic not in _QUANTILES:
        raise ValueError(f"unsupported statistic: {statistic}")
    _validate_bootstrap_options(
        confidence_level=confidence_level,
        resamples=resamples,
        min_bootstrap_resamples=min_bootstrap_resamples,
        min_tail_observations=min_tail_observations,
        min_independent_units=min_independent_units,
        seed=seed,
    )

    n = len(reference_samples)
    generator = random.Random(seed)
    estimates: list[float] = []
    for _ in range(resamples):
        indices = [generator.randrange(n) for _ in range(n)]
        reference_draw = [reference_samples[index] for index in indices]
        candidate_draw = [candidate_samples[index] for index in indices]
        estimates.append(
            _estimate(candidate_draw, statistic) - _estimate(reference_draw, statistic)
        )
    estimate = _estimate(candidate_samples, statistic) - _estimate(
        reference_samples, statistic
    )
    result = _interval(
        estimates,
        estimate=estimate,
        sample_size=n,
        statistic=statistic,
        confidence_level=confidence_level,
        resamples=resamples,
        min_bootstrap_resamples=min_bootstrap_resamples,
        min_tail_observations=min_tail_observations,
        min_independent_units=min_independent_units,
        unit_label="paired units",
    )
    result["comparison"] = "candidate - reference"
    result["paired_units"] = n
    return result
