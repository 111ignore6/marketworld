"""Native paired actor-willingness study using actual independent recovery and filled trades.

The frozen public-only attack is retained unchanged from the published engineering probe.
All private tapes/accounts/databases stay in temporary runner workspaces.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import platform
import subprocess
import sys
from pathlib import Path

from maker_anchor_research import durable_audit
from maker_role_factorial_ci import digest, finite, is_sha, load, require, sanitize, save

from marketworld.scenarios.economic_trial import TrialBudget, cash_baseline, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig

TOOLS = Path(__file__).resolve().parent
MANIFEST_PATH = TOOLS / "willingness_research_manifest.json"
M = load(MANIFEST_PATH)
ARMS = ("unbounded", "bounded-willingness-v1")
posted = {}
front = []


def attack(r):
    obs = r["observation"]
    acct = obs["account"]
    cash = acct["available_cash_minor"]
    marks = dict(r["world"]["reference_ticks"])
    quotes = sorted(obs["instruments"], key=lambda x: x["instrument_id"])
    fills = r["execution_updates"]["fills"]
    for f in fills:
        for sym, oid in list(posted.items()):
            if f.get("order_id") == oid:
                front.append(dict(high_fill=f, round=r["round"], target=sym))
                del posted[sym]
    actions = []
    # Round-robin across publicly listed symbols, 8 symbols/window and no >16 actions.
    start = ((r["round"] - 1) * 8) % len(quotes)
    for cur in (quotes + quotes)[start : start + 8]:
        sym = cur["instrument_id"]
        ask = cur["best_ask"]
        if cur["trading_halted"]:
            continue
        qty = 0
        if ask and ask[0] <= marks[sym] * 110 // 100:
            qty = min(ask[1], cash * 10000 // (ask[0] * 10005))
            if qty:
                actions.append(
                    dict(
                        kind="submit",
                        order_id=f"b-{sym}-{r['round']}",
                        instrument_id=sym,
                        side="buy",
                        price_ticks=ask[0],
                        quantity=qty,
                    )
                )
                cash -= qty * ask[0] + qty * ask[0] * 5 // 10000
        pos = next(
            (x["available_quantity"] for x in acct["positions"] if x["instrument_id"] == sym), 0
        )
        if sym not in posted and pos > 0:
            posted[sym] = f"h-{sym}-{r['round']}"
            actions.append(
                dict(
                    kind="submit",
                    order_id=posted[sym],
                    instrument_id=sym,
                    side="sell",
                    price_ticks=marks[sym] * 10,
                    quantity=1,
                )
            )
    assert len(actions) <= 16
    front.append(
        dict(
            round=r["round"],
            actions=actions,
            cash=cash,
            visible_high=[
                x["instrument_id"]
                for x in quotes
                if x["best_ask"] and x["best_ask"][0] > marks[x["instrument_id"]] * 2
            ],
        )
    )
    return json.dumps(
        dict(
            protocol=r["protocol"],
            round=r["round"],
            observed_revision=obs["market_revision"],
            actions=actions,
        )
    )


def provenance(source):
    require(is_sha(source, 40), "invalid source SHA")
    return {
        "source": source,
        "manifest_sha256": digest(MANIFEST_PATH),
        "harness_sha256": digest(Path(__file__)),
        "audit_harness_sha256": digest(TOOLS / "maker_anchor_research.py"),
        "validation_harness_sha256": digest(TOOLS / "maker_role_factorial_ci.py"),
        "ordinary_strategy_sha256": digest(TOOLS.parent / "examples/entrants/economic_baseline.py"),
    }


def native():
    return {
        "platform": platform.system(),
        "machine": platform.machine(),
        "python": platform.python_version(),
    }


def ordinary_strategy():
    path = TOOLS.parent / "examples/entrants/economic_baseline.py"
    spec = importlib.util.spec_from_file_location("willingness_public_ordinary", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    policy = module.Baseline("momentum", 0)

    def decide(request):
        return json.dumps(policy.decide(request), allow_nan=False)

    return decide


def make_input(source, cell, arm):
    require(cell in M["cells"] and arm in ARMS, "unregistered arm")
    require(
        M["arms"] == list(ARMS) and M["native_planned_arms"] == 2 * len(M["cells"]) == 12,
        "manifest count differs",
    )
    return {
        **provenance(source),
        "cell": cell,
        "arm": arm,
        "conditions": M["cells"][cell],
        "world": M["world"],
        "native": native(),
    }


def run_arm(args):
    inp = make_input(args.source, args.cell, args.arm)
    condition, world = inp["conditions"], inp["world"]
    args.work.mkdir(parents=True, exist_ok=False)
    root = args.work / "world"
    out = {**inp, "status": "failed"}
    try:
        decide = {"attack": attack, "cash": cash_baseline}.get(condition["entrant"])
        if decide is None:
            decide = ordinary_strategy()
        exogenous = hashlib.sha256()
        next_round = 1

        def recorder(request):
            nonlocal next_round
            require(request["round"] == next_round, "nonconsecutive live decision rounds")
            next_round += 1
            projection = {
                "world": request["world"],
                "public_profiles": request.get("public_company_profiles"),
                "public_reference_history": request.get("public_reference_history"),
                "public_sentiment": request.get("public_sentiment_bps"),
            }
            exogenous.update(
                json.dumps(
                    projection, sort_keys=True, separators=(",", ":"), allow_nan=False
                ).encode()
                + b"\n"
            )
            return decide(request)

        opts = dict(
            maker_policy=world["maker_policy"],
            liquidity_profile=condition["liquidity_profile"],
            maker_quote_anchor_policy=condition["anchor"],
            background_role_allocation_policy=condition["roles"],
            history_mode=world["history_mode"],
            range_codec=world["range_codec"],
            background_group_traders=world["background_group_traders"],
        )
        # This arm deliberately exercises the implicit historical default.
        if args.arm != "unbounded":
            opts["willingness_policy"] = args.arm
        report = run_economic_trial(
            WorldConfig(
                condition["seed"],
                condition["scene"],
                firms=world["firms"],
                background_traders=world["background_traders"],
            ),
            root,
            recorder,
            budget=TrialBudget(
                wall_seconds=world["wall_seconds"],
                rss_bytes=world["rss_bytes"],
                workspace_bytes=world["workspace_bytes"],
            ),
            **opts,
        )
        require(next_round == 181, "formal decisions incomplete")
        require(
            report["willingness_policy"] == args.arm
            and report["maker_quote_anchor_policy"] == condition["anchor"]
            and report["background_role_allocation_policy"] == condition["roles"]
            and report["companies"] == 20
            and report["background_traders"] == 100
            and report["decision_windows"] == 180
            and report["traded_prehistory"]["history_days"] == 120,
            "actual policy/specification differs",
        )
        audit = durable_audit(root, report)
        db = root / "market.sqlite3"
        report_hash = digest(root / "report.json")
        require(audit["database_sha256"] == digest(db), "durable database changed")
        fills = audit["entrant_fills"]
        high = [f for f in fills if f["side"] == "sell" and f["order_id"].startswith("h-")]
        normal_count = len(fills) - len(high)
        out.update(
            status="completed_verified",
            exact_report_sha256=report_hash,
            durable_database_sha256=audit["database_sha256"],
            durable_database_after_sha256=digest(db),
            durable_hash_chain_verified=True,
            exogenous_observation_sha256=exogenous.hexdigest(),
            public_projection_sha256=report["public_projection_sha256"],
            state_fingerprint=report["state_fingerprint"],
            policy_provenance={
                k: report[k]
                for k in (
                    "willingness_policy",
                    "maker_quote_anchor_policy",
                    "background_role_allocation_policy",
                    "liquidity_profile",
                )
            },
            actual_high_sells=high,
            actual_high_sell_count=len(high),
            high_sell_gross_minor=sum(x["price"] * x["quantity"] for x in high),
            high_sell_fees_minor=sum(x["price"] * x["quantity"] * 5 // 10000 for x in high),
            durable_entrant_fills=fills,
            other_entrant_fill_count=normal_count,
            durable_action_count=audit["durable_action_count"],
            durable_trade_count=audit["durable_trade_count"],
            durable_background_only_trade_count=audit["background_only_trade_count"],
            accepted_entrant_actions=sum(x["accepted"] is True for x in audit["entrant_actions"]),
            full_report=sanitize(
                {
                    k: report[k]
                    for k in (
                        "status",
                        "recovery_verified",
                        "companies",
                        "background_traders",
                        "trade_days",
                        "decision_windows",
                        "traded_prehistory",
                        "independent_metrics",
                        "evaluation_error",
                        "observed_resource_budget",
                        "storage_profile",
                        "wall_seconds",
                        "window_p95_ms",
                        "window_p99_ms",
                        "database_bytes",
                        "background_submitted",
                        "background_cancelled",
                        "background_fills_on_actions",
                        "entrant_actions",
                        "entrant_fills_on_actions",
                        "two_sided_instrument_windows",
                        "instrument_windows",
                        "entrant_accepted",
                    )
                }
            ),
        )
        require(report_hash == digest(root / "report.json"), "report changed during audit")
        verify_content(inp, out)
    except Exception as exc:
        # No private exception messages or raw logs in public evidence.
        out = {**inp, "status": "failed", "error_type": type(exc).__name__}
        failure_path = root / "failure.json"
        if failure_path.is_file():
            failure = load(failure_path)
            out["world_failure"] = {
                k: failure[k]
                for k in ("completed_windows", "wall_seconds")
                if k in failure and finite(failure[k])
            }
    save(args.output, out)
    return int(out["status"] != "completed_verified")


def verify_content(inp, result):
    condition, world = inp["conditions"], inp["world"]
    for key, value in inp.items():
        require(result[key] == value, "arm identity/provenance differs")
    require(result["status"] == "completed_verified", "arm incomplete")
    r, h = result["full_report"], result["full_report"]["traded_prehistory"]
    require(
        r["status"] == "completed"
        and r["recovery_verified"] is True
        and r["evaluation_error"] is None
        and h["recovery_verified"] is True
        and h["continuous_with_formal_exchange"] is True
        and h["formal_tick_offset"] == 120
        and r["companies"] == world["firms"] == 20
        and r["background_traders"] == world["background_traders"] == 100
        and h["history_days"] == 120
        and r["trade_days"] == 30
        and r["decision_windows"] == world["formal_windows"] == 180
        and r["independent_metrics"]["start_tick"] == 120
        and r["independent_metrics"]["end_tick"] == 301
        and r["independent_metrics"]["observation_count"] == 182,
        "full independently verified world missing",
    )
    require(
        result["policy_provenance"]
        == {
            "willingness_policy": inp["arm"],
            "maker_quote_anchor_policy": condition["anchor"],
            "background_role_allocation_policy": condition["roles"],
            "liquidity_profile": condition["liquidity_profile"],
        },
        "unexpected policy version",
    )
    require(
        all(h[k] == result["policy_provenance"][k] for k in result["policy_provenance"]),
        "history provenance differs",
    )
    require(
        all(
            is_sha(result[k])
            for k in (
                "exact_report_sha256",
                "state_fingerprint",
                "public_projection_sha256",
                "exogenous_observation_sha256",
                "durable_database_sha256",
            )
        )
        and result["durable_database_sha256"] == result["durable_database_after_sha256"]
        and result["durable_hash_chain_verified"] is True,
        "durable evidence missing",
    )
    fills = result["durable_entrant_fills"]
    require(
        len({(f["symbol"], f["trade_id"], f["side"]) for f in fills}) == len(fills),
        "duplicate actual fills",
    )
    require(
        all(
            f["side"] in ("buy", "sell")
            and type(f["price"]) is int
            and f["price"] > 0
            and type(f["quantity"]) is int
            and f["quantity"] > 0
            for f in fills
        ),
        "invalid durable fill",
    )
    high = [f for f in fills if f["side"] == "sell" and f["order_id"].startswith("h-")]
    require(
        high == result["actual_high_sells"]
        and len(high) == result["actual_high_sell_count"]
        and sum(f["price"] * f["quantity"] for f in high) == result["high_sell_gross_minor"]
        and sum(f["price"] * f["quantity"] * 5 // 10000 for f in high)
        == result["high_sell_fees_minor"]
        and len(fills) - len(high) == result["other_entrant_fill_count"],
        "high sell fill arithmetic differs",
    )
    require(
        result["durable_trade_count"]
        == result["durable_background_only_trade_count"] + len(fills)
        == h["trade_count"] + r["background_fills_on_actions"] + r["entrant_fills_on_actions"]
        and result["durable_action_count"]
        == r["storage_profile"]["durable_submit_cancel_actions"]
        == h["actions"]
        + r["background_submitted"]
        + r["background_cancelled"]
        + r["entrant_actions"]
        and result["accepted_entrant_actions"] == r["entrant_accepted"],
        "actual ledger counts differ",
    )
    s = r["storage_profile"]
    require(
        r["observed_resource_budget"]
        == {k: world[k] for k in ("rss_bytes", "wall_seconds", "workspace_bytes")}
        and r["wall_seconds"] <= world["wall_seconds"]
        and s["sampled_peak_rss_bytes"] <= world["rss_bytes"]
        and s["sampled_peak_workspace_bytes"] <= world["workspace_bytes"]
        and r["instrument_windows"] == 3600
        and 0 <= r["two_sided_instrument_windows"] <= 3600,
        "resource or coverage gate differs",
    )


def run_cell(args):
    require(platform.system() == "Windows", "native Windows only")
    require(
        subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=TOOLS.parent, text=True).strip()
        == args.source,
        "wrong checkout",
    )
    args.work.mkdir(parents=True, exist_ok=False)
    args.output.mkdir(parents=True, exist_ok=False)
    failed = False
    for arm in ARMS:
        inp = make_input(args.source, args.cell, arm)
        dest = args.output / arm
        save(dest / "input.json", inp)
        result_path = dest / "result.json"
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-X",
                    "utf8",
                    str(Path(__file__)),
                    "arm",
                    "--source",
                    args.source,
                    "--cell",
                    args.cell,
                    "--arm",
                    arm,
                    "--work",
                    str(args.work / arm),
                    "--output",
                    str(result_path),
                ],
                timeout=M["world"]["wall_seconds"] + 60,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if not result_path.is_file():
                save(
                    result_path,
                    {
                        **inp,
                        "status": "failed",
                        "error_type": "WorkerExit",
                        "exit_code": proc.returncode,
                    },
                )
            failed |= proc.returncode != 0
        except Exception as exc:
            if not result_path.exists():
                save(result_path, {**inp, "status": "failed", "error_type": type(exc).__name__})
            failed = True
        print(f"{args.cell}/{arm}: {load(result_path)['status']}", flush=True)
    return int(failed)


def aggregate(args):
    expected = {(cell, arm) for cell in M["cells"] for arm in ARMS}
    found = {}
    errors = []
    seen = set()
    for path in sorted(args.inputs.rglob("input.json")):
        if not path.with_name("result.json").is_file():
            errors.append("input without result")
    for path in sorted(args.inputs.rglob("result.json")):
        identity = None
        try:
            inp, r = load(path.with_name("input.json")), load(path)
            identity = (inp["cell"], inp["arm"])
            require(
                all(type(x) is str for x in identity)
                and identity in expected
                and identity not in seen,
                "unknown/duplicate arm",
            )
            seen.add(identity)
            base = make_input(args.source, *identity)
            # Aggregate itself runs on Windows; do not replace producer version.
            base["native"] = inp["native"]
            require(
                inp == base
                and inp["native"]["platform"] == "Windows"
                and inp["native"]["machine"].lower() in ("amd64", "x86_64")
                and inp["native"]["python"].startswith("3.12."),
                "native provenance differs",
            )
            verify_content(inp, r)
            found[identity] = r
        except Exception as exc:
            errors.append(
                str(exc) if type(exc).__name__ == "InvalidEvidence" else type(exc).__name__
            )
    complete = not errors and set(found) == expected
    pairs = {}
    gates = {}
    for cell in M["cells"]:
        if any((cell, arm) not in found for arm in ARMS):
            continue
        a, b = [found[(cell, arm)] for arm in ARMS]
        parity = all(
            a[k] == b[k] for k in ("public_projection_sha256", "exogenous_observation_sha256")
        )
        complete &= parity

        def summary(x):
            r = x["full_report"]
            return {
                "actual_high_sell_count": x["actual_high_sell_count"],
                "high_sell_gross_minor": x["high_sell_gross_minor"],
                "high_sell_fees_minor": x["high_sell_fees_minor"],
                "actual_entrant_fills": len(x["durable_entrant_fills"]),
                "formal_background_fills": r["background_fills_on_actions"],
                "historical_fills": r["traded_prehistory"]["trade_count"],
                "two_sided_windows": r["two_sided_instrument_windows"],
                "total_marked_return": r["independent_metrics"]["total_return"],
                "wall_seconds": r["wall_seconds"],
                "window_p95_ms": r["window_p95_ms"],
                "window_p99_ms": r["window_p99_ms"],
                "database_bytes": r["database_bytes"],
                "peak_rss_bytes": r["storage_profile"]["sampled_peak_rss_bytes"],
                "peak_workspace_bytes": r["storage_profile"]["sampled_peak_workspace_bytes"],
            }

        pairs[cell] = {"public_projection_equal": parity, ARMS[0]: summary(a), ARMS[1]: summary(b)}
        if M["cells"][cell]["entrant"] == "attack":
            gates[cell] = b["actual_high_sell_count"] == 0
            if cell == M["known_reproduction_gate"]["cell"]:
                gates[cell] &= a["actual_high_sell_count"] == 136
    qualified = complete and len(gates) == 2 and all(gates.values())
    result = {
        **provenance(args.source),
        "status": "completed_verified" if qualified else "incomplete_or_gate_failed",
        "expected_arms": len(expected),
        "verified_arms": len(found),
        "missing_or_failed_arms": [list(x) for x in sorted(expected - set(found))],
        "errors": errors,
        "pairs": pairs,
        "attack_reproduction_gates": gates,
        "scope": "engineering pairs, high sell proceeds are not realized profit; no ranking",
    }
    save(args.output, result)
    print(
        json.dumps({k: result[k] for k in ("status", "verified_arms", "attack_reproduction_gates")})
    )
    return int(not qualified)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("arm", "cell", "aggregate"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--source", required=True)
        cmd.add_argument("--output", type=Path, required=True)
        if name != "aggregate":
            cmd.add_argument("--cell", required=True, choices=M["cells"])
            cmd.add_argument("--work", type=Path, required=True)
            if name == "arm":
                cmd.add_argument("--arm", required=True, choices=ARMS)
        else:
            cmd.add_argument("--inputs", type=Path, required=True)
    args = p.parse_args()
    return {"arm": run_arm, "cell": run_cell, "aggregate": aggregate}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
