"""Precommitted two-day optional momentum-anchor research, six fresh seeds.
Exact baseline/sizing candidates retain defaults; anchor-only/both optional.
No entrant actions: isolate background role direction, own balances and actual last trades.
"""
import sys, json, hashlib, time, shutil, copy, traceback, concurrent.futures, importlib.util
from pathlib import Path
from dataclasses import asdict
from contextlib import closing
from collections import Counter
from marketworld.scenarios.paced_http_full_runtime import _init_manifest,_specs,initialize_v10,open_hybrid_manager,RunManager,_HybridReadStore,execute_continuous_history,build_roster,ENTRANT,ROLE,HISTORY,RUN_ID,OFFSET,PublicSentiment,source_attestation
from marketworld.scenarios import background_market as original
from marketworld.scenarios.paced_http_full_plan import Plan
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_world import generate_network_world
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.product_research import digest
import candidate_background_market as anchor
spec_import=importlib.util.spec_from_file_location('frozen_role_sizing','/tmp/mw-role-sizing/candidate_background_market.py')
sizing=importlib.util.module_from_spec(spec_import);sys.modules[spec_import.name]=sizing;spec_import.loader.exec_module(sizing)
SEEDS=(2203,2309,2411,2503,2609,2711)
PROFILES=('old','sizing-only','anchor-only','both')
TICKS=48
PACKAGE=Path('/tmp/pr56-audit/runtime/packages')
FIXTURE=PACKAGE/'marketworld/scenarios/fixtures/exam_stimulus_known_demo.json'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def anon(pid):return hashlib.sha256(pid.encode()).hexdigest()[:12]
def sign(x):return (x>0)-(x<0) if x is not None else None
def main_seed(seed,root):
 start=time.monotonic();out=root/str(seed);out.mkdir()
 cfg=WorldConfig(seed,'normal',firms=20,background_traders=100,windows_per_day=24)
 world=generate_network_world(cfg);template=Plan('v2-scripted',FIXTURE)
 manifest=_init_manifest(world,liquidity_profile='notional-v1',history_mode=HISTORY,background_role_allocation_policy=ROLE)
 roster=build_roster(_specs(world,HISTORY),cfg.background_traders,cfg.seed,liquidity_profile='notional-v1',listed_shares={f.symbol:f.shares for f in world.firms},background_role_allocation_policy=ROLE)
 industry={f.symbol:f.industry for f in world.firms};roles={r.participant_id:r.role for r in roster}
 role_counts=Counter(roles.values()); sentiment=PublicSentiment(24)
 prefix=out/'prefix.sqlite3'; init=initialize_v10(prefix,manifest,engine='v14-lab',codec='zstd-19');tokens=init['participant_tokens']
 def auth(m):return m.authenticate(RUN_ID,tokens[ENTRANT]),{r.participant_id:m.authenticate(RUN_ID,tokens[r.participant_id]) for r in roster}
 def balances(run):
  ret={}
  for r in roster:
   a=run.account(r.participant_id);v=ret.setdefault(r.role,Counter())
   assert a.available_cash_minor>=0 and a.available_position(r.symbol)>=0
   v['cash']+=a.cash_minor;v['available_cash']+=a.available_cash_minor;v['stock']+=a.positions.get(r.symbol,0);v['zero_stock']+=int(a.positions.get(r.symbol,0)==0);v['zero_available_stock']+=int(a.available_position(r.symbol)==0)
  return ret
 def surface(run):
  ret={}
  for sym in sorted(industry):
   q=run.snapshot(sym)
   ret[sym]={'bid':q.best_bid,'ask':q.best_ask,'last':q.last_price_ticks,'last_tick':q.last_trade_tick,'genesis_open':q.open_price_ticks,'volume':q.cumulative_volume,'turnover':q.cumulative_turnover_minor}
  return ret
 with open_hybrid_manager(prefix) as m:
  entrant,actors=auth(m)
  bars,history=execute_continuous_history(m,manifest,ENTRANT,world.history,roster,actors,maker_policy='inventory-v1',maker_quote_anchor_policy='reference-on-untraded-v1',willingness_policy='bounded-willingness-v1',group_traders=16,sentiment=sentiment,industries=industry,enable_public_sentiment=True,background_role_allocation_policy=ROLE,check_budget=lambda:None)
  run=m.get_run(RUN_ID);prefix_fp=stream_state_fingerprint(run);prefix_head=m._store.timeline_head_sequence(RUN_ID);prefix_bal=balances(run)
 raw_prefix=sha(prefix);results={}
 for profile in PROFILES:
  db=out/(profile+'.sqlite3');shutil.copy2(prefix,db);assert sha(db)==raw_prefix
  sent=copy.deepcopy(sentiment);audit={};momentum_records=[];anchors=[];tape=[];totals=[]
  module=original if profile=='old' else sizing if profile=='sizing-only' else anchor
  use_anchor=profile in ('anchor-only','both');use_sizing=profile in ('sizing-only','both')
  original_intents=module.background_intents; current_anchor=None
  # Research-only tap: exact function still computes decisions; no returned mutation.
  def observed(trader,spec,snapshot,mark,seed,window,**opts):
   intents=original_intents(trader,spec,snapshot,mark,seed,window,**opts)
   if trader.role=='momentum':
    a=current_anchor[trader.symbol]; shading=mark*opts.get('sentiment_bps',0)//80000
    old_signal=(snapshot.last_price_ticks or mark)-(snapshot.open_price_ticks or mark)+shading
    actual_signal=(snapshot.last_price_ticks-a.price_ticks+shading) if snapshot.last_trade_tick is not None and a.price_ticks is not None else None
    signal=actual_signal if use_anchor else old_signal
    assert len(intents)<=1
    if intents: assert sign(signal)==(1 if intents[0].side.value=='buy' else -1)
    momentum_records.append({'actor':anon(trader.participant_id),'symbol':trader.symbol,'tick':window,'last':snapshot.last_price_ticks,'last_trade_tick':snapshot.last_trade_tick,'genesis_open':snapshot.open_price_ticks,'reference':mark,'shading':shading,'prior':asdict(a),'old_signal':old_signal,'prior_signal':actual_signal,'chosen_signal':signal,'halted':snapshot.trading_halted,'base_side':intents[0].side.value if intents else None})
   return intents
  module.background_intents=observed
  try:
   with open_hybrid_manager(db) as m:
    entrant,actors=auth(m);run=m.get_run(RUN_ID);assert stream_state_fingerprint(run)==prefix_fp and m._store.timeline_head_sequence(RUN_ID)==prefix_head
    for w in range(1,TICKS+1):
     tick=OFFSET+w
     if (w-1)%24==0:
      current_anchor=anchor.capture_prior_traded_closes(m,RUN_ID,tick-1)
      anchors.append({'window':w,'boundary':tick-1,'mapping':{k:asdict(v) for k,v in current_anchor.items()},'sha256':digest({k:asdict(v) for k,v in current_anchor.items()})})
     m.advance_run(RUN_ID,tick)
     pub=template.public(world,w);signals=dict(sent.update(pub))
     opts={}
     if use_sizing:opts.update(role_sizing_policy='role-notional-sizing-v1',role_sizing_audit=audit)
     if use_anchor:opts.update(momentum_anchor_policy='prior-traded-close-v1',momentum_anchors=current_anchor,formal_tick_offset=OFFSET,windows_per_day=24)
     r=module.execute_background_window(m,RUN_ID,roster,actors,dict(pub.reference_ticks),cfg.seed,tick,group_traders=16,sentiments={s:signals[i] for s,i in industry.items()},maker_policy='inventory-v1',maker_quote_anchor_policy='reference-on-untraded-v1',willingness_policy='bounded-willingness-v1',**opts)
     totals.append(asdict(r));tape.append({'window':w,'tick':tick,'public_sha256':digest(asdict(pub)),'surface':surface(run),'background':asdict(r)})
    final_fp=stream_state_fingerprint(run);head=m._store.timeline_head_sequence(RUN_ID);final_tick=run.current_tick;final_bal=balances(run); final_cash=m.observation(entrant).account.cash_minor
  finally: module.background_intents=original_intents
  assert final_cash==100000000 and len(momentum_records)==role_counts['momentum']*TICKS
  # Rebuild trusted prior-close provenance solely from retained durable trades.
  checks={a['boundary']:a['mapping'] for a in anchors};last_trade={k:None for k in industry};checked=[];requests={};role_stats={k:Counter() for k in role_counts};before_tick=None; counts=Counter()
  def verify_boundary(t):
   if t in checks and t not in checked:
    for sym,a in checks[t].items():
     want=last_trade[sym]
     assert (a['price_ticks'],a['last_trade_tick'])==(want if want else (None,None))
    checked.append(t)
  dbsha=sha(db)
  with closing(_HybridReadStore(db)) as store:
   assert store.verify_hash_chain(RUN_ID)
   recovered=RunManager(store).get_run(RUN_ID)
   assert stream_state_fingerprint(recovered)==final_fp and recovered.current_tick==final_tick and balances(recovered)==final_bal
   for row in store.iter_timeline(RUN_ID,include_trades=True):
    tick=row['tick']
    # At first row after a boundary, all earlier events completed, including the final trade at boundary.
    for b in checks:
     if b<tick and b not in checked:verify_boundary(b)
    for tr in row['trades']:
     last_trade[tr['instrument_id']]=(tr['price_ticks'],tr['executed_at'])
     if tick>OFFSET:
      counts['market_trades']+=1;counts['market_volume']+=tr['quantity']
      for pid,side in ((tr['buyer_id'],'buy'),(tr['seller_id'],'sell')):
       if pid in roles:
        v=role_stats[roles[pid]];v['filled_qty_'+side]+=tr['quantity'];v['fill_count_'+side]+=1;v['filled_notional_'+side]+=tr['quantity']*tr['price_ticks']
    if tick>OFFSET and row['event_type'] in ('submit_order','cancel_order'):
     counts['actions']+=1
     if row['event_type']=='submit_order':
      role=roles[row['participant_id']];pp=row['payload'];v=role_stats[role];v['submitted_'+pp['side']]+=1;v['submitted_qty_'+pp['side']]+=pp['quantity'];v['rejected']+=int(not row['accepted']);v['accepted']+=int(row['accepted'])
      if role=='momentum':
       key=(anon(row['participant_id']),tick);assert key not in requests;requests[key]={'side':pp['side'],'quantity':pp['quantity'],'accepted':row['accepted']}
  assert sorted(checked)==sorted(checks) and sha(db)==dbsha
  for v in momentum_records:
   k=(v['actor'],v['tick']);rr=requests.pop(k,None);v['durable_request']=rr
   if rr:assert rr['side']==v['base_side']
   if v['chosen_signal'] is None or v['chosen_signal']==0:assert rr is None
  assert not requests
  result={'profile':profile,'source_sha':sha(Path(module.__file__)),'role_counts':role_counts,'prefix_balances':prefix_bal,'final_balances':final_bal,'final_cash':final_cash,'final_fp':final_fp,'head':head,'db_sha':dbsha,'replay':True,'anchors':anchors,'anchor_provenance_verified':checked,'momentum_records':momentum_records,'role_ledger_stats':role_stats,'sizing_audit':audit,'tape':tape,'counts':counts,'background_totals':{k:sum(t[k] for t in totals) for k in totals[0]}}
  (out/(profile+'.json')).write_text(json.dumps(result,sort_keys=True));results[profile]=result
 assert len({tuple(t['public_sha256'] for t in p['tape']) for p in results.values()})==1
 summary={'seed':seed,'history_public_sha':history['public_bars_sha256'],'prefix_fp':prefix_fp,'prefix_head':prefix_head,'prefix_sha':raw_prefix,'profiles':results,'elapsed_s':time.monotonic()-start}
 (out/'summary.json').write_text(json.dumps(summary,sort_keys=True));return {'seed':seed,'success':True,'elapsed_s':summary['elapsed_s']}
def wrapped(seed,root):
 try:return main_seed(seed,root)
 except BaseException as e:
  r={'seed':seed,'error':str(e),'traceback':traceback.format_exc()};(root/(str(seed)+'-failure.json')).write_text(json.dumps(r));return r
if __name__=='__main__':
 root=Path(sys.argv[1]);root.mkdir()
 commitment={'driver_sha256':sha(Path(__file__)),'original_sha256':sha(Path(original.__file__)),'sizing_sha256':sha(Path(sizing.__file__)),'anchor_sha256':sha(Path(anchor.__file__)),'source_attestation':source_attestation(),'seeds':SEEDS,'profiles':PROFILES,'ticks':TICKS,'scope':'direct research 48 formal ticks/2 complete days on actual common continuous history. All entrant cash hold. Identical V2 20/100 24-window public stimulus and maker policy. Prior close captured before each next day from actual latest trade; original/default and sizing exact unchanged.'}
 (root/'precommit.json').write_text(json.dumps(commitment,sort_keys=True));print(json.dumps(commitment),flush=True)
 with concurrent.futures.ProcessPoolExecutor(max_workers=2) as ex:
  futures={ex.submit(wrapped,s,root):s for s in SEEDS};status=[]
  for f in concurrent.futures.as_completed(futures):
   a=f.result();status.append(a);print(json.dumps(a),flush=True)
 (root/'status.json').write_text(json.dumps(sorted(status,key=lambda a:a['seed']),sort_keys=True))

