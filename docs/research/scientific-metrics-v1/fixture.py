"""Adversarial synthetic arithmetic only; no actual market/seed/arm."""
from copy import deepcopy
from hashlib import sha256
import json
import scientific_metrics_v1 as m

def fake(label):return sha256(("synthetic-fixture:"+label).encode()).hexdigest()
def terminal(cash=100_000_000):
    return {"initial_cash_minor":100_000_000,"settled_cash_minor":cash,
        "positions":[],"open_order_count":0,"reserved_cash_minor":0,
        "forced_liquidation_performed":False,"own_action_count":0,"own_fill_count":0,
        "paid_fee_minor":0,"fee_remainder":0,"own_turnover_minor":0}
def make():
    weights=[{"symbol":"S1","numerator":1,"denominator":3},
             {"symbol":"S2","numerator":2,"denominator":3}]
    nominal=[]; trades=[]
    for role in m.PAIR:
        for s in ("S1","S2"):
            for day in m.DAYS:
                changed=role=="H" and day>=8
                ref=10000-(10 if changed else 0)
                nominal.append({"role":role,"symbol":s,"day":day,
                    "produced_units":90 if changed else 100,
                    "paid_final_units":40 if changed else 50,
                    "paid_intercompany_units":30,"paid_final_minor":400 if changed else 500,
                    "paid_intercompany_minor":300,"reference_ticks":ref})
                # Exact 10bp decline; D8/9 opposite 10000bp deliberately irrelevant.
                trade=9990 if role=="H" and day>=10 else 20000 if role=="H" and day in (8,9) else 10000
                trades.append({"role":role,"symbol":s,"day":day,"quantity":100,"notional_minor":trade})
    pre=json.loads(m.derive_prelaunch_nominal(weights,nominal))
    assert pre["binding"] and pre["reference_did_bp"]=={"numerator":-10,"denominator":1}
    plan={"version":m.PLAN_VERSION,"metric_protocol_sha256":m.METRIC_PROTOCOL_SHA256,
        "block_plan_sha256":fake("plan"),"block_commitment":fake("block"),
        "source_lock_sha256":fake("lock"),"weights":weights,
        "intended_direction":pre["intended_direction"],
        "expected_prelaunch_nominal_sha256":pre["expected_prelaunch_nominal_sha256"]}
    arms=[]
    for role in m.ROLES:
        t=terminal(100_100_000 if role=="A" else 100_000_000)
        if role in ("A","B","R"):t.update(own_action_count=2,own_fill_count=2,paid_fee_minor=99,fee_remainder=50,own_turnover_minor=198010)
        arms.append({"role":role,"arm_entry_sha256":fake(role+"entry"),
            "verified_arm_receipt_sha256":fake(role+"receipt"),"sealed_db_sha256":fake(role+"db"),
            "inventory_sha256":fake(role+"inventory"),"terminal":t})
    obs={"version":m.OBS_VERSION,"metric_protocol_sha256":m.METRIC_PROTOCOL_SHA256,
        "metric_plan_sha256":m.digest(plan),"block_plan_sha256":plan["block_plan_sha256"],
        "block_commitment":plan["block_commitment"],"source_lock_sha256":plan["source_lock_sha256"],
        "prefix_receipt_sha256":fake("prefix"),"arms":arms,"trade_rows":trades,"nominal_rows":nominal}
    return plan,obs
def go(plan,obs):
    raw=m.canonical(obs);p=m.canonical(plan)
    m.validate_metric_plan(p,m.sha256(p),plan["source_lock_sha256"])
    result=json.loads(m.reduce_block_metrics(raw,expected_observations_sha256=m.sha256(raw),
        metric_plan_bytes=p,expected_metric_plan_sha256=m.sha256(p),
        expected_source_lock_sha256=plan["source_lock_sha256"]))
    evidence=result.pop("metric_evidence_sha256");assert m.digest(result)==evidence
    return result
def rebind(plan,obs):
    obs["metric_plan_sha256"]=m.digest(plan)
def row(obs,key,role="H",symbol="S1",day=10):
    return next(r for r in obs[key] if (r["role"],r["symbol"],r["day"])==(role,symbol,day))
p,o=make();r=go(p,o)
assert r["market_gate"]["status"]==r["decision_gate"]["status"]=="success"
assert r["market_gate"]["did_bp"]=={"numerator":-10,"denominator":1}
assert r["decision_gate"]["A_minus_R_cash_bp"]=={"numerator":10,"denominator":1}
assert r["descriptive_D8_D9_only"]["trade_did_bp"]=={"numerator":10000,"denominator":1}
assert not r["descriptive_D8_D9_only"]["gate_eligible"]
# Exact weighted fractional example -10 * 1/3 + -11 * 2/3 = -32/3.
p,o=make()
for d in m.POST:row(o,"trade_rows",symbol="S2",day=d)["notional_minor"]=9989
assert go(p,o)["market_gate"]["did_bp"]=={"numerator":-32,"denominator":3}
# Explicit absent trading support stays unresolved, despite other days.
p,o=make();row(o,"trade_rows").update(quantity=0,notional_minor=0)
r=go(p,o);assert r["market_gate"]["status"]=="unresolved" and r["market_gate"]["did_bp"] is None
assert len(r["market_gate"]["missing_trade_days"])==1
# Valid counterfactual nonflat is non-success; actual cash must not substitute mark.
p,o=make();o["arms"][2]["terminal"]["positions"]=[{"symbol":"S1","quantity":1,"reserved_quantity":0}]
r=go(p,o);assert r["decision_gate"]["status"]=="valid_non_success" and r["decision_gate"]["A_minus_R_cash_bp"] is None
# Below threshold and tie are non-success, actual paid fees already counted.
for a_cash in (100099999,100000000,99999999):
    p,o=make();o["arms"][2]["terminal"]["settled_cash_minor"]=a_cash
    assert go(p,o)["decision_gate"]["status"]=="valid_non_success"
# Nonbinding nominal reference materiality remains registered non-success.
for price in (9991,10000):
    p,o=make()
    for n in o["nominal_rows"]:
        if n["role"]=="H" and n["day"]>=8:n["reference_ticks"]=price
    pre=json.loads(m.derive_prelaunch_nominal(p["weights"],o["nominal_rows"]))
    assert not pre["binding"]
    p["expected_prelaunch_nominal_sha256"]=pre["expected_prelaunch_nominal_sha256"]
    p["intended_direction"]=pre["intended_direction"];rebind(p,o)
    assert go(p,o)["market_gate"]["reason"]=="nonbinding_stimulus_not_market_defect"
# Unsupported evidence is not accepted as valid outcome.
bad=[]
def rejection(label,func):
    p,o=make();func(p,o)
    try:go(p,o)
    except m.MetricInputError:bad.append(label)
    else:raise AssertionError(label)
rejection("missing day extraction",lambda p,o:o["trade_rows"].pop())
rejection("duplicate/reordered day",lambda p,o:o["trade_rows"].__setitem__(1,deepcopy(o["trade_rows"][0])))
rejection("wrong symbol",lambda p,o:row(o,"trade_rows").update(symbol="OTHER"))
rejection("bool quantity",lambda p,o:row(o,"trade_rows").update(quantity=True))
rejection("fraction/float money",lambda p,o:row(o,"trade_rows").update(notional_minor=1.5))
rejection("negative notional",lambda p,o:row(o,"trade_rows").update(notional_minor=-1))
rejection("zero fake paid",lambda p,o:row(o,"trade_rows").update(quantity=0))
rejection("pre-effect contradiction",lambda p,o:row(o,"trade_rows",day=3).update(notional_minor=10001))
rejection("nominal payment tamper",lambda p,o:row(o,"nominal_rows").update(paid_final_minor=401))
rejection("wrong intended direction",lambda p,o:(p.update(intended_direction=1),rebind(p,o)))
rejection("unreduced weight",lambda p,o:(p["weights"][0].update(numerator=2,denominator=6),rebind(p,o)))
rejection("zero weight",lambda p,o:(p["weights"][0].update(numerator=0),rebind(p,o)))
rejection("wrong sum",lambda p,o:(p["weights"][0].update(numerator=1,denominator=2),rebind(p,o)))
rejection("weight order",lambda p,o:(p["weights"].reverse(),rebind(p,o)))
rejection("wrong role",lambda p,o:o["arms"][2].update(role="R"))
rejection("duplicate arm identity",lambda p,o:o["arms"][2].update(arm_entry_sha256=o["arms"][4]["arm_entry_sha256"]))
rejection("phantom flat cash gain with no fill",lambda p,o:o["arms"][2].update(terminal=terminal(100_100_000)))
rejection("zero fills with impossible fee",lambda p,o:o["arms"][2]["terminal"].update(own_fill_count=0))
rejection("zero actions with actual fills",lambda p,o:o["arms"][2]["terminal"].update(own_action_count=0))
rejection("one fill fully flat",lambda p,o:o["arms"][2]["terminal"].update(own_fill_count=1))
rejection("no-fill pre-genesis inventory",lambda p,o:o["arms"][2]["terminal"].update(own_fill_count=0,positions=[{"symbol":"S1","quantity":1,"reserved_quantity":0}],settled_cash_minor=100_000_000,paid_fee_minor=0,fee_remainder=0))
rejection("carry-only fills impossible positive cash profit",lambda p,o:o["arms"][2]["terminal"].update(paid_fee_minor=0,fee_remainder=15,own_turnover_minor=3))
rejection("actual turnover omitted",lambda p,o:o["arms"][2]["terminal"].pop("own_turnover_minor"))
rejection("actual turnover fee carry contradiction",lambda p,o:o["arms"][2]["terminal"].update(own_turnover_minor=198011))
rejection("positive fills zero turnover",lambda p,o:o["arms"][2]["terminal"].update(settled_cash_minor=100_000_000,paid_fee_minor=0,fee_remainder=0,own_turnover_minor=0))
rejection("zero fills positive turnover",lambda p,o:o["arms"][2]["terminal"].update(own_fill_count=0))
rejection("reused inventory identity",lambda p,o:o["arms"][2].update(inventory_sha256=o["arms"][4]["inventory_sha256"]))
# Genuine no-fill flat active A avoids actual R loss: cash-only contrast
# retains preregistered arithmetic, separately identifies zero-paid activity.
p,o=make();o["arms"][2]["terminal"]=terminal();o["arms"][4]["terminal"].update(settled_cash_minor=99_900_000)
r=go(p,o);assert r["decision_gate"]["status"]=="success"
assert r["decision_gate"]["actual_terminal_activity_by_role"]["A"]["status"]=="active_no_own_fills"
assert r["decision_gate"]["A_R_both_positive_aggregate_paid_fee"] is False
p,o=make();o["arms"][2]["terminal"]=terminal();o["arms"][4]["terminal"]=terminal()
r=go(p,o);assert r["decision_gate"]["status"]=="valid_non_success" and r["decision_gate"]["A_minus_R_cash_bp"]=={"numerator":0,"denominator":1}
p,o=make();o["arms"][2]["terminal"].update(settled_cash_minor=100_000_001,paid_fee_minor=0,fee_remainder=15,own_turnover_minor=3)
r=go(p,o);assert r["decision_gate"]["actual_terminal_activity_by_role"]["A"]["status"]=="active_own_fills_zero_aggregate_paid_fee"
# A single standing order can have many passive fills; counts must not
# assume one own action per fill. A valid positive-fill nonflat still loses.
p,o=make();o["arms"][2]["terminal"].update(own_action_count=1,own_fill_count=5,positions=[{"symbol":"S1","quantity":2,"reserved_quantity":0}])
assert go(p,o)["decision_gate"]["status"]=="valid_non_success"
rejection("hold not actually hold",lambda p,o:o["arms"][0]["terminal"].update(own_fill_count=1))
rejection("forced liquidation",lambda p,o:o["arms"][2]["terminal"].update(forced_liquidation_performed=True))
rejection("reserve mismatch",lambda p,o:o["arms"][2]["terminal"].update(open_order_count=1))
rejection("wrong initial denominator",lambda p,o:o["arms"][2]["terminal"].update(initial_cash_minor=10))
rejection("wrong receipt hash syntax",lambda p,o:o["arms"][2].update(verified_arm_receipt_sha256="bad"))
rejection("invented score field",lambda p,o:o.update(market_did_bp=999))
rejection("wrong plan binding",lambda p,o:o.update(metric_plan_sha256=fake("wrong")))
rejection("wrong source lock",lambda p,o:o.update(source_lock_sha256=fake("wrong")))
p,o=make();raw=m.canonical(o);pbytes=m.canonical(p)
for badraw in (raw+b"\n",raw.replace(b'"version":',b'"version":"duplicate","version":',1)):
    try:m.reduce_block_metrics(badraw,expected_observations_sha256=m.sha256(badraw),
        metric_plan_bytes=pbytes,expected_metric_plan_sha256=m.sha256(pbytes),expected_source_lock_sha256=p["source_lock_sha256"])
    except m.MetricInputError:bad.append("noncanonical/duplicate")
    else:raise AssertionError("noncanonical input")
print("synthetic only: success exact threshold, fractional weighting, D8–9 descriptive, explicit untraded unresolved, nonflat/tie/below/nonbinding non-success")
print("adversarial rejected",len(bad),bad)
print("metric protocol SHA256",m.METRIC_PROTOCOL_SHA256)
