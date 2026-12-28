"""Research cohort registry and engineering leaderboard; no formal admission."""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from contextlib import closing
from typing import Any
from marketworld.evaluation.unified_research_scoring import (
 unified_artifact_commitment,verify_unified_edition,
)
from marketworld.scenarios.research_edition_contract import resolve_profile
from marketworld.scenarios.unified_research_profiles import profile_version_proof
from marketworld.scenarios.run_unified_research import run_unified_research
from marketworld.scenarios.economic_trial import RUN_ID
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.hybrid_recovery import _HybridReadStore

SCHEMA="marketworld-engineering-cohort-v1"
SOURCE="f516b1805401a6e2ae4f43676f887b4afdbdd415"
TREE="0819d4c9632668a7ccf92e43b638020e8c8db911"
REPO=Path(__file__).resolve().parents[3]
BUDGET={"world_wall_seconds":600,"decision_timeout_seconds":30,"rss_bytes":1024**3,
        "workspace_bytes":1024**3}
DIRECTIONS={"full_liquidation_return":"higher","marked_return":"higher",
            "maximum_drawdown":"lower","period_volatility":"lower",
            "downside_deviation":"lower","positive_period_ratio":"higher"}
TERMINAL={"settled_cash_minor_actual","counterfactual_partial_sales_cash_minor",
          "net_counterfactual_sales_minor","residual_marked_value_minor_not_cash",
          "fully_executable","full_liquidation_return","marked_inventory_executable_fraction"}

def canonical(x:Any)->bytes:
 return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def sha(x:Any)->str:return hashlib.sha256(canonical(x)).hexdigest()

def file_sha(p:Path)->str:
 if not p.is_file() or p.is_symlink():raise ValueError("regular evidence file required")
 with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def require(ok:bool,msg:str)->None:
 if not ok:raise ValueError(msg)

def read(p:Path)->Any:
 require(p.is_file() and not p.is_symlink(),"regular evidence file required")
 raw=p.read_bytes();value=json.loads(raw)
 require(raw==canonical(value)+b"\n","noncanonical data or duplicate keys")
 return value

def write(p:Path,v:Any)->None:
 with p.open("xb") as f:
  f.write(canonical(v)+b"\n")
  f.flush()
  import os
  os.fsync(f.fileno())

def valid_id(x:Any)->bool:
 return type(x)is str and re.fullmatch("[a-zA-Z0-9_-]{1,64}",x)is not None

def valid_sha(x:Any)->bool:
 return type(x)is str and re.fullmatch("[0-9a-f]{64}",x)is not None

def source_check()->None:
 def git(*a:str)->str:return subprocess.check_output(["git","-C",str(REPO),*a],text=True).strip()
 require(git("rev-parse","HEAD")==SOURCE and git("rev-parse","HEAD^{tree}")==TREE,
         "wrong source checkout")
 require(subprocess.run(["git","-C",str(REPO),"diff","--quiet","HEAD","--"]).returncode==0,
         "tracked source changed")

def manifest(composite:dict[str,int]|None=None)->dict[str,Any]:
 """Public-known fixtures only; no fresh/private seed generation."""
 baseline=file_sha(REPO/"examples/entrants/economic_baseline.py")
 return {"schema":SCHEMA,"source":SOURCE,"tree":TREE,"mode":"engineering-demo",
         "qualification":"not official model ranking","endpoint":"unified-process-jsonl-v1",
         "budget":BUDGET,"entrants":[{"id":i,"artifact_sha256":baseline,
                                     "argv":["--strategy",i,"--policy-seed","0"]}
                                    for i in ("cash","buy-hold")],
         "clusters":[{"id":"c01","seed":42},{"id":"c02","seed":43}],
         "scenes":[{"id":"normal-v2","profile":"canonical-normal-v2","scenario":"normal",
                    "severity":None}],
         "directions":DIRECTIONS,"composite":composite,
         "tie_policy":"competition rank, equal value ties; lexical ID only display",
         "rank_eligible":False,"score_eligible":False}

def check_manifest(m:Any,expected:str)->None:
 require(type(m)is dict and valid_sha(expected) and sha(m)==expected,"manifest commitment mismatch")
 require(m==manifest(m.get("composite")),"unsupported edition, scope, entry or budget")
 c=m["composite"]
 if c is not None:
  require(type(c)is dict and bool(c) and set(c)<={
   "full_liquidation_return","maximum_drawdown","period_volatility","downside_deviation"} and
   all(type(v)is int and v>0 for v in c.values()) and sum(c.values())==100,
   "invalid frozen Borda weight policy")

def arms(m:dict[str,Any])->list[dict[str,Any]]:
 return [{"id":f"{c['id']}-{s['id']}-{e['id']}","cluster":c["id"],"scene":s["id"],
          "entrant":e["id"],"plan":resolve_profile(s["profile"],seed=c["seed"],
           scenario=s["scenario"],severity=s["severity"]),"artifact":e["artifact_sha256"],
          "argv":e["argv"]} for c in m["clusters"] for s in m["scenes"] for e in m["entrants"]]

def init(root:Path)->str:
 source_check()
 root.mkdir(mode=0o700,exist_ok=False)
 m=manifest()
 write(root/"manifest.private.json",m)
 (root/"arms").mkdir(mode=0o700)
 return sha(m)

def load(root:Path,expected:str)->dict[str,Any]:
 source_check()
 m=read(root/"manifest.private.json")
 check_manifest(m,expected)
 return m

def execute_arm(root:Path,expected:str,arm_id:str)->None:
 """One attempt. No replacement/retry. Keep interruption and errors separate."""
 m=load(root,expected)
 a=next((a for a in arms(m) if a["id"]==arm_id),None)
 require(a is not None,"unknown arm")
 dest=root/"arms"/arm_id
 dest.mkdir(mode=0o700,exist_ok=False)
 launch={"manifest_sha256":expected,"arm":arm_id,"artifact_sha256":a["artifact"],
         "plan_sha256":a["plan"].commitment,"endpoint":m["endpoint"],"budget":BUDGET,
         "flags":["-I","-S","-B"],"argv":a["argv"]}
 write(dest/"launch.json",launch)
 try:
  baseline=REPO/"examples/entrants/economic_baseline.py"
  require(file_sha(baseline)==a["artifact"],"entrant artifact changed")
  run_unified_research(a["plan"],dest/"world",[sys.executable,"-I","-S","-B",str(baseline),*a["argv"]])
  frozen=unified_artifact_commitment(dest/"world",a["plan"].profile)
  write(dest/"seal.json",frozen)
  result=verify_arm(root,expected,a,allow_uncommitted=True)
  write(dest/"receipt.json",result)
 except Exception:
  write(dest/"failure.json",{"status":"failed","arm":arm_id})
  raise

def verify_arm(root:Path,expected:str,a:dict[str,Any],*,allow_uncommitted:bool=False)->dict[str,Any]:
 dest=root/"arms"/a["id"]
 launch=read(dest/"launch.json")
 require(launch=={"manifest_sha256":expected,"arm":a["id"],"artifact_sha256":a["artifact"],
         "plan_sha256":a["plan"].commitment,"endpoint":"unified-process-jsonl-v1","budget":BUDGET,
         "flags":["-I","-S","-B"],"argv":a["argv"]},"launch identity differs")
 require(not (dest/"failure.json").exists(),"failed arm cannot score")
 frozen=read(dest/"seal.json")
 world=dest/"world"
 proof=verify_unified_edition(world,a["plan"],frozen,version_proof=profile_version_proof(a["plan"]))
 require(proof["ranking_eligible"] is False and proof["score_eligible"] is False and
         proof["provenance"]["ledger_and_tape_replayed"] is True,"research proof not verified")
 report=json.loads((world/"research-report.json").read_bytes())
 require(report["observed_resource_budget"]=={"wall_seconds":600,"rss_bytes":1024**3,
          "workspace_bytes":1024**3} and report["decision_windows"]==180 and
          report["recovery_verified"] is True,"incomplete or mismatched budget")
 require(report.get("timing",{}).get("mode")=="fast-forward","unexpected endpoint timing")
 mark=proof["research_report"]["marked_curve_diagnostic"]
 require(mark is None or mark["period_count"]==180,"decision-close period count differs")
 terminal=proof["research_report"]["terminal_execution"]
 require((terminal["full_liquidation_return"] is not None)==terminal["fully_executable"],
         "liquidation null mismatch")
 metrics={k:None if mark is None else mark["total_return" if k=="marked_return" else k]
          for k in DIRECTIONS if k!="full_liquidation_return"}
 metrics["full_liquidation_return"]=terminal["full_liquidation_return"]
 require(all(v is None or type(v) in (float,int) and math.isfinite(v) for v in metrics.values()),
         "invalid finite metrics")
 fills=0
 with closing(_HybridReadStore(world/"market.sqlite3")) as store:
  for row in store.iter_timeline(RUN_ID,include_trades=True):
   if row["tick"]>120:
    fills+=sum(t["buyer_id"]==ENTRANT or t["seller_id"]==ENTRANT for t in row["trades"])
 require(unified_artifact_commitment(world,a["plan"].profile)==frozen,"artifact changed")
 stats={"actions":report["entrant_actions"],"accepted":report["entrant_accepted"],"actual_fills":fills}
 require(all(type(v)is int and v>=0 for v in stats.values()) and stats["accepted"]<=stats["actions"],
         "invalid counts")
 result={"arm":a["id"],"cluster":a["cluster"],"scene":a["scene"],"entrant":a["entrant"],
         "status":"verified-engineering","ranking_eligible":False,"score_eligible":False,
         "proof_sha256":sha(proof),"seal_sha256":sha(frozen),
         "exogenous_sha256":sha({k:v for k,v in frozen.items() if k in (
            "market-manifest.json","public-traded-history.json","private-network-ledger.jsonl",
            "private-research-schedule.json","private-research-joint.json")}),
         "metrics":metrics,"marked_curve_available":mark is not None,
         "terminal":{k:terminal[k] for k in sorted(TERMINAL)},
         "behavior":stats,"timing":{"wall_seconds":report["wall_seconds"],
           "window_p95_ms":report["window_p95_ms"],"decision_budget_enforced_for_formal_rank":False},
         "formal_admission_errors":["research quarantine","no formal timing/receipt qualification",
                                    "no blind cohort/security qualification"]}
 if not allow_uncommitted:require(read(dest/"receipt.json")==result,"receipt differs from independent proof")
 return result

def rank_values(values:dict[str,float],direction:str)->dict[str,int]:
 ordered=sorted(values.values(),reverse=direction=="higher")
 return {name:ordered.index(v)+1 for name,v in values.items()}

def summarize(m:dict[str,Any],verified:list[dict[str,Any]],missing:list[dict[str,Any]])->dict[str,Any]:
 all_a=arms(m);ids={a["id"] for a in all_a}
 require(len(verified)+len(missing)==len(ids) and {x["arm"] for x in verified+missing}==ids,
         "missing or duplicate arm status")
 entrants=[e["id"] for e in m["entrants"]]
 blocks=[]
 for c in m["clusters"]:
  for s in m["scenes"]:
   b=[x for x in verified if x["cluster"]==c["id"] and x["scene"]==s["id"]]
   matched=len(b)==len(entrants) and len({x["exogenous_sha256"] for x in b})==1
   blocks.append({"cluster":c["id"],"scene":s["id"],"matched":matched})
 complete=all(b["matched"] for b in blocks)
 dimensions={}
 for key,direction in DIRECTIONS.items():
  means={};coverage={}
  for e in entrants:
   xs=[x["metrics"][key] for x in verified if x["entrant"]==e and
       any(b["matched"] and b["cluster"]==x["cluster"] and b["scene"]==x["scene"] for b in blocks)
       and x["metrics"][key] is not None]
   coverage[e]={"available":len(xs),"required":len(blocks),"mean":sum(xs)/len(xs) if
                len(xs)==len(blocks) else None,"range": [min(xs),max(xs)] if xs else None}
   if complete and len(xs)==len(blocks):means[e]=sum(xs)/len(xs)
  dimensions[key]={"direction":direction,"coverage":coverage,
                   "engineering_order":rank_values(means,direction) if len(means)==len(entrants) else None}
 composite=None
 if m["composite"] and all(dimensions[k]["engineering_order"] is not None for k in m["composite"]):
  scores={e:sum(w*(len(entrants)-dimensions[k]["engineering_order"][e]) for k,w in m["composite"].items())
          for e in entrants}
  composite={"policy":"weighted Borda points, cohort-relative, no missing dimensions",
             "weights":m["composite"],"points":scores,"engineering_order":rank_values(scores,"higher")}
 return {"schema":SCHEMA,"label":"PUBLIC KNOWN-SEED ENGINEERING DEMO — NO OFFICIAL RANK",
         "manifest_sha256":sha(m),"ranking_eligible":False,"score_eligible":False,
         "formal_admission":"blocked","expected_arms":len(ids),"verified_arms":len(verified),
         "independent_seed_clusters":len(m["clusters"]),"uncertainty":"descriptive range only; no p-values",
         "matched_blocks":blocks,"dimensions":dimensions,"composite":composite,
         "arms":verified,"unavailable_arms":missing}

def query(root:Path,expected:str)->dict[str,Any]:
 m=load(root,expected);verified=[];missing=[]
 for a in arms(m):
  dest=root/"arms"/a["id"]
  if not (dest/"receipt.json").exists():
   missing.append({"arm":a["id"],"status":"failed" if (dest/"failure.json").exists() else
                   "incomplete" if dest.exists() else "not-started"})
   continue
  try:verified.append(verify_arm(root,expected,a))
  except (ValueError,OSError,KeyError,TypeError):
   missing.append({"arm":a["id"],"status":"invalid-evidence"})
 return summarize(m,verified,missing)

def main()->None:
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument("action",choices=("init","run-arm","query"))
 p.add_argument("root",type=Path)
 p.add_argument("--commitment");p.add_argument("--arm")
 a=p.parse_args()
 try:
  if a.action=="init":print(init(a.root))
  elif a.action=="run-arm":execute_arm(a.root,a.commitment,a.arm);print("verified engineering arm")
  else:print(json.dumps(query(a.root,a.commitment),indent=2,allow_nan=False))
 except Exception:
  print("cohort operation rejected; no official score",file=sys.stderr);raise SystemExit(1) from None

if __name__=="__main__":main()
