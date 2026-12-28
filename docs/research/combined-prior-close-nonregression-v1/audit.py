"""Read-only independent durable trade marks and finite balances; no source edits."""
import pathlib,json,sys,hashlib,collections,statistics,math
from contextlib import closing
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.participants.service import RunManager
P=pathlib.Path('/tmp/mw-anchor-nonregression')
variant,seed,arm=sys.argv[1:4];p=P/variant
root=p/f'{seed}-{arm}'; path=p/f'{seed}-{arm}.trace.jsonl'
with path.open() as f:
    head=json.loads(next(f)); obs={x['tick']:x for x in map(json.loads,f)}
with (p/f'{seed}-{arm}.background.jsonl').open() as f:
    roster=json.loads(next(f))['roster']; bgs=[json.loads(x) for x in f]
roles={t['participant_id']:t['role'] for t in roster};roles['entrant']='entrant'
assert len(bgs)==180 and [x['tick'] for x in bgs]==list(range(121,301))
man=json.loads((root/'market-manifest.json').read_text())
initial={q['instrument_id']:q['initial_price_ticks'] for q in man['instruments']}
cash={t['participant_id']:t['cash_minor'] for t in man['participants']}
inv={t['participant_id']:collections.Counter(t['positions']) for t in man['participants']}
assert set(cash)==set(roles)
state={};checks=0;formal=[];formal_volume=0;turnover=0;last_seen=-1
role_volume=collections.Counter();role_counts=collections.Counter();role_submission_n=collections.Counter();role_rejections=collections.Counter();role_submission_quantity=collections.defaultdict(list)
mincash=min(cash.values());mininv=0;fees=0
def verify(tick):
    global checks
    if tick not in obs:return
    for q in obs[tick]['quotes']:
        s=q['instrument_id'];st=state.get(s)
        if st is None:
            if q['last_trade_tick'] is not None or q['cumulative_volume']!=0:raise ValueError(('unexpected mark',tick,s))
        else:
            for k in ['last_price_ticks','last_trade_tick','open_price_ticks','high_price_ticks','low_price_ticks','cumulative_volume','cumulative_turnover_minor']:
                if q[k]!=st[k]:raise ValueError(('mismatch',tick,s,k,q[k],st[k]))
        checks+=1
with closing(_HybridReadStore(root/'market.sqlite3')) as store:
    for e in store.iter_timeline('economic-trial',include_trades=True):
        tick=e['tick']
        if tick!=last_seen:
            verify(last_seen);last_seen=tick
        if tick>=121 and e['event_type']=='submit_order':
            r=roles[e['participant_id']];role_submission_n[r]+=1
            if not e['accepted']:role_rejections[r]+=1
            role_submission_quantity[r].append(e['payload']['quantity'])
        for v in e.get('trades',[]):
            s=v['instrument_id'];z=v['price_ticks'];n=v['quantity']
            buyer,seller=v['buyer_id'],v['seller_id'];notional=n*z;fee=notional*man['fee_bps']//10000
            cash[buyer]-=notional+fee;cash[seller]+=notional-fee
            inv[buyer][s]+=n;inv[seller][s]-=n
            mincash=min(mincash,cash[buyer],cash[seller]);mininv=min(mininv,inv[buyer][s],inv[seller][s]);fees+=fee*2
            if mincash<0 or mininv<0:raise ValueError(('negative trade-settled cash/inventory',tick,s))
            if tick>=121:
                formal.append(n);formal_volume+=n;turnover+=notional
                for pid in (buyer,seller):role_volume[roles[pid]]+=n;role_counts[roles[pid]]+=1
            if s not in state:state[s]=dict(open_price_ticks=initial[s],high_price_ticks=initial[s],low_price_ticks=initial[s],cumulative_volume=0,cumulative_turnover_minor=0)
            st=state[s];st.update(last_price_ticks=z,last_trade_tick=v['executed_at'],high_price_ticks=max(z,st['high_price_ticks']),low_price_ticks=min(z,st['low_price_ticks']))
            st['cumulative_volume']+=n;st['cumulative_turnover_minor']+=n*z
    verify(last_seen)
    run=RunManager(store).get_run('economic-trial')
    for pid in cash:
        q=run.account(pid)
        assert q.cash_minor==cash[pid],(pid,q.cash_minor,cash[pid])
        assert {s:v for s,v in q.positions.items() if v}=={s:v for s,v in inv[pid].items() if v},pid
        assert q.available_cash_minor>=0 and all(q.available_position(s)>=0 for s in q.positions)
assert checks==3600
def quantities(v):
    s=sorted(v)
    if not s:return None
    return dict(n=len(s),mean=statistics.mean(s),median=statistics.median(s),p90=s[max(0,math.ceil(.9*len(s))-1)],p99=s[max(0,math.ceil(.99*len(s))-1)],one_share_fraction=sum(x==1 for x in s)/len(s),max=max(s))
sizing=collections.defaultdict(collections.Counter)
for x in bgs:
 for role,counters in x.get('role_sizing_audit',{}).items():sizing[role].update(counters)
print(json.dumps(dict(seed=int(seed),arm=arm,variant=variant,quote_trade_marks_verified=checks,formal_trade_rows=len(formal),formal_volume=formal_volume,formal_turnover_minor=turnover,trade_quantities=quantities(formal),role_volume=role_volume,role_counts=role_counts,role_submission_counts=role_submission_n,role_rejections=role_rejections,role_submission_quantities={k:quantities(v) for k,v in role_submission_quantity.items()},min_trade_settled_cash_minor=mincash,min_trade_settled_inventory=mininv,all_accounts_terminal_exact=True,sizing_audit=sizing,trace_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),db_sha256=hashlib.sha256((root/'market.sqlite3').read_bytes()).hexdigest(),ledger_sha256=hashlib.sha256((root/'private-network-ledger.jsonl').read_bytes()).hexdigest(),traded_history_sha256=hashlib.sha256((root/'public-traded-history.json').read_bytes()).hexdigest(),roster_sha256=hashlib.sha256(json.dumps(roster,sort_keys=True,separators=(',',':')).encode()).hexdigest())))
