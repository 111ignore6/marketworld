from policy import choose_actions

from copy import deepcopy
def instrument(s, step, price=1100, depth=100):
    return dict(instrument_id=s,sector="one sector",bid_ticks=price-2,bid_fifo_quantity=depth,ask_ticks=price,ask_fifo_quantity=depth,traded_closes_ticks=[1000+i*step for i in range(21)])
def view():
    return dict(round=1,total_rounds=180,max_actions=16,fee_bps=5,fee_denominator=10000,cash_minor=1_000_000,available_cash_minor=1_000_000,instruments=[instrument("ABC",20),instrument("DEF",1),instrument("GHI",0)],positions=[],active_orders=[],active_directional_facts=[])
v=view(); a=choose_actions(v)
assert len(a)==1 and a[0]["side"]=="buy" and a[0]["instrument_id"]=="ABC", a
assert a[0]["quantity"]<=100
assert a==choose_actions(deepcopy(v))
w=deepcopy(v); w["active_directional_facts"]=[dict(instrument_id="ABC",direction="adverse")]
assert choose_actions(w)==[]
w=deepcopy(v); w["round"]=178; w["positions"]=[dict(instrument_id="ABC",quantity=200,available_quantity=100)]
a=choose_actions(w); assert a==[dict(kind="submit",order_id="A-next-178-1",instrument_id="ABC",side="sell",price_ticks=1098,quantity=100)], a
w=deepcopy(v); w["active_orders"]=[dict(order_id="existing",instrument_id="ABC")]
assert choose_actions(w)==[dict(kind="cancel",order_id="existing")]
w=deepcopy(v); w["available_cash_minor"]=10
assert choose_actions(w)==[]
w=deepcopy(v); w["max_actions"]=0
assert choose_actions(w)==[]
w=deepcopy(v); w["instruments"][0]["traded_closes_ticks"][-1]=None
assert choose_actions(w)==[]
w=deepcopy(v); w["instruments"][0]["ask_ticks"]=None; w["instruments"][0]["ask_fifo_quantity"]=0
assert choose_actions(w)==[]
print("9 assertions passed; no actual market")
