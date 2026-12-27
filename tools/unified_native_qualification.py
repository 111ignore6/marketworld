"""Qualification of exact Windows installed research edition; no official rank."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import math
import platform
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.control.economics import _reject_research_report
from marketworld.evaluation.unified_research_scoring import (
    COMMON_FILES,
    EXTRA_FILES,
    unified_artifact_commitment,
    verify_unified_edition,
)
from marketworld.scenarios.economic_matrix_dispatch import _validate_report
from marketworld.scenarios.research_edition_contract import (
    PROFILES,
    SOURCE_FILES,
    ResearchEditionPlan,
    resolve_profile,
    verify_quarantine_location,
)
from marketworld.scenarios.run_unified_research import run_unified_research
from marketworld.scenarios.unified_research_profiles import profile_version_proof

REPO = Path(__file__).resolve().parent.parent
MANIFEST = REPO / "tools/unified_research_native_manifest.json"
M = json.loads(MANIFEST.read_text(encoding="utf-8"))
MODULES = SOURCE_FILES + (
    "evaluation/research_durable.py",
    "evaluation/liquidation.py",
    "scenarios/process_decider.py",
    "runs/state_stream.py",
    "market/order_book.py",
    "market/compact_book.py",
    "participants/service.py",
    "storage/hybrid_recovery.py",
)


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def require(value: bool, reason: str) -> None:
    if not value:
        raise ValueError(reason)


def sha(value: object, length: int = 64) -> bool:
    return (
        isinstance(value, str)
        and len(value) == length
        and all(c in "0123456789abcdef" for c in value)
    )


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=REPO, text=True).strip()


def attest(source: str, tree: str) -> dict[str, Any]:
    require(
        platform.system() == "Windows"
        and platform.machine().lower() in ("amd64", "x86_64")
        and struct.calcsize("P") == 8,
        "native Windows x64 required",
    )
    require(
        sha(source, 40)
        and sha(tree, 40)
        and git("rev-parse", "HEAD") == source
        and git("rev-parse", "HEAD^{tree}") == tree,
        "checkout source/tree differs",
    )
    require(
        subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], cwd=REPO, check=False).returncode
        == 0,
        "tracked checkout modified",
    )
    mods = {}
    for rel in MODULES:
        module = importlib.import_module("marketworld." + rel[:-3].replace("/", "."))
        require(isinstance(module.__file__, str), "loaded module unavailable")
        loaded = Path(str(module.__file__)).resolve()
        checked = (REPO / "src/marketworld" / rel).resolve()
        require(not loaded.is_relative_to(REPO.resolve()), "expected installed package")
        expected, actual = digest(checked.read_bytes()), digest(loaded.read_bytes())
        require(actual == expected, f"installed source bytes differ: {rel}")
        mods[rel] = {"checkout_sha256": expected, "loaded_sha256": actual}
    entrant = REPO / M["entrant"]["path"]
    require(digest(entrant.read_bytes()) == M["entrant"]["sha256"], "predeclared entrant changed")
    return {
        "source": source,
        "tree": tree,
        "manifest_sha256": digest(MANIFEST.read_bytes()),
        "qualification_tool_sha256": digest(Path(__file__).read_bytes()),
        "loaded_modules": mods,
        "entrant_sha256": M["entrant"]["sha256"],
        "platform": platform.system(),
        "machine": platform.machine(),
        "pointer_bits": struct.calcsize("P") * 8,
        "python": platform.python_version(),
    }


def plan_for(profile: str) -> ResearchEditionPlan:
    if profile not in PROFILES or tuple(M["profiles"]) != PROFILES:
        raise ValueError("unexpected qualification profiles")
    return resolve_profile(profile, **M["profiles"][profile])


def expect_rejected(call: Any, reason: str | None = None) -> str:
    try:
        call()
    except ValueError as exc:
        if reason is not None and reason not in str(exc):
            raise
        return str(exc)
    raise ValueError("negative evidence was admitted")


def negative_checks(root: Path, plan: ResearchEditionPlan) -> dict[str, str]:
    """Never mutate authoritative run. Refreshed hashes don't bypass semantics."""
    report = json.loads((root / "research-report.json").read_text(encoding="utf-8"))
    result = {
        "control": expect_rejected(lambda: _reject_research_report(report), "research-only"),
        "matrix": expect_rejected(lambda: _validate_report(report, {}, {}), "research-only"),
    }
    with TemporaryDirectory(prefix="unified-negative-", dir=root.parent) as temp:
        dest = Path(temp) / "copy"
        shutil.copytree(root, dest)
        frozen = unified_artifact_commitment(dest, plan.profile)
        path = dest / "private-unified-edition.json"
        original = path.read_bytes()
        value = json.loads(original)
        value["edition_plan_sha256"] = "0" * 64
        path.write_bytes(canonical(value))
        result["trusted_hash"] = expect_rejected(
            lambda: verify_unified_edition(
                dest, plan, frozen, version_proof=profile_version_proof(plan)
            ),
            "commitment differs",
        )
        tampered = unified_artifact_commitment(dest, plan.profile)
        result["semantic_manifest"] = expect_rejected(
            lambda: verify_unified_edition(
                dest, plan, tampered, version_proof=profile_version_proof(plan)
            ),
            "manifest differs",
        )
        path.write_bytes(original)
        p = dest / "research-report.json"
        value = json.loads(p.read_bytes())
        value["research_metrics"]["period_count"] = 181
        p.write_bytes(canonical(value))
        tampered = unified_artifact_commitment(dest, plan.profile)
        result["semantic_curve"] = expect_rejected(
            lambda: verify_unified_edition(
                dest, plan, tampered, version_proof=profile_version_proof(plan)
            ),
            "180-period",
        )
        (dest / "report.json").write_text("{}", encoding="utf-8")
        result["official_file"] = expect_rejected(
            lambda: unified_artifact_commitment(dest, plan.profile), "official"
        )
    return result


RESOURCE_COUNTS = (
    "background_submitted",
    "background_accepted",
    "background_rejected",
    "background_cancelled",
    "background_cancelled_accepted",
    "background_fills_on_actions",
    "entrant_actions",
    "entrant_accepted",
    "entrant_fills_on_actions",
)


def finite_number(value: object, *, nullable: bool = False) -> bool:
    return (nullable and value is None) or (
        type(value) in (int, float) and math.isfinite(value)  # type: ignore[arg-type]
    )


def valid_count(value: object) -> bool:
    return type(value) is int and value >= 0


def validate_resource_summary(resource: dict[str, Any], valuation: dict[str, Any]) -> None:
    require(
        set(resource)
        == {
            "wall_seconds",
            "window_p95_ms",
            "window_p99_ms",
            "database_bytes",
            "sampled_peak_rss_bytes",
            "sampled_peak_workspace_bytes",
            "resource_sample_count",
            "formal_counts",
        },
        "resource summary incomplete",
    )
    nums = ("wall_seconds", "window_p95_ms", "window_p99_ms")
    require(
        all(finite_number(resource.get(k)) and resource[k] > 0 for k in nums)
        and resource["window_p99_ms"] >= resource["window_p95_ms"],
        "invalid finite wall/window timings",
    )
    require(
        all(
            valid_count(resource.get(k)) and resource[k] > 0
            for k in (
                "database_bytes",
                "sampled_peak_rss_bytes",
                "sampled_peak_workspace_bytes",
                "resource_sample_count",
            )
        ),
        "invalid sampled resource counts",
    )
    counts = resource["formal_counts"]
    require(
        isinstance(counts, dict)
        and set(counts) == set(RESOURCE_COUNTS)
        and all(valid_count(v) for v in counts.values()),
        "invalid formal action/fill counts",
    )
    require(
        counts["background_accepted"]
        + counts["background_cancelled_accepted"]
        + counts["background_rejected"]
        == counts["background_submitted"] + counts["background_cancelled"],
        "background count reconciliation differs",
    )
    require(
        set(valuation)
        == {
            "marked_return",
            "maximum_drawdown",
            "full_liquidation_return",
            "marked_inventory_executable_fraction",
            "fully_executable",
        },
        "valuation summary incomplete",
    )
    require(
        finite_number(valuation["marked_return"])
        and finite_number(valuation["maximum_drawdown"])
        and 0 <= valuation["maximum_drawdown"] <= 1,
        "invalid finite research marked metrics",
    )
    coverage = valuation["marked_inventory_executable_fraction"]
    require(
        finite_number(coverage, nullable=True) and (coverage is None or 0 <= coverage <= 1),
        "invalid liquidation coverage",
    )
    full = valuation["full_liquidation_return"]
    fully = valuation["fully_executable"]
    require(
        type(fully) is bool
        and finite_number(full, nullable=True)
        and ((full is not None) == fully),
        "invalid liquidation return/feasibility",
    )


def resource_and_valuation(
    report: dict[str, Any], proof: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    samples = report["resource_samples"]
    resource = {
        k: report[k]
        for k in (
            "wall_seconds",
            "window_p95_ms",
            "window_p99_ms",
            "database_bytes",
        )
    }
    for k in ("sampled_peak_rss_bytes", "sampled_peak_workspace_bytes"):
        values = [v[k] for v in samples.values() if valid_count(v.get(k))]
        require(bool(values), "missing sampled resources")
        resource[k] = max(values)
    resource["resource_sample_count"] = sum(v.get("resource_samples", 0) for v in samples.values())
    resource["formal_counts"] = {k: report[k] for k in RESOURCE_COUNTS}
    research = proof["research_report"]
    mark = research["marked_curve_diagnostic"]
    terminal = research["terminal_execution"]
    valuation = {
        "marked_return": mark["total_return"],
        "maximum_drawdown": mark["maximum_drawdown"],
        "full_liquidation_return": terminal["full_liquidation_return"],
        "marked_inventory_executable_fraction": terminal["marked_inventory_executable_fraction"],
        "fully_executable": terminal["fully_executable"],
    }
    validate_resource_summary(resource, valuation)
    return resource, valuation


def produce(source: str, tree: str, profile: str, out: Path, evidence: Path) -> None:
    evidence.mkdir(parents=True, exist_ok=False)
    inp = attest(source, tree)
    plan = plan_for(profile)
    separate_input = {
        "input": inp,
        "profile": profile,
        "plan": plan.identity(),
        "plan_sha256": plan.commitment,
        "world": M["world"],
    }
    (evidence / "input.json").write_bytes(canonical(separate_input) + b"\n")
    cmd = [
        sys.executable,
        str(REPO / M["entrant"]["path"]),
        "--strategy",
        M["entrant"]["strategy"],
        "--policy-seed",
        str(M["entrant"]["policy_seed"]),
    ]
    report = run_unified_research(plan, out, cmd)
    verify_quarantine_location(plan, out)
    frozen = unified_artifact_commitment(out, profile)
    proof = verify_unified_edition(out, plan, frozen, version_proof=profile_version_proof(plan))
    negatives = negative_checks(out, plan)
    require(unified_artifact_commitment(out, profile) == frozen, "original proof changed")
    require(attest(source, tree) == inp, "source identity changed during run")
    p = proof["provenance"]
    metrics = proof["research_report"]["marked_curve_diagnostic"]
    require(
        proof["ranking_eligible"] is False
        and proof["score_eligible"] is False
        and p["ledger_and_tape_replayed"] is True
        and p["all_artifact_hashes_unchanged"] is True
        and metrics is not None
        and metrics["period_count"] == 180,
        "unqualified research result",
    )
    resource, valuation = resource_and_valuation(report, proof)
    result = {
        "qualification_schema": "unified-research-native-arm-v1",
        "input": inp,
        "profile": profile,
        "plan": plan.identity(),
        "plan_sha256": plan.commitment,
        "world": M["world"],
        "ranking_eligible": False,
        "score_eligible": False,
        "independent_proof_sha256": digest(canonical(proof)),
        "artifact_commitment": frozen,
        "native_research_completed": True,
        "negative_checks": negatives,
        "marked_period_count": metrics["period_count"],
        "actual_tape": p,
        "state_fingerprint": report["state_fingerprint"],
        "official_report_present": False,
        "research_report_sha256": frozen["research-report.json"],
        "resource_summary": resource,
        "valuation_summary": valuation,
    }
    (evidence / "arm.json").write_bytes(canonical(result) + b"\n")


def verify_focused_shards(directory: Path, source: str) -> dict[str, Any]:
    """Require every preregistered independent suite's successful exact JUnit."""
    rows = {}
    expected = M["focused_suites"]
    for p in directory.rglob("status.json"):
        status = json.loads(p.read_text(encoding="utf-8-sig"))
        suite = status.get("suite")
        require(suite in expected and suite not in rows, "unknown/duplicate focused suite")
        require(
            status.get("source") == source and status.get("status") == "success",
            "focused shard did not complete on exact source",
        )
        junit = p.parent / "junit.xml"
        log = p.parent / "test.log"
        require(
            junit.is_file() and log.is_file() and log.stat().st_size > 0,
            "focused shard raw evidence missing",
        )
        xml = ET.fromstring(junit.read_bytes())
        suites = [xml] if xml.tag == "testsuite" else list(xml.findall("testsuite"))
        require(bool(suites), "focused JUnit missing suites")
        totals = {
            k: sum(int(x.attrib[k]) for x in suites)
            for k in (
                "tests",
                "failures",
                "errors",
                "skipped",
            )
        }
        require(
            totals == {"tests": expected[suite], "failures": 0, "errors": 0, "skipped": 0},
            "focused shard JUnit counts differ",
        )
        rows[suite] = {
            **totals,
            "junit_sha256": digest(junit.read_bytes()),
            "log_sha256": digest(log.read_bytes()),
        }
    require(set(rows) == set(expected), "focused suite evidence incomplete")
    return rows


def aggregate(source: str, tree: str, directory: Path, output: Path, focused_dir: Path) -> None:
    inp = attest(source, tree)
    focused = verify_focused_shards(focused_dir, source)
    require(
        not list(directory.rglob("failure.json")), "native arm emitted failure/partial evidence"
    )
    rows = {}
    for path in directory.rglob("arm.json"):
        r = json.loads(path.read_text(encoding="utf-8"))
        profile = r.get("profile")
        require(profile in PROFILES and profile not in rows, "unknown or duplicate native arm")
        plan = plan_for(profile)
        separate = json.loads((path.parent / "input.json").read_text(encoding="utf-8"))
        expected_input = {k: r[k] for k in ("input", "profile", "plan", "plan_sha256", "world")}
        require(
            separate == expected_input, "separate input.json does not match arm provenance/plan"
        )
        validate_resource_summary(r["resource_summary"], r["valuation_summary"])
        # Different Windows runners can use slightly different Python patch versions;
        # all checkout/module/manifest/input facts must be exact.
        comparable = (
            "source",
            "tree",
            "manifest_sha256",
            "qualification_tool_sha256",
            "loaded_modules",
            "entrant_sha256",
            "platform",
            "pointer_bits",
            "python",
        )
        require(all(r["input"].get(k) == inp[k] for k in comparable), "arm source differs")
        require(r["input"]["machine"].lower() in ("amd64", "x86_64"), "arm architecture differs")
        require(
            r["qualification_schema"] == "unified-research-native-arm-v1"
            and r["plan"] == plan.identity()
            and r["plan_sha256"] == plan.commitment
            and r["world"] == M["world"]
            and r["ranking_eligible"] is False
            and r["score_eligible"] is False
            and r["official_report_present"] is False
            and r["native_research_completed"] is True
            and r["marked_period_count"] == 180
            and sha(r["independent_proof_sha256"])
            and sha(r["state_fingerprint"]),
            "unqualified native record",
        )
        require(
            set(r["negative_checks"])
            == {
                "control",
                "matrix",
                "trusted_hash",
                "semantic_manifest",
                "semantic_curve",
                "official_file",
            }
            and all(r["negative_checks"].values()),
            "negative evidence missing",
        )
        tape = r["actual_tape"]
        require(
            tape["ledger_and_tape_replayed"] is True
            and tape["all_artifact_hashes_unchanged"] is True
            and type(tape["durable_action_count"]) is int
            and tape["durable_action_count"] > 0
            and valid_count(tape["complete_tape_trade_count"])
            and valid_count(tape["complete_sealed_head_sequence"])
            and tape["complete_sealed_head_sequence"] >= tape["durable_action_count"]
            and sha(tape["public_projection_sha256"])
            and sha(tape["ordered_actions_and_trades_sha256"])
            and sha(tape["complete_sealed_head_sha256"]),
            "actual sealed tape proof missing",
        )
        require(
            set(r["artifact_commitment"]) == COMMON_FILES | EXTRA_FILES[profile]
            and all(sha(x) for x in r["artifact_commitment"].values())
            and r["research_report_sha256"] == r["artifact_commitment"]["research-report.json"],
            "artifact commitment incomplete",
        )
        rows[profile] = r
    require(set(rows) == set(PROFILES), "missing one or more native profile arms")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(
        canonical(
            {
                "status": "native-engineering-qualified-research-only",
                "source": source,
                "tree": tree,
                "profiles": rows,
                "focused_suites": focused,
                "ranking_eligible": False,
                "score_eligible": False,
            }
        )
        + b"\n"
    )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", required=True)
    p.add_argument("--tree", required=True)
    p.add_argument("--profile", choices=PROFILES)
    p.add_argument("--world", type=Path)
    p.add_argument("--evidence", type=Path, required=True)
    p.add_argument("--aggregate", type=Path, help="directory of all native arm artifacts")
    p.add_argument("--focused-evidence", type=Path, help="directory of all focused shard artifacts")
    p.add_argument("--focused-result", choices=("success", "failure", "cancelled", "skipped"))
    p.add_argument("--profile-result", choices=("success", "failure", "cancelled", "skipped"))
    a = p.parse_args()
    try:
        if a.aggregate is not None:
            require(
                a.focused_result == "success" and a.profile_result == "success",
                "required focused/profile native jobs not all successful",
            )
            require(a.focused_evidence is not None, "required focused shard artifacts missing")
            aggregate(a.source, a.tree, a.aggregate, a.evidence, a.focused_evidence)
        elif a.profile is not None and a.world is not None:
            produce(a.source, a.tree, a.profile, a.world, a.evidence)
        else:
            p.error("profile and world required for native production")
    except BaseException as exc:
        target = a.evidence.parent if a.aggregate is not None else a.evidence
        target.mkdir(parents=True, exist_ok=True)
        # The traceback remains in stdout/stderr. Archive bounded public error
        # class/message and never include raw account/report/ledger files.
        (target / "failure.json").write_bytes(
            canonical(
                {
                    "status": "incomplete-or-rejected",
                    "profile": a.profile,
                    "source": a.source,
                    "tree": a.tree,
                    "error_type": type(exc).__name__,
                    "message": str(exc)[:500],
                    "native_research_completed": False,
                    "ranking_eligible": False,
                    "score_eligible": False,
                    "focused_result": a.focused_result,
                    "profile_result": a.profile_result,
                }
            )
            + b"\n"
        )
        raise


if __name__ == "__main__":
    main()
