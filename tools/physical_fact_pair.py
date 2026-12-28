"""Two independent live physical worlds, same shock; selective factual release comparison."""
from __future__ import annotations

import argparse
import importlib
import json
import platform
import secrets
import struct
import subprocess
import sys
import time
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from unified_native_qualification import attest as unified_attest
from unified_native_qualification import canonical, digest, resource_and_valuation

from marketworld.control.economics import _reject_research_report
from marketworld.evaluation.unified_research_scoring import audit_market_snapshot
from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.economic_matrix_dispatch import _validate_report
from marketworld.scenarios.economic_trial import (
    RUN_ID,
    TrialBudget,
    _init_manifest,
    run_economic_trial,
)
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.live_physical_operator import (
    LiveOperatorChannel,
    commitment,
    publish,
    read_packet,
    signed_response,
    wait_packet,
)
from marketworld.scenarios.network_world import (
    generate_network_world,
    verify_network_ledger,
)
from marketworld.scenarios.physical_research_world import verify_physical_ledger
from marketworld.scenarios.physical_selective_fact import (
    PhysicalFactGrant,
    verify_fact_evidence,
)
from marketworld.scenarios.physical_shock_contract import PhysicalShock
from marketworld.scenarios.process_decider import ProcessDecider
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.hybrid_recovery import _HybridReadStore

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tools/physical_fact_manifest.json"
M = json.loads(MANIFEST.read_text())


def require(value, reason):
    if not value:
        raise ValueError(reason)


def hashfile(path):
    return digest(path.read_bytes())


def attest(source, tree):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)
    require(platform.system()=="Windows" and platform.machine().lower() in ("amd64","x86_64")
            and struct.calcsize("P")==8, "native Windows x64 required")
    require(git("rev-parse","HEAD").decode().strip()==source
            and git("rev-parse","HEAD^{tree}").decode().strip()==tree
            and git("rev-parse","HEAD^1").decode().strip()==M["parent"]
            and git("rev-parse",M["parent"]+"^{tree}").decode().strip()==M["parent_tree"],
            "exact selective fact source differs")
    installed = unified_attest(source,tree)
    for name in ("physical_shock_contract","physical_research_world","live_physical_operator",
                 "physical_selective_fact"):
        rel = f"src/marketworld/scenarios/{name}.py"
        file = Path(importlib.import_module(f"marketworld.scenarios.{name}").__file__).resolve()
        raw = git("show",f"HEAD:{rel}")
        require(not file.is_relative_to(ROOT) and raw == file.read_bytes()
                and raw == (ROOT/rel).read_bytes(),"physical source differs")
    require(git("show","HEAD:tools/physical_fact_manifest.json")==MANIFEST.read_bytes(),
            "manifest bytes differ")
    for name in ("entrant","baseline"):
        require(hashfile(ROOT/M[name]["path"])==M[name]["sha256"], "frozen entrant differs")
    return {**installed,"source":source,"tree":tree,"parent":M["parent"],
            "physical_fact_manifest_sha256":hashfile(MANIFEST),
            "platform":"Windows","machine":platform.machine(),"pointer_bits":64}


def reject(report):
    for gate in (lambda: _reject_research_report(report), lambda: _validate_report(report, {}, {})):
        try:
            gate()
        except ValueError:
            pass
        else:
            raise ValueError("official admission unexpectedly accepts physical trial")


def durable_reaction(db, cutoff):
    before = hashfile(db)
    prefix = sha256()
    action_count = 0
    common_prefix = sha256()
    common_actions = 0
    target_actions = []
    target_fills = []
    with closing(_HybridReadStore(db)) as store:
        require(store.verify_hash_chain(RUN_ID), "durable market chain invalid")
        for row in store.iter_timeline(RUN_ID, include_trades=True):
            if row["event_type"] in ("submit_order", "cancel_order"):
                payload = row["payload"]
                if row["tick"] < 157:
                    common_prefix.update(canonical({k:row[k] for k in (
                        "event_type","tick","participant_id","action_id","accepted",
                        "payload","trades"
                    )})+b"\n")
                    common_actions += 1
                if row["tick"] < cutoff:
                    prefix.update(canonical({k:row[k] for k in (
                        "event_type","tick","participant_id","action_id","accepted",
                        "payload","trades"
                    )})+b"\n")
                    action_count += 1
                if (row["participant_id"] == ENTRANT and
                        "physical-reduce-" in json.dumps(payload,sort_keys=True)):
                    require(row["tick"] >= cutoff, "reaction order before disclosure")
                    target_actions.append({"tick":row["tick"],"accepted":row["accepted"],
                                           "action_id":row["action_id"],"payload":payload})
            for trade in row["trades"]:
                if str(trade["sell_order_id"]).startswith("entrant:physical-reduce-"):
                    require(trade["seller_id"]==ENTRANT and trade["executed_at"]>=cutoff,
                            "unexpected physical reaction fill")
                    target_fills.append(trade)
    require(hashfile(db)==before,"retained market evidence modified")
    return {"pre_disclosure_prefix_sha256":prefix.hexdigest(),"pre_disclosure_actions":action_count,
            "common_pre_D6_sha256":common_prefix.hexdigest(),
            "common_pre_D6_actions":common_actions,
            "reaction_actions":target_actions,"reaction_fills":target_fills,
            "database_sha256":before,
            "gross_sale_minor":sum(t["price_ticks"]*t["quantity"] for t in target_fills)}


def arm(work, label, command, grant):
    config=WorldConfig(seed=M["seed"])
    root=work/label
    cmd=[sys.executable,"-I","-S",str(ROOT/M["entrant"]["path"]),
         "--baseline",str(ROOT/M["baseline"]["path"]),"--policy-seed",str(M["policy_seed"])]
    key=secrets.token_bytes(32)
    with TemporaryDirectory(prefix="live-private-operator-",dir=work) as private:
        channel=LiveOperatorChannel(Path(private),key,15.0)
        operator=subprocess.Popen(
            [sys.executable,str(Path(__file__).resolve()),"--operator",private],
            stdin=subprocess.PIPE,
        )
        try:
            require(operator.stdin is not None,"missing operator secret pipe")
            operator.stdin.write(key)
            operator.stdin.close()
            with TemporaryDirectory(prefix="physical-entrant-",dir=work) as agent:
                seen_path=Path(agent)/"seen-fact.jsonl"
                cmd.extend(["--evidence",str(seen_path)])
                with ProcessDecider(cmd,Path(agent),30.0,
                                    env=_agent_environment(Path(agent),{})) as decide:
                    report=run_economic_trial(
                        config,root,decide,physical_director_trial=True,
                        live_physical_operator=channel,physical_fact_grant=grant,
                        world_model="economic-network-accounting-v2",maker_policy="inventory-v1",
                        liquidity_profile="notional-v1",history_mode="continuous-v1",
                        maker_quote_anchor_policy="reference-on-untraded-v1",
                        background_role_allocation_policy="seeded-stratified-v1",
                        willingness_policy="bounded-willingness-v1",background_group_traders=16,
                        range_codec="zstd-19",budget=TrialBudget(wall_seconds=600),
                    )
                seen=[json.loads(line) for line in seen_path.read_text().splitlines()]
            require(operator.wait(timeout=5)==0,"external operator process failed")
            request=read_packet(Path(private)/"request.json")
            response=read_packet(Path(private)/"response.json")
            require(response==signed_response(key,request,command),"operator packet differs")
        finally:
            if operator.poll() is None:
                operator.kill()
                operator.wait()
    require(report["status"]=="research-completed" and report["research_only"] is True
            and report["score_eligible"] is False and report["ranking_eligible"] is False
            and not (root/"report.json").exists() and "independent_metrics" not in report
            and "terminal_liquidation" not in report, "official report leakage")
    reject(report)
    baseline_hash,_=verify_network_ledger(
        generate_network_world(config),root/"private-network-ledger.jsonl",
    )
    ledger_hash,branch=verify_physical_ledger(
        config,command,root/"private-live-physical-ledger.jsonl",
    )
    world=branch._projection
    receipt=json.loads((root/"private-live-operator-receipt.json").read_text())
    require(receipt==report["live_operator_receipt"] and receipt["request"]==request
            and receipt["authenticated_response_sha256"]==commitment(response)
            and receipt["before"]==receipt["after"]==request["boundary"]
            and receipt["before"]["tick"]==156 and receipt["before"]["completed_decisions"]==36
            and receipt["baseline_ledger_sha256"]==baseline_hash
            and receipt["candidate_ledger_sha256"]==ledger_hash
            and receipt["command"]==asdict(command)
            and receipt["prefix_public_sha256"]==branch.prefix_public_sha256
            and receipt["prefix_truth_sha256"]==branch.prefix_truth_sha256,
            "live boundary receipt differs")
    require(len(seen)==180 and [v["round"] for v in seen]==list(range(1,181))
            and [v["tick"] for v in seen]==list(range(121,301)),
            "participant evidence incomplete")
    private_packets=[v for v in seen if v["private_fact"] is not None]
    if grant is not None:
        fact_evidence=json.loads((root/"private-physical-fact.json").read_text())
        packet=verify_fact_evidence(grant,command,receipt,fact_evidence)
        require(fact_evidence==report["private_physical_fact_evidence"]
                and private_packets==[{"round":37,"tick":157,"private_fact":packet}],
                "actual private recipient evidence differs")
    else:
        require(not private_packets and not (root/"private-physical-fact.json").exists()
                and "private_physical_fact_evidence" not in report,
                "private fact leaked into control")
        fact_evidence=None
    require(ledger_hash==report["network_accounting"]["ledger_sha256"],"ledger differs")
    require(world.summary["initial_money_minor"]==world.summary["final_money_minor"],
            "economic cash does not conserve")
    expected=_init_manifest(world,1,"notional-v1","continuous-v1",
                            background_role_allocation_policy="seeded-stratified-v1")
    db=root/"market.sqlite3"
    db_hash=hashfile(db)
    proof=audit_market_snapshot(root,world,expected,report)
    require(hashfile(db)==db_hash and proof["provenance"]["ledger_and_tape_replayed"],
            "retained market replay differs")
    require(proof["research_report"]["marked_curve_diagnostic"]==report["research_metrics"]
            and proof["research_report"]["terminal_execution"]==
                report["research_terminal_liquidation"],"valuation differs")
    resource,valuation=resource_and_valuation(report,proof)
    reaction=durable_reaction(db,157 if grant is not None else 181)
    lines=(root/"public-window-evidence.jsonl").read_text().splitlines()
    public=[json.loads(line) for line in lines]
    require(len(public)==180,"missing public windows")
    public_before=hashfile(root/"public-traded-history.json")
    prior=[r["public_window_sha256"] for r in public if r["logical_tick"]<181]
    require(len(prior)==60,"wrong public prefix length")
    release = next(v for v in world.trading if (v.day,v.window)==(10,0))
    target_symbols = {f.symbol for f in world.firms if f.industry=="materials"}
    public_release = {"day":release.day,"window":release.window,
                      "news":[asdict(n) for n in release.news],
                      "target_disclosures":[asdict(d) for d in release.disclosures
                                            if d.symbol in target_symbols]}
    return {"arm":label,"live_receipt":receipt,"status":"verified",
            "private_fact_evidence":fact_evidence,"participant_private_packets":private_packets,
            "participant_windows":len(seen),
            "ranking_eligible":False,"score_eligible":False,
            "ledger_sha256":ledger_hash,
            "report_sha256":hashfile(root/"physical-research-report.json"),
            "proof_sha256":digest(canonical(proof)),"resource":resource,"valuation":valuation,
            "reaction":reaction,"public_release":public_release,
            "pre_release_public_sha256":digest(canonical(prior)),
            "prehistory_sha256":public_before,"history_boundary":
            report["traded_prehistory"]["boundary_state_fingerprint"],
            "actual_tape":proof["provenance"]}


def operator_main(directory):
    key=sys.stdin.buffer.read(32)
    require(len(key)==32,"missing private operator key")
    request=wait_packet(Path(directory)/"request.json",time.monotonic()+180.0)
    require(request["boundary"]["tick"]==156 and request["boundary"]["completed_decisions"]==36,
            "operator saw wrong boundary")
    # A prospectively frozen engineering command is submitted only after the real request.
    publish(Path(directory)/"response.json",
            signed_response(key,request,PhysicalShock(**M["command"])))
    return 0


def main():
    if len(sys.argv)==3 and sys.argv[1]=="--operator":
        return operator_main(sys.argv[2])
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",required=True)
    p.add_argument("--tree",required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--evidence",type=Path,required=True)
    a=p.parse_args()
    a.evidence.mkdir(parents=True,exist_ok=False)
    a.work.mkdir(parents=True,exist_ok=False)
    evidence={"source":attest(a.source,a.tree),"seed":M["seed"],"command":M["command"],
              "scope":("matched independent live physical markets with or without early "
                       "authorized factual commitment; no ranking or payoff sign gate"),
              "comparison":M["comparison"],"rows":[],
              "semantic_comparison_version":M["semantic_comparison_version"]}
    command=PhysicalShock(**M["command"])
    for label,grant in (("control",None),("selective",PhysicalFactGrant(**M["fact_grant"]))):
        try:
            row=arm(a.work,label,command,grant)
        except Exception as exc:
            row={"arm":label,"status":"failed","error_type":type(exc).__name__,"error":str(exc)}
        evidence["rows"].append(row)
        (a.evidence/(label+".json")).write_bytes(canonical(row)+b"\n")
    valid=all(row["status"]=="verified" for row in evidence["rows"])
    if valid:
        control,early=evidence["rows"]
        old=M["comparison"]
        semantic_tape=(
            "complete_sealed_head_sequence","complete_tape_trade_count",
            "durable_action_count","ledger_and_tape_replayed",
            "ordered_actions_and_trades_sha256","public_projection_sha256",
        )
        valid=(
            all(control[key]==old[key] for key in (
                "ledger_sha256","history_boundary","pre_release_public_sha256",
                "prehistory_sha256","public_release","valuation",
            ))
            and all(control["actual_tape"][key]==old["actual_tape"][key]
                    for key in semantic_tape)
            and all(control["reaction"][key]==old["reaction"][key] for key in (
                "pre_disclosure_prefix_sha256","pre_disclosure_actions",
                "reaction_actions","reaction_fills",
            ))
            and all(control[key]==early[key] for key in (
                "ledger_sha256","history_boundary","pre_release_public_sha256",
                "prehistory_sha256","public_release",
            ))
            and control["actual_tape"]["public_projection_sha256"]==
                early["actual_tape"]["public_projection_sha256"]
            and control["reaction"]["common_pre_D6_sha256"]==
                early["reaction"]["common_pre_D6_sha256"]
            and control["reaction"]["common_pre_D6_actions"]==
                early["reaction"]["common_pre_D6_actions"]
            and control["live_receipt"]["before"]==early["live_receipt"]["before"]
            and all(row["actual_tape"]["ledger_and_tape_replayed"] is True
                    and len(row["actual_tape"]["complete_sealed_head_sha256"])==64
                    for row in (control,early))
            and bool(early["reaction"]["reaction_fills"])
            and any(t["executed_at"]<181 for t in early["reaction"]["reaction_fills"])
        )
    evidence["status"]="verified" if valid else "failed"
    (a.evidence/"fact-pair-result.json").write_bytes(canonical(evidence)+b"\n")
    return int(not valid)


if __name__=="__main__":
    raise SystemExit(main())
