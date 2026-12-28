import json,statistics as st,collections
from pathlib import Path
R=Path('/tmp/mw-momentum-anchor/results');status=json.loads((R/'status.json').read_text());xs=[json.loads((R/str(k['seed'])/'summary.json').read_text()) for k in status if k.get('success')]
def sign(v):return (v>0)-(v<0) if v is not None else None
def summarize(vs):
 a=[v for v in vs if v is not None]
 return {'n':len(a),'min':min(a) if a else None,'median':st.median(a) if a else None,'max':max(a) if a else None}
def counts_sign(y,k):return collections.Counter(str(sign(x[k])) for x in y)
def ratio(x,y):return x/y if y else None
res={};per=[]
for profile in ('old','sizing-only','anchor-only','both'):
 roles={};p=[]
 for x in xs:
  q=x['profiles'][profile];m=q['momentum_records'];assert q['replay'] and q['anchor_provenance_verified']==[120,144]
  prev=None;spreads=[];abs_move=[];missing=0;untraded=0;priceobs=0
  for row in q['tape']:
   for s,v in row['surface'].items():
    priceobs+=1
    if v['bid'] and v['ask']:spreads.append(v['ask'][0]-v['bid'][0])
    else:missing+=1
    if v['last_tick'] is None:untraded+=1
    if prev and prev[s]['last'] and v['last']:
     abs_move.append(abs(v['last']/prev[s]['last']-1)*10000)
   prev=row['surface']
  byday=[]
  for day in (1,2):
   mm=[v for v in m if (v['tick']-121)//24+1==day]
   a=q['anchors'][day-1]
   byday.append({'day':day,'anchor_missing':sum(v['price_ticks'] is None for v in a['mapping'].values()),'anchor_carried':sum(v['last_trade_tick'] is not None and v['last_trade_tick']<(120 if day==1 else 121) for v in a['mapping'].values()),'signals':counts_sign(mm,'chosen_signal'),'requested_side':collections.Counter(v['durable_request']['side'] if v['durable_request'] else 'none' for v in mm)})
  opposed=sum(sign(y['old_signal']) in (-1,1) and sign(y['prior_signal'])==-sign(y['old_signal']) for y in m)
  comparable=sum(sign(y['old_signal']) in (-1,1) and sign(y['prior_signal']) in (-1,1) for y in m)
  record={'seed':x['seed'],'profile':profile,'role_stats':q['role_ledger_stats'],'momentum_signal_counts':counts_sign(m,'chosen_signal'),'momentum_requests':collections.Counter(y['durable_request']['side'] if y['durable_request'] else 'none' for y in m),'counterfactual_same_snapshot_opposed':opposed,'counterfactual_same_snapshot_nonzero_comparable':comparable,'momentum_actor_windows':len(m),'byday':byday,'market_volume':q['counts']['market_volume'],'market_trades':q['counts']['market_trades'],'mean_fill_size':ratio(q['counts']['market_volume'],q['counts']['market_trades']),'background_rejected':q['background_totals']['rejected'],'median_spread':st.median(spreads) if spreads else None,'missing_book_share':missing/priceobs,'never_traded_share':untraded/priceobs,'median_abs_last_move_bps':st.median(abs_move) if abs_move else None,'nonzero_last_move_share':ratio(sum(z>0 for z in abs_move),len(abs_move)),'momentum_stock_delta':q['final_balances']['momentum']['stock']-q['prefix_balances']['momentum']['stock'],'momentum_cash_delta':q['final_balances']['momentum']['cash']-q['prefix_balances']['momentum']['cash'],'momentum_zero_available_stock_delta':q['final_balances']['momentum']['zero_available_stock']-q['prefix_balances']['momentum']['zero_available_stock']}
  per.append(record);p.append(record)
  for role,d in q['role_ledger_stats'].items():
   roles.setdefault(role,collections.Counter()).update(d)
 res[profile]={'role_totals':roles,'signal_counts':sum((collections.Counter(z['momentum_signal_counts']) for z in p),collections.Counter()),'request_counts':sum((collections.Counter(z['momentum_requests']) for z in p),collections.Counter()),'same_snapshot_noise_free_opposed':sum(z['counterfactual_same_snapshot_opposed'] for z in p),'same_snapshot_comparable':sum(z['counterfactual_same_snapshot_nonzero_comparable'] for z in p),'metrics':{k:summarize([z[k] for z in p]) for k in ('market_volume','market_trades','mean_fill_size','background_rejected','median_spread','missing_book_share','never_traded_share','median_abs_last_move_bps','nonzero_last_move_share','momentum_stock_delta','momentum_cash_delta','momentum_zero_available_stock_delta')}}
pairs={}
for baseline,new in (('old','anchor-only'),('sizing-only','both')):
 rows=[]
 for x in xs:
  a={ (z['actor'],z['tick']):z for z in x['profiles'][baseline]['momentum_records']};b={(z['actor'],z['tick']):z for z in x['profiles'][new]['momentum_records']}
  assert set(a)==set(b)
  opposite=both_nonzero=actual_opposite=actual_both=0;trans=collections.Counter()
  for k,aa in a.items():
   bb=b[k];sa=sign(aa['chosen_signal']);sb=sign(bb['chosen_signal'])
   trans[f'{sa}->{sb}']+=1
   if sa in (-1,1) and sb in (-1,1):
    both_nonzero+=1;opposite+=int(sa!=sb)
   ra=aa['durable_request'];rb=bb['durable_request']
   if ra and rb:actual_both+=1;actual_opposite+=int(ra['side']!=rb['side'])
  rows.append({'seed':x['seed'],'actor_windows':len(a),'signal_comparable':both_nonzero,'signal_opposed':opposite,'signal_transitions':trans,'actual_request_comparable':actual_both,'actual_request_opposed':actual_opposite})
 pairs[baseline+'->'+new]={'individual':rows,'total_actor_windows':sum(r['actor_windows'] for r in rows),'signal_comparable':sum(r['signal_comparable'] for r in rows),'signal_opposed':sum(r['signal_opposed'] for r in rows),'actual_request_comparable':sum(r['actual_request_comparable'] for r in rows),'actual_request_opposed':sum(r['actual_request_opposed'] for r in rows),'signal_transitions':sum((r['signal_transitions'] for r in rows),collections.Counter())}
print(json.dumps({'summary':res,'paired_switches':pairs,'individual':per,'failed':[a for a in status if not a.get('success')]},indent=2,sort_keys=True))

