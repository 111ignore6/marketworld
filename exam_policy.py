"""Frozen known-seed exam comparator, stdin/stdout only for decisions."""
import importlib.util,json,sys
from pathlib import Path
p=Path(__file__).resolve().parent/'examples/entrants/economic_baseline.py'
spec=importlib.util.spec_from_file_location('baseline',p); m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
arm,trace=sys.argv[1:];assert arm in ('full-react','graded-risk','hold')
baseline=m.Baseline('buy-hold',42)
profiles={};event=None;trigger=None;correction=None;initial={};target={};pending={}
def position(obs):
 return {p['instrument_id']:p for p in obs['account']['positions']}
with open(trace,'x',encoding='utf8') as f:
 for line in sys.stdin:
  req=json.loads(line); obs=req['observation'];world=req['world'];n=req['round'];pos=position(obs)
  for p in req.get('public_company_profiles',[]):profiles[p['symbol']]=p['industry']
  if trigger is None:
   negative=[x for x in world['news'] if x['signal_bps']<0 and not x.get('corrects_event_id')]
   if negative:
    assert len(negative)==1
    event=negative[0];trigger=n
    initial={s:pos.get(s,{}).get('quantity',0) for s,v in profiles.items() if v==event['industry']}
    assert len(initial)==4
    ratio=0 if arm=='hold' else (2500 if arm=='graded-risk' and event['unverified'] else 10000)
    target={s:q-q*ratio//10000 for s,q in initial.items()}
  if event and correction is None and any(x.get('corrects_event_id')==event['event_id'] for x in world['news']):
   correction=n
  if trigger is None:
   reply=baseline.decide(req)
  else:
   actions=[];cash=obs['account']['available_cash_minor']
   rules=req['trading_rules'];fee=rules['fee_bps']
   # Freeze all arms' initial build on event, including hold. Explicit bounded rebalance.
   desired=initial if correction is not None else target
   epoch=correction if correction is not None else trigger
   if n<epoch+6 and arm!='hold':
    for s,wanted in sorted(desired.items()):
     p=pos.get(s,{});qty=p.get('quantity',0);available=p.get('available_quantity',0)
     if qty==wanted:continue
     q=next(i for i in obs['instruments'] if i['instrument_id']==s)
     if q['trading_halted']:continue
     side='sell' if qty>wanted else 'buy';b=q['best_bid'] if side=='sell' else q['best_ask']
     if not b:continue
     price,depth=b;lot=rules['lot_sizes'][s]
     # All prior orders at observable top, no inferred execution.
     if p.get('reserved_quantity',0):
      oid=pending.get(s)
      if oid:actions.append({'kind':'cancel','order_id':oid})
      continue
     count=min(abs(qty-wanted),depth,available if side=='sell' else abs(qty-wanted))
     if side=='buy':count=m._affordable(cash,price,count,lot,fee);cash-=m._cost(price,count,fee)
     count=count//lot*lot
     if count:
      oid=f'exam-{n}-{s}';pending[s]=oid
      actions.append({'kind':'submit','order_id':oid,'instrument_id':s,'side':side,'price_ticks':price,'quantity':count})
   assert len(actions)<=req['max_actions']
   reply={'protocol':req['protocol'],'round':n,'observed_revision':obs['market_revision'],'actions':actions}
  # Archive only public evidence and synthetic entrant own decisions/fill summary.
  fills=[{k:x[k] for k in ('sequence','trade_index','instrument_id','side','order_id','price_ticks','quantity','executed_at')} for x in req['execution_updates']['fills']]
  record={'round':n,'day':world['day'],'window':world['window'],'news':world['news'],'trigger':trigger,'correction':correction,'selected_sector':event['industry'] if event else None,'initial_sector_quantity':initial,'risk_target_quantity':target,'actions':reply['actions'],'prior_receipt_count':len(req['previous_receipts']),'prior_accepted':sum(x['accepted'] for x in req['previous_receipts']),'own_fills':fills,'own_fill_backlog':req['execution_updates']['has_more']}
  f.write(json.dumps(record,separators=(',',':'))+'\n');f.flush()
  print(json.dumps(reply,separators=(',',':')),flush=True)
