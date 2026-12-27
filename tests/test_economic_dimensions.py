"""Independent dimensions honor missing/undefined/failed paired evidence."""

from marketworld.evaluation.economic_dimensions import economic_dimensions


def test_dimensions_do_not_impute_or_rank_incomplete_coverage():
    scenarios = ("normal", "supply_crisis")
    strategies = ("cash", "equal-weight")
    trials = [
        {"trial_id": f"{scenario}-{strategy}", "strategy": strategy,
         "world_config": {"scenario": scenario}}
        for scenario in scenarios for strategy in strategies
    ]
    evidence = {
        "normal-cash": {"status": "scored", "metrics": {"total_return": 0.0}},
        "normal-equal-weight": {
            "status": "scored",
            "metrics": {"total_return": 0.1, "marked_inventory_executable_fraction": 0.6},
        },
        "supply_crisis-equal-weight": {"status": "failed"},
    }
    contrasts = [{
        "scenario": "normal", "strategy": "equal-weight", "reference": "cash",
        "pairs": [{"strategy_minus_reference": {"total_return": 0.1}}],
    }]
    result = economic_dimensions(
        trials, evidence, set(evidence), contrasts, scenarios=scenarios,
        strategies=strategies, seeds_per_scenario=1,
    )
    first = result["economic_return"][1]
    assert first["metrics"]["total_return"]["single_observation"] == 0.1
    assert first["metrics"]["full_liquidation_return"]["defined_count"] == 0
    assert result["liquidity"][1]["metrics"]["marked_inventory_executable_fraction"][
        "single_observation"
    ] == 0.6
    assert result["operational_reliability"][2]["scored_fraction_of_claimed"] is None
    assert result["operational_reliability"][3]["scored_fraction_of_claimed"] == 0.0
    robustness = next(row for row in result["cross_scenario_robustness"] if (
        row["strategy"], row["reference"]
    ) == ("equal-weight", "cash"))
    assert not robustness["complete_all_scenarios"]
    assert robustness["worst_scenario_median_delta"] is None
    assert robustness["scenarios"][0]["median_book_return_delta"] == 0.1
    assert robustness["scenarios"][1]["median_book_return_delta"] is None
    assert result["independent_metrics_not_composite"] is True


def test_cross_scenario_summary_requires_every_committed_pair():
    scenarios = ("normal", "supply_crisis")
    constraints = [
        {"scenario": scenario, "strategy": "equal-weight", "reference": "cash",
         "pairs": [
             {"strategy_minus_reference": {"total_return": x}} for x in values
         ]}
        for scenario, values in zip(scenarios, [(0.1, 0.3), (-0.2, 0.0)], strict=True)
    ]
    result = economic_dimensions(
        [], {}, set(), constraints, scenarios=scenarios,
        strategies=("cash", "equal-weight"), seeds_per_scenario=2,
    )
    row = next(item for item in result["cross_scenario_robustness"]
               if item["reference"] == "cash" and item["strategy"] == "equal-weight")
    assert row["complete_all_scenarios"]
    assert row["mean_of_scenario_median_deltas"] == 0.05
    assert row["worst_scenario_median_delta"] == -0.1
    assert row["positive_scenario_fraction"] == 0.5
