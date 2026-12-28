import json,statistics as st,hashlib
from contextlib import closing
from pathlib import Path
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.participants.service import RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
R=Path('/tmp/mw-b-dose/results')
xs=json.loads((R/'results.json').read_text())
def get(x,side): return x[side][0] if x[side] else None
def mid(x):
 b,a=get(x,'best_bid'),get(x,'best_ask')
 return (b+a)/2 if b is not None and a is not None else None
def diff(a,b):return a-b if a is not None and b is not None else None
def fmt(values):
 y=[v for v in values if v is not None]
 return {'present':len(y),'positive':sum(v>0 for v in y),'zero':sum(v==0 for v in y),'negative':sum(v<0 for v in y),'min':min(y) if y else None,'median':st.median(y) if y else None,'max':max(y) if y else None}
rows=[]
for p in xs:
 before=p['before']; choice=p['symbol']; cash=100000000
 for arm, a in p['arms'].items():
  db=R/str(p['seed'])/(arm+'.sqlite3'); sha=hashlib.sha256(db.read_bytes()).hexdigest()
  with closing(_HybridReadStore(db)) as store:
   assert store.verify_hash_chain('economic-trial')
   run=RunManager(store).get_run('economic-trial')
   assert stream_state_fingerprint(run)==a['final_fp']
   acct=run.account('entrant')
   assert acct.cash_minor==a['final_cash']==a['cash_after']
   total=0;owned=[];n_actions=0;trades_count=0
   for z in store.iter_timeline('economic-trial',include_trades=True):
    if z['tick']<121 or z['event_type'] not in ('submit_order','cancel_order'):continue
    if z['participant_id']=='entrant':n_actions+=1
    for t in z['trades']:
     trades_count+=1;total+=t['quantity']
     if 'entrant' in (t['buyer_id'],t['seller_id']):owned.append((t['price_ticks'],t['quantity']))
   assert owned==[tuple(x) for x in a['receipt_prices_quantities']]
   assert n_actions==(1 if arm!='hold' else 0)
   assert sum(q for _,q in owned)==a['actual_qty']
   assert sum(pr*q for pr,q in owned)==a['notional']
   assert hashlib.sha256(db.read_bytes()).hexdigest()==sha
  a['verified']={'durable_entrant_actions':n_actions,'durable_fills':trades_count,'own_fills':len(owned),'own_fill_volume':sum(q for _,q in owned),'market_fill_volume':total,'own_market_volume_share':sum(q for _,q in owned)/total,'sha256':sha}
  # verify order/quantity/fee if branch actually submitted
  assert a['actual_qty']==a['quantity']
  assert cash-a['final_cash']==a['notional']+a['fee']
  for r,h in zip(a['rows'],p['arms']['hold']['rows']):
   q,g=r['snapshot'],h['snapshot']
   ask=diff(get(q,'best_ask'),get(g,'best_ask')); last=diff(q['last_price_ticks'],g['last_price_ticks']); md=diff(mid(q),mid(g))
   spread=diff(diff(get(q,'best_ask'),get(q,'best_bid')),diff(get(g,'best_ask'),get(g,'best_bid')))
   adiff=(q['aggregate_ask']['aggregate_quantity'] if q['aggregate_ask'] else 0)-(g['aggregate_ask']['aggregate_quantity'] if g['aggregate_ask'] else 0)
   rows.append({'seed':p['seed'],'arm':arm,'h':r['offset'],'symbol':choice,'ask_tick_diff':ask,'ask_absent':q['best_ask'] is None,'last_tick_diff':last,'mid_tick_diff':md,'spread_tick_diff':spread,'aggregate_ask_depth_diff':adiff,'symbol_cumulative_volume_diff':q['cumulative_volume']-g['cumulative_volume'],'market_cumulative_volume_diff':r['total_volume']-h['total_volume']})
out={}
for arm in ('moderate','aggregate'):
 aa=[p['arms'][arm] for p in xs]
 out[arm]={'dose':fmt([a['actual_qty'] for a in aa]),'notional':fmt([a['notional'] for a in aa]),'fee':fmt([a['fee'] for a in aa]),'own_share':fmt([a['verified']['own_market_volume_share'] for a in aa]),'total_actions':sum(a['counts']['actions'] for a in aa),'durable_fills_total':sum(a['verified']['durable_fills'] for a in aa),'horizons':{}}
 for h in (0,1,4,12):
  rr=[x for x in rows if x['arm']==arm and x['h']==h]
  out[arm]['horizons'][h]={k:fmt([x[k] for x in rr]) for k in ('ask_tick_diff','last_tick_diff','mid_tick_diff','spread_tick_diff','aggregate_ask_depth_diff','symbol_cumulative_volume_diff','market_cumulative_volume_diff')}
  out[arm]['horizons'][h]['ask_absent']=sum(x['ask_absent'] for x in rr)
print(json.dumps({'summary':out,'paired_rows':rows,'per_seed':[{'seed':p['seed'],'symbol':p['symbol'],'top':p['before']['aggregate_ask'],'arms':{k:{'verified':a['verified'],'quantity':a['quantity'],'notional':a['notional'],'fee':a['fee']} for k,a in p['arms'].items()}} for p in xs]},indent=2,sort_keys=True))

