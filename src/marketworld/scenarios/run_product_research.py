"""Launch an actual standard 20/100 research market; external clients connect via HTTP."""

from __future__ import annotations

import argparse
import json
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.scenarios.economic_trial import TrialBudget, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.live_physical_operator import LiveOperatorChannel
from marketworld.scenarios.physical_selective_fact import PhysicalFactGrant
from marketworld.scenarios.product_research import Mode, ProductBridge

SEED = 314159265


def launch(
    root: Path,
    mode: Mode,
    physical: bool,
    *,
    deadline: float = 30,
    wall: int = 600,
    early_fact: bool = False,
) -> dict[str, Any]:
    if early_fact and not physical:
        raise ValueError("selective fact requires live physical command")
    if (physical or mode == "benchmark-rehearsal") and deadline != 30:
        raise ValueError("physical/rehearsal standard requires exact 30-second decision budget")
    if not 1 <= deadline <= 120:
        raise ValueError("free simulator decision budget must be 1..120 seconds")
    if mode != "simulator" and physical:
        raise ValueError("physical intervention unavailable in benchmark rehearsal")
    with TemporaryDirectory(prefix="marketworld-trusted-director-") as private:
        channel = (
            LiveOperatorChannel(Path(private), secrets.token_bytes(32), 15.0) if physical else None
        )
        with ProductBridge(root, mode, deadline, channel) as bridge:
            print(
                json.dumps(
                    {
                        "url": bridge.url,
                        "entrant_token": bridge.token,
                        "operator_token": bridge.operator_token,
                        "mode": mode,
                        "research_only": True,
                    }
                ),
                flush=True,
            )
            return run_economic_trial(
                WorldConfig(SEED),
                root,
                bridge,
                physical_director_trial=physical,
                live_physical_operator=channel,
                physical_fact_grant=PhysicalFactGrant() if early_fact else None,
                world_model="economic-network-accounting-v2",
                maker_policy="inventory-v1",
                liquidity_profile="notional-v1",
                history_mode="continuous-v1",
                maker_quote_anchor_policy="reference-on-untraded-v1",
                background_role_allocation_policy="seeded-stratified-v1",
                willingness_policy="bounded-willingness-v1",
                background_group_traders=16,
                range_codec="zstd-19",
                budget=TrialBudget(wall_seconds=wall),
                http_ready_timeout=180.0,
            )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--mode", choices=("simulator", "benchmark-rehearsal"), default="simulator")
    p.add_argument("--physical", action="store_true", help="trusted one-shot D5 operator channel")
    p.add_argument("--wall", type=int, default=600)
    p.add_argument(
        "--early-fact",
        action="store_true",
        help="fixed authenticated D6 grant; requires --physical",
    )
    p.add_argument(
        "--decision-seconds",
        type=float,
        default=30,
        help="free simulator only (physical/rehearsal fixed 30s)",
    )
    a = p.parse_args()
    report = launch(
        a.output,
        a.mode,
        a.physical,
        deadline=a.decision_seconds,
        wall=a.wall,
        early_fact=a.early_fact,
    )
    print(
        json.dumps(
            {
                "status": report["status"],
                "ranking_eligible": False,
                "result_file": str(a.output / "participant-result.json"),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
