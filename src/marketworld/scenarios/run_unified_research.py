"""Explicit local source-only research edition runner; no official admission."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.economic_trial import (
    TrialBudget,
    run_economic_trial,
)
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.process_decider import ProcessDecider
from marketworld.scenarios.research_edition_contract import (
    PROFILES,
    SCENARIOS,
    ResearchEditionPlan,
    resolve_profile,
    validate_runner_contract,
)


def run_unified_research(
    plan: ResearchEditionPlan,
    output: Path,
    command: Sequence[str],
) -> dict[str, Any]:
    """A single isolated independent process world, standard six-window scope."""
    validate_runner_contract(plan, run_economic_trial)
    if not command or any(not isinstance(s, str) or not s for s in command):
        raise ValueError("invalid explicit entrant command")
    # Reject before subprocess or output directory creation.
    if output.exists() or output.is_symlink():
        raise ValueError("research output must be fresh")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="unified-entrant-", dir=output.parent) as agent:
        with ProcessDecider(
            command, Path(agent), 30.0, env=_agent_environment(Path(agent), {})
        ) as decide:
            return run_economic_trial(
                WorldConfig(**plan.config()),
                output,
                decide,
                research_edition_plan=plan,
                budget=TrialBudget(wall_seconds=600),
                **plan.options(),
            )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--scenario", choices=SCENARIOS, default="normal")
    parser.add_argument("--severity", choices=("elevated", "severe"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--entrant-command", required=True, help="trusted JSON token array, no shell"
    )
    args = parser.parse_args(argv)
    try:
        plan = resolve_profile(
            args.profile, seed=args.seed, scenario=args.scenario, severity=args.severity
        )
        cmd = json.loads(args.entrant_command)
        if not isinstance(cmd, list):
            raise ValueError("entrant command must be a JSON array")
        report = run_unified_research(plan, args.output, cmd)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
