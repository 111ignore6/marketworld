"""Supplemental signed activity requested independently; no metric gate change."""
import pathlib,json,sys,collections
from contextlib import closing
from marketworld.storage.hybrid_recovery import _HybridReadStore
P=pathlib.Path('/tmp/mw-anchor-nonregression')
variant,seed,scenario=sys.argv[1:4];p=P/variant;root=p/f'{seed}-{scenario}'
with (p/f'{seed}-{scenario}.background.jsonl').open() as f:roster=json.loads(next(f))['roster']
roles={t['participant_id']:t['role'] for t in roster};roles['entrant']='entrant'
actors=collections.defaultdict(collections.Counter);role=collections.defaultdict(collections.Counter)
manifest=json.loads((root/'market-manifest.json').read_text()); holdings={t['participant_id']:collections.Counter(t['positions']) for t in manifest['participants']}
by_actor={t['participant_id']:t for t in roster}
opening_formal=None
with closing(_HybridReadStore(root/'market.sqlite3')) as store:
 for e in store.iter_timeline('economic-trial',include_trades=True):
    if e['tick']>=121 and opening_formal is None:opening_formal={p:h.copy() for p,h in holdings.items()}
    for t in e.get('trades',[]):
        holdings[t['buyer_id']][t['instrument_id']]+=t['quantity'];holdings[t['seller_id']][t['instrument_id']]-=t['quantity']
    if e['tick']<121:continue
    if e['event_type']=='submit_order' and e['accepted']:
        pid=e['participant_id'];s=e['payload']['side'];q=e['payload']['quantity']
        for c in (actors[pid],role[roles[pid]]):c['submit_'+s]+=1;c['submit_qty_'+s]+=q
    for t in e.get('trades',[]):
        for pid,s in [(t['buyer_id'],'buy'),(t['seller_id'],'sell')]:
            for c in (actors[pid],role[roles[pid]]):c['fill_'+s]+=1;c['fill_qty_'+s]+=t['quantity']
by_role={}
for r in role:
    members=[pid for pid,v in roles.items() if v==r]
    one_way=sum(actors[p]['submit_sell']==0 and actors[p]['submit_buy']>0 for p in members)
    one_way_sell=sum(actors[p]['submit_buy']==0 and actors[p]['submit_sell']>0 for p in members)
    by_role[r]={'members':len(members),'zero_final_assigned_inventory_actors':sum(holdings[p][by_actor[p]['symbol']]==0 for p in members if p in by_actor),'formal_opening_assigned_inventory':sum(opening_formal[p][by_actor[p]['symbol']] for p in members if p in by_actor),'final_assigned_inventory':sum(holdings[p][by_actor[p]['symbol']] for p in members if p in by_actor),'buy_only_actors':one_way,'sell_only_actors':one_way_sell,'inactive_actors':sum(not actors[p]['submit_sell'] and not actors[p]['submit_buy'] for p in members),**role[r]}
print(json.dumps(dict(seed=int(seed),scenario=scenario,variant=variant,by_role=by_role)))
