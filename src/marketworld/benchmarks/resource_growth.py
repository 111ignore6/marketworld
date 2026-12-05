"""Exploratory growth models for independent resource benchmark runs.

This module uses only the Python standard library. It fits ordinary least
squares to caller-supplied observations and deliberately does not search for a
piecewise breakpoint. Results describe the observed scale range only; they are
not certification evidence and must not be extrapolated to million-scale
loads.

The CLI input contract is ``marketworld-resource-observations-v1``:

    {
      "schema": "marketworld-resource-observations-v1",
      "source": {"run_id": 17, "commit": "..."},
      "groups": [{"workload": "resting", "metric": "peak_rss_bytes",
                   "observations": [{"scale_n": 1000, "value": 1234,
                                     "run_order": 1}]}],
      "hinge_thresholds": [{"workload": "resting",
                            "metric": "peak_rss_bytes", "threshold": 10000}]
    }

``hinge_thresholds`` is optional. Each observation is one independent run;
``run_order`` is optional and is never inferred when omitted.

The CLI only checks that ``source`` is a non-empty JSON object; it does not
require or verify commit, platform, durability, seed, or machine metadata. A
group is keyed only by ``(workload, metric)``. Callers must split groups by all
conditions that should not be pooled and include sufficient provenance in
``source``. This tool does not validate run independence or environment parity.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

type Observation = (
    Mapping[str, object]
    | tuple[int | float, int | float]
    | tuple[int | float, int | float, int | None]
)
type GroupKey = tuple[str, str]

_Z_975 = 1.959963984540054
_MIN_DISTINCT_SCALES = 4
_MIN_REPEATS_AT_REPEATED_SCALE = 3
_EPSILON = 1e-12
OBSERVATIONS_SCHEMA = "marketworld-resource-observations-v1"
REPORT_SCHEMA = "marketworld-resource-growth-report-v1"


def analyze_resource_growth(
    groups: Mapping[GroupKey, Sequence[Observation]],
    *,
    hinge_thresholds: Mapping[GroupKey, int | float] | None = None,
) -> dict[str, object]:
    """Fit one linear model per ``(workload, metric)`` group.

    An observation is either ``(scale_n, value)``,
    ``(scale_n, value, run_order)``, or a mapping with ``scale_n`` and
    ``value`` keys and an optional ``run_order`` key. Each observation must
    represent one independent benchmark run. Repeated scale points are kept as
    separate runs, but a repeated scale needs at least three runs under this
    module's conservative replication policy.

    If a group has an explicitly supplied hinge threshold, the report also
    fits ``beta0 + beta1*n + beta2*max(0, n-threshold)``. The threshold is never
    inferred from the observations. Invalid groups are returned with an
    ``insufficient`` status rather than silently dropping observations.

    The grouping key contains only workload and metric. Callers must separate
    platform, commit, durability, codec, and other experimental conditions in
    distinct workload labels/groups or distinct calls. Independence and
    environment parity are caller-supplied assumptions, not validated here.

    ``run_order`` is used only for residual diagnostics. Missing, invalid, or
    duplicate order values make that diagnostic ``not_available``; the
    function does not infer execution order from input order or scale.
    """
    if not isinstance(groups, Mapping):
        raise TypeError("groups must map (workload, metric) keys to observations")
    thresholds = {} if hinge_thresholds is None else hinge_thresholds
    if not isinstance(thresholds, Mapping):
        raise TypeError("hinge_thresholds must be a mapping")
    unknown_thresholds = set(thresholds).difference(groups)
    if unknown_thresholds:
        raise ValueError(
            "hinge thresholds were supplied for unknown groups: "
            f"{sorted(unknown_thresholds, key=repr)!r}"
        )

    reports: list[dict[str, object]] = []
    for key in sorted(groups, key=repr):
        if (
            not isinstance(key, tuple)
            or len(key) != 2
            or any(not isinstance(part, str) or not part for part in key)
        ):
            raise TypeError("each group key must be a nonempty (workload, metric) pair")
        workload, metric = key
        raw_observations = groups[key]
        if isinstance(raw_observations, (str, bytes)) or not isinstance(
            raw_observations, Sequence
        ):
            raise TypeError(f"observations for {key!r} must be a sequence")

        observations, parse_errors = _parse_observations(raw_observations)
        scales = [item[0] for item in observations]
        values = [item[1] for item in observations]
        distinct_scales = sorted(set(scales))
        counts = Counter(scales)
        repeated_scales_below_policy = sorted(
            scale
            for scale, count in counts.items()
            if 1 < count < _MIN_REPEATS_AT_REPEATED_SCALE
        )
        reasons = list(parse_errors)
        if not observations:
            reasons.append("no_valid_observations")
        if len(distinct_scales) < _MIN_DISTINCT_SCALES:
            reasons.append(
                f"requires_at_least_{_MIN_DISTINCT_SCALES}_distinct_scales"
            )
        if repeated_scales_below_policy:
            reasons.append("repeated_scale_has_fewer_than_three_independent_runs")

        base: dict[str, object] = {
            "workload": workload,
            "metric": metric,
            "status": "insufficient" if reasons else "estimated",
            "inference_status": (
                "refused"
                if reasons
                else "exploratory_only_not_automatically_sufficient"
            ),
            "status_reasons": reasons,
            "observation_count": len(raw_observations),
            "valid_observation_count": len(observations),
            "distinct_scale_count": len(distinct_scales),
            "scale_range": (
                {"min": distinct_scales[0], "max": distinct_scales[-1]}
                if distinct_scales
                else None
            ),
            "replication_policy": {
                "repeated_scale_minimum_independent_runs": (
                    _MIN_REPEATS_AT_REPEATED_SCALE
                ),
                "note": (
                    "A policy gate, not a statistical sufficiency theorem. "
                    "The caller is responsible for supplying independent runs."
                ),
            },
            "applicability": {
                "scope": "descriptive interpolation within the observed scale range",
                "observed_range_only": True,
                "extrapolation_performed": False,
                "million_scale_certification": False,
                "million_scale_note": (
                    "This model does not certify or predict million-scale behavior. "
                    "That requires direct, controlled benchmark runs."
                ),
            },
        }

        if reasons:
            base["linear"] = None
            base["hinge"] = (
                {
                    "status": "insufficient",
                    "status_reasons": ["base_observation_group_is_insufficient"],
                }
                if key in thresholds
                else None
            )
            base["observation_diagnostics"] = {
                "status": "insufficient",
                "status_reasons": reasons,
            }
            reports.append(base)
            continue

        linear = _fit_model(
            scales,
            values,
            basis="linear",
            threshold=None,
            run_orders=[item[2] for item in observations],
        )
        base["linear"] = linear
        threshold_report: dict[str, object] | None = None
        if key in thresholds:
            threshold, error = _finite_number(thresholds[key], "hinge threshold")
            if error is not None or threshold is None or threshold < 0:
                threshold_report = {
                    "status": "insufficient",
                    "status_reasons": ["hinge_threshold_must_be_finite_nonnegative_number"],
                    "threshold_source": "caller_supplied",
                }
            else:
                threshold_report = _fit_hinge(
                    scales,
                    values,
                    threshold=threshold,
                    run_orders=[item[2] for item in observations],
                )
        base["hinge"] = threshold_report
        base["observation_diagnostics"] = linear["residual_diagnostics"]
        reports.append(base)

    return {
        "groups": reports,
        "modeling_policy": {
            "linear_form": "y = beta0 + beta1*n",
            "hinge_form": "y = beta0 + beta1*n + beta2*max(0, n-threshold)",
            "hinge_threshold_policy": "caller_supplied_only; no breakpoint search",
            "confidence_interval_policy": (
                "OLS standard errors with a normal 1.95996 multiplier; exploratory "
                "approximation, not a Student-t interval or guaranteed coverage."
            ),
            "diagnostic_policy": (
                "Curvature and step indicators are heuristics that add reminders; "
                "they never promote a candidate or replace direct benchmarks."
            ),
        },
    }


def build_resource_growth_report(payload: object) -> dict[str, object]:
    """Validate the stable JSON input contract and attach source metadata."""
    document = _json_object(payload, "input")
    _check_keys(
        document,
        "input",
        required={"schema", "source", "groups"},
        optional={"hinge_thresholds"},
    )
    if document.get("schema") != OBSERVATIONS_SCHEMA:
        raise ValueError(f"input schema must be {OBSERVATIONS_SCHEMA!r}")

    source = _json_object(document.get("source"), "source")
    if not source:
        raise ValueError("source metadata must be a non-empty JSON object")
    raw_groups = document.get("groups")
    if not isinstance(raw_groups, list) or not raw_groups:
        raise ValueError("groups must be a non-empty JSON array")

    groups: dict[GroupKey, list[Observation]] = {}
    for index, raw_group in enumerate(raw_groups):
        location = f"groups[{index}]"
        group = _json_object(raw_group, location)
        _check_keys(
            group,
            location,
            required={"workload", "metric", "observations"},
        )
        workload = _nonempty_string(group.get("workload"), f"{location}.workload")
        metric = _nonempty_string(group.get("metric"), f"{location}.metric")
        key = (workload, metric)
        if key in groups:
            raise ValueError(f"duplicate workload/metric group: {key!r}")
        raw_observations = group.get("observations")
        if not isinstance(raw_observations, list):
            raise ValueError(f"{location}.observations must be a JSON array")
        observations: list[Observation] = []
        for observation_index, raw_observation in enumerate(raw_observations):
            observation_location = f"{location}.observations[{observation_index}]"
            observation = _json_object(raw_observation, observation_location)
            _check_keys(
                observation,
                observation_location,
                required={"scale_n", "value"},
                optional={"run_order"},
            )
            _input_number(observation["scale_n"], f"{observation_location}.scale_n")
            _input_number(observation["value"], f"{observation_location}.value")
            if "run_order" in observation:
                _input_integer(
                    observation["run_order"],
                    f"{observation_location}.run_order",
                    minimum=0,
                )
            observations.append(observation)
        groups[key] = observations

    thresholds: dict[GroupKey, int | float] = {}
    raw_thresholds = document.get("hinge_thresholds", [])
    if not isinstance(raw_thresholds, list):
        raise ValueError("hinge_thresholds must be a JSON array")
    for index, raw_threshold in enumerate(raw_thresholds):
        location = f"hinge_thresholds[{index}]"
        item = _json_object(raw_threshold, location)
        _check_keys(
            item,
            location,
            required={"workload", "metric", "threshold"},
        )
        workload = _nonempty_string(item.get("workload"), f"{location}.workload")
        metric = _nonempty_string(item.get("metric"), f"{location}.metric")
        key = (workload, metric)
        if key in thresholds:
            raise ValueError(f"duplicate hinge threshold for group: {key!r}")
        if key not in groups:
            raise ValueError(f"hinge threshold references unknown group: {key!r}")
        thresholds[key] = _input_number(item.get("threshold"), f"{location}.threshold")

    analysis = analyze_resource_growth(groups, hinge_thresholds=thresholds)
    return {
        "schema": REPORT_SCHEMA,
        "source_schema": OBSERVATIONS_SCHEMA,
        "source": source,
        "groups": analysis["groups"],
        "modeling_policy": analysis["modeling_policy"],
    }


def _json_object(value: object, location: str) -> dict[str, Any]:
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise ValueError(f"{location} must be a JSON object with string keys")
    return value


def _check_keys(
    value: dict[str, Any],
    location: str,
    *,
    required: set[str],
    optional: set[str] | None = None,
) -> None:
    allowed = required | (optional or set())
    missing = required.difference(value)
    unknown = set(value).difference(allowed)
    if missing:
        raise ValueError(f"{location} is missing required fields: {sorted(missing)!r}")
    if unknown:
        raise ValueError(f"{location} has unknown fields: {sorted(unknown)!r}")


def _nonempty_string(value: object, location: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{location} must be a non-empty trimmed string")
    return value


def _input_number(value: object, location: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{location} must be an integer or float")
    try:
        converted = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError(f"{location} must be finite") from exc
    if not math.isfinite(converted):
        raise ValueError(f"{location} must be finite")
    return value


def _input_integer(value: object, location: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{location} must be an integer >= {minimum}")
    return value


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON numeric constant is not allowed: {value}")


def load_observations_input(path: Path) -> dict[str, Any]:
    """Load one UTF-8 JSON input document with non-standard numbers rejected."""
    try:
        payload = json.loads(
            path.read_text(encoding="utf-8"),
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, OSError) as exc:
        raise ValueError(f"cannot read valid UTF-8 JSON input {path}: {exc}") from exc
    return _json_object(payload, "input")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marketworld-resource-growth",
        description=(
            "Fit exploratory resource-growth models from independent run-level "
            "observations. Reports do not certify or extrapolate to million-scale loads."
        ),
    )
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        payload = load_observations_input(args.input)
        result = build_resource_growth_report(payload)
        rendered = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output is None:
            sys.stdout.write(rendered)
        else:
            try:
                with args.output.open("x", encoding="utf-8") as output_file:
                    output_file.write(rendered)
            except FileExistsError as exc:
                raise ValueError(f"output already exists: {args.output}") from exc
    except (OSError, TypeError, ValueError) as exc:
        print(f"marketworld-resource-growth: error: {exc}", file=sys.stderr)
        return 2
    return 0


def _parse_observations(
    raw_observations: Sequence[Observation],
) -> tuple[list[tuple[float, float, int | None]], list[str]]:
    parsed: list[tuple[float, float, int | None]] = []
    errors: list[str] = []
    for index, raw in enumerate(raw_observations):
        if isinstance(raw, Mapping):
            if "scale_n" not in raw or "value" not in raw:
                errors.append(f"observation_{index}_missing_scale_n_or_value")
                continue
            scale_value, value_value = raw["scale_n"], raw["value"]
            order_value = raw.get("run_order")
        elif isinstance(raw, tuple) and len(raw) in (2, 3):
            scale_value, value_value = raw[0], raw[1]
            order_value = raw[2] if len(raw) == 3 else None
        else:
            errors.append(f"observation_{index}_must_be_mapping_or_2_or_3_tuple")
            continue

        scale, scale_error = _finite_number(scale_value, f"observation_{index}_scale_n")
        value, value_error = _finite_number(value_value, f"observation_{index}_value")
        if scale_error is not None:
            errors.append(scale_error)
        elif scale is not None and scale < 0:
            errors.append(f"observation_{index}_scale_n_must_be_nonnegative")
        if value_error is not None:
            errors.append(value_error)
        if scale_error is not None or value_error is not None or scale is None or value is None:
            continue
        if scale < 0:
            continue

        order: int | None = None
        if order_value is not None:
            if (
                isinstance(order_value, bool)
                or not isinstance(order_value, int)
                or order_value < 0
            ):
                order = None
            else:
                order = order_value
        parsed.append((scale, value, order))
    return parsed, errors


def _finite_number(value: object, name: str) -> tuple[float | None, str | None]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, f"{name}_must_be_integer_or_float"
    try:
        converted = float(value)
    except (OverflowError, ValueError):
        return None, f"{name}_must_be_finite"
    if not math.isfinite(converted):
        return None, f"{name}_must_be_finite"
    return converted, None


def _fit_hinge(
    scales: Sequence[float],
    values: Sequence[float],
    *,
    threshold: float,
    run_orders: Sequence[int | None],
) -> dict[str, object]:
    distinct = sorted(set(scales))
    left_count = sum(scale <= threshold for scale in distinct)
    right_count = sum(scale > threshold for scale in distinct)
    if left_count < 2 or right_count < 2:
        return {
            "status": "insufficient",
            "status_reasons": [
                "hinge_threshold_needs_at_least_two_distinct_scales_on_each_side"
            ],
            "threshold": threshold,
            "threshold_source": "caller_supplied",
        }
    return _fit_model(
        scales,
        values,
        basis="hinge",
        threshold=threshold,
        run_orders=run_orders,
    )


def _fit_model(
    scales: Sequence[float],
    values: Sequence[float],
    *,
    basis: str,
    threshold: float | None,
    run_orders: Sequence[int | None],
) -> dict[str, object]:
    count = len(scales)
    x_mean = math.fsum(scales) / count
    x_scale = max(scales) - min(scales)
    if x_scale <= 0:
        return {"status": "insufficient", "status_reasons": ["rank_deficient_design"]}
    x_basis = [(scale - x_mean) / x_scale for scale in scales]

    if basis == "linear":
        raw_hinge = [0.0] * count
        h_mean = 0.0
        design = [[1.0, x] for x in x_basis]
        parameter_count = 2
    elif basis == "hinge" and threshold is not None:
        raw_hinge = [max(0.0, scale - threshold) for scale in scales]
        h_mean = math.fsum(raw_hinge) / count
        h_basis = [(value - h_mean) / x_scale for value in raw_hinge]
        design = [[1.0, x, h] for x, h in zip(x_basis, h_basis, strict=True)]
        parameter_count = 3
    else:
        raise ValueError("invalid model basis")

    if count <= parameter_count:
        return {
            "status": "insufficient",
            "status_reasons": ["no_residual_degrees_of_freedom"],
        }

    xtx = [
        [math.fsum(row[i] * row[j] for row in design) for j in range(parameter_count)]
        for i in range(parameter_count)
    ]
    inverse = _inverse(xtx)
    if inverse is None:
        return {"status": "insufficient", "status_reasons": ["rank_deficient_design"]}
    xty = [
        math.fsum(row[i] * value for row, value in zip(design, values, strict=True))
        for i in range(parameter_count)
    ]
    scaled_parameters = [
        math.fsum(inverse[i][j] * xty[j] for j in range(parameter_count))
        for i in range(parameter_count)
    ]
    predictions = [
        math.fsum(coefficient * basis_value for coefficient, basis_value in zip(
            scaled_parameters, row, strict=True,
        ))
        for row in design
    ]
    residuals = [value - prediction for value, prediction in zip(
        values, predictions, strict=True,
    )]
    sse = math.fsum(residual * residual for residual in residuals)
    degrees = count - parameter_count
    residual_variance = sse / degrees
    residual_rmse = math.sqrt(sse / count)
    residual_roundoff_tolerance = 64.0 * math.ulp(max(abs(value) for value in values))
    residual_variance_unavailable = residual_rmse <= residual_roundoff_tolerance
    scaled_covariance = [
        [residual_variance * inverse[i][j] for j in range(parameter_count)]
        for i in range(parameter_count)
    ]

    if basis == "linear":
        transform = [
            [1.0, -x_mean / x_scale],
            [0.0, 1.0 / x_scale],
        ]
        names = ["beta0", "beta1"]
    else:
        transform = [
            [1.0, -x_mean / x_scale, -h_mean / x_scale],
            [0.0, 1.0 / x_scale, 0.0],
            [0.0, 0.0, 1.0 / x_scale],
        ]
        names = ["beta0", "beta1_before", "beta2_slope_change"]
    original_parameters = [
        math.fsum(transform[i][j] * scaled_parameters[j]
                  for j in range(parameter_count))
        for i in range(parameter_count)
    ]
    original_covariance = _transform_covariance(transform, scaled_covariance)
    parameter_uncertainty_status = (
        "unavailable_numerically_zero_residual_variance"
        if residual_variance_unavailable
        else "exploratory_normal_approximation"
    )
    parameters = {
        name: _parameter_result(
            original_parameters[index],
            original_covariance[index][index],
            uncertainty_status=parameter_uncertainty_status,
        )
        for index, name in enumerate(names)
    }

    if basis == "hinge":
        after_estimate = original_parameters[1] + original_parameters[2]
        after_variance = (
            original_covariance[1][1]
            + original_covariance[2][2]
            + 2.0 * original_covariance[1][2]
        )
        parameters["beta1_after"] = _parameter_result(
            after_estimate,
            after_variance,
            uncertainty_status=parameter_uncertainty_status,
        )

    total_sum_squares = math.fsum(
        (value - math.fsum(values) / count) ** 2 for value in values
    )
    r_squared = (
        1.0 - sse / total_sum_squares
        if total_sum_squares > 0
        else None
    )
    if r_squared is not None and 1.0 - 1e-12 <= r_squared <= 1.0 + 1e-12:
        r_squared = 1.0
    rmse = residual_rmse
    residual_median = statistics.median(residuals)
    residual_mad = statistics.median(
        abs(residual - residual_median) for residual in residuals
    )
    scale_range = [min(scales), max(scales)]

    report: dict[str, object] = {
        "status": "estimated",
        "model": "linear" if basis == "linear" else "continuous_hinge_piecewise",
        "model_form": (
            "y = beta0 + beta1*n"
            if basis == "linear"
            else "y = beta0 + beta1_before*n + beta2_slope_change*max(0, n-threshold)"
        ),
        "threshold": threshold,
        "threshold_source": "caller_supplied" if basis == "hinge" else None,
        "observation_count": count,
        "parameter_count": parameter_count,
        "residual_degrees_of_freedom": degrees,
        "parameters": parameters,
        "fit_metrics": {
            "r_squared": r_squared,
            "r_squared_status": "defined" if r_squared is not None else "constant_outcome",
            "residual_mad": residual_mad,
            "residual_mad_definition": "median(abs(residual - median(residual)))",
            "residual_rmse": rmse,
        },
        "residual_diagnostics": _residual_diagnostics(
            scales, residuals, run_orders, rmse=rmse, residual_mad=residual_mad,
        ),
        "uncertainty": {
            "standard_error_method": (
                "classical OLS covariance under independent, homoskedastic errors"
            ),
            "interval_method": (
                "normal approximation: estimate +/- 1.95996398454 * standard_error; "
                "not a Student-t interval"
            ),
            "interval_status": parameter_uncertainty_status,
            "residual_variance_diagnostic": {
                "status": (
                    "numerically_zero"
                    if residual_variance_unavailable
                    else "positive"
                ),
                "residual_rmse": residual_rmse,
                "roundoff_tolerance": residual_roundoff_tolerance,
                "note": (
                    "When residual RMSE is at or below 64 ULPs of the outcome scale, "
                    "standard errors and confidence intervals are unavailable. A "
                    "near-perfect fit is not evidence of zero real-world uncertainty."
                ),
            },
            "small_sample_note": (
                "Coverage is not guaranteed; these intervals are especially unstable "
                "with few independent runs or residual degrees of freedom."
            ),
            "unavailable_interval_note": (
                "Parameter point estimates are retained when residual variance is "
                "numerically zero, but standard errors and confidence intervals are null."
                if residual_variance_unavailable
                else None
            ),
        },
        "applicability": {
            "scale_range": {"min": scale_range[0], "max": scale_range[1]},
            "valid_for_extrapolation": False,
            "million_scale_certification": False,
        },
    }
    return report


def _parameter_result(
    estimate: float,
    variance: float,
    *,
    uncertainty_status: str,
) -> dict[str, object]:
    if uncertainty_status == "unavailable_numerically_zero_residual_variance":
        return {
            "estimate": estimate,
            "standard_error": None,
            "ci95_normal_approximation": None,
            "uncertainty_status": uncertainty_status,
        }
    standard_error = math.sqrt(max(0.0, variance))
    half_width = _Z_975 * standard_error
    return {
        "estimate": estimate,
        "standard_error": standard_error,
        "ci95_normal_approximation": [estimate - half_width, estimate + half_width],
        "uncertainty_status": uncertainty_status,
    }


def _inverse(matrix: Sequence[Sequence[float]]) -> list[list[float]] | None:
    size = len(matrix)
    augmented = [
        list(row) + [1.0 if i == j else 0.0 for j in range(size)]
        for i, row in enumerate(matrix)
    ]
    scale = max((abs(value) for row in matrix for value in row), default=0.0)
    if scale == 0:
        return None
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot][column]) <= _EPSILON * scale:
            return None
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        augmented[column] = [value / divisor for value in augmented[column]]
        for row in range(size):
            if row == column:
                continue
            factor = augmented[row][column]
            augmented[row] = [
                value - factor * pivot_value
                for value, pivot_value in zip(
                    augmented[row], augmented[column], strict=True,
                )
            ]
    return [row[size:] for row in augmented]


def _transform_covariance(
    transform: Sequence[Sequence[float]], covariance: Sequence[Sequence[float]],
) -> list[list[float]]:
    left = [
        [
            math.fsum(transform[i][k] * covariance[k][j]
                      for k in range(len(covariance)))
            for j in range(len(covariance))
        ]
        for i in range(len(transform))
    ]
    return [
        [
            math.fsum(left[i][k] * transform[j][k]
                      for k in range(len(covariance)))
            for j in range(len(transform))
        ]
        for i in range(len(transform))
    ]


def _residual_diagnostics(
    scales: Sequence[float],
    residuals: Sequence[float],
    run_orders: Sequence[int | None],
    *,
    rmse: float,
    residual_mad: float,
) -> dict[str, object]:
    by_scale: dict[float, list[float]] = {}
    for scale, residual in zip(scales, residuals, strict=True):
        by_scale.setdefault(scale, []).append(residual)
    scale_points = [
        {
            "scale_n": scale,
            "run_count": len(by_scale[scale]),
            "mean_residual": math.fsum(by_scale[scale]) / len(by_scale[scale]),
            "median_residual": statistics.median(by_scale[scale]),
        }
        for scale in sorted(by_scale)
    ]
    scale_means = [point["mean_residual"] for point in scale_points]
    if len(scale_points) < _MIN_DISTINCT_SCALES:
        by_scale_report: dict[str, object] = {
            "status": "insufficient_distinct_scales",
            "points": scale_points,
            "curvature_hint": False,
        }
    else:
        scale_values = [point["scale_n"] for point in scale_points]
        x_mid = (scale_values[0] + scale_values[-1]) / 2.0
        x_half_range = (scale_values[-1] - scale_values[0]) / 2.0
        z_values = [(x - x_mid) / x_half_range for x in scale_values]
        design = [[1.0, z, z * z] for z in z_values]
        quadratic = _least_squares_coefficients(design, scale_means)
        amplitude = abs(quadratic[2]) if quadratic is not None else 0.0
        mean_median = statistics.median(scale_means)
        mean_mad = statistics.median(abs(value - mean_median) for value in scale_means)
        trigger = max(2.0 * mean_mad, 0.5 * rmse, _EPSILON)
        by_scale_report = {
            "status": "available",
            "points": scale_points,
            "quadratic_component_amplitude": amplitude,
            "curvature_hint_threshold": trigger,
            "curvature_hint": amplitude > trigger,
            "heuristic_note": (
                "Quadratic fit to per-scale residual means; threshold crossing is a "
                "reminder only, not a significance test or model-selection rule."
            ),
        }

    by_order_report = _run_order_diagnostic(
        residuals, run_orders, rmse=rmse, residual_mad=residual_mad,
    )
    return {"by_scale": by_scale_report, "by_run_order": by_order_report}


def _run_order_diagnostic(
    residuals: Sequence[float],
    run_orders: Sequence[int | None],
    *,
    rmse: float,
    residual_mad: float,
) -> dict[str, object]:
    if len(run_orders) != len(residuals) or any(order is None for order in run_orders):
        return {
            "status": "not_available",
            "reason": "run_order_not_supplied_or_invalid",
            "step_change_hint": False,
        }
    concrete_orders = [order for order in run_orders if order is not None]
    if len(set(concrete_orders)) != len(concrete_orders):
        return {
            "status": "not_available",
            "reason": "run_order_values_must_be_unique",
            "step_change_hint": False,
        }
    ordered = sorted(zip(concrete_orders, residuals, strict=True))
    if len(ordered) < 6:
        return {
            "status": "insufficient_observations",
            "reason": "step_diagnostic_requires_at_least_six_ordered_runs",
            "ordered_residuals": [
                {"run_order": order, "residual": residual} for order, residual in ordered
            ],
            "step_change_hint": False,
        }

    best: tuple[float, int, float, float] | None = None
    for split in range(2, len(ordered) - 1):
        before = [item[1] for item in ordered[:split]]
        after = [item[1] for item in ordered[split:]]
        before_mean = math.fsum(before) / len(before)
        after_mean = math.fsum(after) / len(after)
        difference = abs(after_mean - before_mean)
        if best is None or difference > best[0]:
            best = (difference, split, before_mean, after_mean)
    assert best is not None
    trigger = max(2.0 * residual_mad, 0.75 * rmse, _EPSILON)
    split_after = ordered[best[1] - 1][0]
    return {
        "status": "available",
        "ordered_residuals": [
            {"run_order": order, "residual": residual} for order, residual in ordered
        ],
        "largest_mean_shift": best[0],
        "step_change_hint_threshold": trigger,
        "step_change_hint": best[0] >= trigger,
        "split_after_run_order": split_after,
        "mean_residual_before_split": best[2],
        "mean_residual_after_split": best[3],
        "heuristic_note": (
            "Largest two-sided residual mean shift over ordered splits; a reminder "
            "only, not a significance test or automatic rejection/promotion rule."
        ),
    }


def _least_squares_coefficients(
    design: Sequence[Sequence[float]], values: Sequence[float],
) -> list[float] | None:
    parameter_count = len(design[0])
    xtx = [
        [math.fsum(row[i] * row[j] for row in design) for j in range(parameter_count)]
        for i in range(parameter_count)
    ]
    inverse = _inverse(xtx)
    if inverse is None:
        return None
    xty = [
        math.fsum(row[i] * value for row, value in zip(design, values, strict=True))
        for i in range(parameter_count)
    ]
    return [
        math.fsum(inverse[i][j] * xty[j] for j in range(parameter_count))
        for i in range(parameter_count)
    ]


if __name__ == "__main__":
    raise SystemExit(main())
