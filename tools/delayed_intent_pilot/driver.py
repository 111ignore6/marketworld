"""Separate partial V14 actual-market timing feasibility driver. Never scores."""
import argparse,hashlib,json,queue,sys,threading,time
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from marketworld.market.models import Side
from marketworld.participants.service import OpenOrderNotFoundError,RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.background_market import build_roster,execute_background_window
from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.economic_trial import ENTRANT,RUN_ID,_canonical,_init_manifest,_public_receipt,_specs
from marketworld.scenarios.economic_world import PublicSentiment,WorldConfig,generate_world
from marketworld.scenarios.pacing import WindowPacer
from marketworld.scenarios.process_decider import ProcessDecider
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager,seal_hybrid_hot
from marketworld.storage.v10_init import initialize_v10
S=10**9; PROTOCOL="marketworld-delayed-intent-feasibility-v1"
BUDGET=12*S; APPLY=18*S; GUARD=2*S; MARGIN=200_000_000

def digest(v): return hashlib.sha256(_canonical(v)).hexdigest()

class Gate:
 def __init__(self,r,published,apply,end):
  self.r=r;self.published=published;self.deadline=published+BUDGET;self.apply_time=apply;self.accepted=None;self.applied=False
  if self.deadline+MARGIN>apply or apply+GUARD>end: raise ValueError("full budget cannot fit")
 def submit(self,r,received):
  if self.accepted is not None:
   if _canonical(r)==_canonical(self.accepted):return "already_received"
   raise ValueError("altered retry")
  if received<self.published or received>=self.deadline:raise ValueError("late response")
  identifying=("protocol","round","origin","ticket","apply_window")
  if set(r)!=set(identifying)|{"actions"} or any(r[k]!=self.r[k] for k in identifying):raise ValueError("wrong origin or fixed apply")
  if not isinstance(r["actions"],list) or len(r["actions"])>16:raise ValueError("bad batch")
  own={o["order_id"]:o["generation"] for o in self.r["snapshot"]["own_orders"]}
  for a in r["actions"]:
   if a["kind"]=="limit":
    if set(a)!={"kind","order_id","instrument","side","price_ticks","quantity"} or a["side"] not in ("buy","sell") or any(type(a[k]) is not int or not 0<a[k]<=2**31-1 for k in ("price_ticks","quantity")):raise ValueError("bad explicit limit")
   elif a["kind"]=="cancel":
    if set(a)!={"kind","order_id","generation"} or type(a["generation"]) is not int or own.get(a["order_id"])!=a["generation"]:raise ValueError("cancel not origin generation")
   else:raise ValueError("unknown action")
  self.accepted=r;return "received"
 def apply(self,w,now):
  if self.applied:raise ValueError("duplicate apply")
  if w!=self.r["apply_window"] or not self.apply_time<=now<=self.apply_time+50_000_000:raise ValueError("outside fixed apply slot")
  if self.accepted is None:raise ValueError("missing intent not hold")
  self.applied=True;return self.accepted["actions"]

def asdict_clock():
 c=time.get_clock_info("perf_counter")
 return {"implementation":c.implementation,"resolution":c.resolution,"monotonic":c.monotonic,"adjustable":c.adjustable}

def main():
 p=argparse.ArgumentParser();p.add_argument("output",type=Path);p.add_argument("--late",action="store_true");p.add_argument("--invalid",action="store_true");args=p.parse_args()
 root=args.output.resolve();root.mkdir();agent=root/"agent";agent.mkdir();db=root/"partial.sqlite3"
 cfg=WorldConfig(42,"normal",firms=20,background_traders=100,windows_per_day=24)
 world=generate_world(cfg);manifest=_init_manifest(world,liquidity_profile="notional-v1")
 init=initialize_v10(db,manifest,engine="v14-lab",codec="zstd-19")
 roster=build_roster(_specs(world),cfg.background_traders,cfg.seed,liquidity_profile="notional-v1",listed_shares={f.symbol:f.shares for f in world.firms})
 sentiment=PublicSentiment(24);industries={f.symbol:f.industry for f in world.firms}
 N=4 if args.late or args.invalid else 12;trace=[];proof=[];own={};used=set();prior=[];worker=None;gate=None;failure=None
 start=time.perf_counter_ns()
 def log(kind,**kwargs):trace.append({"seconds":round((time.perf_counter_ns()-start)/S,5),"kind":kind,**kwargs})
 cmd=[sys.executable,str(Path(__file__).with_name("entrant.py"))]+(["--late"] if args.late else ["--invalid"] if args.invalid else [])
 with ProcessDecider(cmd,agent,12.0,env=_agent_environment(agent,{})) as decide:
  with open_hybrid_manager(db) as manager:
   tokens=init["participant_tokens"];actors={t.participant_id:manager.authenticate(RUN_ID,tokens[t.participant_id]) for t in roster};entrant=manager.authenticate(RUN_ID,tokens[ENTRANT])
   pacer=WindowPacer(5,N,clock_ns=time.perf_counter_ns);start=pacer.anchor_ns
   try:
    for w in range(1,N+1):
     pacer.begin(w);manager.advance_run(RUN_ID,w);public=world.trading[w-1];sent=dict(sentiment.update(public))
     b=execute_background_window(manager,RUN_ID,roster,actors,dict(public.reference_ticks),cfg.seed,w,
        group_traders=16,sentiments={s:sent[i] for s,i in industries.items()},maker_policy="inventory-v1")
     obs=manager.observation(entrant)
     log("actual_post_background",window=w,revision=obs.market_revision,background=asdict(b),
         pending=worker is not None and worker.is_alive(),cohort_sha256=digest([asdict(q) for q in obs.instruments]))
     if (w-1)%4==0:
      n=(w-1)//4+1; orders=[]
      for oid,gen in own.items():
       try: o=manager.own_order(entrant,"entrant:"+oid)
       except OpenOrderNotFoundError:continue
       orders.append({"order_id":oid,"generation":gen,"remaining_quantity":o.remaining_quantity})
      snapshot={"observation":asdict(obs),"world":asdict(public),"own_orders":orders,"previous_receipts":prior,"min_prices":{s.instrument_id:s.min_price_ticks for s in _specs(world)}}
      origin={"market_window":w,"tick":w,"market_revision":obs.market_revision,"snapshot_sha256":digest(snapshot)}
      req={"protocol":PROTOCOL,"round":n,"origin":origin,"ticket":digest(origin),"apply_window":4*n,"snapshot":snapshot}
      published=time.perf_counter_ns(); apply=pacer.anchor_ns+(n-1)*20*S+APPLY
      gate=Gate(req,published,apply,pacer.anchor_ns+n*20*S);results=queue.Queue(maxsize=1)
      def exchange(r=req,g=gate,q=results):
       try:
        raw=decide.decide_with_timeout(r,max(.001,(g.deadline-time.perf_counter_ns())/S))
        received=time.perf_counter_ns();q.put((json.loads(raw),received,None))
       except Exception as e:q.put((None,time.perf_counter_ns(),type(e).__name__))
      worker=threading.Thread(target=exchange,daemon=True)
      log("origin_frozen",round=n,origin=origin,deadline_elapsed=(gate.deadline-start)/S,apply_elapsed=(apply-start)/S,live_http=False)
      worker.start()
     if w%4==0:
      payload,received,error=results.get_nowait()
      if error:raise RuntimeError("entrant response failed: "+error)
      ack=gate.submit(payload,received)
      log("transport_receipt_not_execution",status=ack,round=gate.r["round"],received_elapsed=(received-start)/S,intent_sha256=digest(payload))
      assert gate.submit(payload,received)=="already_received"
      while time.perf_counter_ns()<gate.apply_time:time.sleep(max(0,(gate.apply_time-time.perf_counter_ns())/S))
      now=time.perf_counter_ns();actions=gate.apply(w,now);apply_revision=manager.observation(entrant).market_revision
      log("fixed_application",round=gate.r["round"],window=w,origin_revision=gate.r["origin"]["market_revision"],apply_revision=apply_revision,lag_ms=(now-gate.apply_time)/1e6)
      prior=[]
      for s,a in enumerate(actions):
       aid=f"delayed:{gate.r['round']}:{s}";oid=a["order_id"];stored="entrant:"+oid
       if a["kind"]=="limit":
        if oid in used:raise ValueError("order reuse")
        used.add(oid)
        rr=manager.submit_order(entrant,aid,stored,a["instrument"],Side(a["side"]),a["price_ticks"],a["quantity"],expected_revision=manager.observation(entrant).market_revision)
        if rr.accepted:own[oid]=1
        item={"status":"actual_limit","intent":a,"receipt":_public_receipt(rr)}
       else:
        try:manager.own_order(entrant,stored);live=True
        except OpenOrderNotFoundError:live=False
        if not live or own.get(oid)!=a["generation"]:
         item={"status":"stale_or_closed_cancel_noop","intent":a}
        else:
         rr=manager.cancel_order(entrant,aid,stored,expected_revision=manager.observation(entrant).market_revision)
         item={"status":"actual_cancel","intent":a,"receipt":_public_receipt(rr)}
       prior.append(item);log("execution_ack",**item)
      proof.append({"round":gate.r["round"],"origin":gate.r["origin"],"apply_window":w,"apply_revision":apply_revision,"intent_sha256":digest(payload),"receipts":prior})
      worker.join(.1)
     ev=pacer.window_evidence(w);pacer.complete(w);log("completed",window=w,evidence=ev)
    pacer.finish()
   except Exception as e:
    failure={"error":type(e).__name__,"message":str(e)};log("failure_unscored",**failure)
   finally:
    if worker is not None and worker.is_alive():worker.join(.2)
    head=manager._store.timeline_head_sequence(RUN_ID);final=manager.get_run(RUN_ID)
    fp=stream_state_fingerprint(final);tick=final.current_tick;revision=final.market_revision
 seal=seal_hybrid_hot(db,RUN_ID,through_sequence=head,codec="zstd-19")
 before=hashlib.sha256(db.read_bytes()).hexdigest()
 with closing(_HybridReadStore(db)) as store:
  recovered=RunManager(store).get_run(RUN_ID)
  assert stream_state_fingerprint(recovered)==fp and recovered.current_tick==tick and recovered.market_revision==revision
  actor=[];background=0;limits=[]
  for row in store.iter_timeline(RUN_ID,include_trades=True):
   if row["event_type"] not in ("submit_order","cancel_order"):continue
   if row["participant_id"]==ENTRANT:
    actor.append(row["tick"])
    if row["event_type"]=="submit_order":
     payload=row["payload"];limits.append((row["tick"],payload["price_ticks"],payload["quantity"]))
   else:background+=1
 assert hashlib.sha256(db.read_bytes()).hexdigest()==before
 assert all(t%4==0 for t in actor)
 evidence={"source_parent":"f516b1805401a6e2ae4f43676f887b4afdbdd415","clock":asdict_clock(),"platform":__import__("platform").system(),"head":__import__("subprocess").check_output(["git","rev-parse","HEAD"],text=True).strip(),"clock_source":"perf_counter_ns","research_only":True,"actual_partial_market":True,
   "full_trial_completed":False,"official_report_exists":False,"trace":trace,"intents":proof,"failure":failure,
   "actor_ticks":actor,"durable_limit_payloads":limits,"durable_background_actions":background,
   "recovered_read_only":True,"fingerprint":fp,"db_sha256":before,"db_bytes":db.stat().st_size,"tick":tick,"revision":revision,"schedule":pacer.snapshot()}
 (root/"evidence.json").write_bytes(_canonical(evidence))
 if args.late:
  assert failure and "DecisionTimeout" in failure["message"] and not actor
 elif args.invalid:
  assert failure and "wrong origin" in failure["message"] and not actor
 else:
  assert failure is None and len(proof)==3 and actor==[4,4,8]
  assert all(next(x for x in trace if x["kind"]=="actual_post_background" and x["window"]==w)["pending"] for w in [2,3])
  assert any(x.get("status")=="stale_or_closed_cancel_noop" for x in trace)
  assert proof[2]["receipts"]==[]
  assert [(4,r["intent"]["price_ticks"],r["intent"]["quantity"]) for r in proof[0]["receipts"] if r["status"]=="actual_limit"]==limits
 print(json.dumps({k:v for k,v in evidence.items() if k not in ("trace","intents")},indent=2))
if __name__=="__main__":main()

