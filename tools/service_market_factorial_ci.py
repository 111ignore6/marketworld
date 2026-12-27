"""Native-only, noncompetitive service × market policy factorial and retained verifier."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import platform
import struct
import subprocess
import sys
import zipfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from marketworld.control.economics import _reject_research_report
from marketworld.scenarios.economic_matrix_dispatch import _validate_report
from marketworld.scenarios.economic_trial import (
    SERVICE_MARKET_COMPOSITION,
    SERVICE_MARKET_FACTORIAL,
    _canonical,
    _replay,
)
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_world import (
    WORLD_MODEL,
    generate_network_world,
    verify_network_ledger,
)
from marketworld.scenarios.research_service_world import (
    RESEARCH_VERSION,
    verify_research_service_ledger,
)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tools/service_market_factorial_manifest.json"
ENTRANT = ROOT / "examples/entrants/economic_baseline.py"
COMPARATOR = ROOT / "docs/research/service-cost/linux-composition/linux-composition-proof.zip"
COMPARATOR_MANIFEST = COMPARATOR.with_name("linux-composition-proof-manifest.json")
PARENTS = (
    "e91dffc2ed373b9d12ff6d2f8f336e42918de38a",
    "2e1c5f0087a6bccbecf6a290f5c1bcfbf4aee671",
)
JOINT_MERGE_ANCHOR = "601027658b1ef9b00341768a3e7069767816bec5"
ARMS = ("canonical-normal", "canonical-severe", "improved-normal", "improved-severe")
SEED_RULE = "marketworld-service-market-native-v1:000"
SOURCE_SEEDS = (771236, 1509874774)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def blob_sha(raw: bytes) -> str:
    return hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()


def load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("expected JSON evidence object")
    return value


def write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, allow_nan=False)


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT)


def expected_plan() -> dict[str, Any]:
    plan = load(MANIFEST)
    seed = int.from_bytes(hashlib.sha256(SEED_RULE.encode()).digest()[:4], "big") & 0x7fffffff
    if (
        tuple(plan["parents"]) != PARENTS or tuple(plan["arms"]) != ARMS
        or plan["joint_merge_anchor"] != JOINT_MERGE_ANCHOR
        or tuple(plan["source_reproduction_seeds"]) != SOURCE_SEEDS
        or plan["new_prospective_seed"] != seed
        or plan["research_profile"] != SERVICE_MARKET_FACTORIAL
        or plan["entrant_sha256"] != digest(ENTRANT)
        or plan["linux_comparator_sha256"] != digest(COMPARATOR)
        or plan["linux_comparator_manifest_sha256"] != digest(COMPARATOR_MANIFEST)
    ):
        raise ValueError("prospective plan, entrant or Linux comparator differs")
    return plan


def provenance(source: str, plan: dict[str, Any]) -> dict[str, Any]:
    head, *direct_parents = git("rev-list", "--parents", "-n", "1", "HEAD").decode().split()
    anchor, *parents = git(
        "rev-list", "--parents", "-n", "1", JOINT_MERGE_ANCHOR
    ).decode().split()
    if (
        head != source or direct_parents != [JOINT_MERGE_ANCHOR]
        or anchor != JOINT_MERGE_ANCHOR or tuple(parents) != PARENTS
    ):
        raise ValueError("checkout must be exact child of original two-parent research merge")
    tree = git("rev-parse", "HEAD^{tree}").decode().strip()
    files = {}
    for rel, pin in sorted(plan["source_files"].items()):
        committed = git("show", f"HEAD:{rel}")
        local = (ROOT / rel).read_bytes()
        object_sha = git("rev-parse", f"HEAD:{rel}").decode().strip()
        if (
            committed != local or sha(local) != pin["sha256"]
            or blob_sha(committed) != object_sha or object_sha != pin["git_blob"]
        ):
            raise ValueError(f"source or checkout bytes differ: {rel}")
        module_name = pin.get("module")
        if module_name:
            module = importlib.import_module(module_name)
            module_file = getattr(module, "__file__", None)
            if not module_file or Path(module_file).read_bytes() != local:
                raise ValueError(f"executed module bytes differ: {module_name}")
        files[rel] = {"sha256": sha(local), "git_blob": object_sha, "module": module_name}
    raw = MANIFEST.read_bytes()
    if raw != git("show", f"HEAD:{MANIFEST.relative_to(ROOT).as_posix()}"):
        raise ValueError("manifest checkout bytes differ from committed file")
    return {
        "source": source, "tree": tree, "parents": parents,
        "joint_merge_anchor": anchor, "direct_parents": direct_parents,
        "manifest_sha256": sha(raw), "manifest_git_blob": blob_sha(raw),
        "source_files": files,
    }


def require_native() -> dict[str, Any]:
    native = {"platform": platform.system(), "machine": platform.machine(),
              "pointer_bits": struct.calcsize("P") * 8, "python": platform.python_version()}
    if (
        native["platform"] != "Windows" or str(native["machine"]).lower() not in ("amd64", "x86_64")
        or native["pointer_bits"] != 64
    ):
        raise ValueError("native Windows x64 is mandatory")
    return native


def comparator_reports() -> dict[tuple[int, str], dict[str, Any]]:
    manifest = load(COMPARATOR_MANIFEST)
    if digest(COMPARATOR) != manifest["archive_sha256"]:
        raise ValueError("source comparator archive differs")
    result = {}
    with zipfile.ZipFile(COMPARATOR) as archive:
        if set(archive.namelist()) != set(manifest["members"]):
            raise ValueError("source comparator member roster differs")
        for name, pin in manifest["members"].items():
            raw = archive.read(name)
            if sha(raw) != pin["sha256"] or len(raw) != pin["bytes"]:
                raise ValueError(f"source comparator archive member differs: {name}")
        for seed in SOURCE_SEEDS:
            for arm in ARMS:
                result[seed, arm] = json.loads(
                    archive.read(f"reports/{seed}-{arm}/report.json")
                )
    return result


def require_rejected(report: dict[str, Any]) -> None:
    for gate in (lambda: _reject_research_report(report),
                 lambda: _validate_report(report, {}, {})):
        try:
            gate()
        except ValueError as exc:
            if "research-only" not in str(exc):
                raise
        else:
            raise ValueError("final research report improperly admitted to official score")


def verify_arm(folder: Path, seed: int, arm: str,
               comparators: dict[tuple[int, str], dict[str, Any]]) -> dict[str, Any]:
    report = load(folder / "report.json")
    config = WorldConfig(**load(folder / "world-config.json"))
    if config != WorldConfig(seed=seed) or report["status"] != "completed":
        raise ValueError("trial configuration or status differs")
    if (
        report.get("research_only") is not True or report.get("score_eligible") is not False
        or report.get("independent_metrics") is not None
        or report.get("service_market_factorial") != SERVICE_MARKET_FACTORIAL
    ):
        raise ValueError("all factorial reports must be research-only, no formal score")
    require_rejected(report)
    scores = report["research_diagnostic_metrics"]
    improved, severe = arm.startswith("improved"), arm.endswith("severe")
    expected_policies = (
        ("reference-on-untraded-v1", "seeded-stratified-v1", "bounded-willingness-v1")
        if improved else ("initial-or-last-v1", "cyclic-v1", "unbounded")
    )
    if (
        (report["maker_quote_anchor_policy"], report["background_role_allocation_policy"],
         report["willingness_policy"]) != expected_policies
        or report.get("service_market_composition") != (
            SERVICE_MARKET_COMPOSITION if improved else None
        )
        or report.get("service_cost_research") != ("severe" if severe else None)
        or report["history_mode"] != "continuous-v1"
        or report["maker_policy"] != "inventory-v1" or report["liquidity_profile"] != "notional-v1"
        or report["background_group_traders"] != 64
    ):
        raise ValueError("factorial policy commitment differs")
    if severe:
        ledger_hash, candidate = verify_research_service_ledger(
            config, "severe", folder / "private-network-ledger.jsonl"
        )
        world = candidate._projection
        rates = dict(candidate.schedule)
        notice_count = 0
        for public in world.trading:
            rate = rates.get(config.history_days + public.day - 2)
            notes = [n for n in public.news if n.event_id.startswith("service-cost-day-")]
            if rate is None or public.window != 0:
                if notes:
                    raise ValueError("cost notice leaked outside T+2 disclosure")
            else:
                if len(notes) != 5 or any(
                    n.unverified or n.signal_bps != 0
                    or f"tariff {rate} basis points" not in n.headline for n in notes
                ):
                    raise ValueError("cost notice differs from realized tariff")
                notice_count += len(notes)
        if notice_count != 100:
            raise ValueError("incomplete T+2 tariff notices")
    else:
        ledger_hash, world = verify_network_ledger(
            generate_network_world(config), folder / "private-network-ledger.jsonl"
        )
    history = report["traded_prehistory"]
    if (
        report["world_model"] != (RESEARCH_VERSION if severe else WORLD_MODEL)
        or ledger_hash != report["network_accounting"]["ledger_sha256"]
        or report["network_accounting"]["independent_recovery_verified"] is not True
        or report["recovery_verified"] is not True or history["recovery_verified"] is not True
        or history["history_days"] != 120 or report["formal_tick_offset"] != 120
        or report["decision_windows"] != 180 or report["evaluation_error"] is not None
        or report["entrant_fills_on_actions"] <= 0 or not scores
        or world.summary["initial_money_minor"] != world.summary["final_money_minor"]
    ):
        raise ValueError("independent market/accounting evidence incomplete")
    projection = sha(_canonical({
        "history": [asdict(v) for v in world.history],
        "trading": [asdict(v) for v in world.trading],
    }))
    if projection != report["public_projection_sha256"]:
        raise ValueError("public projection differs")
    lines = (folder / "public-window-evidence.jsonl").read_text(encoding="utf-8").splitlines()
    if len(lines) != 180:
        raise ValueError("public windows incomplete")
    for i, (line, public) in enumerate(zip(lines, world.trading, strict=True), start=1):
        evidence = json.loads(line)
        if (
            evidence["round"] != i or evidence["logical_tick"] != 120 + i
            or evidence["public_window_sha256"] != sha(_canonical(asdict(public)))
        ):
            raise ValueError("released public window differs")
    db = folder / "market.sqlite3"
    before = digest(db)
    replay = _replay(
        db, world, expected_actions=report, liquidity_profile=report["liquidity_profile"],
        history_mode=report["history_mode"], expected_history=history,
        background_role_allocation_policy=report["background_role_allocation_policy"],
    )
    if _canonical(replay) != _canonical((
        report["state_fingerprint"], scores, report["evaluation_error"],
        report["terminal_liquidation"],
    )) or digest(db) != before:
        raise ValueError("independent retained replay differs or modifies database")
    old = comparators.get((seed, arm))
    reproduction = None
    if old:
        reproduction = {
            "state_fingerprint_equal": old["state_fingerprint"] == report["state_fingerprint"],
            "ledger_equal": old["network_accounting"]["ledger_sha256"] == ledger_hash,
            "public_projection_equal": old["public_projection_sha256"] == projection,
            "history_boundary_equal": old["traded_prehistory"]["boundary_state_fingerprint"]
            == history["boundary_state_fingerprint"],
        }
        if not all(reproduction.values()):
            raise ValueError("source reproduction state/economic evidence differs")
    idx = [dict(x.index_levels)["composite"] for x in world.trading if x.window == 0]
    return {
        "arm": arm, "seed": seed, "status": "verified", "research_only": True,
        "score_eligible": False, "official_report_admission_rejected": True,
        "research_profile": SERVICE_MARKET_FACTORIAL,
        "reference_return": idx[-1] / idx[0] - 1,
        "diagnostic_entrant_return": scores["total_return"],
        "diagnostic_max_drawdown": scores["maximum_drawdown"],
        "history_fingerprint": history["boundary_state_fingerprint"],
        "history_actions": history["actions"], "history_trades": history["trade_count"],
        "formal_windows": report["decision_windows"],
        "entrant_fills_on_actions": report["entrant_fills_on_actions"],
        "background_fills_on_actions": report["background_fills_on_actions"],
        "cash_conserved_minor": world.summary["initial_money_minor"],
        "service_paid_minor": world.summary["service_paid_minor"],
        "produced_units": world.summary["produced_units"],
        "ledger_sha256": ledger_hash, "database_sha256": before,
        "report_sha256": digest(folder / "report.json"),
        "public_projection_sha256": projection,
        "state_fingerprint": report["state_fingerprint"],
        "database_bytes": report["database_bytes"], "wall_seconds": report["wall_seconds"],
        "independent_replay_and_public_evidence_verified": True,
        "source_reproduction": reproduction,
    }


def paired(rows: list[dict[str, Any]], seed: int) -> bool:
    if len(rows) != 4 or [r.get("arm") for r in rows] != list(ARMS):
        return False
    if any(
        r.get("status") != "verified" or r.get("seed") != seed
        or r.get("research_only") is not True or r.get("score_eligible") is not False
        or r.get("official_report_admission_rejected") is not True
        or r.get("independent_replay_and_public_evidence_verified") is not True
        or r.get("formal_windows") != 180 or r.get("entrant_fills_on_actions", 0) <= 0
        or (seed in SOURCE_SEEDS and not (
            isinstance(r.get("source_reproduction"), dict)
            and all(r["source_reproduction"].values())
            and set(r["source_reproduction"]) == {
                "state_fingerprint_equal", "ledger_equal", "public_projection_equal",
                "history_boundary_equal",
            }
        ))
        or (seed not in SOURCE_SEEDS and r.get("source_reproduction") is not None)
        for r in rows
    ):
        return False
    cn, cs, imn, ims = rows
    return (
        cn["history_fingerprint"] == cs["history_fingerprint"]
        and imn["history_fingerprint"] == ims["history_fingerprint"]
        and cn["public_projection_sha256"] == imn["public_projection_sha256"]
        and cs["public_projection_sha256"] == ims["public_projection_sha256"]
        and cn["ledger_sha256"] == imn["ledger_sha256"]
        and cs["ledger_sha256"] == ims["ledger_sha256"]
        and len({r["cash_conserved_minor"] for r in rows}) == 1
    )


def interaction(rows: list[dict[str, Any]]) -> dict[str, Any]:
    effects = {}
    for metric in ("diagnostic_entrant_return", "diagnostic_max_drawdown",
                   "background_fills_on_actions", "entrant_fills_on_actions"):
        cn, cs, imn, ims = (r[metric] for r in rows)
        effects[metric] = {
            "macro_canonical": cs-cn, "macro_improved": ims-imn,
            "market_normal": imn-cn, "market_severe": ims-cs,
            "interaction_difference_in_differences": (ims-imn)-(cs-cn),
        }
    return effects


def cell(seed: int, source: str, work: Path, output: Path) -> int:
    plan = expected_plan()
    native = require_native()
    prov = provenance(source, plan)
    comparators = comparator_reports()
    if seed not in (*SOURCE_SEEDS, plan["new_prospective_seed"]):
        raise ValueError("seed outside prospective manifest")
    work.mkdir(parents=True, exist_ok=False)
    output.mkdir(parents=True, exist_ok=False)
    identity = {**prov, **native, "seed": seed, "scope": "research only; no ranking"}
    write(output / "input.json", identity)
    base = [
        sys.executable, "-m", "marketworld.scenarios.economic_trial",
        "--scenario", "normal", "--profile", "standard", "--seed", str(seed),
        "--world-model", WORLD_MODEL, "--history-mode", "continuous-v1",
        "--background-group-traders", "64", "--maker-policy", "inventory-v1",
        "--liquidity-profile", "notional-v1", "--range-codec", "zstd-9",
        "--service-market-factorial", SERVICE_MARKET_FACTORIAL,
        "--public-info-http", "--public-statements-http",
        "--max-wall-seconds", "600", "--max-rss-mib", "1024", "--max-workspace-mib", "1024",
        "--entrant-command", json.dumps([
            sys.executable, "-I", "-S", str(ENTRANT), "--strategy", "buy-hold",
            "--policy-seed", "7712",
        ]),
    ]
    rows = []
    for arm in ARMS:
        folder = work / arm
        command = [*base, "--output", str(folder)]
        if arm.endswith("severe"):
            command += ["--service-cost-research", "severe"]
        if arm.startswith("improved"):
            command += [
                "--service-market-composition", SERVICE_MARKET_COMPOSITION,
                "--maker-quote-anchor-policy", "reference-on-untraded-v1",
                "--background-role-allocation-policy", "seeded-stratified-v1",
                "--willingness-policy", "bounded-willingness-v1",
            ]
        try:
            with (work / f"{arm}.log").open("w", encoding="utf-8") as log:
                subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                               check=True, timeout=660)
            rows.append(verify_arm(folder, seed, arm, comparators))
        except Exception as exc:
            rows.append({"seed": seed, "arm": arm, "status": "failed",
                         "error": str(exc), "error_type": type(exc).__name__})
    valid = paired(rows, seed)
    write(output / "result.json", {
        **identity, "status": "verified" if valid else "failed", "arms": rows,
        "effects": interaction(rows) if valid else None,
    })
    return int(not valid)


def aggregate(source: str, inputs: Path, output: Path) -> int:
    plan = expected_plan()
    require_native()
    prov = provenance(source, plan)
    comparator_reports()
    expected = set((*SOURCE_SEEDS, plan["new_prospective_seed"]))
    clusters = {}
    errors = []
    for path in sorted(inputs.rglob("result.json")):
        result = load(path)
        seed = result.get("seed")
        identity = load(path.with_name("input.json"))
        if (
            type(seed) is not int or seed not in expected or seed in clusters
            or any(result.get(k) != v or identity.get(k) != v for k, v in prov.items())
            or result.get("platform") != "Windows" or result.get("pointer_bits") != 64
            or str(result.get("machine")).lower() not in ("amd64", "x86_64")
            or any(result.get(k) != identity.get(k) for k in (
                "seed", "platform", "pointer_bits", "machine", "python",
            ))
        ):
            errors.append("invalid, duplicate, nonnative or mismatched cluster provenance")
            continue
        clusters[seed] = result
    for seed in sorted(expected):
        result = clusters.get(seed)
        if (
            not result or result.get("status") != "verified"
            or not paired(result.get("arms", []), seed)
            or result.get("effects") != interaction(result["arms"])
        ):
            errors.append(f"missing or invalid paired cluster {seed}")
    write(output, {
        **prov, "scope": "native engineering factorial only; no payoff gate or ranking",
        "expected_clusters": 3, "expected_arms": 12, "errors": errors,
        "status": "verified" if not errors else "failed", "clusters": clusters,
    })
    return int(bool(errors))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    run = sub.add_parser("cell")
    run.add_argument("--seed", type=int, required=True)
    run.add_argument("--source", required=True)
    run.add_argument("--work", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    collect = sub.add_parser("aggregate")
    collect.add_argument("--source", required=True)
    collect.add_argument("--inputs", type=Path, required=True)
    collect.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.mode == "cell":
        return cell(args.seed, args.source, args.work, args.output)
    return aggregate(args.source, args.inputs, args.output)


if __name__ == "__main__":
    raise SystemExit(main())
