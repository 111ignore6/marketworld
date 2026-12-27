"""Research-only native paired-market qualification; no ranking or direction-based gate."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from marketworld.scenarios.economic_trial import _canonical, _replay
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_world import generate_network_world, verify_network_ledger
from marketworld.scenarios.research_service_world import (
    RESEARCH_VERSION,
    verify_research_service_ledger,
)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tools/service_cost_research_manifest.json"
ENTRANT = ROOT / "examples/entrants/economic_baseline.py"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load(path: Path) -> dict[str, Any]:
    result = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(result, dict):
        raise ValueError("expected evidence JSON object")
    return result


def write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, allow_nan=False)


def expected_plan() -> dict[str, Any]:
    plan = load(MANIFEST)
    seeds = [
        int.from_bytes(hashlib.sha256(
            f"marketworld-service-windows-qualification-v1:{i:03d}".encode()
        ).digest()[:4], "big") & 0x7fffffff
        for i in range(3)
    ]
    if (
        plan["held_out_seeds"] != seeds or plan["reproduction_seed"] != 771236
        or plan["arms"] != ["normal", "elevated", "severe"]
        or plan["candidate_model"] != RESEARCH_VERSION
        or plan["entrant_sha256"] != digest(ENTRANT)
    ):
        raise ValueError("research manifest or entrant commitment differs")
    return plan


def verify_arm(folder: Path, arm: str, seed: int) -> dict[str, Any]:
    report = load(folder / "report.json")
    config = WorldConfig(**load(folder / "world-config.json"))
    if config != WorldConfig(seed=seed) or report["status"] != "completed":
        raise ValueError("trial config or status differs")
    if arm == "normal":
        world = generate_network_world(config)
        ledger_hash, world = verify_network_ledger(world, folder / "private-network-ledger.jsonl")
        if report["world_model"] != "economic-network-accounting-v2":
            raise ValueError("canonical comparator version differs")
        scores = report["independent_metrics"]
    else:
        if arm not in ("elevated", "severe"):
            raise ValueError("unknown research arm")
        ledger_hash, candidate = verify_research_service_ledger(
            config, arm, folder / "private-network-ledger.jsonl"
        )
        world = candidate._projection
        if (
            report["world_model"] != RESEARCH_VERSION or report["research_only"] is not True
            or report["score_eligible"] is not False or report["independent_metrics"] is not None
            or report["service_cost_research"] != arm
        ):
            raise ValueError("candidate must not emit an official score")
        scores = report["research_diagnostic_metrics"]
        rates = dict(candidate.schedule)
        notice_count = 0
        for window in world.trading:
            expected = rates.get(config.history_days + window.day - 2)
            notices = [x for x in window.news if x.event_id.startswith("service-cost-day-")]
            if expected is None or window.window != 0:
                if notices:
                    raise ValueError("research notice leaked before T+2")
            else:
                if len(notices) != 5 or any(
                    x.unverified or x.signal_bps != 0
                    or f"tariff {expected} basis points" not in x.headline for x in notices
                ):
                    raise ValueError("research notice differs from realized daily rate")
                notice_count += len(notices)
        if notice_count != 100:
            raise ValueError("incomplete daily rate notices")
    history = report["traded_prehistory"]
    if (
        ledger_hash != report["network_accounting"]["ledger_sha256"]
        or report["network_accounting"]["independent_recovery_verified"] is not True
        or report["recovery_verified"] is not True or history["recovery_verified"] is not True
        or history["history_days"] != 120 or report["formal_tick_offset"] != 120
        or report["decision_windows"] != 180 or report["evaluation_error"] is not None
        or report["entrant_fills_on_actions"] <= 0 or not scores
        or world.summary["initial_money_minor"] != world.summary["final_money_minor"]
    ):
        raise ValueError("incomplete accounting, market or cash evidence")
    projection = hashlib.sha256(_canonical({
        "history": [asdict(v) for v in world.history],
        "trading": [asdict(v) for v in world.trading],
    })).hexdigest()
    if projection != report["public_projection_sha256"]:
        raise ValueError("public projection differs")
    lines = (folder / "public-window-evidence.jsonl").read_text(encoding="utf-8").splitlines()
    if len(lines) != 180:
        raise ValueError("missing or extra public windows")
    for i, (line, public) in enumerate(zip(lines, world.trading, strict=True), start=1):
        evidence = json.loads(line)
        if (
            evidence["round"] != i or evidence["logical_tick"] != 120 + i
            or evidence["public_window_sha256"] != hashlib.sha256(
                _canonical(asdict(public))
            ).hexdigest()
        ):
            raise ValueError("released public window evidence differs")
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
        raise ValueError("independent DB replay differs or modifies retained database")
    idx = [dict(x.index_levels)["composite"] for x in world.trading if x.window == 0]
    return {
        "arm": arm, "seed": seed, "status": "verified",
        "research_only": True, "score_eligible": False,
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
        "database_bytes": report["database_bytes"], "wall_seconds": report["wall_seconds"],
        "independent_replay_and_public_evidence_verified": True,
    }


def cell(seed: int, source: str, work: Path, output: Path) -> int:
    plan = expected_plan()
    if seed not in (*plan["held_out_seeds"], plan["reproduction_seed"]):
        raise ValueError("seed not in prospective manifest")
    actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if actual != source:
        raise ValueError("checkout differs from committed source")
    work.mkdir(parents=True, exist_ok=False)
    output.mkdir(parents=True, exist_ok=False)
    identity = {
        "source": source, "manifest_sha256": digest(MANIFEST), "seed": seed,
        "platform": platform.system(), "machine": platform.machine(),
        "scope": "research-only evidence, no ranking",
    }
    write(output / "input.json", identity)
    command = [
        sys.executable, "-m", "marketworld.scenarios.economic_trial",
        "--scenario", "normal", "--profile", "standard", "--seed", str(seed),
        "--world-model", "economic-network-accounting-v2",
        "--history-mode", "continuous-v1", "--background-group-traders", "64",
        "--maker-policy", "inventory-v1", "--liquidity-profile", "notional-v1",
        "--range-codec", "zstd-9", "--public-info-http", "--public-statements-http",
        "--max-wall-seconds", "600", "--max-rss-mib", "1024", "--max-workspace-mib", "1024",
        "--entrant-command", json.dumps([
            sys.executable, "-I", "-S", str(ENTRANT), "--strategy", "buy-hold",
            "--policy-seed", "7712",
        ]),
    ]
    rows = []
    for arm in plan["arms"]:
        folder = work / arm
        args = [*command, "--output", str(folder)]
        if arm != "normal":
            args += ["--service-cost-research", arm]
        try:
            with (work / f"{arm}.log").open("w", encoding="utf-8") as log:
                subprocess.run(args, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                               check=True, timeout=660)
            rows.append(verify_arm(folder, arm, seed))
        except Exception as exc:
            rows.append({"seed": seed, "arm": arm, "status": "failed",
                         "error_type": type(exc).__name__, "error": str(exc)})
    verified = [r for r in rows if r["status"] == "verified"]
    valid_pair = (
        len(verified) == 3 and len({r["history_fingerprint"] for r in verified}) == 1
        and len({r["cash_conserved_minor"] for r in verified}) == 1
    )
    write(output / "result.json", {
        **identity, "status": "verified" if valid_pair else "failed", "arms": rows,
    })
    return 0 if valid_pair else 1


def aggregate(source: str, inputs: Path, output: Path) -> int:
    plan = expected_plan()
    expected = set((*plan["held_out_seeds"], plan["reproduction_seed"]))
    clusters: dict[int, dict[str, Any]] = {}
    errors = []
    for path in sorted(inputs.rglob("result.json")):
        result = load(path)
        seed = result.get("seed")
        if (
            type(seed) is not int or seed not in expected or seed in clusters
            or result.get("source") != source or result.get("manifest_sha256") != digest(MANIFEST)
            or result.get("platform") != "Windows"
        ):
            errors.append("invalid, duplicate, non-Windows or mismatched cluster")
            continue
        clusters[seed] = result
    for seed in sorted(expected):
        result = clusters.get(seed)
        if not result:
            errors.append(f"missing seed {seed}")
            continue
        rows = result.get("arms", [])
        if result.get("status") != "verified" or len(rows) != 3 or (
            [r.get("arm") for r in rows] != plan["arms"]
        ):
            errors.append(f"incomplete cluster {seed}")
            continue
        if any(
            r.get("status") != "verified" or r.get("seed") != seed
            or r.get("research_only") is not True or r.get("score_eligible") is not False
            or r.get("independent_replay_and_public_evidence_verified") is not True
            or r.get("formal_windows") != 180 or r.get("entrant_fills_on_actions", 0) <= 0
            for r in rows
        ) or len({r.get("history_fingerprint") for r in rows}) != 1:
            errors.append(f"invalid paired evidence for seed {seed}")
    write(output, {
        "scope": "native Windows engineering research, not calibration or ranking",
        "source": source, "manifest_sha256": digest(MANIFEST), "expected_clusters": len(expected),
        "expected_arms": len(expected) * 3, "errors": errors, "clusters": clusters,
        "status": "verified" if not errors else "failed",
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
