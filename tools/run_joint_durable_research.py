"""Actual paired joint-policy fresh-world qualification; research only."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from marketworld.evaluation.research_durable import (
    artifact_commitment,
    durable_research,
    joint_reproduced_durable_research,
    reproduced_durable_research,
    run_joint_controlled_world,
)
from marketworld.scenarios.economic_world import WorldConfig


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--profile", choices=["held-position-v1", "designated-high-sell-v1"], required=True
    )
    p.add_argument("--arm", choices=["combined", "combined-bounded"], required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--source", help="exact source commit for native producer provenance")
    args = p.parse_args()
    source_provenance = None
    if args.source:
        from joint_native_qualification import provenance

        source_provenance = provenance(args.source)
    args.output.mkdir(parents=True, exist_ok=False)
    world = args.output / "world"
    scene = "normal" if args.profile == "held-position-v1" else "supply_crisis"
    cfg = WorldConfig(args.seed, scene, firms=20, background_traders=100)
    run_joint_controlled_world(cfg, world, arm=args.arm, profile=args.profile)
    commitment = artifact_commitment(world)
    if args.arm == "combined-bounded":
        # Legacy v1 verifier must explicitly fail closed, before attempting replay.
        for audit, extra in (
            (durable_research, ()),
            (reproduced_durable_research, (args.output / "unwanted-reproduction",)),
        ):
            try:
                audit(world, commitment, *extra)
            except ValueError as exc:
                if "supported completed" not in str(exc):
                    raise
            else:
                raise ValueError("old verifier admitted bounded candidate")
    result = joint_reproduced_durable_research(
        world,
        commitment,
        args.output / "fresh",
        arm=args.arm,
        profile=args.profile,
    )
    execution = result["research_report"]["terminal_execution"]
    if args.profile == "held-position-v1" and not execution["positions"]:
        raise ValueError("held-position audit did not retain any inventory")
    if result["ranking_eligible"]:
        raise ValueError("research evidence cannot rank")
    if source_provenance is not None:
        if provenance(args.source) != source_provenance:
            raise ValueError("source or loaded module changed during the joint trial")
        result["source_execution_provenance"] = source_provenance
    with (args.output / "research.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
    print(
        json.dumps(
            {
                "profile": args.profile,
                "arm": args.arm,
                "world": result["world"],
                "schema": result["schema"],
                "provenance": result["policy_provenance"],
                "state_fingerprint": result["research_report"]["provenance"]["state_fingerprint"],
                "tape_sha256": result["provenance"]["ordered_actions_and_trades_sha256"],
                "trade_count": result["provenance"]["complete_tape_trade_count"],
                "legacy_return": result["legacy_v1_metrics"]["total_return"],
                "legacy_period_count": result["legacy_v1_metrics"]["period_count"],
                "corrected_period_count": result["research_report"]["marked_curve_diagnostic"][
                    "period_count"
                ],
                "terminal_marked_return": execution["book_mark_return_not_executable"],
                "full_liquidation_return": execution["full_liquidation_return"],
                "marked_inventory_executable_fraction": execution[
                    "marked_inventory_executable_fraction"
                ],
                "position_count": len(execution["positions"]),
                "ranking_eligible": result["ranking_eligible"],
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
