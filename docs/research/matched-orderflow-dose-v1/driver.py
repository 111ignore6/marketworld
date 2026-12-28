"""Research-only partial matched order-flow test; untouched guarded package runtime.
Frozen design: six deterministic seeds, one known anchor, 20/100, V2 normal 24/day,
shared actual historical/first-tick DB prefix, hold/half first FIFO/whole top aggregate.
All outcomes reported, no formal rank or full product claim.
"""
import sys, json, hashlib, time, shutil, copy, traceback, concurrent.futures
from pathlib import Path
from dataclasses import asdict
from contextlib import closing
from marketworld.scenarios.paced_http_full_runtime import _init_manifest,_specs,initialize_v10,open_hybrid_manager,RunManager,_HybridReadStore,execute_continuous_history,execute_background_window,build_roster,ENTRANT,ROLE,HISTORY,RUN_ID,OFFSET,PublicSentiment,source_attestation
from marketworld.scenarios.paced_http_full_plan import Plan
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_world import generate_network_world
from marketworld.market.models import Side
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.product_research import canonical, digest
SEEDS=(314159265,17,41,73,101,137)
PACKAGE=Path('/tmp/pr56-audit/runtime/packages')
FIXTURE=PACKAGE/'marketworld/scenarios/fixtures/exam_stimulus_known_demo.json'
ARMS=('hold','moderate','aggregate')
TICKS=13
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def depth(run,s,side): 
 d=run._market.top_price_depth(s,side)
 return asdict(d) if d else None
def snap(run,s):
 q=asdict(run.snapshot(s)); q['aggregate_bid']=depth(run,s,Side.BUY);q['aggregate_ask']=depth(run,s,Side.SELL);return q
def main_seed(seed,root):
 start=time.monotonic()
 out=root/str(seed);out.mkdir()
 cfg=WorldConfig(seed,'normal',firms=20,background_traders=100,windows_per_day=24)
 world=generate_network_world(cfg)
 template=Plan('v2-scripted',FIXTURE) # same fixed public stimulus timing only; own research seed, no private branch over 13 ticks
 manifest=_init_manifest(world,liquidity_profile='notional-v1',history_mode=HISTORY,background_role_allocation_policy=ROLE)
 roster=build_roster(_specs(world,HISTORY),cfg.background_traders,cfg.seed,liquidity_profile='notional-v1',listed_shares={f.symbol:f.shares for f in world.firms},background_role_allocation_policy=ROLE)
 industry={f.symbol:f.industry for f in world.firms}
 sentiment=PublicSentiment(24)
 prefix=out/'prefix.sqlite3'; init=initialize_v10(prefix,manifest,engine='v14-lab',codec='zstd-19'); tokens=init['participant_tokens']
 def auth(m): return m.authenticate(RUN_ID,tokens[ENTRANT]),{r.participant_id:m.authenticate(RUN_ID,tokens[r.participant_id]) for r in roster}
 def bg(m,actors,w,sent):
  tick=OFFSET+w;m.advance_run(RUN_ID,tick)
  pub=template.public(world,w);signals=dict(sent.update(pub))
  r=execute_background_window(m,RUN_ID,roster,actors,dict(pub.reference_ticks),cfg.seed,tick,group_traders=16,sentiments={s:signals[i] for s,i in industry.items()},maker_policy='inventory-v1',maker_quote_anchor_policy='reference-on-untraded-v1',willingness_policy='bounded-willingness-v1')
  return {'bg':asdict(r),'public_sha256':digest(asdict(pub))}
 with open_hybrid_manager(prefix) as m:
  entrant,actors=auth(m)
  bars,history=execute_continuous_history(m,manifest,ENTRANT,world.history,roster,actors,maker_policy='inventory-v1',maker_quote_anchor_policy='reference-on-untraded-v1',willingness_policy='bounded-willingness-v1',group_traders=16,sentiment=sentiment,industries=industry,enable_public_sentiment=True,background_role_allocation_policy=ROLE,check_budget=lambda:None)
  first=bg(m,actors,1,sentiment)
  run=m.get_run(RUN_ID)
  cash=m.observation(entrant).account.available_cash_minor
  eligible=[]
  for sym in sorted(industry):
   q=snap(run,sym);top=q['aggregate_ask']
   if top and q['best_bid'] and not q['trading_halted']:
    assert tuple(q['best_ask'])==(top['price_ticks'],top['first_fifo_quantity'])
    n=top['aggregate_quantity']*top['price_ticks']
    if 0<n+n*cfg.fee_bps//10000<=cash//2: eligible.append((n,sym,q))
  if not eligible: raise RuntimeError('frozen eligibility found no quote')
  _,sym,q=max(eligible,key=lambda x:(x[0],-int(x[1][1:])))
  pref_fp=stream_state_fingerprint(run);pref_head=m._store.timeline_head_sequence(RUN_ID)
  before_total=sum(run.snapshot(s).cumulative_volume for s in industry)
 raw_prefix=sha(prefix)
 results={}
 for arm in ARMS:
  db=out/(arm+'.sqlite3');shutil.copy2(prefix,db); assert sha(db)==raw_prefix
  sent=copy.deepcopy(sentiment)
  with open_hybrid_manager(db) as m:
   entrant,actors=auth(m);run=m.get_run(RUN_ID)
   assert stream_state_fingerprint(run)==pref_fp and m._store.timeline_head_sequence(RUN_ID)==pref_head and snap(run,sym)==q
   qty=0 if arm=='hold' else max(1,q['aggregate_ask']['first_fifo_quantity']//2) if arm=='moderate' else q['aggregate_ask']['aggregate_quantity']
   receipt=None; actual_qty=0;notional=0
   if qty:
    rr=m.submit_order(entrant,'impact:'+arm,'entrant:impact-'+arm,sym,Side.BUY,q['aggregate_ask']['price_ticks'],qty)
    receipt=asdict(rr);actual_qty=sum(tr.quantity for tr in rr.trades);notional=sum(tr.quantity*tr.price_ticks for tr in rr.trades)
   after=m.observation(entrant).account
   fee=cash-after.cash_minor-notional
   rows=[{'offset':0,'snapshot':snap(run,sym),'total_volume':sum(run.snapshot(s).cumulative_volume for s in industry),'public_sha256':first['public_sha256']}]
   for w in range(2,TICKS+1):
    row=bg(m,actors,w,sent)
    if w-1 in (1,4,12): rows.append({'offset':w-1,'snapshot':snap(run,sym),'total_volume':sum(run.snapshot(s).cumulative_volume for s in industry),'public_sha256':row['public_sha256']})
   final_fp=stream_state_fingerprint(run);head=m._store.timeline_head_sequence(RUN_ID);final_tick=run.current_tick
   final=asdict(m.observation(entrant).account)
  with closing(_HybridReadStore(db)) as store:
   assert store.verify_hash_chain(RUN_ID)
   recovered=RunManager(store).get_run(RUN_ID)
   assert stream_state_fingerprint(recovered)==final_fp and recovered.current_tick==final_tick
   assert asdict(recovered.snapshot(sym))==snap(run,sym) or recovered.snapshot(sym)==run.snapshot(sym)
   counts={'actions':0,'fills':0,'entrant_actions':0,'entrant_fill_volume':0}
   for r in store.iter_timeline(RUN_ID,include_trades=True):
    if r['event_type'] not in ('submit_order','cancel_order') or r.get('tick',0)<=120:continue
    counts['actions']+=1
    if r['participant_id']==ENTRANT:counts['entrant_actions']+=1
    # only aggregate fill rows if explicit list exposed; counts verified below via actual market-volume/position
    trades=r.get('trades',[])
    counts['fills']+=len(trades) if isinstance(trades,list) else 0
   # Verify actual terminal account via fresh recovered run state plus actual cash/position observation.
   assert recovered.account(ENTRANT).cash_minor==final['cash_minor']
  entry={'quantity':qty,'actual_qty':actual_qty,'notional':notional,'fee':fee,'cash_after':after.cash_minor,'final_cash':final['cash_minor'],'final_fp':final_fp,'head':head,'tick':final_tick,'replay':True,'rows':rows,'counts':counts,'db_bytes':db.stat().st_size,'receipt_accepted':receipt['accepted'] if receipt else None,'receipt_prices_quantities':[(tr['price_ticks'],tr['quantity']) for tr in receipt['trades']] if receipt else []}
  assert rows[0]['snapshot']['cumulative_volume']-q['cumulative_volume']==actual_qty
  if rows[0]['total_volume']>before_total: assert rows[0]['total_volume']-before_total==actual_qty
  results[arm]=entry
  (out/(arm+'.json')).write_text(json.dumps(entry,sort_keys=True))
 assert len({tuple(r['public_sha256'] for r in v['rows']) for v in results.values()})==1
 summary={'seed':seed,'known_anchor':seed==314159265,'symbol':sym,'prefix_fp':pref_fp,'prefix_head':pref_head,'prefix_sha':raw_prefix,'history_public_sha':history['public_bars_sha256'],'before':q,'before_total_volume':before_total,'arms':results,'elapsed_s':time.monotonic()-start}
 (out/'summary.json').write_text(json.dumps(summary,sort_keys=True)); return summary
def wrapped(seed,root):
 try:return main_seed(seed,root)
 except BaseException as e:
  err={'seed':seed,'error':str(e),'traceback':traceback.format_exc()};(root/(str(seed)+'-failure.json')).write_text(json.dumps(err));return err
if __name__=='__main__':
 root=Path(sys.argv[1]);root.mkdir()
 commitment={'driver_sha256':sha(Path(__file__)),'source_attestation':source_attestation(),'seeds':SEEDS,'arms':ARMS,'ticks':TICKS,'scope':'separate direct engine research driver, V2 normal, same early public scripted events, exact package module settings; no HTTP/Windows/full market certification'}
 (root/'precommit.json').write_text(json.dumps(commitment,sort_keys=True));print(json.dumps(commitment),flush=True)
 with concurrent.futures.ProcessPoolExecutor(max_workers=2) as ex:
  futures={ex.submit(wrapped,s,root):s for s in SEEDS}; results=[]
  for f in concurrent.futures.as_completed(futures):
   r=f.result();results.append(r);print(json.dumps({'seed':r['seed'],'status':'failure' if 'error' in r else 'success','error':r.get('error'),'elapsed':r.get('elapsed_s')}),flush=True)
 (root/'results.json').write_text(json.dumps(sorted(results,key=lambda x:x['seed']),sort_keys=True))

