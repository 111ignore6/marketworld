"""Bounded public-seed engineering discrimination pilot, not official ranking."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from marketworld.control.economics import _reject_research_report
from marketworld.evaluation.unified_research_scoring import (
    unified_artifact_commitment, verify_unified_edition,
)
from marketworld.scenarios.economic_matrix_dispatch import _validate_report
from marketworld.scenarios.research_edition_contract import (
    resolve_profile, verify_quarantine_location,
)
from marketworld.scenarios.run_unified_research import run_unified_research
from marketworld.scenarios.unified_research_profiles import profile_version_proof
from unified_native_qualification import MODULES, attest, canonical, digest, resource_and_valuation

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tools/discrimination_pilot_manifest.json"
M = json.loads(MANIFEST.read_text(encoding="utf-8"))


def require(test, message):
    if not test:
        raise ValueError(message)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(canonical(value) + b"\n")


def source_proof(source, tree):
    inherited = attest(source, tree)
    for name in MODULES:
        rel = "src/marketworld/" + name
        require(subprocess.check_output(["git", "show", "HEAD:" + rel], cwd=ROOT) == (ROOT / rel).read_bytes(), "Git source module differs: " + rel)
    raw = subprocess.check_output(["git", "show", "HEAD:tools/discrimination_pilot_manifest.json"], cwd=ROOT)
    require(raw == MANIFEST.read_bytes(), "manifest checkout bytes differ")
    parent = subprocess.check_output(["git", "rev-parse", "HEAD^"], cwd=ROOT, text=True).strip()
    require(parent == M["parent"], "unexpected source parent")
    require(subprocess.check_output(["git", "rev-parse", "HEAD^1^{tree}"], cwd=ROOT, text=True).strip() == M["parent_tree"], "unexpected source parent tree")
    require(digest((ROOT / M["entrant"]["path"]).read_bytes()) == M["entrant"]["sha256"], "entrant changed")
    for seed in M["seeds"]:
        for scenario in M["scenarios"]:
            plan = resolve_profile(M["profile"], seed=seed, scenario=scenario)
            c = plan.config()
            require((c["firms"], c["background_traders"], c["history_days"], c["trading_days"], c["windows_per_day"]) == (20,100,120,30,6), "profile world differs")
    return {**inherited, "pilot_manifest_sha256": digest(raw), "pilot_tool_sha256": digest(Path(__file__).read_bytes()), "parent": parent}


def run_cell(source, tree, seed, scenario, work, evidence):
    require(seed in M["seeds"] and scenario in M["scenarios"], "uncommitted cell")
    inp = source_proof(source, tree)
    plan = resolve_profile(M["profile"], seed=seed, scenario=scenario)
    identity = {"source": inp, "seed": seed, "scenario": scenario, "plan": plan.identity(), "plan_sha256": plan.commitment}
    write(evidence / "input.json", identity)
    rows = []
    for strategy in M["strategies"]:
        out = work / strategy
        try:
            cmd = [sys.executable, "-I", "-S", str(ROOT / M["entrant"]["path"]), "--strategy", strategy, "--policy-seed", str(M["entrant"]["policy_seed"])]
            report = run_unified_research(plan, out, cmd)
            verify_quarantine_location(plan, out)
            frozen = unified_artifact_commitment(out, plan.profile)
            proof = verify_unified_edition(out, plan, frozen, version_proof=profile_version_proof(plan))
            require(unified_artifact_commitment(out, plan.profile) == frozen, "retained evidence changed")
            p = proof["provenance"]
            require(proof["ranking_eligible"] is False and proof["score_eligible"] is False and p["ledger_and_tape_replayed"] and p["all_artifact_hashes_unchanged"], "unqualified replay")
            require(not (out / "report.json").exists(), "official report present")
            for gate in (lambda: _reject_research_report(report), lambda: _validate_report(report, {}, {})):
                try:
                    gate()
                except ValueError:
                    pass
                else:
                    raise ValueError("official admission unexpectedly accepts research")
            resource, valuation = resource_and_valuation(report, proof)
            row = {"strategy": strategy, "status": "verified", "score_eligible": False, "ranking_eligible": False, "resource": resource, "valuation": valuation,
                   "state": report["state_fingerprint"], "public_projection": report["public_projection_sha256"],
                   "history_boundary": report["traded_prehistory"]["boundary_state_fingerprint"],
                   "proof_sha256": digest(canonical(proof)), "artifact_commitment": frozen, "actual_tape": p}
        except Exception as exc:
            row = {"strategy": strategy, "status": "failed", "error_type": type(exc).__name__, "error": str(exc)}
        rows.append(row)
        write(evidence / (strategy + ".json"), row)
    valid = all(r["status"] == "verified" for r in rows) and len({r["public_projection"] for r in rows}) == 1 and len({r["history_boundary"] for r in rows}) == 1
    write(evidence / "cell.json", {**identity, "status": "verified" if valid else "failed", "rows": rows})
    return 0 if valid else 1


def aggregate(source, tree, inputs, evidence):
    expected = {(s,c) for s in M["seeds"] for c in M["scenarios"]}
    inp = source_proof(source, tree)
    cells = {}
    errors = []
    for path in inputs.rglob("cell.json"):
        c = json.loads(path.read_text())
        key = c["seed"],c["scenario"]
        if key not in expected or key in cells or c["source"] != inp:
            errors.append("unknown, duplicate or mismatched cell")
            continue
        cells[key] = c
    contrasts = []
    for seed, scenario in sorted(expected):
        c = cells.get((seed, scenario))
        if not c or c["status"] != "verified":
            errors.append(f"incomplete cell {seed}/{scenario}")
            continue
        rows = c["rows"]
        if [r["strategy"] for r in rows] != M["strategies"] or any(r["status"] != "verified" or r["score_eligible"] is not False or r["ranking_eligible"] is not False for r in rows):
            errors.append(f"invalid row coverage {seed}/{scenario}")
            continue
        base = rows[1]["valuation"]
        for row in rows:
            q = row["valuation"]
            liquid = q["full_liquidation_return"]
            bl = base["full_liquidation_return"]
            contrasts.append({"seed": seed, "scenario": scenario, "strategy": row["strategy"], "mark_minus_buy_hold": q["marked_return"]-base["marked_return"], "liquid_minus_buy_hold": None if liquid is None or bl is None else liquid-bl, "marked_minus_full_liquidation": None if liquid is None else q["marked_return"]-liquid, "fully_executable": q["fully_executable"]})
    write(evidence, {"scope":"descriptive public engineering pairs only; two seed clusters, no statistical inference, calibration or ranking", "status":"verified" if not errors else "failed", "errors":errors, "cells":list(cells.values()), "contrasts":contrasts})
    return int(bool(errors))


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--source",required=True)
    p.add_argument("--tree",required=True)
    p.add_argument("--seed",type=int)
    p.add_argument("--scenario")
    p.add_argument("--work",type=Path)
    p.add_argument("--evidence",type=Path,required=True)
    p.add_argument("--aggregate",type=Path)
    a=p.parse_args()
    if a.aggregate:
        raise SystemExit(aggregate(a.source,a.tree,a.aggregate,a.evidence))
    raise SystemExit(run_cell(a.source,a.tree,a.seed,a.scenario,a.work,a.evidence))
