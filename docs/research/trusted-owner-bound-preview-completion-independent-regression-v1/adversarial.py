"""Independent synthetic contradictions only. No actual replay or market."""
from copy import deepcopy
import json
import test_completion_adapter as t
from marketworld.scenarios.bound_local_preview_completion_v1 import *
from marketworld.evaluation.bound_local_preview_completion_verifier_v1 import verify_local_completion_extension
def classify(f):
    try:return {"accepted":True,"category":derive_execution_outcome(**f)["category"]}
    except ValueError as e:return {"accepted":False,"why":str(e)}
def verify(f):
    try:return {"accepted":True,"extension_scope":verify_local_completion_extension(**f)["external_full_replay_claimed_by_this_adapter"]}
    except ValueError as e:return {"accepted":False,"why":str(e)}
def state_hash(f):
    s=f["terminal_fee_state"];s["fee_state_sha256"]=digest({k:v for k,v in s.items() if k!="fee_state_sha256"})
def relink(f,core,admission):
    co=canonical(core);cs=raw_sha(co)
    admission["public_contract_core_sha256"]=cs
    a=canonical(admission);ads=raw_sha(a)
    f.update(expected_contract_core_bytes=co,expected_contract_core_sha256=cs,expected_admission_bytes=a,expected_admission_sha256=ads)
    c=f["actual_contract"];c.update(public_contract_core=core,admission_envelope=admission,public_contract_core_sha256=cs,admission_commitment=ads)
    w=f["actual_wrapped_terminal"];body={k:v for k,v in w.items() if k not in OUTER};p=digest(body)
    w.update(admission_commitment=ads,public_contract_core_sha256=cs,admission_payload_sha256=p,admission_receipt_sha256=digest({
        "version":"marketworld-admission-payload-v1","admission_commitment":ads,"public_contract_core_sha256":cs,"payload_sha256":p}))
    td=terminal_payload_sha(w,core["plan_commitment"])
    f["client_terminal_trace"].update(value={**w,"terminal_receipt_sha256":td},calculated_digest=td)
    f["client_ack_trace"].update(digest=td,value={"status":"acknowledged","terminal_receipt_sha256":td})
    ack=f["actual_server_ack"];ack.update(terminal_served_sha256=td,actual_wrapped_terminal_sha256=digest(w),expected_terminal_receipt_sha256=td)
    f["local_host_completion"].update(admission_commitment=ads,public_contract_core_sha256=cs,terminal_receipt_sha256=td,actual_server_terminal_ack=ack)
r=t.receipt(1,2001,1,0)
rows=[]
for tag,tick in [("entrant_fill_in_history",120),("entrant_fill_on_terminal_advance",841)]:
    x={**r,"executed_at":tick};rows.append({"case":tag,**classify(t.fixture([x]))})
x={**r,"order_id":"unrelated-background:O1"};rows.append({"case":"other_order_id",**classify(t.fixture([x]))})
first=t.receipt(1,2001,1,0);second=t.receipt(2,1999,1,first["remainder_after"],side="sell",passive=True)
first["executed_at"]=400;second["executed_at"]=300
rows.append({"case":"reversed_tick_chronology",**classify(t.fixture([first,second]))})
rows.append({"case":"nonsense_order_with_reserved_cash",**classify(t.fixture([],reserved=1000,orders=[None]))})
case=t.fixture([]);case["terminal_fee_state"].update(plan_commitment="a"*64,transport_commitment="b"*64);state_hash(case)
v=t.adapter_fixture(t.fixture([]))
v["independently_verified_terminal_fee_state"]=case["terminal_fee_state"]
v["actual_wrapped_terminal"]["execution_fee_state"]=case["terminal_fee_state"]
relink(v,json.loads(v["expected_contract_core_bytes"]),json.loads(v["expected_admission_bytes"]))
rows.append({"case":"wrong_nested_fee_plan_transport",**verify(v)})
f=t.adapter_fixture(t.fixture([]));co=json.loads(f["expected_contract_core_bytes"]);adm=json.loads(f["expected_admission_bytes"]);adm.update(core_sha256="c"*64,internal_base_admission_commitment="d"*64)
relink(f,co,adm)
rows.append({"case":"mixed_expected_admission_core_and_base_identity",**verify(f)})
rows.append({"case":"valid_empty_scope",**verify(t.adapter_fixture(t.fixture([])))})
buy={"order_id":"OpenBuy","instrument_id":"F01","side":"buy","limit_price_ticks":1000,"remaining_quantity":1,"reserved_cash_minor":1001,"current_tick":841,"market_revision":10}
rows.append({"case":"valid_no_fill_reserved_buy",**verify(t.adapter_fixture(t.fixture([],reserved=1001,orders=[buy])))})
sell={"order_id":"OpenSell","instrument_id":"F01","side":"sell","limit_price_ticks":1000,"remaining_quantity":1,"reserved_cash_minor":0,"current_tick":841,"market_revision":10}
hold=t.fixture([t.receipt(1,100,1,0)],orders=[sell]);hold["account"]["positions"][0].update(reserved_quantity=1,available_quantity=0)
rows.append({"case":"valid_carry_only_reserved_sell",**verify(t.adapter_fixture(hold))})
rows.append({"case":"valid_positive",**verify(t.adapter_fixture(t.fixture([r])))})
# Additional residual contradictory PositionObservation wire, source exact available_quantity=qty-reserved.
bad=deepcopy(hold);bad["account"]["positions"][0]["available_quantity"]=999
rows.append({"case":"invalid_position_available_quantity",**verify(t.adapter_fixture(bad))})
print(json.dumps({"scope":"pure synthetic malformed shape only, not independent actual replay","cases":rows},sort_keys=True,indent=2))

