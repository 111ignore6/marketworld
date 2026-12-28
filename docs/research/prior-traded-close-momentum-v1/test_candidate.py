import sys,inspect,random
from dataclasses import asdict
sys.path.insert(0,'/tmp/mw-role-sizing')
# Explicit isolated import name for immutable earlier candidate, not import shadowing.
import importlib.util
s=importlib.util.spec_from_file_location('frozen_sizing','/tmp/mw-role-sizing/candidate_background_market.py')
old=importlib.util.module_from_spec(s);sys.modules[s.name]=old;s.loader.exec_module(old);sys.path.pop(0)
import candidate_background_market as c
from marketworld.market.accounting import AccountState
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import MarketSnapshot
from marketworld.market.models import Side
assert inspect.getsource(old._size_nonmaker_intents)==inspect.getsource(c._size_nonmaker_intents)
assert inspect.getsource(old._inventory_maker_intents)==inspect.getsource(c._inventory_maker_intents)
r=random.Random(49213)
for j in range(2400):
 role=old.ROLES[j%5];price=r.randint(100,10000);lot=r.choice([1,3,10])
 spec=InstrumentSpec('F01','f',lot_size=lot,min_price_ticks=1,max_price_ticks=20000)
 t=old.BackgroundTrader('bg-%04d'%(j+1),'F01',role,r.randint(1,4),100000000,1000)
 cand=c.BackgroundTrader(**asdict(t));a=AccountState(t.participant_id,10000000,{'F01':1000})
 last=r.randint(max(1,price-80),price+80); prior=r.randint(max(1,price-80),price+80)
 tick=r.choice([None,120,121,122]);opened=r.randint(max(1,price-80),price+80)
 snap=MarketSnapshot('F01','f',1,(max(1,price-1),100),(price+1,100),last,opened,price,price,0,0,tick)
 sentiment=r.randint(-10000,10000);opts=dict(account=a,fee_bps=5,maker_policy='inventory-v1',maker_quote_anchor_policy='reference-on-untraded-v1',willingness_policy='bounded-willingness-v1',sentiment_bps=sentiment)
 b1=old.background_intents(t,spec,snap,price,13,122,**opts)
 b2=c.background_intents(cand,spec,snap,price,13,122,**opts)
 assert [asdict(z) for z in b1]==[asdict(z) for z in b2]
 # Construct coherent completed actual prior mark; if current still same last trade, same price.
 anchor=c.PriorTradedClose(last if tick==120 else prior,120,120) if tick is not None else c.PriorTradedClose(None,None,120)
 q=c.background_intents(cand,spec,snap,price,13,122,momentum_anchor_policy='prior-traded-close-v1',momentum_anchor=anchor,**opts)
 if role!='momentum':
  assert [asdict(z) for z in q]==[asdict(z) for z in b1]
 elif tick is None:
  assert not q
 else:
  signal=last-anchor.price_ticks + price*sentiment//80000
  assert (not q and signal==0) or (not q) or q[0].side==(Side.BUY if signal>0 else Side.SELL)
# Explicit future/unknown/contradictory anchor behaviors.
for args in [(11,121,120),(None,120,120),(0,120,120)]:
 try:c.PriorTradedClose(*args)
 except ValueError:pass
 else:raise AssertionError(args)
spec=InstrumentSpec('F01','f');t=c.BackgroundTrader('m','F01','momentum',2,100000000,1000);a=AccountState('m',100000000,{'F01':1000})
snap=MarketSnapshot('F01','f',1,(999,10),(1001,10),1000,700,1000,700,0,0,120)
opts=dict(account=a,maker_policy='inventory-v1',willingness_policy='bounded-willingness-v1',fee_bps=5)
assert c.background_intents(t,spec,snap,1000,5,121,**opts)[0].side is Side.BUY
assert c.background_intents(t,spec,snap,1000,5,121,momentum_anchor_policy='prior-traded-close-v1',momentum_anchor=c.PriorTradedClose(1020,119,120),**opts)[0].side is Side.SELL
assert not c.background_intents(t,spec,snap,1000,5,121,momentum_anchor_policy='prior-traded-close-v1',momentum_anchor=c.PriorTradedClose(1000,120,120),**opts)
for anchor in (c.PriorTradedClose(999,120,120),c.PriorTradedClose(1000,120,121),None):
 try:c.background_intents(t,spec,snap,1000,5,121,momentum_anchor_policy='prior-traded-close-v1',momentum_anchor=anchor,**opts)
 except ValueError:pass
 else:raise AssertionError(anchor)
print('2400 generated mixed-role tests exact old-off semantics and non-momentum unchanged; actual prior mark/no mark/future and price mismatch fail-closed; explicit genesis-up vs prior-close-down correction passed')

