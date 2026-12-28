"""Strict operator-approved launch edition outside its own host source commitment."""

from __future__ import annotations

import json
import re
from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.scenarios.exam_stimulus import ExamStimulusPlan
from marketworld.scenarios.research_edition_contract import SOURCE_FILES

VERSION = "marketworld-exam-launch-research-v1"
ENDPOINT = "marketworld-product-http-scripted-exam-research-v3"
BUDGET = {
    "decision_ms": 30000,
    "wall_seconds": 600,
    "rss_bytes": 1024**3,
    "workspace_bytes": 1024**3,
    "decisions": 180,
}


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value: Any) -> str:
    return sha256(canonical(value)).hexdigest()


def hexstr(value: Any, n: int) -> bool:
    return (
        isinstance(value, str) and len(value) == n and re.fullmatch(r"[0-9a-f]+", value) is not None
    )


def host_source_files() -> dict[str, str]:
    package = Path(__file__).resolve().parent.parent
    extra = (
        "scenarios/exam_stimulus.py",
        "scenarios/exam_launch.py",
        "scenarios/product_research.py",
        "scenarios/run_product_research.py",
        "scenarios/physical_selective_fact.py",
        "scenarios/live_physical_operator.py",
        "scenarios/physical_research_world.py",
        "scenarios/physical_shock_contract.py",
        "scenarios/http_decider.py",
        "scenarios/product_client.py",
        "evaluation/cohort_research.py",
        "evaluation/exam_registry_research.py",
    )
    return {
        name: sha256((package / name).read_bytes()).hexdigest()
        for name in sorted(set((*SOURCE_FILES, *extra)))
    }


def validate_launch(
    raw: bytes, expected_sha: str, plan: ExamStimulusPlan, sources: dict[str, str] | None = None
) -> dict[str, Any]:
    if len(raw) > 65536 or not hexstr(expected_sha, 64) or sha256(raw).hexdigest() != expected_sha:
        raise ValueError("exact approved launch edition bytes differ")
    try:
        v = json.loads(raw)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError("malformed launch edition") from exc
    if (
        type(v) is not dict
        or raw != canonical(v) + b"\n"
        or set(v)
        != {
            "schema",
            "host_source_commit",
            "host_source_tree",
            "host_source_sha256",
            "plan_sha256",
            "plan_edition_sha256",
            "script_sha256",
            "seed_commitment",
            "endpoint",
            "budget",
            "entrants",
            "ranking_eligible",
            "score_eligible",
        }
    ):
        raise ValueError("launch edition noncanonical or unknown fields")
    if (
        v["schema"] != VERSION
        or not hexstr(v["host_source_commit"], 40)
        or not hexstr(v["host_source_tree"], 40)
        or v["host_source_sha256"] != digest(host_source_files() if sources is None else sources)
        or v["plan_sha256"] != plan.commitment
        or v["plan_edition_sha256"] != plan.edition_sha256
        or v["script_sha256"] != plan.script_sha256
        or v["seed_commitment"] != plan.seed_commitment
        or v["endpoint"] != ENDPOINT
        or v["budget"] != BUDGET
        or any(type(x) is not int for x in v["budget"].values())
        or v["ranking_eligible"] is not False
        or v["score_eligible"] is not False
    ):
        raise ValueError("launch edition profile, source or plan differs")
    entrants = v["entrants"]
    if type(entrants) is not list or not 2 <= len(entrants) <= 32:
        raise ValueError("launch edition requires predeclared cohort")
    seen = set()
    for entrant in entrants:
        if (
            type(entrant) is not dict
            or set(entrant) != {"solver_id", "artifact_sha256", "invocation_sha256"}
            or not isinstance(entrant["solver_id"], str)
            or re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", entrant["solver_id"]) is None
            or entrant["solver_id"] in seen
            or not all(hexstr(entrant[k], 64) for k in ("artifact_sha256", "invocation_sha256"))
        ):
            raise ValueError("invalid operator-attested entrant commitment")
        seen.add(entrant["solver_id"])
    return v


def load_launch(path: Path, expected_sha: str, plan: ExamStimulusPlan) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        raise ValueError("regular launch edition file required")
    with path.open("rb") as f:
        return validate_launch(f.read(65537), expected_sha, plan)


def select_solver(launch: dict[str, Any], solver_id: str) -> dict[str, str]:
    match = [e for e in launch["entrants"] if e["solver_id"] == solver_id]
    if len(match) != 1:
        raise ValueError("solver identity not predeclared")
    return dict(match[0])


if __name__ == "__main__":
    # Operator-only helper to freeze a separate launch edition after source commit.
    print(
        json.dumps(
            {
                "source_file_sha256": host_source_files(),
                "host_source_sha256": digest(host_source_files()),
            },
            sort_keys=True,
        )
    )
