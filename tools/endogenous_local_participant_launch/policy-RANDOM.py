"""Frozen random control, source-only; no market/SDK launch or key derivation.

Decision helpers and RandomControl class are copied verbatim from
docs/research/blind-reference-ar-v1/reference_ar.py.txt @
5cc9f57d5869efce11bfcce33114bd6d09a1d247 (raw SHA256
b497c04a626b3991e47a8756cb6789c249842d38f9f60f2739e8577182b371ed).
The prior independent A strategy and transport wrapper are omitted. No
decision math is changed. Only a separately frozen feasibility adapter may
invoke this source; actual key bytes externally supplied and committed.
"""
import hashlib
import hmac
import os

R_DOMAIN=b"marketworld-random-control-v1"
R_SEED_ENV="MW_POLICY_RNG_SEED_HEX"
R_COMMITMENT_ENV="MW_POLICY_RNG_SHA256"


def quote(instrument,side):
    v=instrument.get(side)
    if not v:return None
    return (int(v[0]),int(v[1]))
def posmap(account):
    return {str(p['instrument_id']):(int(p['quantity']),int(p.get('reserved_quantity',0))) for p in account.get('positions',[])}

def seed_commitment(seed: bytes) -> str:
    if type(seed) is not bytes or len(seed)!=32:
        raise ValueError("exact external 256-bit random control policy seed required")
    return hashlib.sha256(R_DOMAIN+b"\x00seed-commitment\x00"+seed).hexdigest()


class RandomControl:
    """Precommitted scheduling/symbol/direction independent of market observations."""

    def __init__(self, seed: bytes, expected_commitment: str):
        if (type(expected_commitment) is not str or len(expected_commitment)!=64
                or any(x not in "0123456789abcdef" for x in expected_commitment)
                or seed_commitment(seed)!=expected_commitment):
            raise ValueError("random control policy seed commitment differs")
        self._seed=seed
        self.commitment=expected_commitment
        self._symbols=None
        self._industries=None
        self._last=0

    @classmethod
    def from_env(cls):
        raw=os.environ[R_SEED_ENV]
        if len(raw)!=64 or any(x not in "0123456789abcdef" for x in raw):
            raise ValueError("external random control seed must be canonical hex")
        return cls(bytes.fromhex(raw),os.environ[R_COMMITMENT_ENV])

    def _draw(self, purpose, r, symbol):
        # Distinct domain separation; fixed round+symbol draws, no observation
        # values or action/fill outcomes enter the RNG. No draw is consumed by
        # inability to act, so feasibility cannot shift future random sequence.
        msg=R_DOMAIN+b"\x00"+purpose+b"\x00"+r.to_bytes(4,"big")+symbol.encode("utf-8")
        return hmac.new(self._seed,msg,hashlib.sha256).digest()

    def _roster(self, profiles):
        values={str(v["symbol"]):str(v["industry"]) for v in profiles}
        if len(values)!=20 or len(profiles)!=20:
            raise ValueError("R requires exactly 20 static public company identities")
        symbols=tuple(sorted(values))
        if self._symbols is None:
            self._symbols=symbols
            self._industries=values
        elif symbols!=self._symbols or values!=self._industries:
            raise ValueError("R static public roster changed")
        return symbols,values

    def choose(self,w):
        r=int(w["round"])
        if r!=self._last+1 or not 1<=r<=180:
            raise ValueError("R unexpected decision round")
        self._last=r
        symbols,industries=self._roster(w["public_company_profiles"])
        a=w["observation"]["account"]; p=posmap(a)
        instruments={str(x["instrument_id"]):x for x in w["observation"]["instruments"]}
        if set(instruments)!=set(symbols) or not set(p)<=set(symbols):
            raise ValueError("R unexpected public instrument/own holding")
        cash=int(a["available_cash_minor"]); max_actions=min(int(w["max_actions"]),16)
        actions=[]; why=[]
        def submit(s,side,price,q,reason):
            if q<=0 or price<=0 or len(actions)>=max_actions:return
            actions.append(dict(kind="submit",order_id=f"r-{r}-{len(actions)+1}",
                instrument_id=s,side=side,price_ticks=price,quantity=q))
            why.append(dict(symbol=s,side=side,quantity=q,price=price,reason=reason))
        for o in w.get("own_orders",[]):
            oid=o.get("order_id")
            if oid and len(actions)<max_actions:
                actions.append(dict(kind="cancel",order_id=oid))
                why.append(dict(reason="cancel_unfilled",order_id=oid))
        if actions:return actions,why
        # Marks are visible bid/ask midpoint only for capital limits, never
        # selecting or ordering symbols. Missing held quote blocks new buys,
        # with no invented mark. Same quote/depth cap for actual order feasibility.
        marks={};quotes={}
        for s in symbols:
            x=instruments[s]; b,z=quote(x,"best_bid"),quote(x,"best_ask")
            if (b and z and b[0]>0 and z[0]>=b[0] and b[1]>0 and z[1]>0
                    and not x.get("trading_halted")):
                marks[s]=(b[0]+z[0])//2;quotes[s]=(b,z)
        complete=all(s in marks for s,(q,_) in p.items() if q>0)
        equity=int(a["cash_minor"])+sum(q*marks.get(s,0) for s,(q,_) in p.items())
        # Same A terminal cadence, actual visible depth and max 5% equity
        # per sell. No forced liquidation or unsupported final fill assumed.
        if r>=171:
            for s,(q,reserve) in sorted(p.items()):
                if q-reserve<=0 or s not in quotes:continue
                b,_=quotes[s]
                qty=min(q-reserve,b[1],max(1,equity*5//(100*b[0])))
                submit(s,"sell",b[0],qty,"terminal_liquidity")
            return actions,why
        # Ex-ante cadence and at most four fixed symbol attempts per rebalance.
        # Do not redraw when unfeasible, choose existing holdings preferentially,
        # look at any price/ref trend, or match realized A/B turnover.
        if r%6!=1:return [],{"reason":"scheduled_hold","rng_commitment":self.commitment}
        selected=sorted(symbols,key=lambda s:(self._draw(b"symbol",r,s),s))[:4]
        directions={s:("buy" if self._draw(b"direction",r,s)[0]&1 else "sell") for s in selected}
        invested=sum(q*marks.get(s,0) for s,(q,_) in p.items())
        remaining=min(cash*99//100,max(0,equity*32//100-invested))
        sector={}
        for s,(q,_) in p.items():
            k=industries[s];sector[k]=sector.get(k,0)+q*marks.get(s,0)
        for s in selected:
            if len(actions)>=max_actions:break
            if s not in quotes:continue
            b,z=quotes[s];side=directions[s];held,reserve=p.get(s,(0,0))
            if side=="sell":
                qty=min(max(0,held-reserve),b[1],max(1,equity*5//(100*b[0])))
                submit(s,"sell",b[0],qty,"random_sell")
                continue
            if not complete:continue
            price,depth=z
            # Comparable quote-spread feasibility cap (not a reference signal);
            # integer 1.5% midpoint spread, same A per-name/sector/order limits.
            if (price-b[0])*1000>15*marks[s]:continue
            allowance=min(remaining,equity*65//1000-held*marks[s],
                equity*16//100-sector.get(industries[s],0),equity*35//1000)
            # Carry-aware exact per-share reserve ceil(5bps), no assumed sales
            # proceeds. Match A's conservative original reserve cushion.
            cost_per_share=price+max(1,price//1000)
            if cost_per_share<price+(price*5+9999)//10000:raise AssertionError("reserve")
            qty=min(depth,max(0,allowance//cost_per_share))
            if qty<1:continue
            submit(s,"buy",price,qty,"random_buy")
            remaining-=qty*cost_per_share
            sector[industries[s]]=sector.get(industries[s],0)+qty*price
        return actions,{"reason":"precommitted_random_attempts","rng_commitment":self.commitment,
            "selected_symbols":selected,"directions":directions,"submitted":why}
