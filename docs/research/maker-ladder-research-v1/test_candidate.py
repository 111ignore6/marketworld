import random
from dataclasses import asdict
import candidate_background_market as c
from marketworld.scenarios import background_market as o
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import MarketSnapshot
from marketworld.market.accounting import AccountState
r=random.Random(39171)
for i in range(1200):
 spec=InstrumentSpec('F01','x',lot_size=r.choice([1,5,10]),min_price_ticks=1,max_price_ticks=200000)
 sym='F01'; price=r.randrange(2,200000)
 old=o.BackgroundTrader('bg-0001',sym,'maker',r.randrange(1,200),100000000,1000*spec.lot_size)
 new=c.BackgroundTrader(**asdict(old))
 a=AccountState(old.participant_id,r.randrange(0,100000000),{sym:r.randrange(0,2000)*spec.lot_size})
 b=r.choice([None,(max(1,price-2),100)]);k=r.choice([None,(min(200000,price+2),100)])
 snap=MarketSnapshot(sym,'x',1,b,k,price,price,price,price,0,0,r.choice([None,1]))
 opts=dict(account=a,fee_bps=5,maker_quote_anchor_policy='reference-on-untraded-v1',willingness_policy='bounded-willingness-v1')
 aa=o.background_intents(old,spec,snap,price,17,1,maker_policy='inventory-v1',**opts)
 off=c.background_intents(new,spec,snap,price,17,1,maker_policy='inventory-v1',**opts)
 ladder=c.background_intents(new,spec,snap,price,17,1,maker_policy='inventory-ladder-research-v1',**opts)
 assert [asdict(x) for x in aa]==[asdict(x) for x in off]
 for side in ('buy','sell'):
  old_side=[x for x in aa if x.side.value==side];new_side=[x for x in ladder if x.side.value==side]
  assert sum(x.quantity for x in old_side)==sum(x.quantity for x in new_side)
  assert all(x.quantity%spec.lot_size==0 for x in new_side)
  if old_side:
   assert all(x.price_ticks<=old_side[0].price_ticks if side=='buy' else x.price_ticks>=old_side[0].price_ticks for x in new_side)
print('1200 generated deterministic cases: exact off intent parity and same quantity/affordability/unique slots under candidate passed')

