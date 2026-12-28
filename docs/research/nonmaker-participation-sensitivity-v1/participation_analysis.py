import json,statistics as st
from pathlib import Path
R=Path('/tmp/mw-b-ladder/participation-results')
xs=json.loads((R/'results.json').read_text())
def summary(vals):
 a=[x for x in vals if x is not None]
 return {'n':len(a),'pos':sum(v>0 for v in a),'zero':sum(v==0 for v in a),'neg':sum(v<0 for v in a),'min':min(a) if a else None,'median':st.median(a) if a else None,'max':max(a) if a else None}
def p(x,k): return x[k][0] if x[k] else None
def mid(q):
 a,b=p(q,'best_ask'),p(q,'best_bid')
 return (a+b)/2 if a is not None and b is not None else None
def spread(q):
 a,b=p(q,'best_ask'),p(q,'best_bid');return a-b if a is not None and b is not None else None
def diff(a,b):return a-b if a is not None and b is not None else None
def depth(q):return sum(n for _,n in q['ask_levels'])
rows=[]
for x in xs:
 if 'error' in x:continue
 for profile in ('x1','x4','x16'):
  for arm in ('hold','full'):
   a=x['arms'][profile][arm]; h=x['arms'][profile]['hold'];q=x['profiles'][profile]['before']; b=a['nonmaker_balances_final'];c=a['counts']; common=x['common_nonmaker_balances']
   assert a['replay'] and b['min_cash']>=0 and b['min_available_cash']>=0
   row={'seed':x['seed'],'profile':profile,'arm':arm,'instrument':x['symbol'],'requested':a['quantity'],'actual_qty':a['actual_qty'],'fee':a['fee'],'notional':a['notional'],'cash':a['final_cash'],'bg_volume':c['bg_only_volume'],'bg_trades':c['bg_only_trades'],'bg_mean_size':c['bg_only_volume']/c['bg_only_trades'] if c['bg_only_trades'] else None,'nonmaker_trade_volume':c['nonmaker_trade_volume'],'nonmaker_trade_count':c['nonmaker_trade_count'],'nonmaker_mean_size':c['nonmaker_trade_volume']/c['nonmaker_trade_count'] if c['nonmaker_trade_count'] else None,'entrant_volume_share':c['entrant_fill_volume']/c['market_volume'] if c['market_volume'] else None,'market_volume':c['market_volume'],'bg_rejected':c['bg_rejected'],'nonmaker_rejected':c['nonmaker_rejected'],'nonmaker_stock_zero_delta':b['stock_zero']-common['stock_zero'],'nonmaker_available_zero_delta':b['stock_available_zero']-common['stock_available_zero'],'nonmaker_net_inventory':b['total_stock']-common['total_stock'],'nonmaker_cash_delta':b['cash_total']-common['cash_total'],'end_nonmaker_balances':b,'start_nonmaker_balances':common,'pre_ask_levels':len(q['ask_levels']),'pre_ask_depth':depth(q),'pre_spread':spread(q),'pre_ask':p(q,'best_ask'),'limit':a['limit'],'horizons':{},'rejection_reasons':a['rejection_reasons']}
   for t,z in zip(a['rows'],h['rows']):
    v,w=t['snapshot'],z['snapshot'];k=t['offset']
    row['horizons'][k]={'ask_impact':diff(p(v,'best_ask'),p(w,'best_ask')),'mid_impact':diff(mid(v),mid(w)),'last_impact':diff(v['last_price_ticks'],w['last_price_ticks']),'spread_impact':diff(spread(v),spread(w)),'spread':spread(v),'ask_depth':depth(v),'ask_depth_impact':depth(v)-depth(w),'ask_missing':not v['best_ask'],'absolute_volume_diff':t['total_volume']-z['total_volume']}
   rows.append(row)
res={}
for profile in ('x1','x4','x16'):
 res[profile]={}
 for arm in ('hold','full'):
  r=[x for x in rows if x['profile']==profile and x['arm']==arm]
  d={k:summary([x[k] for x in r]) for k in ('actual_qty','fee','notional','cash','bg_volume','bg_trades','bg_mean_size','nonmaker_trade_volume','nonmaker_trade_count','nonmaker_mean_size','entrant_volume_share','market_volume','bg_rejected','nonmaker_rejected','nonmaker_stock_zero_delta','nonmaker_available_zero_delta','nonmaker_net_inventory','nonmaker_cash_delta','pre_ask_levels','pre_ask_depth','pre_spread')}
  d['horizons']={h:{v:summary([x['horizons'][h][v] for x in r]) for v in ('ask_impact','mid_impact','last_impact','spread_impact','spread','ask_depth','ask_depth_impact','absolute_volume_diff')}|{'ask_missing':sum(x['horizons'][h]['ask_missing'] for x in r)} for h in (0,1,4,12)}
  res[profile][arm]=d
print(json.dumps({'summary':res,'individual':rows,'failed':[x for x in xs if 'error' in x]},indent=2,sort_keys=True))

