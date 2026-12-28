import json,statistics as st
from pathlib import Path
R=Path('/tmp/mw-b-ladder/sustained-results')
xs=json.loads((R/'results.json').read_text())
assert len(xs)==4
def summary(vals):
 a=[x for x in vals if x is not None]
 return {'n':len(a),'pos':sum(x>0 for x in a),'zero':sum(x==0 for x in a),'neg':sum(x<0 for x in a),'min':min(a) if a else None,'median':st.median(a) if a else None,'max':max(a) if a else None}
def mid(q):
 a,b=q['best_ask'],q['best_bid']
 return (a[0]+b[0])/2 if a and b else None
def ask(q): return q['best_ask'][0] if q['best_ask'] else None
def cmp(v,b):return v-b if v is not None and b is not None else None
def bp(v,b):return 10000*(v/b-1) if b and v is not None else None
def depth(q):return sum(n for _,n in q['ask_levels'])
def mean(z):
 z=[v for v in z if v is not None]
 return st.mean(z) if z else None
def total(z):
 z=[v for v in z if v is not None]
 return sum(z) if z else None
def peak(z):
 z=[v for v in z if v is not None]
 return max(z) if z else None
def value(q,k):
 return {'mid':mid,'ask':ask,'last':lambda q:q['last_price_ticks'],'depth':depth,'spread':lambda q:cmp(ask(q),q['best_bid'][0] if q['best_bid'] else None)}[k](q)
res=[]
for z in xs:
 if 'error' in z:continue
 for prof in ('baseline','ladder'):
  a=z['arms'][prof];hold=a['hold']['rows']
  assert all(x['replay'] for x in a.values())
  for arm in ('one_time','staggered'):
   r=a[arm];rows=[];amount=r['actual_qty']
   assert r['quantity']==z['matched_full_qty']
   assert r['limit']==z['matched_limit']
   for h,t in zip(hold,r['rows']):
    assert h['public_sha256']==t['public_sha256']
    hq,tq=h['snapshot'],t['snapshot'];pre=t['before'];out={'window':h['window'],'ask_missing':not tq['best_ask'],'hold_ask_missing':not hq['best_ask'],'post_ask_depth':depth(tq),'pre_ask_depth':depth(pre),'hold_ask_depth':depth(hq)}
    for k in ('mid','ask','last','depth','spread'):
     v,b=value(tq,k),value(hq,k);out[k+'_tick_diff']=cmp(v,b);out[k+'_bp_diff']=bp(v,b) if k in ('mid','ask','last') else None
    rows.append(out)
   d=[x['mid_tick_diff'] for x in rows];l=[x['last_tick_diff'] for x in rows]
   recs=r['records'];last_fill=max((s['window'] for s in recs if s['filled']),default=None)
   res.append({'seed':z['seed'],'profile':prof,'arm':arm,'qty_requested':r['quantity'],'qty_filled':amount,'fill_ratio':amount/r['quantity'],'notional':r['notional'],'fee':r['fee'],'cash':r['final_cash'],'mean_mid_tick':mean(d),'cumulative_mid_tick':total(d),'mid_observed':sum(x is not None for x in d),'peak_mid_tick':peak(d),'mean_last_tick':mean(l),'cumulative_last_tick':total(l),'peak_last_tick':peak(l),'mid_w24':d[-1],'last_w24':l[-1],'mean_mid_bp':mean([x['mid_bp_diff'] for x in rows]),'mean_last_bp':mean([x['last_bp_diff'] for x in rows]),'post_last_planned_mid_w18_24':mean(d[17:]),'post_last_planned_last_w18_24':mean(l[17:]),'missing_asks':sum(x['ask_missing'] for x in rows),'control_missing_asks':sum(x['hold_ask_missing'] for x in rows),'no_fill_actions':sum(s['filled']==0 for s in recs),'partial_actions':sum(0<s['filled']<s['requested'] for s in recs),'last_fill_window':last_fill,'actual_action_count':len(recs),'market_volume':r['counts']['market_volume'],'market_own_share':amount/r['counts']['market_volume'],'records':recs,'rows':rows})
out={}
for prof in ('baseline','ladder'):
 out[prof]={}
 for arm in ('one_time','staggered'):
  y=[x for x in res if x['profile']==prof and x['arm']==arm]
  out[prof][arm]={k:summary([x[k] for x in y]) for k in ('qty_requested','qty_filled','fill_ratio','fee','cash','mean_mid_tick','cumulative_mid_tick','mid_observed','peak_mid_tick','mean_last_tick','cumulative_last_tick','peak_last_tick','mid_w24','last_w24','mean_mid_bp','mean_last_bp','post_last_planned_mid_w18_24','post_last_planned_last_w18_24','missing_asks','control_missing_asks','no_fill_actions','partial_actions','last_fill_window','market_own_share')}
pairs={}
for prof in ('baseline','ladder'):
 a={x['seed']:x for x in res if x['profile']==prof and x['arm']=='one_time'};b={x['seed']:x for x in res if x['profile']==prof and x['arm']=='staggered'}
 pairs[prof]={k:summary([cmp(b[s][k],a[s][k]) for s in a.keys()&b.keys()]) for k in ('qty_filled','mean_mid_tick','cumulative_mid_tick','mean_last_tick','cumulative_last_tick','mid_w24','last_w24','mean_mid_bp','mean_last_bp','post_last_planned_mid_w18_24','post_last_planned_last_w18_24','missing_asks')}
print(json.dumps({'matched_summaries':out,'staggered_minus_one_time':pairs,'individual':res,'failed':[z for z in xs if 'error' in z]},indent=2,sort_keys=True))

