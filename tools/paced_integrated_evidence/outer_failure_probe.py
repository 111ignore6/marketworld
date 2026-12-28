"""Injected server-facing send failures and stale races against actual optional ASGI endpoints."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import platform
import sys
import time
from urllib.parse import urlencode
from fastapi.testclient import TestClient
from starlette.requests import Request
from marketworld.scenarios.paced_response_completion import ConfirmFinalResponse, after_successful_response

from marketworld.scenarios.paced_http_product import ProductPacedSessionBridge
from marketworld.scenarios.product_research import canonical, digest

root=Path(sys.argv[1]).resolve();root.mkdir()
decision={"protocol":"marketworld-economic-window-v1","round":1,"observed_revision":1,"actions":[]}

def pending(name, pages):
 d=root/name;d.mkdir()
 b=ProductPacedSessionBridge(d,"economic-world-v1","a"*64,private_fill_paging_v1=True,terminal_receipt_v2=True)
 snap=b.freeze_fill_pages(1,1,12,pages)
 with b._lock:
  b._round=1;b._revision=1;b._protocol=decision["protocol"];b._pending=canonical({"execution_updates":{**pages[0],"snapshot":snap}})
  b._deadline=time.monotonic()+30;b.clock_anchor_ns=time.perf_counter_ns()
 return b,snap

async def injected(app, path, token, *, method="GET", fail_body=True, fail_start=False, on_start=None):
 raw_path,_,query=path.partition("?")
 scope={"type":"http","asgi":{"version":"3.0","spec_version":"2.4"},"http_version":"1.1","method":method,"scheme":"http","path":raw_path,"raw_path":raw_path.encode(),"query_string":query.encode(),"root_path":"","headers":[(b"authorization",("Bearer "+token).encode())],"client":("127.0.0.1",10000),"server":("local",80),"state":{}}
 started=False;body_sent=0;received=False
 async def receive():
  nonlocal received
  if not received:
   received=True;return {"type":"http.request","body":b"","more_body":False}
  await asyncio.Event().wait()
  raise AssertionError("unreachable")
 async def send(message):
  nonlocal started,body_sent
  if message["type"]=="http.response.start":
   started=True
   # Specifically place delay on the outer server-facing send, not internal stream.
   await asyncio.sleep(.12)
   if on_start:on_start()
   if fail_start:raise OSError("injected outer send header failure")
  elif message["type"]=="http.response.body":
   if fail_body:raise OSError("injected outer send body failure")
   body_sent+=len(message.get("body",b""))
 try:
  await app(scope,receive,send)
 except OSError as e:
  assert (fail_body or fail_start) and "injected outer send" in str(e)
 else:
  assert not fail_body and not fail_start
 assert started
 assert (body_sent==0) if (fail_body or fail_start) else (body_sent>0)
 return body_sent

page0={"fills":[{"trade_id":"fixture-own-fill"}],"has_more":False,"next_sequence":8,"next_trade_index":0}
b,s=pending("initial",[page0]);app=b._app()
assert asyncio.run(injected(app,"/window",b.token,fail_body=False,fail_start=True))==0 and b._fill_served==0
assert asyncio.run(injected(app,"/window",b.token))==0 and b._fill_served==0
auth={"Authorization":"Bearer "+b.token}
with TestClient(app) as c:
 assert c.post("/decision",headers=auth,json=decision).status_code==409
 assert c.get("/window",headers=auth).status_code==200 and b._fill_served==1
 assert c.post("/decision",headers=auth,json=decision).status_code==202
 assert c.post("/decision",headers=auth,json=decision).json()["status"]=="already_received"
 assert len(b.fill_coverage_trace)==1

a0={"fills":[],"has_more":True,"next_sequence":8,"next_trade_index":0}
a1={"fills":[{"trade_id":"continuation-own-fill"}],"has_more":False,"next_sequence":12,"next_trade_index":0}
b2,s2=pending("continuation",[a0,a1]);app2=b2._app();a2={"Authorization":"Bearer "+b2.token}
with TestClient(app2) as c:assert c.get("/window",headers=a2).status_code==200 and b2._fill_served==1
path="/private-fills?"+urlencode({"snapshot_id":s2["snapshot_id"],"round":1,"observed_revision":1,"sequence":8,"trade_index":0})
assert asyncio.run(injected(app2,path,b2.token))==0 and b2._fill_served==1
with TestClient(app2) as c:
 assert c.post("/decision",headers=a2,json=decision).status_code==409
 assert c.get(path,headers=a2).status_code==200 and b2._fill_served==2
 assert c.post("/decision",headers=a2,json=decision).status_code==202

# A successful delayed body must not mark stale/expired active identity.
b3,s3=pending("stale",[page0]);app3=b3._app()
def expire():
 with b3._lock:b3._deadline=time.monotonic()-1
assert asyncio.run(injected(app3,"/window",b3.token,fail_body=False,on_start=expire))>0
assert b3._fill_served==0
with TestClient(app3) as c:assert c.post("/decision",headers={"Authorization":"Bearer "+b3.token},json=decision).status_code==409

# A late response callback scoped to an old snapshot cannot credit a new one.
b_old,s_old=pending("replaced",[page0]);app_old=b_old._app()
def replace_identity():
 with b_old._lock:
  b_old._fill_snapshot={**s_old,"snapshot_id":"new-snapshot"}
assert asyncio.run(injected(app_old,"/window",b_old.token,fail_body=False,on_start=replace_identity))>0
assert b_old._fill_served==0

# Direct outer wrapper receives a disconnect before body dispatch; even successful
# send afterward cannot credit completion. Non-200 final response also never credits.
async def isolated_wrapper(disconnect, status):
 marks=[]
 async def inner(scope, receive, send):
  after_successful_response(Request(scope),lambda:marks.append(True))
  if disconnect:assert (await receive())["type"]=="http.disconnect"
  await send({"type":"http.response.start","status":status,"headers":[]})
  await send({"type":"http.response.body","body":b"fixture","more_body":False})
 async def receive():return {"type":"http.disconnect"}
 async def send(message):pass
 scope={"type":"http","state":{}}
 await ConfirmFinalResponse(inner)(scope,receive,send)
 assert not marks
asyncio.run(isolated_wrapper(True,200));asyncio.run(isolated_wrapper(False,500))

b4,s4=pending("terminal",[page0]);app4=b4._app();a4={"Authorization":"Bearer "+b4.token}
with b4._lock:
 b4._pending=None;b4._completed_rounds=180;b4._terminal_ack_required=True;b4._terminal_deadline=time.monotonic()+30
 b4.terminal_view={"completed_rounds":180,"actual_account":{"cash_minor":123},"final_fill_cursor":[8,0],"final_unseen_fills":[]}
sha=digest({"version":"terminal-receipt-v2","plan_commitment":b4.plan_commitment,"terminal":b4.terminal_view})
ack="/terminal-ack?completed_rounds=180&terminal_sha256="+sha
assert asyncio.run(injected(app4,"/terminal",b4.token))==0 and b4.terminal_served_sha256 is None
with TestClient(app4) as c:
 assert c.post(ack,headers=a4).status_code==409
 assert c.get("/terminal",headers=a4).json()["terminal_receipt_sha256"]==sha
assert b4.terminal_served_sha256==sha
assert asyncio.run(injected(app4,ack,b4.token,method="POST"))==0 and not b4._terminal_acknowledged
with TestClient(app4) as c:
 assert c.post(ack,headers=a4).status_code==200 and b4._terminal_acknowledged
 assert c.post(ack,headers=a4).status_code==200
res={"platform":platform.platform(),"scope":"injected server-facing ASGI failure, synthetic pending/completed states and successful retry; not actual 2s/full market/network receipt","first_failed_send_not_credited":True,"header_failure_not_credited":True,"disconnect_and_non200_not_credited":True,"replaced_identity_not_credited":True,"continuation_failed_send_not_credited":True,"terminal_failed_send_not_credited":True,"ack_failed_send_not_confirmed":True,"successful_retry":True,"stale_successful_send_not_credited":True,"accepted_decision_retry_no_duplicate_coverage":True}
(root/"safe-result.json").write_text(json.dumps(res,indent=2,sort_keys=True)+"\n");print(json.dumps(res),flush=True)
