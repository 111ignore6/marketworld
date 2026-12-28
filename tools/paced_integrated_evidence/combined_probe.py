"""Actual durable overflow + passive fill and live HTTP transport; no full-market claim."""
from __future__ import annotations

import ast
from dataclasses import asdict
import json
from pathlib import Path
import platform
import sys
import time
from typing import Any, cast
import urllib.error
import urllib.parse
import urllib.request

from marketworld.evaluation.intraday_research_scoring import _match_action
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.scenarios import paced_http_full_runtime
from marketworld.scenarios.economic_trial import RUN_ID
from marketworld.scenarios.paced_http_full_plan import Plan, LADDER_SHAPE, ROLE_SIZING, MOMENTUM_ANCHOR
from marketworld.scenarios.paced_http_product import ProductPacedSessionBridge
from marketworld.scenarios.product_research import canonical, digest, require
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.sqlite import SQLiteStore

root=Path(sys.argv[1]).resolve(); root.mkdir()
source=Path(paced_http_full_runtime.__file__).read_text(encoding="utf-8")
parsed=ast.parse(source)
page_block=next(node for node in ast.walk(parsed) if isinstance(node,ast.If) and isinstance(node.test,ast.Name) and node.test.id=="private_fill_paging_v1")
report_loop=next(node for node in ast.walk(parsed) if isinstance(node,ast.For) and isinstance(node.target,ast.Name) and node.target.id=="raw_row")
store=SQLiteStore(":memory:");manager=RunManager(store)
manager.create_run(ExperimentConfig(RUN_ID,1,(InstrumentSpec("F01","F01",initial_price_ticks=100),),130,fee_bps=5))
entrant=manager.authenticate(RUN_ID,manager.register_participant(RUN_ID,ENTRANT,100000,{}))
maker=manager.authenticate(RUN_ID,manager.register_participant(RUN_ID,"background-seller",100000,{"F01":5000}))
manager.start_run(RUN_ID);manager.advance_run(RUN_ID,121)
first=manager.submit_order(entrant,"paced-http-full:1:0","entrant:buy-passive","F01",Side.BUY,99,2)
assert first.accepted and not first.trades
manager.advance_run(RUN_ID,122)
passive=manager.submit_order(maker,"passive-sell","bg:passive","F01",Side.SELL,99,2)
assert passive.accepted and len(passive.trades)==1
manager.advance_run(RUN_ID,125)
start=store.timeline_head_sequence(RUN_ID)+1
for i in range(2100):
 r=manager.submit_order(maker,f"rest{i}",f"rest{i}","F01",Side.SELL,101,1);assert r.accepted and not r.trades
for i in range(300):
 r=manager.submit_order(maker,f"ask{i}",f"ask{i}","F01",Side.SELL,100,1);assert r.accepted and not r.trades
cross=manager.submit_order(entrant,"paced-http-full:2:0","entrant:buy300","F01",Side.BUY,100,300)
assert cross.accepted and len(cross.trades)==300
obs=manager.observation(entrant);initial=asdict(obs);page=manager.fills(entrant,start,0,limit=256)
assert not page.fills and page.has_more
bridge=ProductPacedSessionBridge(root,"economic-world-v1","a"*64,private_fill_paging_v1=True,terminal_receipt_v2=True)
with bridge._lock:bridge._round=2
request={"execution_updates":{"fills":[],"has_more":page.has_more,"next_sequence":page.next_sequence,"next_trade_index":page.next_trade_index}}
scope=dict(private_fill_paging_v1=True,page=page,request=request,obs=obs,require=require,manager=manager,entrant=entrant,fill_seq=page.next_sequence,fill_index=page.next_trade_index,bridge=bridge,n=3,asdict=asdict)
exec(compile(ast.Module(body=[page_block],type_ignores=[]),"runtime-fill-paging","exec"),scope)
snap=request["execution_updates"]["snapshot"];assert snap["page_count"]==3 and scope["fill_seq"]==snap["committed_head"]+1
with bridge._lock:
 bridge._round=3;bridge._revision=obs.market_revision;bridge._protocol="marketworld-economic-window-v1";bridge._pending=canonical(request);bridge._deadline=time.monotonic()+90;bridge.clock_anchor_ns=time.perf_counter_ns()
def call(base,token,path,method="GET",body=None,auth=True):
 hdr={"Content-Type":"application/json"}
 if auth:hdr["Authorization"]="Bearer "+token
 data=json.dumps(body).encode() if body is not None else b"" if method=="POST" else None
 try:
  with urllib.request.urlopen(urllib.request.Request(base+path,method=method,data=data,headers=hdr),timeout=5) as r:
   raw=r.read();return r.status,json.loads(raw) if raw else None
 except urllib.error.HTTPError as e:
  raw=e.read();return e.code,json.loads(raw) if raw else None
def wait_served(b,n):
 limit=time.monotonic()+2
 while time.monotonic()<limit:
  if b._fill_served>=n:return
  time.sleep(.01)
 raise AssertionError("served page callback not observed")
with bridge:
 assert bridge.url is not None
 def req(path,method="GET",body=None,auth=True):return call(bridge.url,bridge.token,path,method,body,auth)
 code,contract=req("/contract");assert code==200 and contract["terminal_receipt_protocol"]=="terminal-receipt-v2" and contract["private_fill_paging_protocol"]=="same-window-private-fill-v1"
 assert contract["transport_commitment"]==digest(contract["transport_identity"])
 decision={"protocol":bridge._protocol,"round":3,"observed_revision":obs.market_revision,"actions":[]}
 params=dict(snapshot_id=snap["snapshot_id"],round=3,observed_revision=obs.market_revision,sequence=request["execution_updates"]["next_sequence"],trade_index=request["execution_updates"]["next_trade_index"])
 def pg(**updates):return req("/private-fills?"+urllib.parse.urlencode({**params,**updates}))
 assert req("/decision","POST",decision)[0]==409
 assert pg()[0]==409 # first window never served
 assert req("/window",auth=False)[0]==401
 code,w=req("/window");assert code==200 and w["execution_updates"]["fills"]==[]
 wait_served(bridge,1)
 assert req("/window")== (200,w)
 assert req("/private-fills?"+urllib.parse.urlencode(params),auth=False)[0]==401
 assert pg(snapshot_id="foreign")[0]==409 and pg(round=4)[0]==409 and pg(round=2)[0]==409
 assert pg(observed_revision=obs.market_revision+1)[0]==409 and pg(sequence=-1)[0]==409
 prior=bridge._fill_pages[1]
 assert pg(sequence=prior["next_sequence"],trade_index=prior["next_trade_index"])[0]==409
 code,second=pg();assert code==200 and len(second["fills"])==256
 wait_served(bridge,2);assert pg()==(200,second)
 assert req("/decision","POST",decision)[0]==409
 code,third=pg(sequence=second["next_sequence"],trade_index=second["next_trade_index"]);assert code==200 and len(third["fills"])==44 and not third["has_more"]
 wait_served(bridge,3)
 fills=second["fills"]+third["fills"];assert len({f["trade_id"] for f in fills})==300
 assert all(f["order_id"]=="buy300" for f in fills)
 assert req("/decision","POST",decision)==(202,{"status":"received"})
 assert req("/decision","POST",decision)==(202,{"status":"already_received"})
 assert pg()[0]==409
 coverage=bridge.fill_coverage_trace[0]
 assert coverage["first_page_served"] and coverage["continuation_pages_served"]==2 and coverage["final_cursor"]==[scope["fill_seq"],scope["fill_index"]]
 # Synthetic terminal transport state, backed only by actually observed own account/cursor.
 with bridge._lock:
  bridge._completed_rounds=180;bridge._terminal_ack_required=True;bridge._terminal_deadline=time.monotonic()+90
  bridge.terminal_view={**bridge.terminal_transport_fields(),"completed_rounds":180,
   "actual_account":initial["account"],"final_unseen_fills":[],"final_fill_cursor":[scope["fill_seq"],scope["fill_index"]]}
 expected=digest({"version":"terminal-receipt-v2","plan_commitment":bridge.plan_commitment,"terminal":bridge.terminal_view})
 ackpath="/terminal-ack?completed_rounds=180&terminal_sha256="
 assert req(ackpath+expected,"POST")[0]==409 and req("/terminal",auth=False)[0]==401
 code,terminal=req("/terminal");assert code==200 and terminal["terminal_receipt_sha256"]==expected
 limit=time.monotonic()+2
 while bridge.terminal_served_sha256!=expected and time.monotonic()<limit:time.sleep(.01)
 assert bridge.terminal_served_sha256==expected
 assert terminal["latest_accepted_fill_snapshot"]["final_cursor"]==terminal["final_fill_cursor"]
 assert req(ackpath+"b"*64,"POST")[0]==409 and req("/terminal-ack?completed_rounds=180","POST")[0]==409
 assert req(ackpath+expected,"POST")[0]==200
 limit=time.monotonic()+2
 while not bridge._terminal_acknowledged and time.monotonic()<limit:time.sleep(.01)
 assert bridge._terminal_acknowledged and req(ackpath+expected,"POST")[0]==200
 assert req("/window")[1]["terminal"]=="completed"
 assert asdict(manager.observation(entrant))==initial
# Exact report loop on actual tape (1 passive fill + 300 initiated).
def expected_action(oid,q,price,tick):
 return [{"kind":"submit","order_id":oid,"instrument_id":"F01","side":"buy","price_ticks":price,"quantity":q},{"tick":tick}]
counts=dict(store=store,RUN_ID=RUN_ID,ENTRANT=ENTRANT,OFFSET=120,cast=cast,Any=Any,_match_action=_match_action,expected_actions={"paced-http-full:1:0":expected_action("buy-passive",2,99,121),"paced-http-full:2:0":expected_action("buy300",300,100,125)},actor=[],trades=0,participant_party_fills=0,background=0)
exec(compile(ast.Module(body=[report_loop],type_ignores=[]),"runtime-loop","exec"),counts)
assert counts["trades"]==300 and counts["participant_party_fills"]==301 and not counts["expected_actions"]
assert store.verify_hash_chain(RUN_ID)
# Single-page empty snapshot still needs actual observation serve; old no opt-in unchanged.
single=ProductPacedSessionBridge(root,"economic-world-v1","a"*64,private_fill_paging_v1=True)
page0={"fills":[],"has_more":False,"next_sequence":scope["fill_seq"],"next_trade_index":scope["fill_index"]}
identity=single.freeze_fill_pages(1,obs.market_revision,snap["committed_head"],[page0])
with single._lock:
 single._round=1;single._revision=obs.market_revision;single._protocol="marketworld-economic-window-v1";single._pending=canonical({"execution_updates":{**page0,"snapshot":identity}});single._deadline=time.monotonic()+90;single.clock_anchor_ns=time.perf_counter_ns()
with single:
 assert single.url is not None
 def req2(path,method="GET",body=None):return call(single.url,single.token,path,method,body)
 decision={"protocol":single._protocol,"round":1,"observed_revision":obs.market_revision,"actions":[]}
 assert req2("/decision","POST",decision)[0]==409
 assert req2("/window")[0]==200;wait_served(single,1)
 assert req2("/decision","POST",decision)[0]==202
legacy=ProductPacedSessionBridge(root,"economic-world-v1","a"*64)
assert legacy.terminal_transport_fields()=={}
with legacy._lock:
 legacy._completed_rounds=180;legacy._terminal_ack_required=True;legacy._terminal_deadline=time.monotonic()+90
with legacy:
 assert legacy.url is not None
 code,contract=call(legacy.url,legacy.token,"/contract");assert code==200 and "transport_commitment" not in contract
 assert call(legacy.url,legacy.token,"/terminal-ack?completed_rounds=180","POST")[0]==200
assert store.verify_hash_chain(RUN_ID);store.close()
fixture=Path(paced_http_full_runtime.__file__).parent/"fixtures/exam_stimulus_known_demo.json"
assert Plan("v1",fixture).commitment==paced_http_full_runtime.KNOWN_PLANS["v1"]
assert Plan("v2-scripted",fixture).commitment==paced_http_full_runtime.KNOWN_PLANS["v2-scripted"]
assert Plan("v2-scripted",fixture,market_shape=LADDER_SHAPE).commitment==paced_http_full_runtime.KNOWN_LADDER_PLAN
assert Plan("v2-scripted",fixture,role_sizing=ROLE_SIZING).commitment==paced_http_full_runtime.KNOWN_SIZING_PLAN
assert Plan("v2-scripted",fixture,momentum_anchor=MOMENTUM_ANCHOR).commitment==paced_http_full_runtime.KNOWN_MOMENTUM_PLAN
assert Plan("v2-scripted",fixture,role_sizing=ROLE_SIZING,momentum_anchor=MOMENTUM_ANCHOR).commitment==paced_http_full_runtime.KNOWN_SIZING_MOMENTUM_PLAN
result={"platform":platform.platform(),"scope":"actual 301 durable trades with scoped live HTTP synthetic pending/terminal states; no complete market or real 2s deadline qualification","actual_unrelated_rows":2100,"page_sizes":[0,256,44],"initiated_fills":counts["trades"],"party_fills":counts["participant_party_fills"],"all_pages_served":True,"one_page_noGET_rejected":True,"premature_decision_and_receipt_rejected":True,"foreign_stale_skipped_cursor_rejected":True,"exact_retry_idempotent":True,"receipt_digest_binds_cursor":True,"legacy_ack_and_six_plan_identities_preserved":True,"actual_account_unchanged_by_transport":True,"durable_chain_verified":True}
(root/"safe-result.json").write_text(json.dumps(result,indent=2,sort_keys=True)+"\n");print(json.dumps(result),flush=True)
