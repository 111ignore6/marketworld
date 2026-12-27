"""Run the exact Windows native paced qualification plan, never an injected clock."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.economic_trial import TrialBudget, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.native_paced_research_contract import (
    NativePacedResearchPlan,
    require_native_host,
    validate_exact_native_plan,
)
from marketworld.scenarios.pacing import TrialTiming
from marketworld.scenarios.process_decider import ProcessDecider


def run_native_paced_research(
    plan: NativePacedResearchPlan, output: Path, command: Sequence[str]
) -> dict[str, Any]:
    validate_exact_native_plan(plan)
    require_native_host()
    if not command or any(type(s) is not str or not s for s in command):
        raise ValueError("explicit independent process command required")
    if output.exists() or output.is_symlink():
        raise ValueError("fresh native output required")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="paced-native-entrant-", dir=output.parent) as agent:
        with ProcessDecider(
            command, Path(agent), 2.0, env=_agent_environment(Path(agent), {})
        ) as decide:
            return run_economic_trial(
                WorldConfig(**plan.config()),
                output,
                decide,
                native_paced_research_plan=plan,
                timing=TrialTiming("paced-intraday", 2.0),
                budget=TrialBudget(wall_seconds=4500),
                **plan.options(),
            )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--entrant-command")
    args = parser.parse_args(argv)
    plan = NativePacedResearchPlan(args.seed)
    if args.plan_only:
        print(json.dumps({**plan.identity(), "plan_sha256": plan.commitment}, indent=2))
        return
    if args.output is None or args.entrant_command is None:
        parser.error("explicit output and entrant command required")
    command = json.loads(args.entrant_command)
    if not isinstance(command, list):
        parser.error("entrant command must be JSON array")
    print(
        json.dumps(run_native_paced_research(plan, args.output, command), indent=2, allow_nan=False)
    )


if __name__ == "__main__":
    main()
