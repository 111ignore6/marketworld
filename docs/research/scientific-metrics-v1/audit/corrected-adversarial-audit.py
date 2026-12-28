"""Independent synthetic source-only arithmetic audit; no market, source changes or seed."""
import json
import scientific_metrics_v1 as m
def h(s):return m.sha256(s.encode())
def terminal(cash=m.INITIAL,actions=0,fills=0,fee=0,rem=0,turnover=0):
 return dict(initial_cash_minor=m.INITIAL,settled_cash_minor=cash,positions=[],open_order_count=0,reserved_cash_minor=0,forced_liquidation_performed=False,own_action_count=actions,own_fill_count=fills,paid_fee_minor=fee,fee_remainder=rem,own_turnover_minor=turnover)
def setup():
 weights=[dict(symbol="Q",numerator=1,denominator=1)]
 nominal=[];trades=[]
 for role in m.PAIR:
  for day in m.DAYS:
   changed=role=="H" and day in m.POST
   # deliberately disjoint one-unit and one-minor-unit divergence
   nominal.append(dict(role=role,symbol="Q",day=day,produced_units=1000000,paid_final_units=1000000+(role=="H" and day==8),paid_intercompany_units=0,paid_final_minor=2000000+(role=="H" and day==12),paid_intercompany_minor=0,reference_ticks=1001 if changed else 1000))
   q=100000 if day==10 else 1
   trades.append(dict(role=role,symbol="Q",day=day,quantity=q,notional_minor=q*(1001 if changed else 1000)))
 pre=json.loads(m.derive_prelaunch_nominal(weights,nominal))
 plan=dict(version=m.PLAN_VERSION,metric_protocol_sha256=m.METRIC_PROTOCOL_SHA256,block_plan_sha256=h("block"),block_commitment=h("commit"),source_lock_sha256=h("source"),weights=weights,intended_direction=pre["intended_direction"],expected_prelaunch_nominal_sha256=pre["expected_prelaunch_nominal_sha256"])
 arms=[]
 for role in m.ROLES:
  t=terminal(m.INITIAL+100000,2,2,100,50,200010) if role=="A" else terminal()
  arms.append(dict(role=role,arm_entry_sha256=h(role+"entry"),verified_arm_receipt_sha256=h(role+"receipt"),sealed_db_sha256=h(role+"db"),inventory_sha256=h(role+"inventory"),terminal=t))
 obs=dict(version=m.OBS_VERSION,metric_protocol_sha256=m.METRIC_PROTOCOL_SHA256,metric_plan_sha256=m.digest(plan),block_plan_sha256=plan["block_plan_sha256"],block_commitment=plan["block_commitment"],source_lock_sha256=plan["source_lock_sha256"],prefix_receipt_sha256=h("prefix"),arms=arms,trade_rows=trades,nominal_rows=nominal)
 return plan,obs,pre
def run(p,o):
 b=m.canonical(o);pb=m.canonical(p)
 out=json.loads(m.reduce_block_metrics(b,expected_observations_sha256=m.sha256(b),metric_plan_bytes=pb,expected_metric_plan_sha256=m.sha256(pb),expected_source_lock_sha256=p["source_lock_sha256"]))
 e=out.pop("metric_evidence_sha256");assert m.digest(out)==e
 return out
def case(name,mut):
 p,o,pre=setup();mut(p,o)
 try:r=run(p,o);return dict(case=name,accepted=True,market=r["market_gate"]["status"],decision=r["decision_gate"]["status"],ar=r["decision_gate"]["A_minus_R_cash_bp"],market_did=r["market_gate"]["did_bp"],missing=r["market_gate"]["missing_trade_days"],binding=r["nominal_binding"]["binding"])
 except m.MetricInputError as e:return dict(case=name,accepted=False,reason=str(e))
def nofill_profit(p,o):o["arms"][2]["terminal"]=terminal(m.INITIAL+100000)
def one_fill_flat(p,o):o["arms"][2]["terminal"]=terminal(m.INITIAL+100000,1,1,100,50,200010)
def zero_action_fills(p,o):o["arms"][2]["terminal"]=terminal(m.INITIAL+100000,0,2,100,50,200010)
def phantom_fee(p,o):o["arms"][2]["terminal"]=terminal(m.INITIAL+100000,2,0,100,50,200010)
def alias_inventory(p,o):o["arms"][2]["inventory_sha256"]=o["arms"][4]["inventory_sha256"]
def alias_db(p,o):o["arms"][2]["sealed_db_sha256"]=o["arms"][4]["sealed_db_sha256"]
def nofill_open_nonflat(p,o):o["arms"][2]["terminal"]=terminal();o["arms"][2]["terminal"]["positions"]=[dict(symbol="Q",quantity=1,reserved_quantity=0)]
def missing(p,o):
 r=next(r for r in o["trade_rows"] if r["role"]=="H" and r["day"]==10);r.update(quantity=0,notional_minor=0)
def nonbinding_and_missing(p,o):
 missing(p,o)
 for x in o["nominal_rows"]:x["reference_ticks"]=1000
 pre=json.loads(m.derive_prelaunch_nominal(p["weights"],o["nominal_rows"]));p.update(intended_direction=pre["intended_direction"],expected_prelaunch_nominal_sha256=pre["expected_prelaunch_nominal_sha256"]);o["metric_plan_sha256"]=m.digest(p)
def unequal_pre_same_vwap(p,o):
 r=next(r for r in o["trade_rows"] if r["role"]=="H" and r["day"]==3);r.update(quantity=2,notional_minor=2000)
def wrong_daily_direction_volume_weighted(p,o):
 # D10 high volume -10bp; D11/D12 each +20bp => equal-day +10bp passes positive
 for r in o["trade_rows"]:
  if r["role"]=="H" and r["day"] in m.POST:r["notional_minor"]=r["quantity"]*(999 if r["day"]==10 else 1002)
def main():
 p,o,pre=setup();r=run(p,o)
 out={"scope":"synthetic pure source audit only; externally authenticated actual provenance not tested","one_unit_disjoint_materiality":{"binding":pre["binding"],"paid_changes":pre["actual_paid_changes"],"reference_did_bp":pre["reference_did_bp"]},"base":case("base",lambda p,o:None),"cases":[case(n,f) for n,f in [("no_fill_positive_cash",nofill_profit),("one_fill_flat_positive_cash",one_fill_flat),("zero_action_positive_cash_fills",zero_action_fills),("zero_fill_nonzero_fee_profit",phantom_fee),("inventory_alias",alias_inventory),("db_alias",alias_db),("no_fill_positive_inventory",nofill_open_nonflat),("binding_missing_trade_support",missing),("nonbinding_and_missing_trade_support",nonbinding_and_missing),("unequal_pre_same_vwap",unequal_pre_same_vwap),("equal_daily_vs_volume_weighted",wrong_daily_direction_volume_weighted)]]}
 print(json.dumps(out,sort_keys=True,indent=2))
if __name__=="__main__":main()
