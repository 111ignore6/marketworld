import inspect,random
from dataclasses import asdict
from marketworld.scenarios import background_market as old
from marketworld.market.accounting import AccountState
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import MarketSnapshot
from marketworld.scenarios.randomness import SeededRandomStreams
from marketworld.market.models import Side
import candidate_background_market as c
assert inspect.getsource(old.background_intents)==inspect.getsource(c.background_intents)
assert inspect.getsource(old._bounded_price_taker)==inspect.getsource(c._bounded_price_taker)
assert inspect.getsource(old._inventory_maker_intents)==inspect.getsource(c._inventory_maker_intents)
r=random.Random(45137)
for j in range(2400):
 role=c.ROLES[j%len(c.ROLES)];lot=r.choice([1,3,10]);price=r.randint(1,15000)
 spec=InstrumentSpec('F01','f',lot_size=lot,min_price_ticks=1,max_price_ticks=30000)
 t=old.BackgroundTrader('bg-%04d'%(j+1),'F01',role,r.randint(1,4),r.randint(1,100000000),r.randint(1,1000)*lot)
 cand=c.BackgroundTrader(**asdict(t))
 cash=r.randint(0,100000000) if j%4 else r.randint(0,1000)
 qty=r.randint(0,1000)*lot if j%5 else 0
 reservation=r.randint(0,cash); reserved_qty=r.randint(0,qty//lot)*lot
 a=AccountState(t.participant_id,cash,{'F01':qty},reservation,{'F01':reserved_qty});f=r.choice([0,5,7,100,10000])
 b=r.choice([None,(max(1,price-2),100)]);ask=r.choice([None,(price+2,100)])
 snap=MarketSnapshot('F01','f',1,b,ask,price,price,price,price,0,0,1)
 opts=dict(account=a,fee_bps=f,maker_policy='inventory-v1',maker_quote_anchor_policy='reference-on-untraded-v1',willingness_policy='bounded-willingness-v1')
 b1=old.background_intents(t,spec,snap,price,13,3,**opts)
 b2=c.background_intents(cand,spec,snap,price,13,3,**opts)
 assert [asdict(y) for y in b1]==[asdict(y) for y in b2]
 if role=='maker':continue
 audit={};out=c._size_nonmaker_intents(b2,cand,spec,price,13,a,f,audit)
 assert out==c._size_nonmaker_intents(b2,cand,spec,price,13,a,f)
 if not b2:
  assert not out and audit[role]['original_no_intent']==1
  continue
 base=b2[0];lo,hi=c.ROLE_INTENSITY_BPS[role];rate=SeededRandomStreams(13).stream(f'role-notional-sizing-v1:{t.participant_id}').randint(lo,hi)
 budget=min(t.initial_cash_minor,t.initial_quantity*price)*rate//10000
 def feasible(q):
  n=q*base.price_ticks
  return q<=2**31-1 and (n+n*f//10000<=min(budget,a.available_cash_minor) if base.side is Side.BUY else n<=budget and q<=a.available_position('F01'))
 if out:
  q=out[0].quantity
  assert out[0].side==base.side and out[0].price_ticks==base.price_ticks and out[0].slot==base.slot
  assert q%lot==0 and feasible(q) and not feasible(q+lot)
 else:
  assert not feasible(lot) and audit[role]['sizing_skips']==1
print('2400 deterministic mixed role cases: original intent/maker/willingness source and semantic parity; exact max feasible lot, fee-floor, reservations, zero stock/cash, independent RNG, side/price retained, skip accounting green')

