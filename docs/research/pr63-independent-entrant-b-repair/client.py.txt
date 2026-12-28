"""Participant B: diversified reference-discount + public-news risk policy.

Precommitted policy; no access to operator state or future truth. Uses no RNG.
"""
import os, time, json, http.client, math, hashlib
from urllib.parse import urlencode, urlsplit
from collections import defaultdict, deque
BASE = os.environ["MW_PRODUCT_URL"].rstrip("/")
TOKEN = os.environ["MW_PRODUCT_ENTRANT_TOKEN"]
PROTOCOL = "marketworld-economic-window-v1"
counter = 0
hist = defaultdict(lambda: deque(maxlen=12))
signals = {}
peak = 0
def emit(kind, **data):
    print(json.dumps({"kind":kind,**data},separators=(",",":")),flush=True)
ORIGIN = urlsplit(BASE)
if ORIGIN.scheme not in ("http","https") or not ORIGIN.hostname or ORIGIN.username or ORIGIN.password or ORIGIN.path or ORIGIN.query or ORIGIN.fragment:
    raise ValueError("expected one exact HTTP(S) origin")
connection = None
transport_exceptions = (OSError, http.client.IncompleteRead)
def close_transport():
    global connection
    if connection is not None:
        connection.close()
        connection=None
def call(path, method="GET", body=None, auth=True, extra=None, deadline=None):
    """One request, one origin, fully drain response before reuse. Never redirects."""
    global connection
    if not path.startswith("/") or path.startswith("//"): raise ValueError("expected relative route")
    timeout=5.0 if deadline is None else min(5.0,deadline-time.monotonic())
    if timeout<=0: raise TimeoutError("original request deadline elapsed")
    headers={"Accept":"application/json"}
    if auth: headers["Authorization"]="Bearer "+TOKEN
    if extra: headers.update(extra)
    data=None
    if body is not None:
        data=json.dumps(body,separators=(",",":")).encode()
        headers["Content-Type"]="application/json"
    if method=="POST" and data is None: data=b""
    cls=http.client.HTTPConnection if ORIGIN.scheme=="http" else http.client.HTTPSConnection
    if connection is None:
        connection=cls(ORIGIN.hostname,ORIGIN.port,timeout=timeout)
    connection.timeout=timeout
    if connection.sock is not None: connection.sock.settimeout(timeout)
    try:
        connection.request(method,path,body=data,headers=headers)
        response=connection.getresponse()
        code=response.status; raw=response.read()
        if response.will_close: close_transport()
        if not raw: return code,None
        try: value=json.loads(raw)
        except ValueError:
            if code<400: raise
            value=raw.decode(errors="replace")
        return code,value
    except BaseException:
        close_transport()
        raise
def wait(path, codes, auth=True, timeout=180):
    limit=time.monotonic()+timeout
    delay=.025 if path=="/window" else .100
    last=None
    while time.monotonic()<limit:
        try:
            code,obj=call(path,auth=auth,deadline=limit)
            if code in codes: return obj
            if code not in (204,409,503): raise RuntimeError((path,code,obj))
            last=(code,obj)
            if path!="/window": delay=min(.250,delay*1.5)
            else: delay=.025
        except transport_exceptions as exc:
            last=(type(exc).__name__,str(exc))
            delay=min(.250,max(.025,delay*2))
        remaining=limit-time.monotonic()
        if remaining>0: time.sleep(min(delay,remaining))
    raise TimeoutError((path,last))
def action_id():
    global counter
    counter+=1
    return f"B-{counter:06d}"
def choose(w):
    global peak
    n=w["round"]
    o=w["observation"]; a=o["account"]; world=w["world"]
    refs=dict(world["reference_ticks"])
    profiles={p["symbol"]:p.get("industry") for p in w["public_company_profiles"]}
    instruments={i["instrument_id"]:i for i in o["instruments"]}
    pos={p["instrument_id"]:p for p in a["positions"]}
    cash=int(a["available_cash_minor"])
    # Public signals persist for eighteen decision windows, correction cancels immediately.
    for e in world.get("news",[]):
        if e.get("corrects_event_id"): signals.pop(e["corrects_event_id"],None)
        if e.get("event_id") and not e.get("corrects_event_id"):
            signals[e["event_id"]]=(n,n+18,e.get("industry"),float(e.get("signal_bps",0)),bool(e.get("unverified")))
    for k,v in list(signals.items()):
        if n>v[1]: signals.pop(k)
    # Midpoint for mark and score; use actual executable side/size for orders.
    candidates=[]; vals={}
    for sym,i in instruments.items():
        bid,ask=i.get("best_bid"),i.get("best_ask"); last=i.get("last_price_ticks")
        if bid and ask: mark=(bid[0]+ask[0])/2
        else: mark=last or refs.get(sym,0)
        vals[sym]=mark
        if mark>0: hist[sym].append(mark)
        if not bid or not ask or i.get("trading_halted") or not refs.get(sym): continue
        spread=(ask[0]-bid[0])/max(mark,1)
        if spread>0.035: continue
        momentum=(mark/hist[sym][0]-1) if len(hist[sym])>=4 else 0
        news=0
        for start,end,ind,bps,rumor in signals.values():
            if ind==profiles.get(sym) or ind in ("all","market"):
                news+=(bps/10000)*(0.15 if rumor else .45)*(end-n+1)/19
        discount=refs[sym]/ask[0]-1
        # Avoid overreaction to momentum, prefer executable discounts and costs.
        score=discount+.25*momentum-1.5*spread+news
        candidates.append((score,sym,news,discount,spread))
    equity=int(a["cash_minor"])+sum(p["quantity"]*vals.get(s,0) for s,p in pos.items())
    peak=max(peak,equity)
    dd=(peak-equity)/max(peak,1)
    # Every 6 rounds following initial entry, or upon sufficiently adverse held news;
    # target eight names max, at most two per industry, 56% capital; cut risk if drawdown.
    selected=[]; inds=defaultdict(int)
    for score,sym,news,discount,spread in sorted(candidates,reverse=True):
        ind=profiles.get(sym)
        if inds[ind]>=2 or news<-.008 or score<-.014: continue
        selected.append(sym); inds[ind]+=1
        if len(selected)>=8: break
    adverse={s for _,s,news,_,_ in candidates if news<-.008 and s in pos}
    rebalance=(n==1 or n%6==1 or bool(adverse) or n>=175)
    if not rebalance: return [],{"equity_estimate":equity,"drawdown":dd,"reason":"hold between planned rebalances"}
    actions=[]; gross=0
    scoremap={s:score for score,s,*_ in candidates}
    cap=.07 if dd<=.035 else .035
    # Close residual positions near terminal; do not report hypothetical liquidation.
    terminal=n>=175
    target={} if terminal else {s:equity*cap for s in selected}
    for s,p in sorted(pos.items()):
        i=instruments.get(s,{}); bid=i.get("best_bid")
        quantity=int(p["quantity"])-int(p.get("reserved_quantity",0))
        if not bid or not quantity or i.get("trading_halted"): continue
        desired=math.floor(target.get(s,0)/bid[0])
        excess=quantity-desired
        if excess<=0: continue
        if s in selected and not terminal and excess*bid[0]<equity*.015: continue
        q=min(excess,max(1,bid[1]//3),max(1,int(equity*.025/bid[0])))
        if q>0:
            actions.append({"kind":"submit","order_id":action_id(),"instrument_id":s,"side":"sell","price_ticks":bid[0],"quantity":q})
        if len(actions)>=min(w.get("max_actions",16),12): break
    # Only use pre-decision available cash, do not presume proceeds from sales.
    if not terminal:
        for s in selected:
            if len(actions)>=min(w.get("max_actions",16),12): break
            i=instruments[s]; ask=i["best_ask"]
            qty=int(pos.get(s,{}).get("quantity",0))
            shortage=math.floor(target[s]/ask[0])-qty
            if shortage<=0 or shortage*ask[0]<equity*.012: continue
            q=min(shortage,max(1,ask[1]//3),max(0,int(equity*.025/ask[0])),max(0,int((cash-gross)/(ask[0]*1.01))))
            if q<=0: continue
            gross+=math.ceil(q*ask[0]*1.01)
            actions.append({"kind":"submit","order_id":action_id(),"instrument_id":s,"side":"buy","price_ticks":ask[0],"quantity":q})
    return actions,{"equity_estimate":equity,"drawdown":dd,"cash_available":cash,"selected":selected,"scores":scoremap,"adverse":sorted(adverse),"reason":"terminal liquidation attempt" if terminal else "scheduled/reference discount rebalance"}
def retry_pending(path, method="GET", body=None, deadline=None):
    """Only documented read/idempotent exact mutation endpoints may retry."""
    allowed=(method=="GET" and path.startswith("/private-fills?")) or (
        method=="POST" and (path=="/decision" or path.startswith("/terminal-ack?")))
    if not allowed or deadline is None: raise ValueError("not a supported pending retry route")
    retries=[];delay=.010
    # Body is never recomputed, only byte-identical JSON encoding of same object.
    while time.monotonic()<deadline:
        try:
            code,obj=call(path,method,body,deadline=deadline)
            if code!=409: return code,obj,retries
            retries.append({"status":code,"value":obj})
        except transport_exceptions as exc:
            retries.append({"status":None,"error":type(exc).__name__+": "+str(exc)})
            delay=min(.100,max(.020,delay*2))
        remaining=deadline-time.monotonic()
        if remaining>0: time.sleep(min(delay,remaining))
    return None,{"error":"original pending deadline elapsed"},retries
def receive_pages(w,deadline):
    update=w["execution_updates"]
    snap=update["snapshot"]
    assert snap["round"]==w["round"] and snap["observed_revision"]==w["observation"]["market_revision"]
    pages=[];retries=[];seen=set()
    cur=(update["next_sequence"],update["next_trade_index"])
    while update["has_more"]:
        if cur in seen or len(pages)>=63: raise RuntimeError("duplicate or excessive pending cursor")
        seen.add(cur)
        path="/private-fills?"+urlencode({"snapshot_id":snap["snapshot_id"],"round":snap["round"],
            "observed_revision":snap["observed_revision"],"sequence":cur[0],"trade_index":cur[1]})
        code,value,attempts=retry_pending(path,deadline=deadline)
        retries.extend({"cursor":cur,**attempt} for attempt in attempts)
        emit("private_fill_page",round=w["round"],cursor=cur,status=code,value=value,retries=attempts)
        if code!=200: raise RuntimeError(("private-fills",cur,code,value))
        pages.append(value)
        update=value
        cur=(update["next_sequence"],update["next_trade_index"])
    if snap["page_count"]!=len(pages)+1: raise RuntimeError(("page count",snap["page_count"],len(pages)+1))
    return pages,retries
def main():
    code,contract=call("/contract",auth=False)
    if code!=200: raise RuntimeError(("contract",code,contract))
    emit("contract",value=contract)
    h=wait("/history",{200},auth=False,timeout=300); emit("history",value=h)
    code,ready=call("/ready","POST",extra={"X-MarketWorld-Terminal-Ack":"v1"})
    emit("ready",status=code,value=ready)
    if code not in (200,202): raise RuntimeError(("ready",code,ready))
    completed=0
    while completed<180:
        w=wait("/window",{200},timeout=180)
        started=time.monotonic()
        if w["round"]<=completed:
            time.sleep(.025); continue
        if w["round"]!=completed+1: raise RuntimeError(("round gap",completed,w["round"]))
        try:
            pages,page_retries=receive_pages(w,started+1.8)
        except Exception as exc:
            emit("private_fills_error",window=w,error=repr(exc)); raise
        actions,reason=choose(w)
        body={"protocol":w["protocol"],"round":w["round"],"observed_revision":w["observation"]["market_revision"],"actions":actions}
        code,receipt,decision_retries=retry_pending("/decision","POST",body,deadline=started+1.8)
        emit("decision",window=w,body=body,reason=reason,status=code,receipt=receipt,
            private_fill_pages=pages,private_fill_retries=page_retries,decision_retries=decision_retries,
            client_round_elapsed_s=time.monotonic()-started)
        if code!=202: raise RuntimeError(("decision",code,receipt))
        completed+=1
    terminal=wait("/terminal",{200},timeout=180)
    digest=terminal["terminal_receipt_sha256"]
    calculated=hashlib.sha256(json.dumps({"version":"terminal-receipt-v2","plan_commitment":contract["plan_commitment"],
        "terminal":{k:v for k,v in terminal.items() if k!="terminal_receipt_sha256"}},
        sort_keys=True,separators=(",",":"),allow_nan=False,ensure_ascii=True).encode()).hexdigest()
    emit("terminal",value=terminal,calculated_digest=calculated)
    if calculated!=digest: raise RuntimeError(("terminal digest mismatch",calculated,digest))
    path="/terminal-ack?"+urlencode({"completed_rounds":180,"terminal_sha256":digest})
    code,ack,retries=retry_pending(path,"POST",deadline=time.monotonic()+1.8)
    emit("ack",status=code,value=ack,digest=digest,retries=retries)
    if code!=200: raise RuntimeError(("terminal ack",code,ack))
if __name__=="__main__":
    try: main()
    finally: close_transport()
