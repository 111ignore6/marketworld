"""Source-only unified paced engineering run with explicit injected clock."""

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
from marketworld.scenarios.paced_research_contract import PacedResearchPlan, validate_exact_plan
from marketworld.scenarios.pacing import TrialTiming
from marketworld.scenarios.process_decider import ProcessDecider


def run_paced_research(
    plan: PacedResearchPlan, output: Path, command: Sequence[str]
) -> dict[str, Any]:
    validate_exact_plan(plan)
    if not command or any(not isinstance(s, str) or not s for s in command):
        raise ValueError("invalid explicit paced entrant command")
    if output.exists() or output.is_symlink():
        raise ValueError("paced research output must be fresh")
    try:
        from marketworld.evaluation.unified_intraday_snapshot import audit_paced_market_snapshot
    except ImportError as exc:
        raise ValueError("paced independent valuation adapter missing") from exc
    if not callable(audit_paced_market_snapshot):
        raise ValueError("paced valuation adapter missing")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="paced-source-entrant-", dir=output.parent) as agent:
        with ProcessDecider(
            command, Path(agent), 2.0, env=_agent_environment(Path(agent), {})
        ) as decide:
            return run_economic_trial(
                WorldConfig(**plan.config()),
                output,
                decide,
                paced_research_plan=plan,
                timing=TrialTiming("paced-intraday", 2.0),
                budget=TrialBudget(wall_seconds=4500),
                **plan.options(),
            )


def main(argv: Sequence[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", required=True, type=int)
    p.add_argument("--output", type=Path)
    p.add_argument("--entrant-command", help="trusted JSON token array; no shell")
    p.add_argument("--plan-only", action="store_true")
    a = p.parse_args(argv)
    try:
        plan = PacedResearchPlan(a.seed)
        if a.plan_only:
            print(json.dumps({**plan.identity(), "plan_sha256": plan.commitment}, indent=2))
            return
        if a.output is None or a.entrant_command is None:
            raise ValueError("explicit fresh output and independent process command required")
        cmd = json.loads(a.entrant_command)
        if not isinstance(cmd, list):
            raise ValueError("entrant command must be JSON array")
        r = run_paced_research(plan, a.output, cmd)
    except ValueError as exc:
        p.error(str(exc))
    print(json.dumps(r, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
