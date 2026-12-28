"""Direct synthetic ARM receipt shape checks, not an actual verified arm."""
import runpy,contextlib,io,json
with contextlib.redirect_stdout(io.StringIO()):
    n=runpy.run_path("tools/blind_cohort_census/check_observed_metric_outcomes.py")
receipt,check=n["receipt"],n["check"]
cases=[]
v,r=receipt("seed-01:A","active-own-fills-zero-paid-fee",2,0,0,3,15,100100000,True)
cases.append(("microscopic_turnover_100k_gain",v,r))
v,r=receipt("seed-01:A","active-positive-paid-fee",1,1,1,2000,0,100000001,True)
cases.append(("flat_one_fill",v,r))
v,r=receipt("seed-01:A","active-positive-paid-fee",2,1,1,2000,0,100000000,True)
v["actual_entrant_actions"]=0;cases.append(("zero_action_fills",v,r))
v,r=receipt("seed-01:A","active-no-own-fills",0,0,0,0,0,100000000,False)
v["actual_entrant_actions"]=0;cases.append(("zero_action_nonflat",v,r))
v,r=receipt("seed-01:A","active-positive-paid-fee",2,1,1,2000,0,100000000,True)
v["actual_normalized_trade_count"]=0;cases.append(("own_fills_two_normalized_trade_zero",v,r))
out=[]
for name,v,r in cases:
    try:check(v,r);out.append({"case":name,"accepted_shape_only":True})
    except (ValueError,RuntimeError) as exc:out.append({"case":name,"accepted_shape_only":False,"reason":str(exc)})
print(json.dumps(out,sort_keys=True,indent=2))
