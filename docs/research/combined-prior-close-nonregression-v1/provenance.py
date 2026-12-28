import pathlib,sys,json,collections,hashlib
from contextlib import closing
from marketworld.storage.hybrid_recovery import _HybridReadStore
p=pathlib.Path('/tmp/mw-anchor-nonregression/candidate');seed,scenario=sys.argv[1:3];stem=f'{seed}-{scenario}'
data=json.loads((p/(stem+'.anchors.json')).read_text());anchors={int(k)-1:v for k,v in data['anchors'].items()}
with (p/(stem+'.background.jsonl')).open() as f:roster=json.loads(next(f))['roster']
actors={r['participant_id']:hashlib.sha256(r['participant_id'].encode()).hexdigest()[:12] for r in roster if r['role']=='momentum'}
with (p/(stem+'.trace.jsonl')).open() as f:head=json.loads(next(f));obs={r['tick']:r for r in map(json.loads,f)}
closed={};marks={};requests={};checked=0
with closing(_HybridReadStore(p/stem/'market.sqlite3')) as store:
 for row in store.iter_timeline('economic-trial',include_trades=True):
  tick=row['tick']
  for b,mp in anchors.items():
   if b<tick and b not in closed:
    for sym,v in mp.items():
     assert v['completed_through_tick']==b and (v['price_ticks'],v['last_trade_tick'])==marks.get(sym,(None,None));checked+=1
    closed[b]=True
  for tr in row['trades']:marks[tr['instrument_id']]=(tr['price_ticks'],tr['executed_at'])
  if tick>=121 and row['event_type']=='submit_order' and row['participant_id'] in actors:
   key=(actors[row['participant_id']],tick);assert key not in requests
   requests[key]=dict(side=row['payload']['side'],quantity=row['payload']['quantity'],accepted=row['accepted'])
assert checked==600
stats=collections.defaultdict(collections.Counter)
for r in data['records']:
 key=(r['actor'],r['tick']);q=requests.pop(key,None);r['request']=q
 assert r['prior']==anchors[120+((r['tick']-121)//6)*6][r['symbol']]
 assert r['last_tick'] is None or r['last_tick']<=r['tick']
 if q:assert q['side']==r['side'] and r['signal'] and ((q['side']=='buy')==(r['signal']>0))
 if not r['signal']:assert q is None
 day,win=[obs[r['tick']]['world'][k] for k in ('day','window')]
 role=head['industry'][r['symbol']];periods=['all']
 if scenario=='supply_crisis' and role=='materials' and 7<=day<=14:periods.append('material_after_release')
 if scenario=='information_noise' and role=='energy' and (2,4)<=(day,win)<(5,2):periods.append('energy_rumor')
 for per in periods:
  c=stats[per];c['actor_windows']+=1;c['positive' if r['signal'] and r['signal']>0 else 'negative' if r['signal'] and r['signal']<0 else 'zero_or_missing']+=1
  c['request_'+q['side'] if q else 'no_request']+=1
  c['old_positive']+=int(r['old_signal']>0)
  decline=r['last'] is not None and r['prior']['price_ticks'] is not None and r['last']<r['prior']['price_ticks']
  c['raw_decline']+=int(decline)
  if decline:c['decline_'+q['side'] if q else 'decline_no_request']+=1
  if q:c['submitted_qty_'+q['side']]+=q['quantity'];c['rejected']+=int(not q['accepted'])
assert not requests
data['stats']=stats;data['verified_anchor_marks']=checked
(p/(stem+'.provenance.json')).write_text(json.dumps(data,separators=(',',':')))
print(json.dumps(dict(seed=seed,scenario=scenario,verified=checked,stats=stats)))
