"""Operator-only creation of a new precommitted known-engineering launch edition."""
from __future__ import annotations

import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.scenarios.exam_launch import (
    BUDGET,
    ENDPOINT,
    VERSION,
    canonical,
    digest,
    host_source_files,
    validate_launch,
)
from marketworld.scenarios.exam_stimulus import load_exam_plan


def bounded_json(path: Path) -> Any:
    if not path.is_file() or path.is_symlink():
        raise ValueError("regular operator JSON file required")
    with path.open("rb") as f:
        raw = f.read(65537)
    if len(raw) > 65536:
        raise ValueError("operator JSON file too large")
    return json.loads(raw)


def prepare(
    app: Path,
    output: Path,
    entrants_file: Path,
    plan_file: Path | None = None,
    plan_sha: str | None = None,
) -> dict[str, Any]:
    metadata = bounded_json(app / "PRODUCT-SOURCE.json")
    if (
        not isinstance(metadata, dict)
        or metadata.get("schema") != "marketworld-portable-product-source-v1"
        or metadata.get("ranking_eligible") is not False
    ):
        raise ValueError("exact product portable source metadata required")
    sources = host_source_files()
    source_hash = digest(sources)
    if (
        sources != metadata.get("source_file_sha256")
        or source_hash != metadata.get("host_source_sha256")
    ):
        raise ValueError("installed source differs from exact portable source map")
    if (plan_file is None) != (plan_sha is None):
        raise ValueError("provide exact plan path and SHA together")
    if plan_file is None:
        plan_file = app / "operator-only" / "known-exam-plan.json"
        plan_sha = metadata["known_demo_plan_sha256"]
    assert plan_sha is not None
    plan = load_exam_plan(plan_file, plan_sha)
    if entrants_file.resolve() == (app / "operator-only/demo-entrants.json").resolve():
        for name, key in (
            ("operator-only/demo-entrants.json", "demo_entrants_sha256"),
            ("operator-only/demo-invocations.json", "demo_invocations_sha256"),
            ("clients/reference_agent.py", "reference_agent_sha256"),
        ):
            if sha256((app / name).read_bytes()).hexdigest() != metadata.get(key):
                raise ValueError("bundled reference solver or invocation commitment differs")
    entrants = bounded_json(entrants_file)
    launch = {
        "schema": VERSION,
        "host_source_commit": metadata["host_source_commit"],
        "host_source_tree": metadata["host_source_tree"],
        "host_source_sha256": source_hash,
        "plan_sha256": plan.commitment,
        "plan_edition_sha256": plan.edition_sha256,
        "script_sha256": plan.script_sha256,
        "seed_commitment": plan.seed_commitment,
        "endpoint": ENDPOINT,
        "budget": BUDGET,
        "entrants": entrants,
        "ranking_eligible": False,
        "score_eligible": False,
    }
    raw = canonical(launch) + b"\n"
    expected = sha256(raw).hexdigest()
    validate_launch(raw, expected, plan)
    # The operator must retain the digest before any independent entrant launch.
    with output.open("xb") as f:
        f.write(raw)
    return {
        "launch_edition_sha256": expected,
        "plan_sha256": plan.commitment,
        "host_source_commit": metadata["host_source_commit"],
        "host_source_sha256": source_hash,
        "operator_attested_solver_identity_only": True,
        "ranking_eligible": False,
        "output": str(output),
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path, help="new exact launch-edition JSON path")
    p.add_argument("--entrants", type=Path, required=True, help="operator-known solver commitments")
    p.add_argument("--plan", type=Path)
    p.add_argument("--plan-sha")
    a = p.parse_args()
    result = prepare(
        Path(__file__).resolve().parent, a.output, a.entrants, a.plan, a.plan_sha,
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
