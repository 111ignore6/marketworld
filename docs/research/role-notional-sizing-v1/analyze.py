import json,statistics as st
from pathlib import Path
R=Path('/tmp/mw-role-sizing/results')
xs=json.loads((R/'results.json').read_text())
def summary(vals):
 a=[v for v in vals if v is not None]
 return {'n':len(a),'min':min(a) if a else None,'median':st.median(a) if a else None,'max':max(a) if a else None,'positive':sum(v>0 for v in a),'zero':sum(v==0 for v in a),'negative':sum(v<0 for v in a)}
def ratio(x,y):return x/y if y else None
def p(q,k):return q[k][0] if q[k] else None
def midpoint(q):
 a,b=p(q,'best_ask'),p(q,'best_bid');return (a+b)/2 if a is not None and b is not None else None
def diff(a,b):return a-b if a is not None and b is not None else None
def total(q):return sum(n for _,n in q['ask_levels'])
def spread(q):return diff(p(q,'best_ask'),p(q,'best_bid'))
rows=[]
for x in xs:
 if 'error' in x:continue
 for profile in ('baseline','adaptive'):
  for arm in ('hold','full'):
   a=x['arms'][profile][arm];h=x['arms'][profile]['hold'];q=x['profiles'][profile]['before'];c=a['counts'];bal=a['nonmaker_balances_final'];common=x['common_nonmaker_balances']
   assert a['replay'] and bal['min_cash']>=0 and bal['min_available_cash']>=0
   row={'seed':x['seed'],'profile':profile,'arm':arm,'symbol':x['symbol'],'requested':a['quantity'],'actual_qty':a['actual_qty'],'fee':a['fee'],'notional':a['notional'],'cash':a['final_cash'],'bg_trades':c['bg_only_trades'],'bg_volume':c['bg_only_volume'],'bg_mean_size':ratio(c['bg_only_volume'],c['bg_only_trades']),'market_volume':c['market_volume'],'entrant_volume_share':ratio(c['entrant_fill_volume'],c['market_volume']),'bg_rejected':c['bg_rejected'],'nonmaker_rejected':c['nonmaker_rejected'],'nonmaker_stock_zero_delta':bal['stock_zero']-common['stock_zero'],'nonmaker_available_zero_delta':bal['stock_available_zero']-common['stock_available_zero'],'nonmaker_net_inventory':bal['total_stock']-common['total_stock'],'nonmaker_cash_delta':bal['cash_total']-common['cash_total'],'nonmaker_min_available_cash':bal['min_available_cash'],'pre_ask_depth':total(q),'pre_ask_levels':len(q['ask_levels']),'pre_spread':spread(q),'pre_ask':p(q,'best_ask'),'limit':a['limit'],'roles':a['role_ledger_stats'],'sizing_audit':a['sizing_audit'],'horizons':{},'rejection_reasons':a['rejection_reasons']}
   if profile=='adaptive':
    assert sum(v['windows'] for v in row['sizing_audit'].values())==64*13
    for k,v in row['sizing_audit'].items():
     assert v['windows']==v.get('original_intents',0)+v.get('original_no_intent',0)
     assert v.get('original_intents',0)==v.get('emitted_intents',0)+v.get('sizing_skips',0)
     assert v.get('emitted_intents',0)==row['roles'][k].get('submitted',0)
   for t,z in zip(a['rows'],h['rows']):
    v,w=t['snapshot'],z['snapshot'];k=t['offset']
    row['horizons'][k]={'ask_impact':diff(p(v,'best_ask'),p(w,'best_ask')),'mid_impact':diff(midpoint(v),midpoint(w)),'last_impact':diff(v['last_price_ticks'],w['last_price_ticks']),'spread':spread(v),'ask_depth':total(v),'ask_depth_impact':total(v)-total(w),'ask_missing':not v['best_ask'],'market_volume_diff':t['total_volume']-z['total_volume']}
   rows.append(row)
res={}
for profile in ('baseline','adaptive'):
 res[profile]={}
 for arm in ('hold','full'):
  y=[z for z in rows if z['profile']==profile and z['arm']==arm]
  d={k:summary([x[k] for x in y]) for k in ('actual_qty','fee','notional','cash','bg_trades','bg_volume','bg_mean_size','market_volume','entrant_volume_share','bg_rejected','nonmaker_rejected','nonmaker_stock_zero_delta','nonmaker_available_zero_delta','nonmaker_net_inventory','nonmaker_cash_delta','nonmaker_min_available_cash','pre_ask_depth','pre_ask_levels','pre_spread')}
  d['horizons']={h:{v:summary([x['horizons'][h][v] for x in y]) for v in ('ask_impact','mid_impact','last_impact','spread','ask_depth','ask_depth_impact','market_volume_diff')}|{'ask_missing':sum(x['horizons'][h]['ask_missing'] for x in y)} for h in (0,1,4,12)}
  roles={}
  for r in ('maker','value','momentum','noise','liquidity'):
   ys=[a['roles'][r] for a in y]
   totalkeys=sorted({k for a in ys for k in a});merged={k:sum(a.get(k,0) for a in ys) for k in totalkeys}
   roleout={'actual_totals':merged,'actual_mean_fill_size':ratio(merged.get('filled_qty_buy',0)+merged.get('filled_qty_sell',0),merged.get('fill_count_buy',0)+merged.get('fill_count_sell',0)),'net_inventory_from_fills':merged.get('filled_qty_buy',0)-merged.get('filled_qty_sell',0)}
   if profile=='adaptive' and r!='maker':
    ys=[a['sizing_audit'][r] for a in y];keys=sorted({k for v in ys for k in v});roleout['sizing_totals']={k:sum(a.get(k,0) for a in ys) for k in keys}
   roles[r]=roleout
  d['role_totals']=roles;res[profile][arm]=d
print(json.dumps({'summary':res,'individual':rows,'failed':[x for x in xs if 'error' in x]},indent=2,sort_keys=True))

