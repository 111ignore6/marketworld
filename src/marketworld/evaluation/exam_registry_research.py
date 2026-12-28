"""Independent frozen exam registry and read-only public engineering boards.

Competition candidate registration is not formal admission. No existing engine,
simulator, or official scoring paths are changed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, HTTPException
from marketworld.evaluation.cohort_research import (
 canonical,sha,read,write,require,valid_id,valid_sha,query,load,arms,file_sha,
)

VERSION="marketworld-exam-registry-research-v1"
KINDS={"competition-candidate","engineering-demo"}

def exact(x:Any,keys:set[str])->dict[str,Any]:
 require(type(x)is dict and set(x)==keys,"unexpected manifest fields")
 return x

def check_edition(e:Any)->None:
 exact(e,{"schema","edition_id","mode","source_sha256","world_model","endpoint",
          "budget","metric_policy_sha256","scenarios","seed_clusters","entrants",
          "interaction_policy","qualification_sha256"})
 require(e["schema"]==VERSION and valid_id(e["edition_id"]) and e["mode"] in KINDS,
         "invalid edition identity")
 for k in ("source_sha256","metric_policy_sha256","qualification_sha256"):require(valid_sha(e[k]),"invalid commitment")
 require(valid_id(e["world_model"]) and valid_id(e["endpoint"]),"invalid versioned engine/endpoint")
 b=exact(e["budget"],{"decision_ms","wall_ms","rss_bytes","workspace_bytes","decisions"})
 require(all(type(v)is int and v>0 for v in b.values()),"invalid equal budget")
 require(e["interaction_policy"]=="frozen-no-manual-intervention","interactive not a competition edition")
 for key,fields,commitment_fields in (
   ("scenarios",{"id","world_config_sha256","scenario_script_sha256"},{"world_config_sha256","scenario_script_sha256"}),
   ("seed_clusters",{"id","seed_commitment"},{"seed_commitment"}),
   ("entrants",{"id","artifact_sha256","invocation_sha256"},{"artifact_sha256","invocation_sha256"})):
  xs=e[key];require(type(xs)is list and bool(xs) and len(xs)<=256,"invalid cohort list")
  ids=[]
  for x in xs:
   exact(x,fields);require(valid_id(x["id"]),"invalid cohort ID")
   require(all(valid_sha(x[k]) for k in commitment_fields),"invalid cohort commitment")
   ids.append(x["id"])
  require(len(set(ids))==len(ids),"duplicate cohort identity")
 require(len({x["seed_commitment"] for x in e["seed_clusters"]})==len(e["seed_clusters"]),
         "duplicate seed commitment")
 require(len(e["seed_clusters"])*len(e["scenarios"])*len(e["entrants"])<=4096,"cohort too large")

def register(root:Path,e:dict[str,Any],approved_sha256:str)->dict[str,Any]:
 check_edition(e)
 require(sha(e)==approved_sha256,"unapproved edition bytes")
 root.mkdir(mode=0o700,exist_ok=False)
 write(root/"edition.private.json",e)
 public={"schema":VERSION,"edition_id":e["edition_id"],"edition_sha256":approved_sha256,
         "mode":e["mode"],"status":"registered-unqualified","formal_ranking_eligible":False,
         "scenario_count":len(e["scenarios"]),"seed_cluster_count":len(e["seed_clusters"]),
         "entrant_count":len(e["entrants"])}
 write(root/"registry.public.json",public)
 return public

def formal_gate(e:dict[str,Any],*,interactive:bool,terminal:bool,
                late_protocol:bool,receipt_complete:bool)->dict[str,Any]:
 """Explicit fail closed: the required qualified production adapter does not exist here."""
 check_edition(e)
 errors=[]
 if interactive:errors.append("manual intervention: unranked simulation")
 if not terminal:errors.append("terminal proof missing")
 if late_protocol:errors.append("late/invalid protocol")
 if not receipt_complete:errors.append("independent receipt incomplete")
 errors.extend(["formal production admission adapter unavailable",
                "no independently qualified transport/cohort identity proof"])
 return {"ranking_eligible":False,"score_eligible":False,"reasons":errors}

def seal_demo(root:Path,manifest_sha:str,out:Path)->dict[str,Any]:
 """Operator-only query replays actual worlds; publish only safe result+root digest."""
 m=load(root,manifest_sha)
 before=[]
 for a in arms(m):
  p=root/"arms"/a["id"]/"receipt.json"
  before.append({"arm":a["id"],"receipt_sha256":file_sha(p) if p.exists() else None})
 board=query(root,manifest_sha)
 after=[]
 for a in arms(m):
  p=root/"arms"/a["id"]/"receipt.json"
  after.append({"arm":a["id"],"receipt_sha256":file_sha(p) if p.exists() else None})
 require(before==after,"receipt changed during independent query")
 payload={"schema":VERSION,"edition_sha256":manifest_sha,"receipt_root_sha256":sha(before),
          "public_board":board}
 write(out,payload)
 return {"publication_sha256":sha(payload),"receipt_root_sha256":sha(before),
         "verified_arms":board["verified_arms"],"ranking_eligible":False}

def open_public_board(path:Path,expected_sha:str)->dict[str,Any]:
 p=read(path)
 exact(p,{"schema","edition_sha256","receipt_root_sha256","public_board"})
 require(p["schema"]==VERSION and valid_sha(p["edition_sha256"]) and
         valid_sha(p["receipt_root_sha256"]) and sha(p)==expected_sha,"public snapshot commitment differs")
 b=p["public_board"]
 require(b["ranking_eligible"] is False and b["score_eligible"] is False and
         b["manifest_sha256"]==p["edition_sha256"] and b["formal_admission"]=="blocked",
         "public snapshot not quarantined")
 return p

def router(publications:Mapping[str,tuple[Path,str]])->APIRouter:
 """Read-only opt-in API: operator-configured immutable public files only."""
 api=APIRouter(prefix="/v1/research")
 registered=dict(publications)
 require(all(valid_id(k) and valid_sha(v[1]) for k,v in registered.items()),"invalid publication registry")
 @api.get("/leaderboards")
 def list_boards()->dict[str,Any]:
  return {"schema":VERSION,"boards":sorted(registered),"official_ranking":False}
 @api.get("/leaderboards/{edition_id}")
 def board(edition_id:str)->dict[str,Any]:
  if edition_id not in registered:raise HTTPException(404,"unknown public board")
  try:return open_public_board(*registered[edition_id])
  except (ValueError,OSError,KeyError,TypeError):raise HTTPException(409,"public evidence commitment differs") from None
 return api

def main()->None:
 p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="action",required=True)
 s=sub.add_parser("seal-demo");s.add_argument("root",type=Path);s.add_argument("--manifest-sha",required=True);s.add_argument("--out",type=Path,required=True)
 q=sub.add_parser("show");q.add_argument("publication",type=Path);q.add_argument("--sha",required=True)
 a=p.parse_args()
 try:
  result=seal_demo(a.root,a.manifest_sha,a.out) if a.action=="seal-demo" else open_public_board(a.publication,a.sha)
  print(json.dumps(result,indent=2,allow_nan=False))
 except Exception:
  print("registry operation rejected; no official rank",file=__import__("sys").stderr)
  raise SystemExit(1) from None

if __name__=="__main__":main()
