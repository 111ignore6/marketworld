"""Fail-closed sanitized research evidence checks; never an official scorer."""
import argparse,json,math,platform,struct
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument("path",type=Path);p.add_argument("arm");p.add_argument("source");p.add_argument("--native",action="store_true");a=p.parse_args()
r=json.loads(a.path.read_text(encoding="utf-8"))
assert r["head"]==a.source and r["source_parent"]=="f516b1805401a6e2ae4f43676f887b4afdbdd415"
assert r["research_only"] and r["actual_partial_market"] and not r["full_trial_completed"] and not r["official_report_exists"] and r["recovered_read_only"]
assert r["clock_source"]=="perf_counter_ns" and r["clock"]["monotonic"] and not r["clock"]["adjustable"]
assert math.isfinite(r["clock"]["resolution"]) and 0<r["clock"]["resolution"]<=.001
if a.native:
 assert platform.system()==r["platform"]=="Windows" and platform.machine().lower() in ("amd64","x86_64") and struct.calcsize("P")==8
 assert "QueryPerformanceCounter" in r["clock"]["implementation"],r["clock"]
trace=r["trace"]
bg={x["window"]:x for x in trace if x["kind"]=="actual_post_background"}
origins=[x for x in trace if x["kind"]=="origin_frozen"]
assert all(not x["live_http"] for x in origins)
assert bg[2]["pending"] and bg[3]["pending"]
assert r["durable_background_actions"]>0 and r["db_bytes"]>0
if a.arm=="success":
 assert r["failure"] is None and r["schedule"]["completed_windows"]==12 and r["schedule"]["schedule_finished"]
 assert 60<=r["schedule"]["observed_formal_seconds"]<=60.05
 assert r["actor_ticks"]==[4,4,8] and len(r["intents"])==3
 assert r["intents"][2]["receipts"]==[]
 applies=[x for x in trace if x["kind"]=="fixed_application"]
 receipts=[x for x in trace if x["kind"]=="transport_receipt_not_execution"]
 assert [x["window"] for x in applies]==[4,8,12]
 for i,(o,t,app) in enumerate(zip(origins,receipts,applies)):
  assert t["received_elapsed"]<o["deadline_elapsed"]
  assert 0<=app["lag_ms"]<=50 and app["origin_revision"]<app["apply_revision"]
  assert app["seconds"]>=18+20*i
 assert receipts[0]["received_elapsed"]>10 and receipts[1]["received_elapsed"]<22
 assert any(x.get("status")=="stale_or_closed_cancel_noop" for x in trace)
else:
 assert not r["actor_ticks"] and not r["intents"] and r["failure"]
 assert ("DecisionTimeout" if a.arm=="late" else "wrong origin") in r["failure"]["message"]
print("validated",a.arm,r["clock"],r["durable_background_actions"],r["db_bytes"])

