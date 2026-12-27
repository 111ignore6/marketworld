"""Native joint research qualification: exact independent reproduction and depth evidence."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import platform
import struct
import subprocess
import sys
from pathlib import Path

from audit_joint_terminal_depth import compare, inspect
from maker_role_factorial_ci import digest, is_sha, load, require, save

from marketworld.evaluation.research_durable import artifact_commitment

TOOLS = Path(__file__).resolve().parent
MANIFEST = TOOLS / "joint_durable_research_manifest.json"
M = load(MANIFEST)
ARMS = ("combined", "combined-bounded")
PROFILES = ("held-position-v1", "designated-high-sell-v1")


SOURCE_MODULES = (
    "marketworld.evaluation.research_durable",
    "marketworld.evaluation.research_scoring",
    "marketworld.evaluation.liquidation",
    "marketworld.scenarios.background_market",
    "marketworld.scenarios.economic_trial",
    "marketworld.scenarios.continuous_history",
    "marketworld.scenarios.traded_history",
    "marketworld.market.models",
    "marketworld.market.market",
    "marketworld.market.exchange",
    "marketworld.market.order_book",
    "marketworld.market.compact_book",
    "marketworld.storage.hybrid_recovery",
    "marketworld.storage.sqlite",
)


def source_module_commitments():
    """Prove loaded installed Python modules match the checked-out exact source."""
    result = {}
    for name in SOURCE_MODULES:
        module = importlib.import_module(name)
        require(isinstance(module.__file__, str), "module source path unavailable")
        imported = Path(module.__file__)
        checkout = TOOLS.parent / "src" / Path(*name.split(".")).with_suffix(".py")
        expected = digest(checkout)
        observed = digest(imported)
        require(observed == expected, "installed module bytes differ from checkout: " + name)
        result[name] = {"checkout_sha256": expected, "loaded_module_sha256": observed}
    return result


def checkout_identity(source):
    require(is_sha(source, 40), "invalid commit source")
    repo = TOOLS.parent
    observed = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=repo, text=True).strip()
    require(observed == source and is_sha(tree, 40), "checkout source/tree differs")
    require(
        subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], cwd=repo, check=False).returncode
        == 0,
        "tracked checkout bytes modified",
    )
    return tree


def provenance(source):
    tree = checkout_identity(source)
    paths = (
        MANIFEST,
        Path(__file__),
        TOOLS / "run_joint_durable_research.py",
        TOOLS / "audit_joint_terminal_depth.py",
        TOOLS / "maker_role_factorial_ci.py",
        TOOLS.parent / "src/marketworld/evaluation/research_durable.py",
        TOOLS.parent / "src/marketworld/evaluation/research_scoring.py",
        TOOLS.parent / "src/marketworld/scenarios/background_market.py",
    )
    return {
        "source": source,
        "git_tree": tree,
        "loaded_source_modules": source_module_commitments(),
        "manifest_sha256": digest(MANIFEST),
        "file_sha256": {str(p.relative_to(TOOLS.parent)): digest(p) for p in paths},
    }


def request(source, profile, arm):
    return {
        **provenance(source),
        "profile": profile,
        "arm": arm,
        "condition": M["profiles"][profile],
        "policies": M["arms"][arm],
        "world": M["world"],
        "platform": platform.system(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "pointer_bits": struct.calcsize("P") * 8,
    }


def arm_summary(inp, root, proof):
    require(
        all(
            proof.get("source_execution_provenance", {}).get(k) == inp[k]
            for k in (
                "source",
                "git_tree",
                "loaded_source_modules",
                "manifest_sha256",
                "file_sha256",
            )
        ),
        "actual child producer module/source evidence differs",
    )
    reproduction = proof["reproduction_provenance"]
    execution = proof["research_report"]["terminal_execution"]
    scorer = proof["research_report"]
    require(
        proof["schema"] == "marketworld-research-durable-audit-willingness-v1"
        and proof["ranking_eligible"] is False
        and scorer["ranking_eligible"] is False
        and proof["policy_arm"] == inp["arm"]
        and proof["decision_profile"] == inp["profile"]
        and proof["willingness_policy"] == inp["policies"]["willingness_policy"],
        "unqualified joint proof",
    )
    require(
        proof["world"]
        == {
            "scenario": inp["condition"]["scene"],
            "seed": inp["condition"]["seed"],
            "firms": 20,
            "background_traders": 100,
        },
        "unexpected actual world scope",
    )
    require(
        reproduction["exact_behavior_reproduced"] is True
        and reproduction["exact_legacy_and_corrected_scores_reproduced"] is True
        and reproduction["exact_public_history_and_window_evidence_reproduced"] is True
        and reproduction["external_signature_verified"] is False,
        "fresh proof missing",
    )
    require(
        proof["legacy_v1_metrics"]["period_count"] == 181
        and scorer["marked_curve_diagnostic"]["period_count"] == 180
        and scorer["formal_cadence"]["terminal_duplicate_verified_same_equity_and_revision"]
        is True,
        "score cadence differs",
    )
    depth = inspect(root / "world", proof)
    return {
        **inp,
        "status": "completed_verified",
        "world_identity": proof["world"],
        "source_execution_provenance": proof["source_execution_provenance"],
        "actual_fill_summary": proof["actual_fill_summary"],
        "original_commitments": proof["artifact_commitment"],
        "fresh_commitments": reproduction["artifact_commitment"],
        "original_provenance": proof["provenance"],
        "fresh_provenance": reproduction["provenance"],
        "state_fingerprint": reproduction["state_fingerprint"],
        "original_state_fingerprint": scorer["provenance"]["state_fingerprint"],
        "original_legacy_period_count": proof["legacy_v1_metrics"]["period_count"],
        "corrected_period_count": scorer["marked_curve_diagnostic"]["period_count"],
        "full_liquidation_return": execution["full_liquidation_return"],
        "marked_return_not_liquidatable": execution["book_mark_return_not_executable"],
        "ranking_eligible": False,
        "depth": depth,
        "exact_behavior_reproduced": reproduction["exact_behavior_reproduced"],
        "exact_legacy_and_corrected_scores_reproduced": reproduction[
            "exact_legacy_and_corrected_scores_reproduced"
        ],
        "exact_public_history_and_window_evidence_reproduced": reproduction[
            "exact_public_history_and_window_evidence_reproduced"
        ],
    }


def verify(inp, row):
    require(all(row[k] == value for k, value in inp.items()), "input identity changed")
    require(
        all(
            row["source_execution_provenance"][k] == inp[k]
            for k in (
                "source",
                "git_tree",
                "loaded_source_modules",
                "manifest_sha256",
                "file_sha256",
            )
        ),
        "producer source evidence changed",
    )
    require(
        inp["platform"] == "Windows"
        and inp["machine"].lower() in ("amd64", "x86_64")
        and inp["python"].startswith("3.12.")
        and inp["pointer_bits"] == 64,
        "not native Windows",
    )
    require(
        row["status"] == "completed_verified"
        and row["ranking_eligible"] is False
        and row["exact_behavior_reproduced"] is True
        and row["exact_legacy_and_corrected_scores_reproduced"] is True
        and row["exact_public_history_and_window_evidence_reproduced"] is True
        and row["original_legacy_period_count"] == 181
        and row["corrected_period_count"] == 180,
        "incomplete verified evidence",
    )
    a, b = row["original_provenance"], row["fresh_provenance"]
    require(
        all(
            a[k] == b[k]
            for k in (
                "ordered_actions_and_trades_sha256",
                "public_projection_sha256",
                "complete_tape_trade_count",
                "durable_action_count",
            )
        )
        and all(
            x["integrity_and_replay_verified"]
            and x["database_unchanged"]
            and x["all_artifact_hashes_unchanged"]
            for x in (a, b)
        )
        and row["state_fingerprint"] == row["original_state_fingerprint"]
        and is_sha(row["state_fingerprint"]),
        "controlled proof differs",
    )
    for name in ("public-traded-history.json", "public-window-evidence.jsonl"):
        require(
            row["original_commitments"][name] == row["fresh_commitments"][name]
            and is_sha(row["original_commitments"][name]),
            "released artifact differs",
        )
    fills = row["actual_fill_summary"]
    require(
        fills["designated_high_sell_gross_minor"] - fills["designated_high_sell_fees_minor"]
        == fills["designated_high_sell_net_proceeds_minor_not_profit"],
        "actual designated proceeds arithmetic differs",
    )
    terminal = row["depth"]["terminal_counterfactual"]
    require(
        terminal["full_liquidation_return"] == row["full_liquidation_return"],
        "terminal depth/score differs",
    )


def assert_native():
    require(
        platform.system() == "Windows"
        and platform.machine().lower() in ("amd64", "x86_64")
        and platform.python_version().startswith("3.12.")
        and struct.calcsize("P") * 8 == 64,
        "native Windows CPython 3.12 x64 only",
    )


def pair(args):
    assert_native()
    source = args.source
    checkout_identity(source)
    args.work.mkdir(parents=True, exist_ok=False)
    args.output.mkdir(parents=True, exist_ok=False)
    failed = False
    for arm in ARMS:
        inp = request(source, args.profile, arm)
        dest = args.output / arm
        save(dest / "input.json", inp)
        work = args.work / arm
        final = {**inp, "status": "failed"}
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-X",
                    "utf8",
                    str(TOOLS / "run_joint_durable_research.py"),
                    "--profile",
                    args.profile,
                    "--seed",
                    str(inp["condition"]["seed"]),
                    "--arm",
                    arm,
                    "--output",
                    str(work),
                    "--source",
                    source,
                ],
                cwd=TOOLS.parent,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=M["world"]["wall_seconds_per_world"] * 2 + 120,
                check=False,
            )
            final["exit_code"] = proc.returncode
            if proc.returncode == 0:
                checked = arm_summary(inp, work, load(work / "research.json"))
                verify(inp, checked)
                final = checked
            else:
                final["error_type"] = "WorkerExit"
        except Exception as exc:
            final["error_type"] = type(exc).__name__
            if type(exc).__name__ == "InvalidEvidence":
                final["reason"] = str(exc)
        save(dest / "result.json", final)
        print(f"{args.profile}/{arm}: {final['status']}", flush=True)
        failed |= final["status"] != "completed_verified"
    return int(failed)


PUBLIC_LEGACY_TEXT_FILES = ("public-traded-history.json", "public-window-evidence.jsonl")


def legacy_text_commitment(raw, retained_sha, archived_sha):
    """Compare exact archived LF content, allowing only consistent CRLF encoding."""
    raw_sha = hashlib.sha256(raw).hexdigest()
    require(raw_sha == retained_sha, "legacy raw evidence commitment differs")
    lf_count = raw.count(b"\n")
    cr_count = raw.count(b"\r")
    crlf_count = raw.count(b"\r\n")
    require(lf_count > 0, "legacy public evidence has no line terminators")
    if cr_count:
        require(
            cr_count == crlf_count == lf_count,
            "legacy public evidence has mixed line endings or stray CR",
        )
        actual = raw.replace(b"\r\n", b"\n")
        eol = "CRLF"
    else:
        actual = raw
        eol = "LF"
    canonical_sha = hashlib.sha256(actual).hexdigest()
    require(canonical_sha == archived_sha, "historical released evidence differs")
    return {
        "raw_sha256": raw_sha,
        "canonical_lf_sha256": canonical_sha,
        "archived_lf_sha256": archived_sha,
        "eol": eol,
        "newline_count": lf_count,
        "raw_bytes": len(raw),
        "canonical_lf_bytes": len(actual),
    }


def verify_legacy_text_summary(result, archive):
    rows = result["historical_public_text_commitments"]
    require(set(rows) == set(PUBLIC_LEGACY_TEXT_FILES), "legacy public text coverage differs")
    for name in PUBLIC_LEGACY_TEXT_FILES:
        row = rows[name]
        require(
            row["raw_sha256"] == result["artifact_commitment"][name]
            and row["canonical_lf_sha256"]
            == row["archived_lf_sha256"]
            == archive["artifact_commitment"][name]
            and row["eol"] in ("LF", "CRLF")
            and type(row["newline_count"]) is int
            and row["newline_count"] > 0
            and type(row["raw_bytes"]) is int
            and type(row["canonical_lf_bytes"]) is int
            and row["canonical_lf_bytes"] >= row["newline_count"]
            and row["raw_bytes"] - row["canonical_lf_bytes"]
            == (row["newline_count"] if row["eol"] == "CRLF" else 0)
            and (row["eol"] != "LF" or row["raw_sha256"] == row["canonical_lf_sha256"]),
            "legacy public text commitment metadata differs",
        )


def legacy_summary(source, root, proof):
    archive_path = (
        TOOLS.parent / "docs/research/market-science/scoring-b5dd/actual-normal42-research.json"
    )
    archived = load(archive_path)
    require(
        proof["world"] == {"scenario": "normal", "seed": 42, "firms": 20, "background_traders": 100}
        and proof["schema"] == archived["schema"]
        and proof["ranking_eligible"] is False,
        "legacy regression scope differs",
    )
    for key in ("legacy_v1_metrics", "metric_differences_candidate_minus_legacy"):
        require(proof[key] == archived[key], "historical scoring differs: " + key)

    # Only sealed-head text may differ; terminal execution, entire corrected
    # marked diagnostic, reference provenance, state and revision must match.
    def without_source_head(value):
        result = dict(value["research_report"])
        result["provenance"] = {
            k: v for k, v in result["provenance"].items() if k != "tape_provenance"
        }
        return result

    require(
        without_source_head(proof) == without_source_head(archived),
        "historical corrected score or state differs",
    )
    for key in ("complete_tape_trade_count", "durable_action_count", "public_projection_sha256"):
        require(
            proof["provenance"][key] == archived["provenance"][key],
            "historical ledger or public projection differs",
        )
    require(
        artifact_commitment(root) == proof["artifact_commitment"],
        "legacy source commitment differs",
    )
    text_commitments = {
        name: legacy_text_commitment(
            (root / name).read_bytes(),
            proof["artifact_commitment"][name],
            archived["artifact_commitment"][name],
        )
        for name in PUBLIC_LEGACY_TEXT_FILES
    }
    return {
        **provenance(source),
        "status": "completed_verified",
        "platform": platform.system(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "pointer_bits": struct.calcsize("P") * 8,
        "archive_sha256": digest(archive_path),
        "legacy_metrics": proof["legacy_v1_metrics"],
        "corrected_metric_difference": proof["metric_differences_candidate_minus_legacy"],
        "state_fingerprint": proof["research_report"]["provenance"]["state_fingerprint"],
        "historical_full_score_equal": True,
        "historical_public_evidence_equal": True,
        "historical_public_text_commitments": text_commitments,
        "provenance": proof["provenance"],
        "artifact_commitment": proof["artifact_commitment"],
    }


def legacy(args):
    assert_native()
    result = legacy_summary(args.source, args.world, load(args.research))
    save(args.output, result)
    print("Actual historical score, state, ledger counts and public evidence equal archive")
    return 0


def aggregate(args):
    assert_native()
    expected = {(profile, arm) for profile in PROFILES for arm in ARMS}
    seen = set()
    found = {}
    invalid = []
    old_result = None
    legacy_files = list(args.inputs.rglob("legacy-result.json"))
    if len(legacy_files) != 1:
        invalid.append("missing or duplicate real legacy regression")
    else:
        try:
            old_result = load(legacy_files[0])
            require(
                all(old_result[k] == v for k, v in provenance(args.source).items())
                and old_result["status"] == "completed_verified"
                and old_result["platform"] == "Windows"
                and old_result["machine"].lower() in ("amd64", "x86_64")
                and old_result["python"].startswith("3.12.")
                and old_result["pointer_bits"] == 64
                and old_result["historical_full_score_equal"] is True
                and old_result["historical_public_evidence_equal"] is True,
                "historical score qualification provenance differs",
            )
            archive = load(
                TOOLS.parent
                / "docs/research/market-science/scoring-b5dd/actual-normal42-research.json"
            )
            verify_legacy_text_summary(old_result, archive)
        except Exception:
            invalid.append("invalid legacy regression")
    for p in sorted(args.inputs.rglob("input.json")):
        if not p.with_name("result.json").is_file():
            invalid.append("missing outcome")
    for p in sorted(args.inputs.rglob("result.json")):
        try:
            inp, row = load(p.with_name("input.json")), load(p)
            identity = inp["profile"], inp["arm"]
            require(
                all(type(x) is str for x in identity)
                and identity in expected
                and identity not in seen,
                "unplanned or duplicate arm",
            )
            seen.add(identity)
            base = request(args.source, *identity)
            for key in ("platform", "machine", "python", "pointer_bits"):
                base[key] = inp[key]
            require(base == inp, "source, manifest or preregistered scope differs")
            verify(inp, row)
            found[identity] = row
        except Exception as exc:
            invalid.append(
                str(exc) if type(exc).__name__ == "InvalidEvidence" else type(exc).__name__
            )
    pairs = {}
    for profile in PROFILES:
        if any((profile, arm) not in found for arm in ARMS):
            continue
        a, b = (found[(profile, arm)] for arm in ARMS)
        same_projection = (
            a["original_provenance"]["public_projection_sha256"]
            == (b["original_provenance"]["public_projection_sha256"])
        )
        pairs[profile] = {
            "same_regenerated_public_projection": same_projection,
            "common_exposure_comparison": compare(a["depth"], b["depth"]),
            ARMS[0]: {
                k: a[k]
                for k in (
                    "actual_fill_summary",
                    "depth",
                    "state_fingerprint",
                    "full_liquidation_return",
                    "marked_return_not_liquidatable",
                )
            },
            ARMS[1]: {
                k: b[k]
                for k in (
                    "actual_fill_summary",
                    "depth",
                    "state_fingerprint",
                    "full_liquidation_return",
                    "marked_return_not_liquidatable",
                )
            },
        }
    gate = pairs.get("designated-high-sell-v1")
    reproduced = gate is not None and (
        gate[ARMS[0]]["actual_fill_summary"]["designated_high_sell_fill_count"] == 186
        and gate[ARMS[1]]["actual_fill_summary"]["designated_high_sell_fill_count"] == 0
    )
    complete = (
        not invalid
        and set(found) == expected
        and reproduced
        and all(p["same_regenerated_public_projection"] for p in pairs.values())
    )
    out = {
        **provenance(args.source),
        "status": "complete_verified" if complete else "incomplete_or_gate_failed",
        "expected_arms": 4,
        "verified_arms": len(found),
        "missing_or_invalid_arms": [list(x) for x in sorted(expected - set(found))],
        "invalid": invalid,
        "exact_exploit_gate": reproduced,
        "pairs": pairs,
        "native_worlds_planned": 8,
        "legacy_actual_regression": old_result,
        "scope": "Engineering source reproduction and native validation only; "
        "no rank or return/depth acceptance threshold.",
    }
    save(args.output, out)
    print(json.dumps({k: out[k] for k in ("status", "verified_arms", "exact_exploit_gate")}))
    return int(not complete)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest="command", required=True)
    pr = subs.add_parser("pair")
    ag = subs.add_parser("aggregate")
    old = subs.add_parser("legacy")
    for parser in (pr, ag, old):
        parser.add_argument("--source", required=True)
        parser.add_argument("--output", required=True, type=Path)
    pr.add_argument("--profile", choices=PROFILES, required=True)
    pr.add_argument("--work", required=True, type=Path)
    ag.add_argument("--inputs", required=True, type=Path)
    old.add_argument("--world", required=True, type=Path)
    old.add_argument("--research", required=True, type=Path)
    args = p.parse_args()
    return {"pair": pair, "aggregate": aggregate, "legacy": legacy}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
