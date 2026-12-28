"""Safe public reducer for exact paired triad (independently verified raw proofs on operator disk)."""
from pathlib import Path
import argparse,json,hashlib,statistics
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def cell(root,seed,scene):
 arms=('hold','full-react','graded-risk')
 traces={};results=[]
 for arm in arms:
  prefix=f'{seed}-{scene}-{arm}';t=root/(prefix+'-trace.jsonl');p=root/(prefix+'-proof.json')
  tr=[json.loads(l) for l in t.open()];raw=json.loads(p.read_text());r=raw['report'];proof=raw['proof']
  assert raw['seed']==seed and raw['scene']==scene and raw['arm']==arm
  assert len(tr)==180 and [x['round'] for x in tr]==list(range(1,181)) and not any(x['own_fill_backlog'] for x in tr)
  assert r['recovery_verified'] and r['research_only'] and not proof['ranking_eligible'] and not proof['score_eligible']
  assert proof['provenance']['ledger_and_tape_replayed'] and proof['provenance']['all_artifact_hashes_unchanged']
  m=proof['research_report']['marked_curve_diagnostic'];l=proof['research_report']['terminal_execution'];assert m['period_count']==180
  event=next(x for x in tr if x['trigger'] is not None);corr=next((x['round'] for x in tr if x['correction'] is not None),None)
  start=event['round'];sales=[f for row in tr if row['round']>start for f in row['own_fills'] if f['side']=='sell'];buys=[f for row in tr if row['round']>start for f in row['own_fills'] if f['side']=='buy']
  assert all(x['instrument_id'] in event['initial_sector_quantity'] for x in [*sales,*buys])
  assert all(x['executed_at']>=120+start for x in sales)
  if buys:assert corr and all(x['executed_at']>=120+corr for x in buys)
  trace_fills=[(f['sequence'],f['trade_index']) for row in tr for f in row['own_fills']];assert len(set(trace_fills))==len(trace_fills)
  risk=sum(event['initial_sector_quantity'].values());sold=sum(x['quantity'] for x in sales);buy=sum(x['quantity'] for x in buys)
  assert sold<=risk and buy<=sold
  before=event['initial_sector_quantity'];remaining={p['instrument_id']:p['held_quantity'] for p in l['positions']}
  for s,q in before.items():
   assert remaining.get(s,0)==q-sum(x['quantity'] for x in sales if x['instrument_id']==s)+sum(x['quantity'] for x in buys if x['instrument_id']==s)
  results.append(dict(arm=arm,public_projection_sha=r['public_projection_sha256'],raw_proof_sha256=digest(p),independent_proof_sha256=hashlib.sha256(canonical(proof)).hexdigest(),trace_sha256=digest(t),sealed_artifact_commitment=raw['artifact_commitment'],edition_plan= r['research_edition_plan'],marked_return=m['total_return'],maximum_drawdown=m['maximum_drawdown'],period_volatility=m['period_volatility'],downside_deviation=m['downside_deviation'],positive_period_ratio=m['positive_period_ratio'],full_liquidation_return=l['full_liquidation_return'],fully_executable=l['fully_executable'],residual_marked_value_minor=l['residual_marked_value_minor_not_cash'],actual_settled_cash_minor=l['settled_cash_minor_actual'],initial_sector_quantity=risk,sale_target_shares=risk-sum(event['risk_target_quantity'].values()),actual_sold_shares=sold,actual_rebought_shares=buy,actual_postnews_turnover_minor=sum(x['price_ticks']*x['quantity'] for x in [*sales,*buys]),actual_sale_count=len(sales),actual_repurchase_count=len(buys),accepted_actions=r['entrant_accepted'],total_actions=r['entrant_actions'],entrant_fills=r['entrant_fills_on_actions'],total_actual_fills_observed=len(trace_fills),observed_through_round=180,db_bytes=r['database_bytes'],wall_seconds=r['wall_seconds'],replay_verified=True,trigger_round=start,correction_round=corr,news=event['news'],risk_target_quantity=event['risk_target_quantity']))
  traces[arm]=tr
 n=results[0]['trigger_round'];assert len(set(x['trigger_round'] for x in results))==len(set(x['public_projection_sha'] for x in results))==1
 assert traces['hold'][:n-1]==traces['full-react'][:n-1]==traces['graded-risk'][:n-1]
 hold=results[0]
 for a in results:
  a['executable_excess_vs_hold']=a['full_liquidation_return']-hold['full_liquidation_return'] if a['fully_executable'] and hold['fully_executable'] else None
 return {'seed':seed,'scenario':scene,'matched_pre_event_rounds':n-1,'arms':results}
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('root',type=Path);parser.add_argument('seed',type=int);parser.add_argument('scene');args=parser.parse_args()
 print(json.dumps(cell(args.root,args.seed,args.scene),indent=2,allow_nan=False))
