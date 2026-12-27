"""Operator-only paired economic baseline plan; never launches trials."""
from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from typing import Any, Final, Literal

from marketworld.scenarios.background_market import LiquidityProfile, MakerPolicy
from marketworld.scenarios.economic_world import Scenario, WorldConfig

SCENARIOS: Final[tuple[Scenario, ...]] = (
    "normal", "speculation", "supply_crisis", "information_noise", "transition",
)
STRATEGIES: Final = (
    "cash", "buy-hold", "equal-weight", "random", "momentum", "mean-reversion", "fundamental",
)
MAX_PAIRED_SEEDS: Final = 32


def plan_baseline_matrix(
    world_seeds: Sequence[int], *, policy_seed_root: int, entrant_script: Path,
    interpreter: str = "python", firms: int = 12, background_traders: int = 50,
    trading_days: int = 30, maker_policy: MakerPolicy = "legacy",
    liquidity_profile: LiquidityProfile = "legacy",
    history_mode: Literal["reference", "continuous-v1"] = "reference",
) -> dict[str, Any]:
    """Commit 5 scenarios × 7 baselines × paired exogenous seeds; no dispatch.

    Each trial owns a separate market. Identical public exogenous worlds do not
    imply identical traded prices, fills, book depth, or participant outcomes.
    Policy randomness is domain-separated from operator world seeds.
    """
    if (
        not 1 <= len(world_seeds) <= MAX_PAIRED_SEEDS
        or any(type(s) is not int or not 0 <= s < 2**256 for s in world_seeds)
        or len(set(world_seeds)) != len(world_seeds)
        or type(policy_seed_root) is not int or not 0 <= policy_seed_root < 2**256
        or not isinstance(interpreter, str) or not interpreter
        or maker_policy not in ("legacy", "inventory-v1")
        or liquidity_profile not in ("legacy", "notional-v1")
        or (liquidity_profile == "notional-v1" and maker_policy != "inventory-v1")
        or history_mode not in ("reference", "continuous-v1")
    ):
        raise ValueError("invalid paired matrix or policy RNG seed")
    script = entrant_script.resolve(strict=True)
    artifact_hash = sha256(script.read_bytes()).hexdigest()
    trials = []
    for scenario in SCENARIOS:
        for index, world_seed in enumerate(world_seeds):
            config = WorldConfig(
                world_seed, scenario, firms=firms, background_traders=background_traders,
                trading_days=trading_days, real_seconds=trading_days * 120,
            )
            # Replicate index and scenario are public labels. Private world
            # seeds are not an input to the policy RNG or entrant command.
            policy_seed = int.from_bytes(sha256(
                f"economic-baseline-policy-v1:{policy_seed_root}:{scenario}:{index}".encode(),
            ).digest()[:16], "big")
            pair_id = f"{scenario}-pair-{index + 1:02d}"
            for strategy in STRATEGIES:
                trials.append({
                    "trial_id": f"{pair_id}-{strategy}", "pair_id": pair_id,
                    "strategy": strategy, "world_config": asdict(config),
                    "policy_seed": policy_seed,
                    "entrant_command": [
                        interpreter, "-I", "-S", str(script), "--strategy", strategy,
                        "--policy-seed", str(policy_seed),
                    ],
                    "entrant_sha256": artifact_hash,
                    "state": "planned",
                })
    identity: dict[str, Any] = {
        "plan_version": 1, "protocol": "marketworld-economic-window-v1",
        "scope": "operator-private planning manifest, no execution or ranking",
        "pairing_basis": "same scenario and private exogenous world seed; separate exchange",
        "scenarios": list(SCENARIOS), "strategies": list(STRATEGIES),
        "paired_seed_count": len(world_seeds), "trial_count": len(trials),
        "trial_settings": {
            "background_group_traders": 16, "maker_depth_multiplier": 1,
            "maker_policy": maker_policy, "enable_public_sentiment": True,
            "compact_terminal_storage": True, "range_codec": "zstd-19",
            "decision_timeout_seconds": 10, "max_wall_seconds": 900,
            "max_rss_mib": 1024, "max_workspace_mib": 1024,
        },
        "trials": trials,
    }
    # Preserve the v1 commitment schema and meaning. A new explicit calibrated
    # supply profile is v2, never silently reinterpreted under a v1 digest.
    if liquidity_profile != "legacy":
        identity["plan_version"] = 2
        identity["trial_settings"]["liquidity_profile"] = liquidity_profile
    if history_mode != "reference":
        identity["plan_version"] = 3
        identity["trial_settings"]["liquidity_profile"] = liquidity_profile
        identity["trial_settings"]["history_mode"] = history_mode
    data = json.dumps(identity, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {**identity, "plan_sha256": sha256(data.encode()).hexdigest()}


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--world-seeds", nargs="+", type=int, required=True)
    parser.add_argument("--policy-seed-root", type=int, required=True)
    parser.add_argument("--entrant-script", type=Path, required=True)
    parser.add_argument("--interpreter", default="python")
    parser.add_argument("--firms", type=int, default=12)
    parser.add_argument("--background-traders", type=int, default=50)
    parser.add_argument("--trading-days", type=int, choices=(30, 60), default=30)
    parser.add_argument("--maker-policy", choices=("legacy", "inventory-v1"), default="legacy")
    parser.add_argument("--liquidity-profile", choices=("legacy", "notional-v1"), default="legacy")
    parser.add_argument("--history-mode", choices=("reference", "continuous-v1"),
                        default="reference")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = plan_baseline_matrix(
        args.world_seeds, policy_seed_root=args.policy_seed_root,
        entrant_script=args.entrant_script, interpreter=args.interpreter,
        firms=args.firms, background_traders=args.background_traders,
        trading_days=args.trading_days, maker_policy=args.maker_policy,
        liquidity_profile=args.liquidity_profile,
        history_mode=args.history_mode,
    )
    # The file contains private operator seeds, never send it to a contestant.
    # Never overwrite existing commitments or automatically run the plan.
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(f"Planned {result['trial_count']} independent trials; none dispatched.")


if __name__ == "__main__":
    main()
