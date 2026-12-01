"""Descriptive matched-seed comparison; no composite score or inferred significance."""

from __future__ import annotations

import math
import statistics
from itertools import combinations
from typing import Any

from marketworld.evaluation.metrics import METRIC_DEFINITIONS

MAX_COMPARISON_TRIALS = 128


def compare_trials(trials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rank only complete cohorts; retain failed trials in every coverage count.

    Comparisons are within one case and a common seed matrix. Pairwise differences
    describe only jointly scored seeds and are never used to impute missing scores.
    """
    if not 1 <= len(trials) <= MAX_COMPARISON_TRIALS:
        raise ValueError("invalid comparison trial count")
    cases: dict[str, dict[str, dict[int, dict[str, Any]]]] = {}
    fingerprints: dict[tuple[str, int], tuple[Any, ...]] = {}
    for row in trials:
        case, entrant, seed = row["case_id"], row["entrant_id"], row["seed"]
        if not isinstance(case, str) or not isinstance(entrant, str) or type(seed) is not int:
            raise ValueError("invalid trial identity")
        keyed = cases.setdefault(case, {}).setdefault(entrant, {})
        if seed in keyed:
            raise ValueError("duplicate case/entrant/seed")
        keyed[seed] = row
        fingerprint = (
            row["scenario_id"], row["manifest_sha256"], row["information_sha256"],
            row["timeout_seconds_per_window"],
        )
        if fingerprints.setdefault((case, seed), fingerprint) != fingerprint:
            raise ValueError("incomparable case/seed scenario or budget")
        if row["status"] == "scored":
            metrics = row["metrics"]
            if (
                row.get("recovery_verified") is not True or not isinstance(metrics, dict)
                or metrics.get("metric_version") != "marketworld-equity-v1"
            ):
                raise ValueError("comparison requires verified versioned metrics")
            for definition in METRIC_DEFINITIONS:
                value = metrics.get(definition.metric_id)
                if (
                    not isinstance(value, (int, float)) or isinstance(value, bool)
                    or not math.isfinite(value)
                ):
                    raise ValueError("comparison requires finite metrics")
        elif row["status"] not in ("failed", "timeout", "interrupted", "unscored"):
            raise ValueError("unknown trial outcome")

    result = []
    for case_id, entrants in sorted(cases.items()):
        seeds = sorted({seed for rows in entrants.values() for seed in rows})
        if any(set(rows) != set(seeds) for rows in entrants.values()):
            raise ValueError("incomplete planned seed matrix")
        scored = {
            entrant: {seed for seed, row in rows.items() if row["status"] == "scored"}
            for entrant, rows in entrants.items()
        }
        complete = all(len(available) == len(seeds) for available in scored.values())
        coverage = [
            {"entrant_id": entrant, "planned": len(seeds), "scored": len(scored[entrant])}
            for entrant in sorted(entrants)
        ]
        dimensions = []
        for definition in METRIC_DEFINITIONS:
            metric = definition.metric_id
            direction = definition.direction
            sign = 1 if direction == "higher_is_better" else -1
            means = {
                entrant: statistics.fmean(
                    rows[seed]["metrics"][metric] for seed in sorted(scored[entrant])
                ) if scored[entrant] else None
                for entrant, rows in entrants.items()
            }
            ranking: list[dict[str, Any]] = []
            if complete:
                ordered = sorted(
                    (-sign * value, entrant) for entrant, value in means.items()
                    if value is not None
                )
                if len(ordered) != len(entrants):
                    raise ValueError("complete cohort missing mean")
                previous = None
                rank = 0
                for index, (_, entrant) in enumerate(ordered, 1):
                    mean = means[entrant]
                    if mean != previous:
                        rank = index
                    ranking.append({"entrant_id": entrant, "rank": rank, "mean": mean})
                    previous = mean
            pairs = []
            for a, b in combinations(sorted(entrants), 2):
                common = sorted(scored[a] & scored[b])
                differences = [
                    sign * (
                        float(entrants[a][seed]["metrics"][metric])
                        - float(entrants[b][seed]["metrics"][metric])
                    )
                    for seed in common
                ]
                pairs.append({
                    "entrant_a": a, "entrant_b": b,
                    "planned_pairs": len(seeds), "scored_pairs": len(common),
                    "mean_advantage_a": statistics.fmean(differences) if differences else None,
                    "median_advantage_a": statistics.median(differences) if differences else None,
                    "wins_a": sum(value > 0 for value in differences),
                    "ties": sum(value == 0 for value in differences),
                    "wins_b": sum(value < 0 for value in differences),
                })
            dimensions.append({
                "metric_id": metric, "version": definition.version,
                "direction": direction, "ranking": ranking,
                "paired_comparisons": pairs,
            })
        result.append({
            "case_id": case_id, "planned_seeds": len(seeds),
            "ranking_eligible": complete,
            "ranking_policy": "complete cohort only; exact ties share competition rank",
            "coverage": coverage, "dimensions": dimensions,
        })
    return result
