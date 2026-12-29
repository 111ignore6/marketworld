"""Independent endogenous-public-value-v1 actor and paid-flow reconstruction.

Separate from host actor implementation. Read-only, no simulation/seed selection.
The caller must independently admit the exact cohort/fee/genesis/source and
verify the actual history/formal PublicWindow rows and complete settled ledger.
This module replays durable commands with the attested exchange implementation,
independently computes every actor candidate and final submission from the
pre-action replay state, and compares the exact host audit digests. It does not
replace independent all-account fee/settlement and nominal/public verification.
"""
from collections import Counter, defaultdict
from dataclasses import asdict
from fractions import Fraction
from hashlib import sha256
import json
from random import Random

PROFILE = "endogenous-public-value-v1"
ROLES = ("maker", "value", "momentum", "noise", "liquidity")
PERIODS = {"pre": (3,4,5), "after_public": (10,11,12), "recovery": (18,19,20)}
TARGET = ("F01", "F06", "F11", "F16")
EXPECTED_ROLE_COUNTS = {"maker":32,"value":20,"momentum":16,"noise":16,"liquidity":16}
INTENSITY = {"value":(300,700), "momentum":(200,500), "noise":(100,300), "liquidity":(300,600)}

def check(ok, why):
    if not ok:
        raise ValueError(why)

def canonical(v):
    return json.dumps(v, sort_keys=True, separators=(",",":"), allow_nan=False).encode()

def extend(previous, value):
    return sha256(bytes.fromhex(previous) + canonical(value)).hexdigest()

def equal(a,b,why):
    check(canonical(a)==canonical(b),why)

def rng(seed, label):
    # Independently reproduce frozen public RNG domain, not host policy helper.
    material = b"marketworld-rng-v1\x00"+seed.to_bytes(32,"big")+b"\x00"+label.encode()
    return Random(int.from_bytes(sha256(material).digest()[:16],"big"))

def preference(seed, pid):
    r = rng(seed,f"endogenous-value-v1:{pid}")
    return dict(horizon=r.choice((5,10,20)), earnings_multiplier=r.choice((60,90,120)),
                margin_bps=r.randint(10,30),desired_inventory_bps=r.randint(7500,12500))

def bound(spec,v):
    return min(spec.max_price_ticks,max(spec.min_price_ticks,v))

def unit_reserve(price, fee):
    return price + (price*fee+9999)//10000

def balance(account, symbol):
    cash=account.cash_minor-account.reserved_cash_minor
    position=account.positions.get(symbol,0)
    available=position-account.reserved_positions.get(symbol,0)
    check(type(cash) is int and cash>=0 and 0<=available<=position,"invalid reconstructed balance")
    return cash, position, available

def last_book(q,tick):
    last,t=q.last_price_ticks,q.last_trade_tick
    if t is None:
        last=None
    else:
        check(type(t) is int and 0<=t<=tick and type(last) is int and last>0,"invalid real last print")
    bid,ask=q.best_bid,q.best_ask
    if bid is None or ask is None:
        return last,t,None,None
    check(0<bid[0]<ask[0] and bid[1]>0 and ask[1]>0,"invalid actual two-sided book")
    return last,t,(bid[0]+ask[0])//2,max(1,(ask[0]-bid[0]+1)//2)

def anchor(spec,q,tick):
    last,t,mid,_=last_book(q,tick)
    if last is not None and tick-t<=4:
        return (bound(spec,(last+mid)//2),"recent-print-and-book") if mid is not None else (bound(spec,last),"recent-print")
    if mid is not None:
        return bound(spec,mid),"observed-book"
    if last is not None:
        return bound(spec,last),"stale-print"
    check(type(spec.initial_price_ticks) is int and spec.initial_price_ticks>0,"missing explicit genesis")
    return bound(spec,spec.initial_price_ticks),"public-genesis"

def observation(spec,q,tick,older):
    center,source=anchor(spec,q,tick)
    last,t,mid,spread=last_book(q,tick)
    floor=max(1,center*10//10000)
    ceiling=max(floor,center*100//10000)
    old=floor if older is None else older
    base=min(ceiling,max(floor,(3*old+spread)//4 if spread is not None else old))
    age=tick-t if t is not None else 25
    widened=base*2 if age>24 else ((base*3+1)//2 if age>4 else base)
    return dict(center=center,half_spread=min(ceiling,widened),actual_last=last,
                last_trade_tick=t,book_mid=mid,center_source=source),base

def quote(slot,side,price,quantity):
    return dict(slot=slot,side=side,price_ticks=price,quantity=quantity)

def executable(q,i):
    opposite=q.best_ask if i["side"]=="buy" else q.best_bid
    return opposite is not None and (i["price_ticks"]>=opposite[0] if i["side"]=="buy" else i["price_ticks"]<=opposite[0])

def passive_cap(actor,q,account,i,pref):
    if actor.role!="value" or executable(q,i):
        return None
    target=actor.initial_quantity*pref["desired_inventory_bps"]//10000
    p=account.positions.get(actor.symbol,0)
    return max(0,target-p if i["side"]=="buy" else p-target)

def valuation(spec, reports, shares, pref):
    if not reports:
        check(type(spec.initial_price_ticks) is int and spec.initial_price_ticks>0,"no genesis")
        return bound(spec,spec.initial_price_ticks)
    tail=reports[-pref["horizon"]:]
    return bound(spec,(tail[-1]["equity"]+pref["earnings_multiplier"]*(sum(x["income"] for x in tail)//len(tail)))//shares)

def intents(actor,spec,q,account,tick,seed,fee,signal,market,scale,pref,prior):
    cash,pos,avail=balance(account,actor.symbol)
    check(account.account_id==actor.participant_id and spec.lot_size==1
          and spec.instrument_id==q.instrument_id==actor.symbol,"actor/spec/account mismatch")
    if q.trading_halted:
        return []
    role=actor.role
    bid=q.best_bid[0] if q.best_bid else None
    ask=q.best_ask[0] if q.best_ask else None
    lots=actor.lots
    if role=="maker":
        check(actor.initial_quantity>0,"zero initial maker holding")
        imbalance=min(10000,max(-10000,(pos-actor.initial_quantity)*10000//actor.initial_quantity))
        spread=market["half_spread"]
        center=market["center"]-imbalance*2*spread//10000
        b,a=bound(spec,center-spread),bound(spec,center+spread)
        if ask is not None:b=min(b,ask-1)
        if bid is not None:a=max(a,bid+1)
        out=[]
        if b>=a:return out
        if spec.min_price_ticks<=b<=spec.max_price_ticks:
            n=min(max(1,lots*(30000-imbalance)//20000),cash//unit_reserve(b,fee))
            if n>0:out.append(quote("bid","buy",b,n))
        if spec.min_price_ticks<=a<=spec.max_price_ticks:
            n=min(max(1,lots*(30000+imbalance)//20000),avail)
            if n>0:out.append(quote("ask","sell",a,n))
        return out
    if role=="value":
        margin=fee+pref["margin_bps"]
        buy=min(spec.max_price_ticks,scale*(10000-margin)//10000)
        sell=max(spec.min_price_ticks,(scale*(10000+margin)+9999)//10000)
        target=actor.initial_quantity*pref["desired_inventory_bps"]//10000
        if ask is not None and spec.min_price_ticks<=ask<=buy:side,price="buy",ask
        elif bid is not None and sell<=bid<=spec.max_price_ticks:side,price="sell",bid
        elif pos<target and buy>=spec.min_price_ticks:side,price="buy",min(buy,ask-1) if ask is not None else buy
        elif pos>target and sell<=spec.max_price_ticks:side,price="sell",max(sell,bid+1) if bid is not None else sell
        else:return []
        if not spec.min_price_ticks<=price<=spec.max_price_ticks:return []
        cap=passive_cap(actor,q,account,quote("act",side,price,lots),pref)
        amount=min(lots,cash//unit_reserve(price,fee) if side=="buy" else avail)
        if cap is not None:amount=min(amount,cap)
        return [quote("act",side,price,amount)] if amount>0 else []
    r=rng(seed,f"background-intent:{actor.participant_id}:{tick}")
    shade=scale*signal//80000
    if role=="momentum":
        actual,t,_,_=last_book(q,tick)
        if prior is not None:
            old,old_t,boundary=prior
            check(boundary<tick,"momentum not prior completed boundary")
            if old is None or actual is None:move=0
            else:
                check(old_t is not None and t is not None and old_t<=t<=tick and (old_t!=t or old==actual),"bad prior print")
                move=actual-old+shade
        else:move=actual-(spec.initial_price_ticks or actual)+shade if actual is not None else 0
        side="buy" if move>0 else "sell" if move<0 else None
    elif role=="noise":
        side="buy" if r.randrange(10000)<max(1000,min(9000,5000+2*signal)) else "sell"
    elif role=="liquidity":
        side="buy" if r.randrange(2)==0 else "sell"
    else:raise ValueError("unknown role")
    if side is None:return []
    if role=="noise":
        spread=market["half_spread"]
        price=bound(spec,scale+r.randint(-2*spread,2*spread)+shade)
    else:
        opposite=ask if side=="buy" else bid
        price=bound(spec,scale if opposite is None else opposite)
    lo,hi=(200,800) if role=="liquidity" else (500,1500)
    urgency=rng(seed,f"bounded-willingness-v1:{actor.participant_id}").randint(lo,hi)
    urgency=max(lo,min(hi,urgency+rng(seed,f"bounded-willingness-v1:{actor.participant_id}:{tick}").randint(-100,100)))
    if side=="buy":
        if price*10000>scale*(10000+urgency):return []
        amount=min(lots,cash//unit_reserve(price,fee))
    else:
        if price*10000<scale*(10000-urgency):return []
        amount=min(lots,avail)
    return [quote("act",side,price,amount)] if amount>0 else []

def size_nonmaker(actor, account, original, scale, seed, fee, cap, counter):
    counter["windows"]+=1
    if not original:
        counter["original_no_intent"]+=1
        return []
    check(len(original)==1,"too many nonmaker intents")
    counter["original_intents"]+=1
    i=original[0];price=i["price_ticks"]
    intensity=rng(seed,f"role-notional-sizing-v1:{actor.participant_id}").randint(*INTENSITY[actor.role])
    budget=min(actor.initial_cash_minor,actor.initial_quantity*scale)*intensity//10000
    cash,_,avail=balance(account,actor.symbol)
    if i["side"]=="buy":
        budget_lots=budget//unit_reserve(price,fee);available_lots=cash//unit_reserve(price,fee);name="cash"
    else:
        budget_lots=budget//price;available_lots=avail;name="inventory"
    durable=2**31-1
    amount=min(budget_lots,available_lots,durable)
    if cap is not None and cap<amount:
        counter["capped_passive_target"]+=1
        amount=cap
    if amount<=0:
        counter["sizing_skips"]+=1
        if budget_lots<=0:counter["skip_budget"]+=1
        if available_lots<=0:counter["skip_"+name]+=1
        if durable<=0:counter["skip_quantity_bound"]+=1
        return []
    if available_lots<budget_lots:counter["capped_"+name]+=1
    if durable<min(budget_lots,available_lots):counter["capped_quantity_bound"]+=1
    counter["sized_intents"]+=1
    return [dict(i,quantity=amount)]

def fresh(i, account, actor, fee):
    if i["side"]!="buy":return i
    cash,_,_=balance(account,actor.symbol)
    n=min(i["quantity"],cash//unit_reserve(i["price_ticks"],fee))
    return dict(i,quantity=n) if n>0 else None

def record_final(counter, original, sized, final):
    if final is None:
        counter.update(("sizing_skips","skip_cash","fresh_cash_skipped"))
        return
    if final["quantity"]<sized["quantity"]:counter["fresh_cash_capped"]+=1
    counter["emitted_intents"]+=1
    counter["original_quantity"]+=original
    counter["emitted_quantity"]+=final["quantity"]
    counter["emitted_notional"]+=final["quantity"]*final["price_ticks"]
    counter["emitted_"+final["side"]]+=1

class PublicInputs:
    """Independent disclosed-report cache and released-headline decay."""
    def __init__(self,shares,industries):
        self.shares=dict(sorted(shares.items()))
        self.industries=dict(industries)
        self.symbols=tuple(self.shares)
        check(set(industries)==set(shares) and all(type(v) is int and v>0 for v in shares.values()),"issuer universe")
        self.reports={s:[] for s in self.symbols}
        self.tick=0;self.report_digest=sha256(canonical(self.shares)).hexdigest()
        self.issuer_digest=self.report_digest
        self.position=None;self.signals={};self.seen={};self.corrected=set();self.information_digest="0"*64

    def update(self,public):
        self.tick+=1
        day,sub=(self.tick-121,0) if self.tick<=120 else divmod(self.tick-121,24)
        check(type(public.day) is int and type(public.window) is int and (public.day,public.window)==(day,sub) and self.tick<=840,"public chronology")
        check(sub==0 or not public.disclosures,"non-boundary disclosure")
        newly={}
        for row in public.disclosures:
            s=row.symbol
            check(s in self.reports and s not in newly and type(row.published_day) is int and type(row.effective_day) is int
                  and row.published_day==day and row.effective_day==day-2
                  and all(type(x) is int for x in (row.book_equity_minor,row.income_minor,row.revenue_minor))
                  and row.revenue_minor>=0,"future/revised report")
            old=self.reports[s]
            check(not old or row.effective_day>old[-1]["effective_day"],"repeated/revised report")
            rec=dict(effective_day=row.effective_day,published_day=row.published_day,equity=row.book_equity_minor,
                     income=row.income_minor,revenue=row.revenue_minor)
            self.reports[s]=[*(old[-19:]),rec];newly[s]=rec
        self.report_digest=extend(self.report_digest,dict(tick=self.tick,day=day,window=sub,
                     reports=[dict(newly[s],symbol=s) for s in sorted(newly)]))
        pos=day*24+sub
        elapsed=0 if self.position is None else pos//4-self.position//4
        check(elapsed>=0,"backward sentiment")
        for key,(industry,value) in list(self.signals.items()):
            sign=-1 if value<0 else 1;magnitude=abs(value)
            for _ in range(elapsed):
                if not magnitude:break
                magnitude=magnitude*31//32
            if magnitude:self.signals[key]=(industry,sign*magnitude)
            else:del self.signals[key]
        valid=set(self.industries.values())
        for n in public.news:
            check(type(n.signal_bps) is int and -10000<=n.signal_bps<=10000 and n.event_id and n.event_id not in self.seen
                  and n.industry in valid,"invalid public news")
            if n.corrects_event_id is not None:
                k=n.corrects_event_id
                check(n.signal_bps==0 and k not in self.corrected and self.seen.get(k)==(n.industry,True),"invalid correction")
                self.corrected.add(k);self.signals.pop(k,None)
            elif n.signal_bps:
                self.signals[n.event_id]=(n.industry,n.signal_bps)
            self.seen[n.event_id]=(n.industry,n.signal_bps!=0)
        self.position=pos
        sums=Counter()
        for ind,val in self.signals.values():sums[ind]+=val
        out={s:max(-10000,min(10000,sums[self.industries[s]])) for s in self.symbols}
        self.information_digest=extend(self.information_digest,{"tick":self.tick,"report_digest":self.report_digest,
            "news":[{"event_id":n.event_id,"industry":n.industry,"signal_bps":n.signal_bps,"corrects_event_id":n.corrects_event_id} for n in public.news],"actor_signals":out})
        return out

def rational(value):
    return None if value is None else {"numerator":value.numerator,"denominator":value.denominator}

class PaidCoverage:
    """Gross matched trade once; by role separately on taker and resting sides."""
    def __init__(self, symbols, roster):
        self.symbols=tuple(symbols)
        self.role={t.participant_id:t.role for t in roster}
        self.cells=defaultdict(Counter)
        self.quotes={}
        self.flow=defaultdict(Counter)
        self.count=0; self.volume=0;self.turnover=0
        self.trade_ids=set()
        self.role_capital=defaultdict(Counter)
        for a in roster:
            self.role_capital[a.role]["accounts"]+=1
            self.role_capital[a.role]["initial_cash_minor"]+=a.initial_cash_minor
            self.role_capital[a.role]["initial_shares"]+=a.initial_quantity

    def trade(self,t,pid,order_id,tick,side):
        check(t.trade_id not in self.trade_ids and t.instrument_id in self.symbols and t.executed_at==tick
              and type(t.price_ticks) is int and t.price_ticks>0 and type(t.quantity) is int and t.quantity>0,
              "duplicate or malformed actual paid trade")
        self.trade_ids.add(t.trade_id)
        if side=="buy":
            check(t.buyer_id==pid and t.buy_order_id==order_id,"actual buy taker not submitting actor")
            passive=t.seller_id
        else:
            check(t.seller_id==pid and t.sell_order_id==order_id,"actual sell taker not submitting actor")
            passive=t.buyer_id
        check(pid in self.role and passive in self.role and passive!=pid,"unmatched counterparty")
        if tick<=120:return
        win=tick-120
        row=self.cells[t.instrument_id,win]
        row["trades"]+=1;row["shares"]+=t.quantity;row["turnover_minor"]+=t.price_ticks*t.quantity
        self.count+=1;self.volume+=t.quantity;self.turnover+=t.price_ticks*t.quantity
        for role,key in ((self.role[pid],"taker"),(self.role[passive],"resting")):
            r=self.flow[role]
            r[key+"_paid_trades"]+=1
            r[key+"_paid_shares"]+=t.quantity
            r[key+"_paid_turnover_minor"]+=t.price_ticks*t.quantity

    def capture_quotes(self,run,tick):
        from marketworld.market.models import Side
        if tick<=120:return
        for s in self.symbols:
            q=run.snapshot(s);b=q.best_bid;a=q.best_ask
            two=(not q.trading_halted and b is not None and a is not None and 0<b[0]<a[0] and b[1]>0 and a[1]>0)
            bid=run.top_price_depth(s,Side.BUY);ask=run.top_price_depth(s,Side.SELL)
            if two:
                check(bid is not None and ask is not None and bid.price_ticks==b[0] and ask.price_ticks==a[0]
                      and bid.aggregate_quantity>=b[1] and ask.aggregate_quantity>=a[1],"actual top price depth differs")
                spread=Fraction((a[0]-b[0])*20000,a[0]+b[0]);bd=bid.aggregate_quantity;ad=ask.aggregate_quantity
            else:spread=bd=ad=None
            self.quotes[s,tick-120]=(two,spread,bd,ad)

    def result(self, *, require_quotes=False):
        if require_quotes:check(len(self.quotes)==720*len(self.symbols),"complete actual quote support missing")
        def med(vals):
            vals=sorted(vals);n=len(vals)
            return (Fraction(vals[n//2])+Fraction(vals[(n-1)//2]))/2 if n else None
        def quote_support(symbol,starts):
            rows=[self.quotes.get((symbol,w),(False,None,None,None)) for w in starts]
            valid=[r for r in rows if r[0]]
            return dict(two_sided_unhalted_windows=len(valid),paid_and_two_sided_windows=sum(r[0] and self.cells.get((symbol,w),{}).get("trades",0)>0 for r,w in zip(rows,starts,strict=True)),
                        median_spread_bps=rational(med([r[1] for r in valid])),median_gross_bid_depth_shares=rational(med([r[2] for r in valid])),median_gross_ask_depth_shares=rational(med([r[3] for r in valid])))
        periods={}
        for label,days in PERIODS.items():
            rows={}
            for symbol in self.symbols:
                drows=[]
                for day in days:
                    start=day*24+1
                    cells=[self.cells.get((symbol,w),{}) for w in range(start,start+24)]
                    trades=sum(c.get("trades",0) for c in cells)
                    shares=sum(c.get("shares",0) for c in cells)
                    turnover=sum(c.get("turnover_minor",0) for c in cells)
                    blocks=sum(any(c.get("trades",0)>0 for c in cells[j:j+4]) for j in range(0,24,4))
                    drows.append(dict(day=day,paid_trades=trades,paid_shares=shares,paid_turnover_minor=turnover,
                                      paid_vwap=rational(Fraction(turnover,shares)) if shares else None,
                                      traded_windows=sum(c.get("trades",0)>0 for c in cells),
                                      windows=24,paid_opportunity_blocks=blocks,blocks=6,**(quote_support(symbol,list(range(start,start+24))) if require_quotes else {})))
                support=all(d["paid_shares"]>0 for d in drows)
                blocks=sum(d["paid_opportunity_blocks"] for d in drows)
                rows[symbol]=dict(day_rows=drows,all_days_paid=support,paid_opportunity_blocks=blocks,
                    blocks=6*len(days),paid_opportunity_fraction=rational(Fraction(blocks,6*len(days))),
                    meets_75_percent_blocks=4*blocks>=3*6*len(days),**(quote_support(symbol,[w for day in days for w in range(day*24+1,day*24+25)]) if require_quotes else {}))
            periods[label]={"symbols":rows,
                 "target_all_days_paid":all(rows[s]["all_days_paid"] for s in TARGET),
                 "target_all_75_percent_blocks":all(rows[s]["meets_75_percent_blocks"] for s in TARGET)}
        lifetime={}
        for symbol in self.symbols:
            cells=[self.cells.get((symbol,w),{}) for w in range(1,721)]
            lifetime[symbol]={"paid_symbol_days":sum(any(c.get("trades",0)>0 for c in cells[j:j+24]) for j in range(0,720,24)),
                              "symbol_days":30,"traded_windows":sum(c.get("trades",0)>0 for c in cells),"windows":720,
                              "paid_trades":sum(c.get("trades",0) for c in cells),
                              "paid_shares":sum(c.get("shares",0) for c in cells),
                              "paid_turnover_minor":sum(c.get("turnover_minor",0) for c in cells),**(quote_support(symbol,list(range(1,721))) if require_quotes else {})}
        check(sum(x["paid_trades"] for x in lifetime.values())==self.count,"paid trade total")
        for label,total in (("paid_trades",self.count),("paid_shares",self.volume),("paid_turnover_minor",self.turnover)):
            for key in ("taker","resting"):
                check(sum(r.get(key+"_"+label,0) for r in self.flow.values())==total,"counterparty flow sum")
        return dict(formal_paid_trades=self.count,formal_paid_shares=self.volume,formal_paid_turnover_minor=self.turnover,
                    whole_formal=lifetime,periods=periods,formal_role_paid_flow={r:dict(self.flow[r]) for r in ROLES},
                    role_genesis_capital={r:dict(self.role_capital[r]) for r in ROLES},
                    all_period_definitions="zero-based formal trading days D0-D29; each symbol-day 24 actual windows; paid block=at least one actual matched trade in four windows")

class ActorReplay:
    def __init__(self,roster,shares,industries,seed,fee):
        self.roster=tuple(roster);self.seed=seed;self.fee=fee
        self.ids={a.participant_id:a for a in roster}
        check(len(self.ids)==len(self.roster)==100 and "entrant" not in self.ids
              and set(shares)=={f"F{i:02d}" for i in range(1,21)}
              and Counter(a.role for a in self.roster)==EXPECTED_ROLE_COUNTS,"new study roster shape")
        for s in shares:
            roles={a.role for a in self.roster if a.symbol==s}
            check({"maker","value"}<=roles,"missing maker/value coverage")
        self.input=PublicInputs(shares,industries)
        self.market_digest=self.intent_digest=self.submission_digest=self.actual_action_digest="0"*64
        self.semantic_checkpoints={}
        self.spreads={}
        self.counts=defaultdict(Counter);self.sizing=defaultdict(Counter)
        self.diagnostics=defaultdict(Counter)
        self.formal_diagnostics=defaultdict(Counter)
        self.paid=PaidCoverage(self.input.symbols,self.roster)
        self.ticks=0;self.cancels=0;self.submits=0;self.prior=None;self.window_counts=None

    def capture_prior(self,run,next_tick):
        if next_tick>=121 and (next_tick-121)%24==0 and next_tick<=840:
            check(run.current_tick==next_tick-1,"prior close cut")
            self.prior={}
            for s in self.input.symbols:
                snapshot=run.snapshot(s)
                last,t,_,_=last_book(snapshot,run.current_tick)
                self.prior[s]=(last,t,run.current_tick)

    @staticmethod
    def order_id(actor,tick,slot):
        return f"world:{actor.participant_id}:{tick}:{slot}"

    def actions(self,run,public):
        """Yield exact expected next actual action; caller must replay it before resuming."""
        tick=run.current_tick
        check(tick==self.ticks+1 and tick<=840,"nonsequential actor cut")
        self.ticks=tick
        self.window_counts=dict.fromkeys(("submitted","accepted","cancelled","cancelled_accepted","rejected","fills_on_actions"),0)
        specs={sp.instrument_id:sp for sp in run.config.instruments}
        check(set(specs)==set(self.input.symbols) and all(sp.lot_size==1 for sp in specs.values()),"bound spec universe")
        signals=self.input.update(public)
        snaps={s:run.snapshot(s) for s in self.input.symbols}
        markets={}
        for s in self.input.symbols:
            markets[s],self.spreads[s]=observation(specs[s],snaps[s],tick,self.spreads.get(s))
        self.market_digest=extend(self.market_digest,dict(tick=tick,observations=markets,
                   pre_cancel_snapshots={s:asdict(snaps[s]) for s in self.input.symbols}))
        if tick>1:
            # Cancellation selection only prior IDs; no candidate cancels another order
            # or creates a fill, so sequential scan equals host committed-head grouping.
            for actor in self.roster:
                for slot in ("bid","ask","act"):
                    oid=self.order_id(actor,tick-1,slot)
                    if run.own_order(actor.participant_id,oid) is not None:
                        yield actor,oid+":cancel",dict(action_type="cancel_order",order_id=oid,expected_revision=None),None
        for maker in (True,False):
            group=sorted((a for a in self.roster if (a.role=="maker")==maker),key=lambda a:a.participant_id)
            phase="maker" if maker else "taker"
            rng(self.seed,f"background-refresh:seeded-phase-permutation-v1:{phase}:{tick}").shuffle(group)
            for actor in group:
                s=actor.symbol;role=actor.role;spec=specs[s]
                q=run.snapshot(s);account=run.account(actor.participant_id)
                cash,pos,avail=balance(account,s)
                pref=preference(self.seed,actor.participant_id)
                market=markets[s]
                value=valuation(spec,self.input.reports[s],self.input.shares[s],pref) if role=="value" else None
                scale=value if value is not None else anchor(spec,q,tick)[0]
                prior=None if tick<=120 else self.prior[s]
                original=intents(actor,spec,q,account,tick,self.seed,self.fee,signals[s],market,scale,pref,prior)
                count=self.counts[role]
                count["generations"]+=1;count["no_intent"]+=int(not original);count["intents"]+=len(original)
                count["actual_last_unavailable"]+=int(market["actual_last"] is None)
                count["genesis_anchor"]+=int(market["center_source"]=="public-genesis")
                count["missing_reports"]+=int(not self.input.reports[s])
                self.intent_digest=extend(self.intent_digest,dict(tick=tick,actor=actor.participant_id,symbol=s,role=role,
                    prefs=pref,report_digest=self.input.report_digest,valuation=value,scale=scale,market=market,snapshot=asdict(q),
                    cash=cash,position=pos,available=avail,fee_bps=self.fee,sentiment_bps=signals[s],intents=original))
                diag=self.diagnostics[role]
                diagnostics=[diag] if tick<=120 else [diag,self.formal_diagnostics[role]]
                for d in diagnostics:
                    d["generations"]+=1;d["no_candidate"]+=int(not original)
                    d["pre_cancel_anchor_"+market["center_source"]]+=1
                    if role=="value":
                        if not original:d["value_no_intent"]+=1
                        else:d["value_executable_candidate" if executable(q,original[0]) else "value_passive_candidate"]+=1
                sized=original
                role_sized=tick>120 and not maker
                if role_sized:
                    cap=passive_cap(actor,q,account,original[0],pref) if original else None
                    sized=size_nonmaker(actor,account,original,scale,self.seed,self.fee,cap,self.sizing[role])
                    if original and not sized:
                        for d in diagnostics:d["skipped_by_sizing"]+=1
                for i in sized:
                    final=fresh(i,run.account(actor.participant_id),actor,self.fee)
                    if role_sized:record_final(self.sizing[role],original[0]["quantity"],i,final)
                    if final is None:
                        for d in diagnostics:d["skipped_by_fresh_cash"]+=1
                        continue
                    oid=self.order_id(actor,tick,final["slot"])
                    crossing=executable(run.snapshot(s),final)
                    if role=="maker":check(not crossing,"maker unexpectedly crosses immediately before actual submit")
                    for d in diagnostics:
                        d["submissions"]+=1
                        if role=="value":d["value_executable_submission" if crossing else "value_passive_submission"]+=1
                    yield actor,oid,dict(action_type="submit_order",order_id=oid,instrument_id=s,side=final["side"],
                        price_ticks=final["price_ticks"],quantity=final["quantity"],expected_revision=None),final

    def observe(self,tick,actor,payload,final,receipt):
        r=asdict(receipt);r.pop("run_id",None)
        self.actual_action_digest=extend(self.actual_action_digest,{"tick":tick,"actor":actor.participant_id,"payload":payload,"receipt":r})
        if final is None:
            self.cancels+=1
            self.window_counts["cancelled"]+=1
            self.window_counts["cancelled_accepted"]+=int(receipt.accepted)
            self.window_counts["rejected"]+=int(not receipt.accepted)
            check(receipt.accepted and not receipt.trades,"actual predecessor cancel unexpectedly rejected or traded")
            return
        self.submits+=1
        count=self.counts[actor.role]
        accepted=receipt.accepted;fills=len(receipt.trades)
        self.window_counts["submitted"]+=1
        self.window_counts["accepted"]+=int(accepted)
        self.window_counts["rejected"]+=int(not accepted)
        self.window_counts["fills_on_actions"]+=fills
        check(type(accepted) is bool and (accepted or not fills),"rejected submit has fills")
        count["submitted"]+=1;count["accepted"]+=int(accepted);count[final["side"]+"_submitted"]+=1
        count["submitted_quantity"]+=final["quantity"]
        count["submitted_notional"]+=final["price_ticks"]*final["quantity"];count["fills_on_actions"]+=fills
        self.submission_digest=extend(self.submission_digest,dict(tick=tick,actor=actor.participant_id,intent=final,accepted=accepted,fills=fills))
        d=self.diagnostics[actor.role]
        ds=[d] if tick<=120 else [d,self.formal_diagnostics[actor.role]]
        for x in ds:
            x["accepted" if accepted else "rejected"]+=1
            if accepted:x["accepted_with_immediate_fill" if fills else "accepted_without_immediate_fill"]+=1
            if actor.role=="value" and fills:
                x["value_immediate_paid_trades"]+=fills
                x["value_immediate_paid_shares"]+=sum(t.quantity for t in receipt.trades)
        for trade in receipt.trades:
            self.paid.trade(trade,actor.participant_id,payload["order_id"],tick,final["side"])

    def audit_record(self):
        return dict(profile=PROFILE,issuer_sha256=self.input.issuer_digest,logical_tick=self.ticks,market_tick=self.ticks,
                    report_digest=self.input.report_digest,market_digest=self.market_digest,intent_digest=self.intent_digest,
                    submission_digest=self.submission_digest,report_counts={s:len(x) for s,x in self.input.reports.items()},
                    roles={r:dict(c) for r,c in sorted(self.counts.items())})

    def result(self, host_audit,host_sizing):
        check(self.ticks==840 and sum(c["generations"] for c in self.counts.values())==84000,"incomplete actor replay")
        digest=self.audit_record()
        if canonical(host_audit)!=canonical(digest):
            fields=[k for k in digest if canonical(host_audit.get(k))!=canonical(digest[k])]
            raise ValueError("independent actor audit mismatch: "+",".join(fields))
        equal(host_sizing,{r:dict(c) for r,c in self.sizing.items()},"independent formal sizing audit differs")
        return dict(actual_independent_actor_generations=84000,actual_verified_cancels=self.cancels,
                    actual_verified_submits=self.submits,actor_audit=digest,semantic_actual_checkpoints=self.semantic_checkpoints,role_sizing={r:dict(c) for r,c in self.sizing.items()},
                    all_840_actor_diagnostics={r:dict(c) for r,c in self.diagnostics.items()},
                    formal_720_actor_diagnostics={r:dict(c) for r,c in self.formal_diagnostics.items()},
                    actual_paid_coverage=self.paid.result(require_quotes=True),
                    scope="Independent report/sentiment/anchor/RNG/intent/reservation/sizing formulas from externally admitted public rows and pre-action replay states; exact durable cancel/submit/receipt and actual paid role flow. Exchange implementation replay shared with attested wheel; outer separate all-account settlement, history, public projection and immutable source/admission required.")

def verify_actor_timeline(store, context, roster, history, formal, industries, listed_shares,
                          host_audit, host_sizing, *, host_history_audit, host_background_rows, entrant_id="entrant"):
    """Read the admitted retained store only. Does not create a market or new seed.

    History and formal MUST come from the outer independent nominal/projection
    verifier, not merely unverified retained host transcript.
    """
    from marketworld.runs.experiment import ExperimentRun,RunStatus
    from marketworld.participants.service import RunManager,ParticipantPrincipal
    from marketworld.runs.state_stream import stream_state_fingerprint
    from marketworld.scenarios.fee_replay_context import replayed_fee_state_sha256
    check(entrant_id=="entrant" and type(host_audit) is dict and type(host_sizing) is dict
          and len(history)==120 and len(formal)==720,"admitted complete 840 public rows required")
    roster=tuple(roster)
    manifest=context.genesis();config=context.config;rid=config.run_id
    context.verify_store_opening(store)
    check(store.verify_hash_chain(rid),"actor retained hash chain failed")
    check(manifest.duration_ticks==841 and config.fee_bps==5 and config.seed>0,"unexpected committed execution shape")
    participants={p.participant_id:p for p in manifest.participants}
    check(tuple(participants)==(*(a.participant_id for a in roster),entrant_id),"exact committed actor roster order")
    for a in roster:
        p=participants[a.participant_id]
        check(p.cash_minor==a.initial_cash_minor and p.positions=={a.symbol:a.initial_quantity},"actor genesis assets differ")
    run=ExperimentRun(config); executor=RunManager()
    actor=ActorReplay(roster,listed_shares,industries,config.seed,config.fee_bps)
    views=iter((*history,*formal));background=iter(host_background_rows)
    expected=None;registered=set();sequence=0;last_tick=0;started=False
    def finish_window():
        nonlocal expected
        if expected is not None:
            check(next(expected,None) is None,"expected actor action missing before next tick")
            if actor.ticks==120:
                equal(actor.audit_record(),host_history_audit,"independent historical actor audit differs")
            if actor.ticks in (312,360):
                actor.semantic_checkpoints[str(actor.ticks)]={"actor_information_sha256":actor.input.information_digest,
                    "actor_audit":actor.audit_record(),"actual_semantic_action_tape_sha256":actor.actual_action_digest}
            if actor.ticks>120:
                actor.paid.capture_quotes(run,actor.ticks)
                equal(next(background),dict(market_window=actor.ticks-120,logical_tick=actor.ticks,actual_background=actor.window_counts),"actual per-window background action summary differs")
            expected=None
    for event in store.iter_timeline(rid, include_trades=True):
        kind=event["event_type"];payload=event["payload"]
        check(type(event["sequence"]) is int and event["sequence"]==sequence+1 and type(event["tick"]) is int
              and last_tick<=event["tick"]<=841,"noncontiguous retained actor events")
        sequence=event["sequence"];last_tick=event["tick"]
        if kind=="run_created":
            check(sequence==1 and RunManager._matches_config_payload(config,payload),"actor replay genesis differs")
        elif kind=="participant_registered":
            pid=payload["participant_id"];p=participants.get(pid)
            check(sequence>1 and p is not None and pid not in registered and run.status is RunStatus.CREATED
                 and payload["initial_cash_minor"]==p.cash_minor and payload["initial_positions"]==p.positions
                 and sorted(payload["scopes"])==sorted(p.scopes),"actor replay registered allocation differs")
            run.register_participant(pid,p.cash_minor,p.positions);registered.add(pid)
        elif kind=="start":
            check(not started and registered==set(participants),"actor replay incomplete registration")
            run.start();started=True
            equal(event["response"],{"status":run.status.value},"actual start differs")
        elif kind=="advance":
            finish_window()
            nxt=run.current_tick+1
            equal(payload,{"until_tick":nxt,"max_events":None},"actor replay time advance")
            actor.capture_prior(run,nxt)
            result=run.advance(nxt)
            equal(RunManager._advance_response(result),event["response"],"actual advance differs")
            if nxt<=840:
                expected=actor.actions(run,next(views))
            else:
                check(nxt==841 and next(views,None) is None,"invalid terminal actor timeline")
        elif kind in ("submit_order","cancel_order"):
            check(expected is not None and event["participant_id"] in actor.ids,"unexpected entrant or out-of-cut action")
            candidate=next(expected,None)
            check(candidate is not None,"extra actual policy action")
            a,aid,request,final=candidate
            check(event["participant_id"]==a.participant_id and event["action_id"]==aid and event["event_type"]==request["action_type"]
                  and RunManager._request_fingerprint(payload)==event["request_hash"],"actual actor order/ID/request hash differs")
            equal(payload,request,"actual actor limit/side/quantity/cancel differs")
            p=participants[a.participant_id]
            principal=ParticipantPrincipal(rid,a.participant_id,frozenset(p.scopes))
            receipt=executor._execute_action(run,principal,aid,payload)
            check(receipt==RunManager._receipt_from_record({**event,"run_id":rid}),"actual command/receipt/trade replay differs")
            actor.observe(run.current_tick,a,payload,final,receipt)
        elif kind=="checkpoint_created":
            # Outer independent normal recoverer validates checkpoint content.
            pass
        else:raise ValueError("unexpected durable lifecycle in actor verification")
        check(event["tick"]==run.current_tick,"actual actor event tick differs")
        if kind not in ("submit_order","cancel_order"):
            check(not event["trades"],"non-action durable paid trade")
    finish_window()
    check(started and run.current_tick==841 and run.status is RunStatus.COMPLETED and next(background,None) is None,"incomplete actor timeline or extra background summary")
    result=actor.result(host_audit,host_sizing)
    result["independent_actor_replay_state_fingerprint"]=stream_state_fingerprint(run)
    result["independent_actor_replay_fee_state_sha256"]=replayed_fee_state_sha256(run,participants)
    result["actual_terminal_sequence"]=sequence
    return result
