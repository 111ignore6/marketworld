"""Frozen independent entrant A: reference-aware, liquidity-constrained portfolio.
Public contract only. No market tuning. All monetary calculations integer ticks/minor.
"""
import os,json,time,urllib.request,urllib.error,sys,math,collections
URL=os.environ['MW_PRODUCT_URL'].rstrip('/')
TOKEN=os.environ['MW_PRODUCT_ENTRANT_TOKEN']
def call(path,method='GET',obj=None,extra=None):
    headers={'Authorization':'Bearer '+TOKEN,'Accept':'application/json'}
    if obj is not None: headers['Content-Type']='application/json'
    if extra: headers.update(extra)
    req=urllib.request.Request(URL+path,data=None if obj is None else json.dumps(obj,separators=(',',':')).encode(),headers=headers,method=method)
    try:
        with urllib.request.urlopen(req,timeout=12) as f:
            data=f.read()
            return f.status,json.loads(data) if data else None
    except urllib.error.HTTPError as e:
        raw=e.read()
        return e.code,json.loads(raw) if raw else None
def log(kind,**kw): print(json.dumps(dict(kind=kind,**kw),ensure_ascii=False,separators=(',',':')),flush=True)
def wait(path,method='GET',obj=None,extra=None,transient=(204,409),timeout=480):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        s,b=call(path,method,obj,extra)
        if s==200 or s==202:return b
        if s not in transient:raise RuntimeError((path,s,b))
        time.sleep(.025)
    raise TimeoutError(path)
def refmap(world):
    v=world.get('reference_ticks',[])
    if isinstance(v,dict):return {str(k):int(x) for k,x in v.items() if x}
    return {str(k):int(x) for k,x in v if x}
def quote(instrument,side):
    v=instrument.get(side)
    if not v:return None
    return (int(v[0]),int(v[1]))
def posmap(account):
    return {str(p['instrument_id']):(int(p['quantity']),int(p.get('reserved_quantity',0))) for p in account.get('positions',[])}
def policy(w,state):
    r=int(w['round']); a=w['observation']['account']; p=posmap(a)
    refs=refmap(w['world'])
    instruments={str(x['instrument_id']):x for x in w['observation']['instruments']}
    profiles={str(x['symbol']):x.get('industry','') for x in w.get('public_company_profiles',[])}
    cash=int(a['available_cash_minor'])
    equity=int(a['cash_minor'])+sum(q*refs.get(s,0) for s,(q,_) in p.items())
    for s,v in refs.items():
        h=state['history'][s]; h.append(v)
    # Conservative score uses public reference discount, recent reference change,
    # actual visible bid/ask spread; no hidden scenario labels or oracle.
    candidates=[]
    for s,x in instruments.items():
        b,z=quote(x,'best_bid'),quote(x,'best_ask')
        fv=refs.get(s)
        if not b or not z or not fv or x.get('trading_halted') or b[0]<=0 or z[0]<b[0]:continue
        h=state['history'][s]
        old=h[-min(len(h),25)]
        trend=(fv/old-1) if old else 0.0
        discount=(fv-z[0])/fv
        spread=(z[0]-b[0])/fv
        score=discount+0.20*trend-0.30*spread
        candidates.append((score,s,b,z,discount,trend,spread))
    candidates.sort(key=lambda x:(-x[0],x[1]))
    rank={x[1]:x for x in candidates}
    actions=[]; rationale=[]
    def submit(s,side,price,q,reason):
        if q<=0 or price<=0:return
        actions.append(dict(kind='submit',order_id=f'a-{r}-{len(actions)+1}',instrument_id=s,side=side,price_ticks=price,quantity=q))
        rationale.append(dict(symbol=s,side=side,quantity=q,price=price,reason=reason))
    # Only marketable visible liquidity is requested (never assume execution).
    # Rebalance six times per week-ish; risk exits every decision, ending liquidation
    # over multiple windows. No order accumulation across windows.
    active=w.get('own_orders',[])
    for o in active:
        oid=o.get('order_id')
        if oid and len(actions)<16:
            actions.append(dict(kind='cancel',order_id=oid))
            rationale.append(dict(reason='cancel_unfilled',order_id=oid))
    if len(actions):return actions,rationale
    for s,(q,reserve) in sorted(p.items()):
        if q-reserve<=0 or s not in rank:continue
        value,s,b,z,d,t,sp=rank[s]
        exit_rule=r>=171 or (b[0]>refs[s]*1.004 and q>0) or t<-.025 or (r%6==1 and value<-.008)
        if exit_rule:
            qty=min(q-reserve,b[1],max(1,int(equity*.05/b[0])))
            submit(s,'sell',b[0],qty,'terminal_liquidity' if r>=171 else 'value_or_trend_exit')
    if r>=171 or r%6!=1:return actions[:16],rationale[:16]
    invested=sum(q*refs.get(s,0) for s,(q,_) in p.items())
    target=max(0,int(.32*equity)-invested)
    remaining=min(cash*99//100,target)
    sector={}
    for s,(q,_) in p.items():
        k=profiles.get(s,'UNKNOWN');sector[k]=sector.get(k,0)+q*refs.get(s,0)
    buys=0
    for score,s,b,z,d,t,sp in candidates:
        if buys>=4 or len(actions)>=16:break
        if any(x.get('instrument_id')==s for x in actions):continue
        # Take a small diversified position when attractive relative to other
        # securities even if the reference discount is modest; avoid wide spreads.
        if sp>.015 or d<-.008 or t<-.025:continue
        price,depth=z;held=p.get(s,(0,0))[0]
        industry=profiles.get(s,'UNKNOWN')
        allowance=min(remaining,int(.065*equity)-held*refs[s],int(.16*equity)-sector.get(industry,0),int(.035*equity))
        qty=min(depth,max(0,allowance//(price+max(1,price//1000))))
        if qty<1:continue
        submit(s,'buy',price,qty,'public_reference_relative_value')
        cost=qty*(price+max(1,price//1000));remaining-=cost
        sector[industry]=sector.get(industry,0)+qty*price;buys+=1
    return actions,rationale
def main():
    contract=wait('/contract');log('contract',data=contract)
    hist=wait('/history');log('history',data=hist)
    state={'history':collections.defaultdict(lambda:collections.deque(maxlen=30))}
    ack=wait('/ready','POST',extra={'X-MarketWorld-Terminal-Ack':'v1'});log('ready',data=ack)
    for expected in range(1,181):
        w=wait('/window')
        if int(w['round'])!=expected:raise RuntimeError(('unexpected_round',expected,w['round']))
        start=time.monotonic()
        act,why=policy(w,state)
        if len(act)>int(w['max_actions']):act=act[:int(w['max_actions'])]
        msg=dict(protocol=w['protocol'],round=expected,observed_revision=w['observation']['market_revision'],actions=act)
        s,res=call('/decision','POST',msg)
        log('decision',window=w,decision=msg,reason=why,http=s,response=res,processing_seconds=time.monotonic()-start)
        if s!=202:raise RuntimeError(('decision rejected',expected,s,res))
    final=wait('/terminal');log('terminal',data=final)
    s,res=call('/terminal-ack?completed_rounds=180','POST');log('terminal_ack',http=s,data=res)
    if s not in (200,202):raise RuntimeError(('terminal ack',s,res))
if __name__=='__main__':main()
