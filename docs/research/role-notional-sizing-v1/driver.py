"""Optional role-notional sizing sensitivity, six new deterministic seeds. Same historical prefix and original maker/side/price; adaptive formal activation only. No calibration or default change."""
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
SEEDS=(1601,1709,1801,1901,2003,2111)
PACKAGE=Path('/tmp/pr56-audit/runtime/packages')
FIXTURE=PACKAGE/'marketworld/scenarios/fixtures/exam_stimulus_known_demo.json'
ARMS=('hold','full')
PROFILES=('baseline','adaptive')
from collections import Counter
import candidate_background_market as candidate
TICKS=13
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def depth(run,s,side): 
 d=run._market.top_price_depth(s,side)
 return asdict(d) if d else None
def snap(run,s):
 q=asdict(run.snapshot(s)); q['aggregate_bid']=depth(run,s,Side.BUY);q['aggregate_ask']=depth(run,s,Side.SELL)
 book=run._market._exchange._book_for(s)
 sides={Side.BUY:Counter(),Side.SELL:Counter()}
 for o,remaining,_ in book.state_view().iter_resting():
  sides[o.side][o.price_ticks]+=remaining
 q['bid_levels']=sorted(sides[Side.BUY].items(),reverse=True);q['ask_levels']=sorted(sides[Side.SELL].items())
 return q

def main_seed(seed,root):
 start=time.monotonic()
 out=root/str(seed);out.mkdir()
 cfg=WorldConfig(seed,'normal',firms=20,background_traders=100,windows_per_day=24)
 world=generate_network_world(cfg);template=Plan('v2-scripted',FIXTURE)
 manifest=_init_manifest(world,liquidity_profile='notional-v1',history_mode=HISTORY,background_role_allocation_policy=ROLE)
 roster=build_roster(_specs(world,HISTORY),cfg.background_traders,cfg.seed,liquidity_profile='notional-v1',listed_shares={f.symbol:f.shares for f in world.firms},background_role_allocation_policy=ROLE)
 industry={f.symbol:f.industry for f in world.firms}
 maker_ids={r.participant_id for r in roster if r.role=='maker'}
 role_by_id={r.participant_id:r.role for r in roster}
 nonmakers=[r for r in roster if r.role!='maker']
 def balances(run):
  accounts=[(r,run.account(r.participant_id)) for r in nonmakers]
  return {'count':len(accounts),'total_stock':sum(a.positions.get(r.symbol,0) for r,a in accounts),'stock_zero':sum(a.positions.get(r.symbol,0)==0 for r,a in accounts),'stock_available_zero':sum(a.available_position(r.symbol)==0 for r,a in accounts),'cash_total':sum(a.cash_minor for r,a in accounts),'cash_available_total':sum(a.available_cash_minor for r,a in accounts),'min_cash':min(a.cash_minor for r,a in accounts),'min_available_cash':min(a.available_cash_minor for r,a in accounts)}
 sentiment=PublicSentiment(24)
 prefix=out/'prefix.sqlite3'; init=initialize_v10(prefix,manifest,engine='v14-lab',codec='zstd-19'); tokens=init['participant_tokens']
 def auth(m): return m.authenticate(RUN_ID,tokens[ENTRANT]),{r.participant_id:m.authenticate(RUN_ID,tokens[r.participant_id]) for r in roster}
 def bg(m,actors,w,sent,profile,audit):
  tick=OFFSET+w;m.advance_run(RUN_ID,tick)
  pub=template.public(world,w);signals=dict(sent.update(pub))
  fn=candidate.execute_background_window if profile=='adaptive' else execute_background_window
  opts={'role_sizing_policy':'role-notional-sizing-v1','role_sizing_audit':audit} if profile=='adaptive' else {}
  r=fn(m,RUN_ID,roster,actors,dict(pub.reference_ticks),cfg.seed,tick,group_traders=16,sentiments={s:signals[i] for s,i in industry.items()},maker_policy='inventory-v1',maker_quote_anchor_policy='reference-on-untraded-v1',willingness_policy='bounded-willingness-v1',**opts)
  return {'bg':asdict(r),'public_sha256':digest(asdict(pub))}
 with open_hybrid_manager(prefix) as m:
  entrant,actors=auth(m)
  bars,history=execute_continuous_history(m,manifest,ENTRANT,world.history,roster,actors,maker_policy='inventory-v1',maker_quote_anchor_policy='reference-on-untraded-v1',willingness_policy='bounded-willingness-v1',group_traders=16,sentiment=sentiment,industries=industry,enable_public_sentiment=True,background_role_allocation_policy=ROLE,check_budget=lambda:None)
  run=m.get_run(RUN_ID); pref_fp=stream_state_fingerprint(run);pref_head=m._store.timeline_head_sequence(RUN_ID)
 common_balances=balances(run);raw_prefix=sha(prefix)
 results={};profile_info={};sym=None;base_qty=None;base_limit=None;moderate_qty=None
 for profile in PROFILES:
  profile_db=out/(profile+'-prefix.sqlite3');shutil.copy2(prefix,profile_db);assert sha(profile_db)==raw_prefix
  sent=copy.deepcopy(sentiment);first_audit={}
  with open_hybrid_manager(profile_db) as m:
   entrant,actors=auth(m);run=m.get_run(RUN_ID);assert stream_state_fingerprint(run)==pref_fp
   first=bg(m,actors,1,sent,profile,first_audit)
   cash=m.observation(entrant).account.available_cash_minor
   if profile=='baseline':
    eligible=[]
    for ss in sorted(industry):
     q=snap(run,ss);top=q['aggregate_ask']
     if top and q['best_bid'] and not q['trading_halted']:
      assert tuple(q['best_ask'])==(top['price_ticks'],top['first_fifo_quantity'])
      limit=top['price_ticks']+3*max(1,dict(world.trading[0].reference_ticks)[ss]//1000)
      n=top['aggregate_quantity']*limit
      if 0<n+n*cfg.fee_bps//10000<=cash//2: eligible.append((top['aggregate_quantity']*top['price_ticks'],ss,q,limit))
    if not eligible: raise RuntimeError('frozen eligibility found no quote')
    _,sym,chosen,base_limit=max(eligible,key=lambda x:(x[0],-int(x[1][1:])))
    base_qty=chosen['aggregate_ask']['aggregate_quantity'];moderate_qty=max(1,chosen['aggregate_ask']['first_fifo_quantity']//2)
   before=snap(run,sym)
   start_fp=stream_state_fingerprint(run);start_head=m._store.timeline_head_sequence(RUN_ID)
   before_total=sum(run.snapshot(s).cumulative_volume for s in industry)
   # Record first refresh intents from actual committed rows (maker role only).
   stats={side:{'orders':0,'quantity':0,'notional':0,'reservation':0} for side in ('buy','sell')}
   for row in m._store.iter_timeline(RUN_ID,include_trades=False,after_sequence=pref_head):
    if row['event_type']=='submit_order' and row['participant_id'] in maker_ids:
     p=row['payload'];z=stats[p['side']];n=p['quantity']*p['price_ticks'];z['orders']+=1;z['quantity']+=p['quantity'];z['notional']+=n;z['reservation']+=n+n*cfg.fee_bps//10000
   profile_info[profile]={'before':before,'first_refresh':first,'maker_first_refresh':stats,'prefix_fp':start_fp,'prefix_head':start_head,'balances_after_first':balances(run)}
  psha=sha(profile_db)
  arms=ARMS
  results[profile]={}
  for arm in arms:
   db=out/(profile+'-'+arm+'.sqlite3');shutil.copy2(profile_db,db); assert sha(db)==psha
   sent2=copy.deepcopy(sent);sizing_audit=copy.deepcopy(first_audit)
   with open_hybrid_manager(db) as m:
    entrant,actors=auth(m);run=m.get_run(RUN_ID)
    assert stream_state_fingerprint(run)==start_fp and m._store.timeline_head_sequence(RUN_ID)==start_head and snap(run,sym)==before
    qty=0 if arm=='hold' else base_qty
    limit=base_limit
    actual_qty=notional=0;receipt=None;cancel=None
    if qty:
     n=qty*limit; assert n+n*cfg.fee_bps//10000<=cash # frozen absolute quantities/limit, no cash cap
     rr=m.submit_order(entrant,'impact:'+arm,'entrant:impact-'+arm,sym,Side.BUY,limit,qty)
     receipt=asdict(rr);actual_qty=sum(tr.quantity for tr in rr.trades);notional=sum(tr.quantity*tr.price_ticks for tr in rr.trades)
     if rr.accepted and actual_qty<qty:
      cancel=asdict(m.cancel_order(entrant,'impact:'+arm+':cancel','entrant:impact-'+arm))
    after=m.observation(entrant).account;fee=cash-after.cash_minor-notional
    rows=[{'offset':0,'snapshot':snap(run,sym),'total_volume':sum(run.snapshot(s).cumulative_volume for s in industry),'public_sha256':first['public_sha256']}]
    totals=[first['bg']]
    for w in range(2,TICKS+1):
     row=bg(m,actors,w,sent2,profile,sizing_audit);totals.append(row['bg'])
     if w-1 in (1,4,12):rows.append({'offset':w-1,'snapshot':snap(run,sym),'total_volume':sum(run.snapshot(s).cumulative_volume for s in industry),'public_sha256':row['public_sha256']})
    fp=stream_state_fingerprint(run);head=m._store.timeline_head_sequence(RUN_ID);final_tick=run.current_tick;final=asdict(m.observation(entrant).account);end_balances=balances(run)
   dbsha=sha(db)
   with closing(_HybridReadStore(db)) as store:
    assert store.verify_hash_chain(RUN_ID)
    recovered=RunManager(store).get_run(RUN_ID)
    assert stream_state_fingerprint(recovered)==fp and recovered.current_tick==final_tick
    assert recovered.snapshot(sym)==run.snapshot(sym)
    assert recovered.account(ENTRANT).cash_minor==final['cash_minor']==after.cash_minor
    counts={'actions':0,'fills':0,'entrant_actions':0,'entrant_fill_volume':0,'market_volume':0,'bg_only_trades':0,'bg_only_volume':0,'nonmaker_trade_count':0,'nonmaker_trade_volume':0,'bg_rejected':0,'nonmaker_rejected':0};nonmaker_ids={r.participant_id for r in nonmakers}; rejection_reasons=Counter();role_stats={role:Counter() for role in set(role_by_id.values())}
    observed=[]
    for r in store.iter_timeline(RUN_ID,include_trades=True,after_sequence=pref_head):
     if r['event_type'] not in ('submit_order','cancel_order'):continue
     counts['actions']+=1
     role=role_by_id.get(r['participant_id'])
     if role and r['event_type']=='submit_order':
      v=role_stats[role]; pp=r['payload'];v['submitted']+=1;v['submitted_'+pp['side']]+=1;v['submitted_qty_'+pp['side']]+=pp['quantity'];v['accepted']+=int(r['accepted']);v['rejected']+=int(not r['accepted'])
     if r['participant_id']==ENTRANT:counts['entrant_actions']+=1
     elif not r['accepted']:
      counts['bg_rejected']+=1;counts['nonmaker_rejected']+=int(r['participant_id'] in nonmaker_ids);rejection_reasons[str(r.get('response',{}).get('error_code','unknown'))]+=1
     for tr in r['trades']:
      counts['fills']+=1;counts['market_volume']+=tr['quantity']
      for pid,side in ((tr['buyer_id'],'buy'),(tr['seller_id'],'sell')):
       if pid in role_by_id:
        vv=role_stats[role_by_id[pid]];vv['fill_count_'+side]+=1;vv['filled_qty_'+side]+=tr['quantity'];vv['filled_notional_'+side]+=tr['quantity']*tr['price_ticks']
      if ENTRANT not in (tr['buyer_id'],tr['seller_id']):counts['bg_only_trades']+=1;counts['bg_only_volume']+=tr['quantity']
      if nonmaker_ids.intersection((tr['buyer_id'],tr['seller_id'])):counts['nonmaker_trade_count']+=1;counts['nonmaker_trade_volume']+=tr['quantity']
      if ENTRANT in (tr['buyer_id'],tr['seller_id']):counts['entrant_fill_volume']+=tr['quantity'];observed.append((tr['price_ticks'],tr['quantity']))
   assert sha(db)==dbsha
   assert observed==[(t['price_ticks'],t['quantity']) for t in receipt['trades']] if receipt else observed==[]
   assert counts['entrant_fill_volume']==actual_qty
   assert rows[0]['snapshot']['cumulative_volume']-before['cumulative_volume']==actual_qty
   entry={'quantity':qty,'limit':limit,'actual_qty':actual_qty,'notional':notional,'fee':fee,'cash_after':after.cash_minor,'final_cash':final['cash_minor'],'final_fp':fp,'head':head,'tick':final_tick,'replay':True,'rows':rows,'counts':counts,'db_bytes':db.stat().st_size,'receipt_accepted':receipt['accepted'] if receipt else None,'cancel_accepted':cancel['accepted'] if cancel else None,'receipt_prices_quantities':observed,'background_totals':{k:sum(t[k] for t in totals) for k in totals[0]},'db_sha':dbsha,'nonmaker_balances_final':end_balances,'rejection_reasons':dict(rejection_reasons),'role_ledger_stats':role_stats,'sizing_audit':sizing_audit}
   results[profile][arm]=entry
   (out/(profile+'-'+arm+'.json')).write_text(json.dumps(entry,sort_keys=True))
 assert len({tuple(r['public_sha256'] for r in v['rows']) for a in results.values() for v in a.values()})==1
 summary={'seed':seed,'symbol':sym,'prefix_fp':pref_fp,'prefix_head':pref_head,'prefix_sha':raw_prefix,'history_public_sha':history['public_bars_sha256'],'common_nonmaker_balances':common_balances,'matched_full_qty':base_qty,'matched_moderate_qty':moderate_qty,'matched_limit':base_limit,'profiles':profile_info,'arms':results,'elapsed_s':time.monotonic()-start}
 (out/'summary.json').write_text(json.dumps(summary,sort_keys=True));return summary
def wrapped(seed,root):
 try:return main_seed(seed,root)
 except BaseException as e:
  err={'seed':seed,'error':str(e),'traceback':traceback.format_exc()};(root/(str(seed)+'-failure.json')).write_text(json.dumps(err));return err
if __name__=='__main__':
 root=Path(sys.argv[1]);root.mkdir()
 commitment={'driver_sha256':sha(Path(__file__)),'source_attestation':source_attestation(),'seeds':SEEDS,'arms':ARMS,'candidate_sha256':sha(Path(candidate.__file__)),'role_intensity_bps':candidate.ROLE_INTENSITY_BPS,'ticks':TICKS,'scope':'separate direct engine research driver; identical continuous 120-day baseline prefix; activate optional role-notional-sizing-v1 only from formal tick121; existing nonmaker side/price intent and willingness; exact original inventory-v1 single-level maker remains fixed; same V2 normal 24-window public stimulus; same symbol, absolute quantity and bounded price limit per seed; no new cash/shares; no HTTP/Windows/full market certification'}
 (root/'precommit.json').write_text(json.dumps(commitment,sort_keys=True));print(json.dumps(commitment),flush=True)
 with concurrent.futures.ProcessPoolExecutor(max_workers=2) as ex:
  futures={ex.submit(wrapped,s,root):s for s in SEEDS}; results=[]
  for f in concurrent.futures.as_completed(futures):
   r=f.result();results.append(r);print(json.dumps({'seed':r['seed'],'status':'failure' if 'error' in r else 'success','error':r.get('error'),'elapsed':r.get('elapsed_s')}),flush=True)
 (root/'results.json').write_text(json.dumps(sorted(results,key=lambda x:x['seed']),sort_keys=True))

