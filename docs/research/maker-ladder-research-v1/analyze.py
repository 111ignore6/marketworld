import json,statistics as st
from pathlib import Path
R=Path('/tmp/mw-b-ladder/results')
xs=json.loads((R/'results.json').read_text())
assert len(xs)==6 and all('error' not in x for x in xs)
def summary(vals):
 y=[v for v in vals if v is not None]
 return {'present':len(y),'pos':sum(v>0 for v in y),'zero':sum(v==0 for v in y),'neg':sum(v<0 for v in y),'min':min(y) if y else None,'median':st.median(y) if y else None,'max':max(y) if y else None}
def p(q,k): return q[k][0] if q[k] else None
def mid(q):
 a,b=p(q,'best_ask'),p(q,'best_bid')
 return (a+b)/2 if a is not None and b is not None else None
def spread(q):
 a,b=p(q,'best_ask'),p(q,'best_bid')
 return a-b if a is not None and b is not None else None
def dif(a,b):return a-b if a is not None and b is not None else None
def total(q,side):return sum(qty for _,qty in q[side+'_levels'])
assert all(z['profiles']['baseline']['maker_first_refresh'][k]['quantity']==z['profiles']['ladder']['maker_first_refresh'][k]['quantity'] for z in xs for k in ('buy','sell'))
assert all(z['profiles']['baseline']['maker_first_refresh']['buy']['reservation']>=z['profiles']['ladder']['maker_first_refresh']['buy']['reservation'] for z in xs)
assert all(total(z['profiles']['baseline']['before'],'ask')==total(z['profiles']['ladder']['before'],'ask') and total(z['profiles']['baseline']['before'],'bid')==total(z['profiles']['ladder']['before'],'bid') for z in xs)
out={}
for profile in ('baseline','ladder'):
 out[profile]={}
 for arm in xs[0]['arms'][profile]:
  aa=[z['arms'][profile][arm] for z in xs]
  assert all(x['replay'] and x['quantity']==x['actual_qty'] for x in aa)
  out[profile][arm]={
   'dose':summary([a['actual_qty'] for a in aa]),
   'fee':summary([a['fee'] for a in aa]),'cash':summary([a['final_cash'] for a in aa]),
   'positions_bought':summary([a['counts']['entrant_fill_volume'] for a in aa]),
   'executed_price_levels':[len(set(pr for pr,q in a['receipt_prices_quantities'])) for a in aa],
   'market_volume':summary([a['counts']['market_volume'] for a in aa]),
   'own_volume_share':summary([a['counts']['entrant_fill_volume']/a['counts']['market_volume'] for a in aa]),
   'background_rejected':sum(a['background_totals']['rejected'] for a in aa),
   'durable_actions':sum(a['counts']['actions'] for a in aa),'durable_fills':sum(a['counts']['fills'] for a in aa),
   'database_bytes':summary([a['db_bytes'] for a in aa]),
   'horizons':{}}
  for i in range(4):
   rr=[(z['arms'][profile][arm]['rows'][i]['snapshot'],z['arms'][profile]['hold']['rows'][i]['snapshot']) for z in xs]
   h=aa[0]['rows'][i]['offset'];v={}
   for label,f in [('ask',lambda q:p(q,'best_ask')),('last',lambda q:q['last_price_ticks']),('mid',mid),('spread',spread),('ask_depth',lambda q:total(q,'ask')),('bid_depth',lambda q:total(q,'bid')),('volume',lambda q:q['cumulative_volume'])]:
    v[label+'_difference_vs_hold']=summary([dif(f(x),f(y)) for x,y in rr])
   v['ask_absent']=sum(not x['ask_levels'] for x,y in rr)
   v['absolute_ask_depth']=summary([total(x,'ask') for x,y in rr]);v['absolute_ask_levels']=summary([len(x['ask_levels']) for x,y in rr])
   out[profile][arm]['horizons'][h]=v
for z in xs:
 for arm in ('hold','moderate','full'):
  a=z['arms']['baseline'][arm];b=z['arms']['ladder'][arm]
  assert (a['quantity'],a['limit'])==(b['quantity'],b['limit'])
slip=[];ledger=[]
for z in xs:
 a=z['arms']['baseline']['full'];b=z['arms']['ladder']['full'];slip.append((b['notional']/b['actual_qty']/(a['notional']/a['actual_qty'])-1)*10000)
 ledger.append({'seed':z['seed'],'symbol':z['symbol'],'full_qty':b['actual_qty'],'baseline_total_ask':total(z['profiles']['baseline']['before'],'ask'),'ladder_total_ask':total(z['profiles']['ladder']['before'],'ask'),'baseline_levels':z['profiles']['baseline']['before']['ask_levels'],'ladder_levels':z['profiles']['ladder']['before']['ask_levels'],'slip_bp':slip[-1],'relative_top_residual_ask':total(z['arms']['ladder']['relative_top']['rows'][0]['snapshot'],'ask'),'first_refresh':{k:v['maker_first_refresh'] for k,v in z['profiles'].items()}})
result={'matched_seed_count':len(xs),'actual_arms':sum(len(a) for z in xs for a in z['arms'].values()),'first_maker_quantity_parity':True,'selected_book_total_depth_parity_first_refresh':True,'full_matched_vwap_slippage_bp':summary(slip),'outcomes':out,'seed_detail':ledger}
print(json.dumps(result,sort_keys=True,indent=2))

