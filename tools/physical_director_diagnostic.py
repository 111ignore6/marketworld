"""Generator-only causal diagnostic; no exchange, calibration or formal scoring claims."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import platform
import struct
import subprocess
from dataclasses import asdict
from pathlib import Path

from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_world import NetworkWorld, generate_network_world
from marketworld.scenarios.physical_research_world import (
    branch_physical_world,
    verify_physical_ledger,
    write_physical_ledger,
)
from marketworld.scenarios.physical_shock_contract import PhysicalShock

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tools/physical_director_manifest.json"


def attest(source, tree, manifest):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)
    prior_fix = "1af5e5d369f84cc4a991aed6c2bf867ce6051a58"
    initial = "9a8354b4058e128379541eeafef84eccd9a160e8"
    checks = {
        "native Windows x64": platform.system() == "Windows"
            and platform.machine().lower() in ("amd64", "x86_64") and struct.calcsize("P") == 8,
        "current HEAD": git("rev-parse", "HEAD").decode().strip() == source,
        "current tree": git("rev-parse", "HEAD^{tree}").decode().strip() == tree,
        "direct parent": git("rev-parse", "HEAD^1").decode().strip() == prior_fix,
        "initial prototype": git("rev-parse", prior_fix + "^1").decode().strip() == initial,
        "exact PR34 parent": git("rev-parse", initial + "^1").decode().strip()
            == manifest["parent"],
        "exact PR34 tree": git("rev-parse", manifest["parent"] + "^{tree}").decode().strip()
            == manifest["parent_tree"],
        "manifest checkout": git("show", "HEAD:tools/physical_director_manifest.json")
            == MANIFEST.read_bytes(),
    }
    for label, passed in checks.items():
        if not passed:
            raise ValueError(f"native physical-director provenance differs: {label}")
    pins = {}
    for name in ("economic_world", "network_world", "network_accounting",
                 "physical_shock_contract", "physical_research_world"):
        rel = f"src/marketworld/scenarios/{name}.py"
        raw = git("show", f"HEAD:{rel}")
        loaded = Path(importlib.import_module(f"marketworld.scenarios.{name}").__file__).resolve()
        if (loaded.is_relative_to(ROOT) or raw != loaded.read_bytes()
                or raw != (ROOT/rel).read_bytes()):
            raise ValueError(f"installed source differs: {name}")
        pins[rel] = hashlib.sha256(raw).hexdigest()
    return {"source":source,"tree":tree,"parent":manifest["parent"],
            "direct_parent":prior_fix,"initial_prototype":initial,
            "platform":"Windows","machine":platform.machine(),"pointer_bits":64,
            "source_file_sha256":pins}


def valuation(world: NetworkWorld) -> dict:
    # Last public disclosure is T+2: formal D0 discloses D-2, D29 discloses D27.
    start = world.config.history_days - 2
    end = world.config.history_days + world.config.trading_days - 3
    initial = dict(world.trading[0].reference_ticks)
    terminal = dict(next(v for v in world.trading if v.day == 29).reference_ticks)
    rows = []
    for firm in world.firms:
        def state_at(i, symbol):
            row = next(r for r in world.truth[i].flows if r.symbol == symbol)
            incomes = [next(r for r in d.flows if r.symbol == symbol).net_income_minor
                       for d in world.truth[max(0, i-19):i+1]]
            return row.closing.equity_minor, 90 * (sum(incomes) // len(incomes))
        eq0, pp0 = state_at(start, firm.symbol)
        eq1, pp1 = state_at(end, firm.symbol)
        # Verify actual valuation formula, integer truncation and lower bound.
        assert max(1, (eq0 + pp0) // firm.shares) == initial[firm.symbol]
        assert max(1, (eq1 + pp1) // firm.shares) == terminal[firm.symbol]
        scale = firm.shares * initial[firm.symbol]
        equity = (eq1 - eq0) / scale
        income = (pp1 - pp0) / scale
        actual = terminal[firm.symbol] / initial[firm.symbol] - 1
        rows.append({"symbol": firm.symbol, "industry": firm.industry,
                     "book_equity_contribution": equity, "trailing_profit_contribution": income,
                     "rounding_residual": actual-equity-income, "reference_return": actual})
    means = {k: sum(r[k] for r in rows)/len(rows) for k in (
        "book_equity_contribution", "trailing_profit_contribution",
        "rounding_residual", "reference_return",
    )}
    return {"definition":"equal-weight firm reference changes from public D0 to D29; "
            "book equity and 90x trailing 20-day profit, rounding residual; not traded returns",
            "means":means, "firms":rows}


def physical(world, target, first=8, last=18):
    symbols = {f.symbol for f in world.firms if target.targets(f)}
    all_rows = [r for d in world.truth[world.config.history_days+first:
                                       world.config.history_days+last] for r in d.flows]
    result = {}
    for label, rows in (("target", [r for r in all_rows if r.symbol in symbols]),
                        ("market", all_rows)):
        result[label] = {
            "output_units": sum(r.output_produced_units for r in rows),
            "final_sold_units": sum(r.final_sold_units for r in rows),
            "internal_sold_units": sum(r.internal_sold_units for r in rows),
            "service_paid_minor": sum(r.conversion_payments_minor+r.operating_payments_minor
                                      for r in rows),
            "net_income_minor": sum(r.net_income_minor for r in rows),
            "cash_change_minor": sum(r.net_cash_change_minor for r in rows),
            "opening_cash_minor": sum(r.opening.cash_minor for r in rows[:len(symbols)]
                                      if label == "target") if label == "target" else
                                  sum(r.opening.cash_minor for r in rows[:len(world.firms)]),
        }
    return result


def run(seed, destination, manifest):
    config = WorldConfig(seed=seed)
    base = generate_network_world(config)
    out = {"seed":seed, "scope":"generator reference and actual accounting, not traded exchange",
           "baseline_ledger":base.ledger_sha256,"baseline_valuation":valuation(base),"arms":[]}
    for arm in manifest["arms"]:
        target = base.firms[0].symbol if arm["target"] == "first-sorted-firm" else arm["target"]
        shock = PhysicalShock(5,8,10,0,arm["target_kind"],target,10,
                              arm["capacity_bps"],arm["demand_bps"],arm["service_bps"])
        world = branch_physical_world(config, shock)
        candidate = world._projection
        ledger = destination / (arm["name"]+".jsonl")
        digest = write_physical_ledger(world, ledger)
        got, replayed = verify_physical_ledger(config, shock, ledger)
        assert digest == got and world._projection == replayed._projection
        assert candidate.summary["initial_money_minor"] == candidate.summary["final_money_minor"]
        assert base.truth[:128] == candidate.truth[:128]
        assert base.history == candidate.history
        before, after = physical(base, shock), physical(candidate, shock)
        delta = {label:{k:after[label][k]-before[label][k] for k in before[label]}
                 for label in before}
        first_truth = next((d.day-config.history_days for b,d in
                            zip(base.truth,candidate.truth,strict=True) if b!=d),None)
        first_public = next(((v.day,v.window) for b,v in
                             zip(base.trading,candidate.trading,strict=True) if b!=v),None)
        out["arms"].append({"name":arm["name"],"command":asdict(shock),"ledger_sha256":digest,
            "prefix_truth_sha256":world.prefix_truth_sha256,
            "prefix_public_sha256":world.prefix_public_sha256,
            "first_changed_truth_day":first_truth,"first_changed_public":first_public,
            "baseline_physical":before,"candidate_physical":after,"delta_physical":delta,
            "candidate_valuation":valuation(candidate),
            "cash_conserved":True,"independent_regeneration_verified":True})
    return out


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",required=True)
    p.add_argument("--tree",required=True)
    p.add_argument("--seed",type=int,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    m=json.loads(MANIFEST.read_text())
    if a.seed not in m["seeds"]:
        raise ValueError("seed outside prospective manifest")
    a.output.mkdir(parents=True,exist_ok=False)
    proof=attest(a.source,a.tree,m)
    result=run(a.seed,a.output,m)
    result["source_provenance"]=proof
    result["manifest_sha256"]=hashlib.sha256(MANIFEST.read_bytes()).hexdigest()
    print(json.dumps(result,indent=2))
    (a.output/"result.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
