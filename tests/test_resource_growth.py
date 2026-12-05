from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from marketworld.benchmarks.resource_growth import (
    OBSERVATIONS_SCHEMA,
    REPORT_SCHEMA,
    analyze_resource_growth,
    main,
)


def _group(report: dict[str, object]) -> dict[str, object]:
    groups = report["groups"]
    assert isinstance(groups, list)
    assert len(groups) == 1
    group = groups[0]
    assert isinstance(group, dict)
    return group


def test_linear_model_recovers_coefficients_and_refuses_degenerate_ci() -> None:
    report = analyze_resource_growth(
        {("long_resting", "checkpoint_bytes"): [(100, 220), (200, 420), (300, 620), (400, 820)]}
    )

    group = _group(report)
    assert group["status"] == "estimated"
    assert group["scale_range"] == {"min": 100.0, "max": 400.0}
    assert group["applicability"]["million_scale_certification"] is False  # type: ignore[index]
    linear = group["linear"]
    assert isinstance(linear, dict)
    assert linear["model_form"] == "y = beta0 + beta1*n"
    parameters = linear["parameters"]
    assert isinstance(parameters, dict)
    assert parameters["beta0"]["estimate"] == pytest.approx(20.0)  # type: ignore[index]
    assert parameters["beta1"]["estimate"] == pytest.approx(2.0)  # type: ignore[index]
    assert parameters["beta0"]["standard_error"] is None  # type: ignore[index]
    assert parameters["beta0"]["ci95_normal_approximation"] is None  # type: ignore[index]
    assert parameters["beta1"]["standard_error"] is None  # type: ignore[index]
    assert parameters["beta1"]["ci95_normal_approximation"] is None  # type: ignore[index]
    assert parameters["beta1"]["uncertainty_status"] == (
        "unavailable_numerically_zero_residual_variance"
    )  # type: ignore[index]
    assert linear["fit_metrics"]["r_squared"] == pytest.approx(1.0)  # type: ignore[index]
    assert linear["fit_metrics"]["residual_rmse"] == pytest.approx(0.0, abs=1e-12)  # type: ignore[index]
    assert linear["uncertainty"]["interval_status"] == (  # type: ignore[index]
        "unavailable_numerically_zero_residual_variance"
    )
    assert linear["uncertainty"]["residual_variance_diagnostic"]["status"] == (  # type: ignore[index]
        "numerically_zero"
    )
    diagnostics = linear["residual_diagnostics"]
    assert diagnostics["by_run_order"]["status"] == "not_available"  # type: ignore[index]
    assert group["hinge"] is None


def test_caller_supplied_hinge_threshold_recovers_continuous_piecewise_slopes() -> None:
    observations = [(n, 10 + 2 * n + 4 * max(0, n - 3.5)) for n in range(1, 7)]
    report = analyze_resource_growth(
        {("resting", "rss_bytes"): observations},
        hinge_thresholds={("resting", "rss_bytes"): 3.5},
    )

    group = _group(report)
    assert group["status"] == "estimated"
    hinge = group["hinge"]
    assert isinstance(hinge, dict)
    assert hinge["status"] == "estimated"
    assert hinge["threshold"] == 3.5
    assert hinge["threshold_source"] == "caller_supplied"
    parameters = hinge["parameters"]
    assert parameters["beta0"]["estimate"] == pytest.approx(10.0)  # type: ignore[index]
    assert parameters["beta1_before"]["estimate"] == pytest.approx(2.0)  # type: ignore[index]
    assert parameters["beta2_slope_change"]["estimate"] == pytest.approx(4.0)  # type: ignore[index]
    assert parameters["beta1_after"]["estimate"] == pytest.approx(6.0)  # type: ignore[index]
    assert hinge["fit_metrics"]["r_squared"] == pytest.approx(1.0)  # type: ignore[index]


def test_nonzero_residual_variance_keeps_exploratory_normal_intervals() -> None:
    report = analyze_resource_growth(
        {
            ("long_resting", "checkpoint_bytes"): [
                (100, 220), (200, 421), (300, 619), (400, 821), (500, 1019)
            ]
        }
    )

    linear = _group(report)["linear"]
    assert isinstance(linear, dict)
    parameters = linear["parameters"]
    assert isinstance(parameters, dict)
    assert parameters["beta1"]["standard_error"] is not None  # type: ignore[index]
    interval = parameters["beta1"]["ci95_normal_approximation"]  # type: ignore[index]
    assert isinstance(interval, list)
    assert interval[0] < interval[1]
    assert linear["uncertainty"]["interval_status"] == (  # type: ignore[index]
        "exploratory_normal_approximation"
    )


@pytest.mark.parametrize("invalid_scale", [-1, float("nan"), float("inf")])
def test_negative_or_non_finite_scale_refuses_inference(invalid_scale: float) -> None:
    report = analyze_resource_growth(
        {("matched", "workspace_bytes"): [(1, 1), (2, 2), (3, 3), (invalid_scale, 4)]}
    )

    group = _group(report)
    assert group["status"] == "insufficient"
    assert group["linear"] is None
    assert group["valid_observation_count"] == 3
    assert group["status_reasons"]


def test_fewer_than_four_distinct_scales_is_insufficient() -> None:
    group = _group(
        analyze_resource_growth(
            {("matched", "seal_seconds"): [(1, 2), (2, 4), (3, 6)]}
        )
    )

    assert group["status"] == "insufficient"
    assert "requires_at_least_4_distinct_scales" in group["status_reasons"]  # type: ignore[operator]


def test_repeated_scale_requires_three_independent_runs_under_declared_policy() -> None:
    insufficient = _group(
        analyze_resource_growth(
            {("resting", "checkpoint_bytes"): [(1, 1), (2, 2), (2, 2.1), (3, 3), (4, 4)]}
        )
    )
    sufficient = _group(
        analyze_resource_growth(
            {
                ("resting", "checkpoint_bytes"): [
                    (1, 1), (2, 2), (2, 2.1), (2, 1.9), (3, 3), (4, 4)
                ]
            }
        )
    )

    assert insufficient["status"] == "insufficient"
    assert "repeated_scale_has_fewer_than_three_independent_runs" in insufficient["status_reasons"]  # type: ignore[operator]
    assert sufficient["status"] == "estimated"


def test_hinge_threshold_without_two_scale_points_on_both_sides_is_insufficient() -> None:
    group = _group(
        analyze_resource_growth(
            {("mixed", "peak_rss_bytes"): [(1, 1), (2, 2), (3, 3), (4, 4)]},
            hinge_thresholds={("mixed", "peak_rss_bytes"): 0},
        )
    )

    assert group["status"] == "estimated"
    hinge = group["hinge"]
    assert hinge["status"] == "insufficient"  # type: ignore[index]
    assert hinge["status_reasons"] == [  # type: ignore[index]
        "hinge_threshold_needs_at_least_two_distinct_scales_on_each_side"
    ]


def test_curvature_and_ordered_step_are_reminders_not_promotion_rules() -> None:
    curved = _group(
        analyze_resource_growth(
            {("curved", "rss"): [(n, n * n) for n in range(5)]}
        )
    )
    curved_model = curved["linear"]
    assert isinstance(curved_model, dict)
    curvature = curved_model["residual_diagnostics"]["by_scale"]  # type: ignore[index]
    assert curvature["curvature_hint"] is True  # type: ignore[index]
    assert curved["status"] == "estimated"

    scale_order = [0, 4, 1, 5, 2, 6, 3, 7]
    ordered_observations = [
        {
            "scale_n": scale,
            "value": 5 + 2 * scale + (10 if run_order >= 4 else 0),
            "run_order": run_order,
        }
        for run_order, scale in enumerate(scale_order)
    ]
    stepped = _group(
        analyze_resource_growth({("ordered", "workspace"): ordered_observations})
    )
    stepped_model = stepped["linear"]
    assert isinstance(stepped_model, dict)
    order_diagnostic = stepped_model["residual_diagnostics"]["by_run_order"]  # type: ignore[index]
    assert order_diagnostic["status"] == "available"  # type: ignore[index]
    assert order_diagnostic["step_change_hint"] is True  # type: ignore[index]
    assert stepped["status"] == "estimated"


def test_invalid_or_duplicate_run_order_is_not_inferred() -> None:
    missing = _group(
        analyze_resource_growth(
            {("missing", "rss"): [(1, 1), (2, 2), (3, 3), (4, 4)]}
        )
    )
    duplicate = _group(
        analyze_resource_growth(
            {
                ("duplicate", "rss"): [
                    (1, 1, 0), (2, 2, 0), (3, 3, 1), (4, 4, 2)
                ]
            }
        )
    )

    missing_diag = missing["linear"]["residual_diagnostics"]["by_run_order"]  # type: ignore[index]
    duplicate_diag = duplicate["linear"]["residual_diagnostics"]["by_run_order"]  # type: ignore[index]
    assert missing_diag["status"] == "not_available"  # type: ignore[index]
    assert duplicate_diag["status"] == "not_available"  # type: ignore[index]


def test_thresholds_are_not_searched_and_unknown_threshold_group_is_rejected() -> None:
    report = analyze_resource_growth(
        {("workload", "metric"): [(1, 1), (2, 2), (3, 3), (4, 4)]}
    )
    assert _group(report)["hinge"] is None

    with pytest.raises(ValueError, match="unknown groups"):
        analyze_resource_growth(
            {("workload", "metric"): [(1, 1), (2, 2), (3, 3), (4, 4)]},
            hinge_thresholds={("other", "metric"): 2},
        )


def test_modeling_report_declares_normal_approximation_and_no_certification() -> None:
    report = analyze_resource_growth(
        {("short", "peak_rss"): [(1, 1), (2, 2), (3, 3), (4, 4)]}
    )

    policy = report["modeling_policy"]
    applicability = _group(report)["applicability"]
    assert "not a Student-t interval" in policy["confidence_interval_policy"]  # type: ignore[index,operator]
    assert "not certify or predict million-scale" in applicability["million_scale_note"]  # type: ignore[index,operator]


def _cli_document(*, scale_count: int = 6) -> dict[str, object]:
    observations = [
        {
            "scale_n": n,
            "value": 10 + 2 * n + 4 * max(0, n - 3.5),
            "run_order": n - 1,
        }
        for n in range(1, scale_count + 1)
    ]
    return {
        "schema": OBSERVATIONS_SCHEMA,
        "source": {
            "name": "resource-growth-test",
            "commit": "abc123",
            "run_id": 17,
        },
        "groups": [
            {
                "workload": "long_resting",
                "metric": "checkpoint_bytes",
                "observations": observations,
            }
        ],
    }


def _write_input(path: Path, payload: dict[str, object]) -> None:
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_cli_writes_report_preserving_source_and_caller_hinge_threshold(
    tmp_path: Path,
) -> None:
    source = tmp_path / "observations.json"
    output = tmp_path / "report.json"
    payload = _cli_document()
    payload["hinge_thresholds"] = [
        {
            "workload": "long_resting",
            "metric": "checkpoint_bytes",
            "threshold": 3.5,
        }
    ]
    _write_input(source, payload)

    assert main(["--input", str(source), "--output", str(output)]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["schema"] == REPORT_SCHEMA
    assert report["source_schema"] == OBSERVATIONS_SCHEMA
    assert report["source"] == payload["source"]
    assert report["groups"][0]["hinge"]["threshold"] == 3.5
    assert report["groups"][0]["hinge"]["status"] == "estimated"


def test_cli_stdout_report_marks_sparse_group_insufficient(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "observations.json"
    _write_input(source, _cli_document(scale_count=3))

    assert main(["--input", str(source)]) == 0
    report = json.loads(capsys.readouterr().out)
    group = report["groups"][0]
    assert group["status"] == "insufficient"
    assert group["linear"] is None
    assert group["applicability"]["extrapolation_performed"] is False
    assert group["applicability"]["million_scale_certification"] is False


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda document: document.update(schema="unknown-v9"), "input schema"),
        (
            lambda document: document["groups"].append(document["groups"][0]),
            "duplicate workload/metric group",
        ),
        (
            lambda document: document.update(
                hinge_thresholds=[
                    {
                        "workload": "long_resting",
                        "metric": "checkpoint_bytes",
                        "threshold": 2,
                    },
                    {
                        "workload": "long_resting",
                        "metric": "checkpoint_bytes",
                        "threshold": 3,
                    },
                ]
            ),
            "duplicate hinge threshold",
        ),
    ],
)
def test_cli_rejects_wrong_schema_and_duplicate_groups_or_thresholds(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    mutate: Callable[[dict[str, object]], None],
    message: str,
) -> None:
    source = tmp_path / "observations.json"
    document = _cli_document()
    mutate(document)
    _write_input(source, document)

    assert main(["--input", str(source)]) == 2
    assert message in capsys.readouterr().err


def test_cli_refuses_to_overwrite_existing_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "observations.json"
    output = tmp_path / "existing-report.json"
    _write_input(source, _cli_document())
    output.write_text("keep this file", encoding="utf-8")

    assert main(["--input", str(source), "--output", str(output)]) == 2
    assert output.read_text(encoding="utf-8") == "keep this file"
    assert "output already exists" in capsys.readouterr().err


def test_cli_help_exposes_required_input_and_optional_output(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--help"])

    assert exit_info.value.code == 0
    help_text = capsys.readouterr().out
    assert "marketworld-resource-growth" in help_text
    assert "--input" in help_text
    assert "--output" in help_text
