"""Descriptive seed-cluster audit of the published Phase 4.1 engineering matrix.

Never infer independence of the five scenes within a shared world seed. The
source matrix is not a formal holdout; no p-values or scientific leaderboard.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path

SCENES = ("normal", "speculation", "supply_crisis", "information_noise", "transition")
STRATEGIES = (
    "cash",
    "buy-hold",
    "equal-weight",
    "random",
    "momentum",
    "mean-reversion",
    "fundamental",
)
SEEDS = tuple(range(1, 6))
METRICS = ("total_return", "maximum_drawdown", "full_liquidation_return")


def summarize(source: dict) -> dict:
    required = {(s, f"{s}-pair-{i:02d}-{a}") for s in SCENES for i in SEEDS for a in STRATEGIES}
    trials = [r["trial_id"] for r in source["trials"] if r["status"] == "scored"]
    if not (
        source["engineering_matrix_complete"] is True
        and source["formal_holdout_certified"] is False
        and source["paired_seeds"] == len(SEEDS)
        and source["planned_trials"] == len(required)
        and len(source["trials"]) == len(required) == len(trials) == len(set(trials))
        and set(trials) == {tid for _, tid in required}
    ):
        raise ValueError("exact complete published engineering matrix required")
    results = {}
    contrasts = {}
    for c in source["contrasts"]:
        key = (c["scenario"], c["strategy"], c["reference"])
        if key in contrasts:
            raise ValueError("duplicate contrast")
        if (
            c["expected_pairs"] != 5
            or c["pair_coverage_complete"] is not True
            or c["matched_scored_pairs"] != 5
        ):
            raise ValueError("incomplete contrast")
        by_id = {p["pair_id"]: p["strategy_minus_reference"] for p in c["pairs"]}
        if len(c["pairs"]) != 5 or set(by_id) != {f"{key[0]}-pair-{i:02d}" for i in SEEDS}:
            raise ValueError("missing or duplicate pair")
        contrasts[key] = by_id
    expected = {
        (s, a, b) for s in SCENES for b in ("cash", "buy-hold") for a in STRATEGIES if a != b
    }
    if set(contrasts) != expected:
        raise ValueError("unexpected contrast inventory")
    for a in STRATEGIES:
        results[a] = {}
        for b in ("cash", "buy-hold"):
            if a == b:
                continue
            cells = {}
            for metric in METRICS:
                raw = [
                    [contrasts[s, a, b][f"{s}-pair-{i:02d}"][metric] for s in SCENES] for i in SEEDS
                ]
                if any(
                    v is not None and (type(v) not in (int, float) or not math.isfinite(v))
                    for row in raw
                    for v in row
                ):
                    raise ValueError("invalid metric")
                available = [v for row in raw for v in row if v is not None]
                # Complete clusters only; undefined full liquidation is not zero or a win/loss.
                complete = [statistics.fmean(row) for row in raw if all(v is not None for v in row)]
                loo = (
                    [
                        statistics.fmean(complete[:j] + complete[j + 1 :])
                        for j in range(len(complete))
                    ]
                    if len(complete) > 1
                    else []
                )
                cells[metric] = {
                    "defined_cells": len(available),
                    "undefined_cells": 25 - len(available),
                    "positive_cells": sum(v > 0 for v in available),
                    "negative_cells": sum(v < 0 for v in available),
                    "complete_seed_clusters": len(complete),
                    "cluster_means": [
                        statistics.fmean(row) if all(v is not None for v in row) else None
                        for row in raw
                    ],
                    "complete_cluster_mean": statistics.fmean(complete) if complete else None,
                    "complete_cluster_mean_min": min(complete) if complete else None,
                    "complete_cluster_mean_max": max(complete) if complete else None,
                    "leave_one_complete_cluster_out_min": min(loo) if loo else None,
                    "leave_one_complete_cluster_out_max": max(loo) if loo else None,
                    "scene_means": {
                        s: statistics.fmean(vs)
                        if len(vs := [r[j] for r in raw if r[j] is not None]) == len(SEEDS)
                        else None
                        for j, s in enumerate(SCENES)
                    },
                    "raw_by_cluster_and_scene": raw,
                }
            results[a][b] = cells
    return {
        "scope": "descriptive engineering evidence only; not a formal holdout or ranking",
        "scenes": SCENES,
        "seed_cluster_count": len(SEEDS),
        "scene_seed_cells": 25,
        "strategy_count": len(STRATEGIES),
        "trial_count": len(trials),
        "source_commit": source["source_commit"],
        "comparison_direction": (
            "strategy minus reference; higher return positive, higher drawdown worse"
        ),
        "results": results,
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    raw = args.source.read_bytes()
    data = summarize(json.loads(raw))
    data["source_sha256"] = hashlib.sha256(raw).hexdigest()
    with args.output.open("x", encoding="utf8") as f:
        json.dump(data, f, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
