"""Proposed independent rehearsal receipt-to-research-board adapter.

Only completed canonical V2 no-event HTTP rehearsal supported. No rank/score,
no acceptance of interactive/physical/scripted competition claims. Trusted
operator supplies independently retained input, artifact and client trace hashes.
"""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import subprocess
from typing import Any

from marketworld.evaluation.unified_research_scoring import audit_market_snapshot
from marketworld.evaluation.intraday_research_scoring import _match_action
from marketworld.scenarios.economic_trial import RUN_ID,EconomicDecision,_init_manifest
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_world import generate_network_world,verify_network_ledger
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.hybrid_recovery import _HybridReadStore

SCHEMA="marketworld-product-rehearsal-receipt-v1"
PUBLIC_SCHEMA="marketworld-exam-registry-research-v1"
VERSION="marketworld-product-http-fact-research-v2"
SEED=314159265
FILES={"market.sqlite3","world-config.json","market-manifest.json","private-network-ledger.jsonl",
       "public-window-evidence.jsonl","public-traded-history.json","private-product-journal.jsonl",
       "participant-result.json","product-research-report.json"}
BUDGET={"wall_seconds":600,"rss_bytes":1024**3,"workspace_bytes":1024**3}
REPO=Path(__file__).resolve().parents[3]

def canonical(x:Any)->bytes:
 return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def digest(x:Any)->str:return sha256(canonical(x)).hexdigest()

def require(ok:bool,msg:str)->None:
 if not ok:raise ValueError(msg)

def hex_digest(x:Any,n:int=64)->bool:
 return type(x)is str and re.fullmatch(f"[0-9a-f]{{{n}}}",x)is not None

def file_digest(p:Path)->str:
 require(p.is_file() and not p.is_symlink(),"missing regular artifact")
 h=sha256()
 with p.open("rb") as f:
  for chunk in iter(lambda:f.read(1024**2),b""):h.update(chunk)
 return h.hexdigest()

def keys(x:Any,fields:set[str])->dict[str,Any]:
 require(type(x)is dict and set(x)==fields,"unexpected fields")
 return x

def unique(pairs:list[tuple[str,Any]])->dict[str,Any]:
 d={}
 for k,v in pairs:
  require(k not in d,"duplicate JSON key");d[k]=v
 return d

def load(p:Path)->Any:
 require(p.is_file() and not p.is_symlink(),"regular file required")
 return json.loads(p.read_bytes(),object_pairs_hook=unique)

def source_identity()->str:
 sha=subprocess.check_output(["git","-C",str(REPO),"rev-parse","HEAD"],text=True).strip()
 require(subprocess.run(["git","-C",str(REPO),"diff","--quiet","HEAD","--"]).returncode==0,
         "tracked source changed")
 return sha

def make_spec(source_commit:str,solver_sha:str,invocation_sha:str,*,phase:str="prelaunch")->dict[str,Any]:
 """Known public rehearsal, freeze before execution; do not generate secrets here."""
 require(hex_digest(source_commit,40) and hex_digest(solver_sha) and hex_digest(invocation_sha),
         "invalid source or actor identity")
 require(phase in ("prelaunch","retrospective-diagnostic"),"invalid spec phase")
 return {"schema":SCHEMA,"registration_phase":phase,"source_commit":source_commit,"adapter_sha256":file_digest(Path(__file__)),
         "mode":"benchmark-rehearsal","product_version":VERSION,"endpoint":"http-jsonl-window-v1",
         "decision_schema_sha256":digest(EconomicDecision.model_json_schema()),
         "world_model":"economic-network-accounting-v2","world_config_sha256":digest(asdict(WorldConfig(SEED))),
         "seed_commitment":digest({"public_known_rehearsal_seed":SEED}),
         "scenario":"normal","script_sha256":digest([]),"grant_sha256":digest([]),
         "decision_seconds":30,"trial_budget":BUDGET,"decision_count":180,"history_days":120,
         "solver_artifact_sha256":solver_sha,"solver_invocation_sha256":invocation_sha,
         "score_eligible":False,"ranking_eligible":False}

def check_spec(s:Any,expected:str,solver_path:Path)->None:
 require(type(s)is dict and hex_digest(expected) and digest(s)==expected,"manifest commitment differs")
 require(canonical(s)==canonical(make_spec(s["source_commit"],file_digest(solver_path),
                     s["solver_invocation_sha256"],phase=s["registration_phase"])),"unsupported mode/edition/budget/solver")
 require(source_identity()==s["source_commit"],"wrong corrected product source")

def preflight_contract(spec:dict[str,Any], response:dict[str,Any])->None:
    """Run against documented machine contract before participant ready."""
    require(response["status"]==200,"contract unavailable")
    c=response["response"]
    require(c["version"]==spec["product_version"] and c["mode"]==spec["mode"] and
            c["ranking_eligible"] is False and
            digest(c["decision_schema"])==spec["decision_schema_sha256"],
            "advertised product version/mode/schema differs from frozen spec")
    require(c["entrant"]=={"ready":"POST /ready","window":"GET /window","status":"GET /status",
        "public":"GET /public","decision":"POST /decision","terminal":"GET /terminal",
        "ack":"POST /terminal-ack","explicit_hold":"actions: []"},"endpoint contract differs")


def artifact_commitment(root:Path)->dict[str,str]:
 require(root.is_dir() and not root.is_symlink(),"regular evidence root required")
 for name in ("report.json","failure.json","market.sqlite3-wal","market.sqlite3-shm",
              "market.sqlite3-journal","private-physical-command.json","private-unified-edition.json","private-physical-fact.json"):
  p=root/name
  require(not p.exists() and not p.is_symlink(),"official, failed, unsealed or wrong-profile artifact")
 return {k:file_digest(root/k) for k in sorted(FILES)}

def read_lines(p:Path,limit:int)->list[Any]:
 require(p.is_file() and not p.is_symlink(),"regular evidence required")
 rows=[]
 with p.open("rb") as f:
  for line in f:
   require(len(line)<=2*1024**2 and len(rows)<limit,"evidence line/count bound")
   rows.append(json.loads(line,object_pairs_hook=unique))
 return rows

def replay_journal(root:Path,world:Any,expected_report:Mapping[str,Any])->tuple[dict[str,Any],dict[str,list[dict[str,Any]]],list[dict[str,Any]]]:
 rows=read_lines(root/"private-product-journal.jsonl",360)
 require(len(rows)==360,"incomplete no-event rehearsal journal")
 head="0"*64;actions={};decisions=[];revision=-1
 for index,row in enumerate(rows,1):
  keys(row,{"seq","prev","kind","data","sha256"})
  require(type(row["seq"])is int and row["seq"]==index and row["prev"]==head and
          row["sha256"]==digest({k:v for k,v in row.items() if k!="sha256"}),"journal hash differs")
  head=row["sha256"];data=row["data"];r=(index+1)//2
  if index%2:
   require(row["kind"]=="boundary","unexpected intervention/release")
   keys(data,{"round","tick","revision","public_sha256","private_news_sha256"})
   require(data["round"]==r and data["tick"]==120+r and type(data["revision"])is int
           and data["revision"]>=revision and data["public_sha256"]==digest(asdict(world.trading[r-1]))
           and data["private_news_sha256"]==digest([]),"actual released boundary differs")
   revision=data["revision"]
  else:
   require(row["kind"]=="decision","unexpected intervention/receipt")
   keys(data,{"round","decision"})
   d=EconomicDecision.model_validate_json(canonical(data["decision"]))
   require(data["round"]==d.round==r and d.observed_revision==revision and
           canonical(d.model_dump(mode="json"))==canonical(data["decision"]),
           "decision identity/payload differs")
   decisions.append(data["decision"])
   for slot,a in enumerate(d.actions):
    actions[f"world-decision:{r}:{slot}"]=[a.model_dump(mode="json"),{"tick":120+r}]
 proof={"journal_sha256":head,"rows":360,"events":0,"public_events":0,"private_events":0,"verified_physical_fact_round":None}
 require(proof==expected_report,"reported journal proof differs")
 return proof,actions,decisions

def verify_client_trace(path:Path,expected_sha:str,decisions:list[dict[str,Any]],terminal:dict[str,Any])->None:
 require(file_digest(path)==expected_sha,"independently captured entrant trace changed")
 rows=read_lines(path,200)
 observed=[x for x in rows if "round" in x and "decision_status" in x]
 require(len(observed)==180,"incomplete entrant trace")
 for r,(x,d) in enumerate(zip(observed,decisions,strict=True),1):
  require(x["round"]==r and x["revision"]==d["observed_revision"] and
          canonical(x["actions"])==canonical(d["actions"]) and x["decision_status"]==202,
          "entrant HTTP decision does not match durable journal")
 end=[x for x in rows if "ack_status"in x]
 require(len(end)==1 and end[0]["terminal_status"]==200 and end[0]["ack_status"]==200
         and end[0]["completed_rounds"]==180 and canonical(end[0]["terminal"])==canonical(terminal),
         "actual terminal receipt/ACK missing or differs")

def verify_rehearsal(root:Path,spec:dict[str,Any],expected_spec_sha:str,solver_path:Path,
                     expected_artifacts:Mapping[str,str],trace:Path,expected_trace_sha:str)->dict[str,Any]:
 check_spec(spec,expected_spec_sha,solver_path)
 frozen=dict(expected_artifacts)
 require(artifact_commitment(root)==frozen,"artifact commitment differs")
 report=load(root/"product-research-report.json")
 expected={"status":"research-completed","research_only":True,"score_eligible":False,
           "ranking_eligible":False,"product_mode":"benchmark-rehearsal","product_version":VERSION,
           "world_model":"economic-network-accounting-v2","scenario":"normal","companies":20,
           "background_traders":100,"trade_days":30,"decision_windows":180,"formal_tick_offset":120,
           "history_mode":"continuous-v1","paced":False,"recovery_verified":True,
           "http_terminal_acknowledged":True,"observed_resource_budget":BUDGET}
 require(all(type(report.get(k))is type(v) and report[k]==v for k,v in expected.items()),
         "wrong mode/edition or incomplete terminal")
 require(not {"official_score","independent_metrics","terminal_liquidation",
              "physical_command","live_operator_receipt","private_physical_fact_evidence"} & report.keys(),"cross-mode/official artifact")
 timing=report["timing"]
 require(timing["transport"]=="http" and timing["mode"]=="fast-forward" and
         timing["external_decision_enforced"] is True and timing["decision_budget_seconds"]==30,
         "wrong rehearsal transport/budget")
 require(type(report["http_terminal_ack_seconds"])in (int,float) and
         math.isfinite(report["http_terminal_ack_seconds"]) and report["http_terminal_ack_seconds"]>=0,
         "invalid terminal timing")
 config=WorldConfig(**load(root/"world-config.json"))
 require(config==WorldConfig(SEED) and digest(asdict(config))==spec["world_config_sha256"],
         "world configuration differs")
 net_sha,world=verify_network_ledger(generate_network_world(config),root/"private-network-ledger.jsonl")
 require(report["network_accounting"]["ledger_sha256"]==net_sha and
         report["network_accounting"]["independent_recovery_verified"] is True,"network proof differs")
 manifest=_init_manifest(world,1,"notional-v1","continuous-v1",
                         background_role_allocation_policy="seeded-stratified-v1")
 journal,actions,decisions=replay_journal(root,world,report["product_proof"]["journal"])
 terminal=load(root/"participant-result.json")
 require(terminal["mode"]=="benchmark-rehearsal" and terminal["completed_rounds"]==180 and
         terminal["liquidated"] is False and terminal["ranking_eligible"] is False and
         terminal["status"]=="independent-market-replay-verified","terminal scope differs")
 verify_client_trace(trace,expected_trace_sha,decisions,terminal)
 proof=audit_market_snapshot(root,world,manifest,report)
 research=proof["research_report"]
 require(proof["provenance"]==report["product_proof"]["market"] and
         research["marked_curve_diagnostic"]==report["research_metrics"] and
         research["terminal_execution"]==report["research_terminal_liquidation"] and
         research["marked_curve_error"]==report.get("research_evaluation_error"),
         "independent retained market proof differs")
 fills=0;accepted=0
 with closing(_HybridReadStore(root/"market.sqlite3")) as store:
  for row in store.iter_timeline(RUN_ID,include_trades=True):
   if row["participant_id"]==ENTRANT and row["event_type"]in ("submit_order","cancel_order"):
    a=actions.pop(row["action_id"],None)
    require(a is not None,"unexpected durable entrant action")
    _match_action(row,a);accepted+=int(row["accepted"] is True)
   if row["tick"]>120:
    fills+=sum(t["buyer_id"]==ENTRANT or t["seller_id"]==ENTRANT for t in row["trades"])
 require(not actions and accepted==report["entrant_accepted"],"missing/mismatched decision actions")
 mark=research["marked_curve_diagnostic"];liq=research["terminal_execution"]
 require(terminal["valuation"]["cash_minor"]==liq["settled_cash_minor_actual"] and
         (mark is None or terminal["valuation"]["equity_minor"]==mark["final_equity_minor"]),
         "participant terminal mark/settled cash differs")
 actual_inventory=[{"instrument_id":p["instrument_id"],"quantity":p["held_quantity"],
    "mark_source":p["mark_source"],"mark_tick":p["mark_tick"],"price_ticks":p["mark_price_ticks"],
    "value_minor":p["marked_value_minor"]} for p in liq["positions"]]
 require(canonical(actual_inventory)==canonical(terminal["valuation"]["positions"]),
         "participant actual inventory/marks differ from independently recovered values")
 samples=report["resource_samples"]
 resources={"database_bytes":report["database_bytes"],"wall_seconds":report["wall_seconds"],
            "window_p95_ms":report["window_p95_ms"],"window_p99_ms":report["window_p99_ms"],
            "sampled_peak_rss_bytes":max(v.get("sampled_peak_rss_bytes",0) or 0 for v in samples.values()),
            "sampled_peak_workspace_bytes":max(v.get("sampled_peak_workspace_bytes",0) or 0 for v in samples.values()),
            "resource_sample_count":sum(v.get("resource_samples",0) for v in samples.values())}
 require(all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in resources.values()),
         "invalid sampled resource diagnostics")
 require(artifact_commitment(root)==frozen and file_digest(trace)==expected_trace_sha,
         "artifact changed during independent replay")
 return {"schema":SCHEMA,"scope":"single actual known-seed HTTP rehearsal diagnostic; no comparator",
         "mode":"benchmark-rehearsal","registration_phase":spec["registration_phase"],
         "product_version":spec["product_version"],"edition_sha256":expected_spec_sha,"artifact_commitment_sha256":digest(frozen),
         "solver_artifact_sha256":spec["solver_artifact_sha256"],"client_trace_sha256":expected_trace_sha,
         "journal":journal,"market_proof":proof["provenance"],"decision_count":180,
         "actual_actions":report["entrant_actions"],"accepted_actions":accepted,"actual_entrant_fills":fills,
         "explicit_hold_count":sum(not x["actions"] for x in decisions),"terminal_ack_verified":True,
         "marked_curve":mark,"actual_terminal_inventory":actual_inventory,"actual_liquidated":False,
         "resource_diagnostics":resources,"terminal_execution":{k:v for k,v in liq.items() if k!="positions"},
         "ranking_eligible":False,"score_eligible":False,"engineering_order":None}

def public_envelope(receipt:dict[str,Any])->dict[str,Any]:
 """Operator public projection of already verified result; no private config/trace."""
 require(receipt["schema"]==SCHEMA and receipt["ranking_eligible"] is False and
         receipt["score_eligible"] is False and receipt["mode"]=="benchmark-rehearsal",
         "receipt not quarantined")
 return {"schema":PUBLIC_SCHEMA,"edition_sha256":receipt["edition_sha256"],
         "receipt_root_sha256":digest(receipt),"public_board":{
          "label":"ACTUAL PRODUCT REHEARSAL — UNRANKED, NOT COMPARABLE", "manifest_sha256":receipt["edition_sha256"],
          "ranking_eligible":False,"score_eligible":False,"formal_admission":"blocked",
          "engineering_order":None,"expected_arms":1,"verified_arms":1,"arms":[receipt],
          "dimensions":{},"composite":None,"reason":"no matched precommitted competitive cohort"}}
