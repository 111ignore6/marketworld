"""Run and independently qualify fixed held-position research worlds."""

import argparse
import json
from pathlib import Path

from marketworld.evaluation.research_durable import (
    artifact_commitment,
    durable_research,
    reproduced_durable_research,
    run_controlled_world,
)
from marketworld.scenarios.economic_world import WorldConfig


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--scene", choices=["normal", "supply_crisis"], required=True)
    parser.add_argument("--arm", choices=["legacy", "combined"], required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=False)
    args.output.mkdir(parents=True, exist_ok=False)
    world = args.work / "world"
    cfg = WorldConfig(args.seed, args.scene, firms=20, background_traders=100)
    run_controlled_world(cfg, world, arm=args.arm)
    commitment = artifact_commitment(world)
    if args.arm == "legacy":
        result = durable_research(world, commitment)
    else:
        result = reproduced_durable_research(world, commitment, args.work / "fresh-reproduction")
    execution = result["research_report"]["terminal_execution"]
    if not execution["positions"]:
        raise ValueError("held-position audit did not retain any inventory")
    if result["ranking_eligible"] or result["research_report"]["ranking_eligible"]:
        raise ValueError("research evidence cannot rank")
    (args.output / "research.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "world": result["world"],
                "arm": result["policy_arm"],
                "provenance": result["policy_provenance"],
                "legacy": result["legacy_v1_metrics"],
                "candidate_delta": result["metric_differences_candidate_minus_legacy"],
                "full_liquidation_return": execution["full_liquidation_return"],
                "position_count": len(execution["positions"]),
                "rank_eligible": result["ranking_eligible"],
            }
        )
    )


if __name__ == "__main__":
    main()
