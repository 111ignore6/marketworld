"""Independent economic benchmark dimensions, with explicit evidence coverage."""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence
from typing import Any

RETURN_METRICS = ("total_return", "full_liquidation_return")
RISK_METRICS = (
    "maximum_drawdown", "period_volatility", "downside_deviation", "positive_period_ratio",
)
LIQUIDITY_METRICS = ("marked_inventory_executable_fraction",)
STATUSES = ("scored", "unscored", "failed", "missing", "invalid_evidence")


def _value(value: Any) -> float | None:
    if type(value) not in (float, int):
        return None
    try:
        return float(value) if math.isfinite(value) else None
    except OverflowError:
        return None


def _summarize(values: Sequence[float], expected: int) -> dict[str, Any]:
    """Never imply a sampling distribution from a single observation."""
    return {
        "defined_count": len(values),
        "missing_or_undefined_count": expected - len(values),
        "single_observation": values[0] if len(values) == 1 else None,
        "sample_summary": ({
            "mean": statistics.mean(values), "median": statistics.median(values),
            "sample_sd": statistics.stdev(values), "min": min(values), "max": max(values),
        } if len(values) >= 2 else None),
    }


def economic_dimensions(
    trials: Sequence[Mapping[str, Any]], evidence: Mapping[str, Mapping[str, Any]],
    claimed: set[str], contrasts: Sequence[Mapping[str, Any]], *,
    scenarios: Sequence[str], strategies: Sequence[str], seeds_per_scenario: int,
) -> dict[str, Any]:
    """Summarize independently verified evidence; never turn failed trials into scores.

    The caller owns admission and database replay. This layer does not recover,
    rank, impute missing scores, or manufacture a composite.
    """
    categories: dict[str, list[dict[str, Any]]] = {
        "economic_return": [], "risk": [], "liquidity": [], "operational_reliability": [],
    }
    for scenario in scenarios:
        for strategy in strategies:
            arms = [
                row["trial_id"] for row in trials
                if row["world_config"]["scenario"] == scenario and row["strategy"] == strategy
            ]
            by_status = dict.fromkeys(STATUSES, 0)
            claimed_status = dict.fromkeys(STATUSES, 0)
            verified = []
            for arm in arms:
                item = evidence.get(arm, {})
                status = item.get("status", "missing")
                by_status[status] += 1
                if arm in claimed:
                    claimed_status[status] += 1
                if status == "scored":
                    verified.append(item["metrics"])
            group = {"scenario": scenario, "strategy": strategy, "planned": len(arms)}
            for category, names in (
                ("economic_return", RETURN_METRICS),
                ("risk", RISK_METRICS), ("liquidity", LIQUIDITY_METRICS),
            ):
                metrics: dict[str, Any] = {}
                for name in names:
                    values = [v for row in verified if (v := _value(row.get(name))) is not None]
                    metrics[name] = _summarize(values, len(arms))
                categories[category].append({**group, "metrics": metrics})
            attempted = sum(claimed_status.values())
            categories["operational_reliability"].append({
                **group, "all_planned_status_counts": by_status,
                "claimed_status_counts": claimed_status, "claimed": attempted,
                "scored_fraction_of_claimed": claimed_status["scored"] / attempted
                if attempted else None,
                "scored_fraction_of_planned": by_status["scored"] / len(arms) if arms else None,
            })

    robustness = []
    for strategy in strategies:
        for reference in ("cash", "buy-hold"):
            if strategy == reference:
                continue
            per_scenario: list[dict[str, Any]] = []
            for scenario in scenarios:
                match = next((row for row in contrasts if (
                    row["scenario"], row["strategy"], row["reference"]
                ) == (scenario, strategy, reference)), None)
                values = [] if match is None else [
                    v for pair in match["pairs"]
                    if (v := _value(
                        pair["strategy_minus_reference"].get("total_return")
                    )) is not None
                ]
                complete = len(values) == seeds_per_scenario
                per_scenario.append({
                    "scenario": scenario, "expected_pairs": seeds_per_scenario,
                    "defined_pairs": len(values), "complete_coverage": complete,
                    "median_book_return_delta": statistics.median(values) if complete else None,
                })
            complete = bool(per_scenario) and all(row["complete_coverage"] for row in per_scenario)
            medians = [
                v for row in per_scenario
                if (v := _value(row["median_book_return_delta"])) is not None
            ]
            robustness.append({
                "strategy": strategy, "reference": reference,
                "complete_all_scenarios": complete, "scenarios": per_scenario,
                "mean_of_scenario_median_deltas": statistics.mean(medians) if complete else None,
                "worst_scenario_median_delta": min(medians) if complete else None,
                "positive_scenario_fraction": sum(v > 0 for v in medians) / len(medians)
                if complete else None,
            })
    return {
        "version": "economic-dimensions-v1",
        "independent_metrics_not_composite": True,
        **categories,
        "cross_scenario_robustness": robustness,
    }
