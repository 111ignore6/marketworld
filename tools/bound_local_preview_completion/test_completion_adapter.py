"""Source-only synthetic receipt/commitment/ACK tests. No DB, seed or market."""
from __future__ import annotations
import copy
import unittest
from marketworld.scenarios.bound_local_preview_completion_v1 import (
    ADMISSION_VERSION, CONTRACT, CORE_VERSION, DEN, FEE_BPS, INITIAL, POLICY,
    PROFILE, RESULT_VERSION, CompletionRejected, canonical, derive_execution_outcome,
    derive_local_admission_records, digest, raw_sha, terminal_payload_sha,
)
from marketworld.evaluation.bound_local_preview_completion_verifier_v1 import (
    verify_local_completion_extension,
)
H="1"*64
PLAN="2"*64
BINDING={"schema_version":2,"manifest_sha256":"3"*64,"edition_sha256":"4"*64}

def receipt(i,price,qty,carry,side="buy",passive=False):
    fee,after=divmod(carry+price*qty*FEE_BPS,DEN)
    return {"sequence":10+i,"trade_index":0,"trade_id":f"T{i}","instrument_id":"F01",
            "order_id":f"entrant:O{i}","side":side,"price_ticks":price,"quantity":qty,
            "executed_at":121+i,"notional_minor":price*qty,"paid_fee_minor":fee,
            "remainder_before":carry,"remainder_after":after,"passive":passive}

def fixture(rows,reserved=0,orders=None):
    cash=INITIAL;qty=0
    for r in rows:
        if r["side"]=="buy":cash-=r["notional_minor"]+r["paid_fee_minor"];qty+=r["quantity"]
        else:cash+=r["notional_minor"]-r["paid_fee_minor"];qty-=r["quantity"]
    paid=sum(x["paid_fee_minor"] for x in rows)
    carry=rows[-1]["remainder_after"] if rows else 0
    audit={"verified_cut_count":181,"verified_own_receipts":len(rows),
           "positive_paid_receipts":sum(x["paid_fee_minor"]>0 for x in rows),
           "passive_own_receipts":sum(x["passive"] for x in rows),
           "active_own_receipts":sum(not x["passive"] for x in rows),
           "actual_entrant_paid_fee_minor":paid,"actual_entrant_remainder":carry,
           "actual_system_fee_minor":500,"independent_terminal_fee_state_sha256":H,
           "own_receipts_sha256":digest(rows)}
    account={"cash_minor":cash,"available_cash_minor":cash-reserved,"reserved_cash_minor":reserved,
             "positions":[{"instrument_id":"F01","quantity":qty,"reserved_quantity":0,"available_quantity":qty}] if qty else []}
    ts=base_records()["base_transport_sha256"]
    state={"version":"own-actual-bound-fee-cut-v2","plan_commitment":PLAN,"transport_commitment":ts,"fee_execution_binding":BINDING,
            "current_tick":841,"market_revision":10,"fee_bps":5,
            "fee_denominator":10000,"fee_policy":"account-carry-fee-v1","reserve_rule":"unit-share-ceil-v1",
            "settlement_provenance":"authoritative-committed-journal-projection-v2",
            "committed_head":500,"committed_head_sha256":H,"request_cursor":[490,0],"next_cursor":[501,0],
            "source_cut_identity_sha256":H,"source_cut_sha256":[H],"pages_sha256":H,
            "own_cash_minor":cash,"own_cumulative_paid_fee_minor":paid,"own_fee_remainder":carry,
            "available_cash_minor":cash-reserved,"reserved_cash_minor":reserved}
    state["fee_state_sha256"]=digest(state)
    return {"receipts":rows,"paid_audit":audit,"account":account,"own_orders":orders or [],
            "terminal_fee_state":state,"expected_plan_commitment":PLAN,"expected_transport_commitment":ts,
            "expected_fee_execution_binding":BINDING}

def base_records():
    transport=canonical({"plan_commitment":PLAN,"version":"marketworld-bound-carry-paced-transport-v2",
                         "fee_execution_binding":BINDING,"fee_policy":"account-carry-fee-v1",
                         "reserve_rule":"unit-share-ceil-v1","settlement_provenance":"authoritative-committed-journal-projection-v2",
                         "fee_bps":5,"fee_denominator":10000})
    co=canonical({"version":"marketworld-bound-admission-public-contract-core-v1",
        "fee_wire_version":"marketworld-bound-carry-paced-http-research-v2",
        "plan_commitment":PLAN,"transport_commitment":raw_sha(transport),"risk_policy_sha256":H,
        "fee_execution_binding":BINDING,"private_core_commitment":{"version":"marketworld-integrated-admission-v1",
          "profile":"nominal-physical-actor-carry-quote-risk-research-v1","core_sha256":PLAN,"seed_commitment":H,
          "ranking_eligible":False,"score_eligible":False},
        "ranking_eligible":False,"score_eligible":False})
    a=canonical({"version":"marketworld-bound-admission-envelope-v1","qualification_only":True,
        "core_sha256":PLAN,"public_contract_core_sha256":raw_sha(co),
        "transport_commitment":raw_sha(transport),"source_lock_sha256":H,"risk_policy_sha256":H,
        "manifest_sha256":BINDING["manifest_sha256"],"fee_edition_sha256":BINDING["edition_sha256"],
        "ranking_eligible":False,"score_eligible":False})
    return {"base_contract_bytes":co,"base_contract_sha256":raw_sha(co),
            "base_admission_bytes":a,"base_admission_sha256":raw_sha(a),
            "base_transport_bytes":transport,"base_transport_sha256":raw_sha(transport)}

def adapter_fixture(f):
    import json
    outcome=derive_execution_outcome(**f)
    co,a=derive_local_admission_records(**base_records())
    cs,ads,ts=raw_sha(co),raw_sha(a),base_records()["base_transport_sha256"]
    contract={"version":CONTRACT,"mode":"trusted-owner-bound-local-preview",
              "terminal_completion_profile":POLICY,"trusted_owner_local":True,"qualification_only":False,
              "ranking_eligible":False,"score_eligible":False,"public_contract_core":json.loads(co),
              "admission_envelope":json.loads(a),"public_contract_core_sha256":cs,
              "admission_commitment":ads,"transport_commitment":ts,
              "transport_identity":json.loads(base_records()["base_transport_bytes"]),"fee_execution":{"binding":BINDING}}
    fh=not outcome["actual_positions"];fo=outcome["actual_open_order_count"]==0;flat=fh and fo
    change=outcome["actual_cash_minor"]-INITIAL
    body={"terminal_completion_profile":PROFILE,"execution_outcome":outcome,
          "status":"bound-local-preview-independently-replayed","completed_rounds":180,
          "market_windows":720,"actual_final_tick":841,"recovery_verified":True,
          "full_logical_session_completed":True,"full_hour_completed":False,
          "ranking_eligible":False,"score_eligible":False,"transport_commitment":ts,
          "actual_account":f["account"],"own_orders":f["own_orders"],
          "execution_fee_state":f["terminal_fee_state"],
          "actual_terminal_settlement":{"initial_cash_minor":INITIAL,
              "settled_cash_minor":outcome["actual_cash_minor"],"settled_cash_change_minor_not_pnl":change,
              "positions":outcome["actual_positions"],"holdings_flat":fh,"orders_flat":fo,"fully_flat":flat,
              "forced_liquidation_performed":False,"actual_cash_only_pnl_minor":change if flat else None,
              "actual_cash_only_return":change/INITIAL if flat else None,
              "paid_fee_minor":outcome["actual_own_paid_fee_minor"],"fee_remainder":outcome["actual_own_fee_remainder"]}}
    p=digest(body)
    wrapped={**body,"admission_receipt_version":"marketworld-admission-payload-v1",
             "admission_commitment":ads,"public_contract_core_sha256":cs,
             "admission_payload_sha256":p,"admission_receipt_sha256":digest({
                 "version":"marketworld-admission-payload-v1","admission_commitment":ads,
                 "public_contract_core_sha256":cs,"payload_sha256":p})}
    td=terminal_payload_sha(wrapped,PLAN)
    server={"completed_rounds":180,"actual_terminal_acknowledged":True,"terminal_served_sha256":td,
            "actual_wrapped_terminal_sha256":digest(wrapped),"expected_terminal_receipt_sha256":td,
            "ack_scope":"authenticated-parent-successful-final-http-response-callback-v1"}
    host={"version":RESULT_VERSION,"status":"completed-local-preview-unranked",
          "terminal_completion_profile":PROFILE,"execution_outcome":outcome,"admission_commitment":ads,
          "public_contract_core_sha256":cs,"transport_commitment":ts,"terminal_receipt_sha256":td,
          "actual_server_terminal_ack":server,"ranking_eligible":False,"score_eligible":False,
          "qualification_only":False}
    return dict(expected_contract_core_bytes=co,expected_contract_core_sha256=cs,
        expected_admission_bytes=a,expected_admission_sha256=ads,expected_transport_commitment=ts,
        expected_base_contract_bytes=base_records()["base_contract_bytes"],expected_base_contract_sha256=base_records()["base_contract_sha256"],
        expected_base_admission_bytes=base_records()["base_admission_bytes"],expected_base_admission_sha256=base_records()["base_admission_sha256"],
        expected_base_transport_bytes=base_records()["base_transport_bytes"],
        actual_contract=contract,independent_receipts=f["receipts"],independent_paid_audit=f["paid_audit"],
        independently_recovered_account=f["account"],independently_verified_own_orders=f["own_orders"],
        independently_verified_terminal_fee_state=f["terminal_fee_state"],
        actual_wrapped_terminal=wrapped,client_terminal_trace={"kind":"terminal","value":{**wrapped,
            "terminal_receipt_sha256":td},"calculated_digest":td},
        client_ack_trace={"kind":"ack","completed_rounds":180,"digest":td,"status":200,
                          "value":{"status":"acknowledged","terminal_receipt_sha256":td}},
        actual_server_ack=server,local_host_completion=host,host_exit_code=0,client_exit_code=0)

class CompletionTests(unittest.TestCase):
    def test_explicit_hold_empty_verified(self):
        f=fixture([])
        result=verify_local_completion_extension(**adapter_fixture(f))
        self.assertEqual(result["execution_outcome"]["category"],"no-own-fills")
        self.assertEqual(result["execution_outcome"]["actual_cash_minor"],INITIAL)
        self.assertFalse(result["qualification_only"])
        self.assertFalse(result["external_full_replay_claimed_by_this_adapter"])

    def test_no_fills_open_buy_reserved_cash(self):
        o=derive_execution_outcome(**fixture([],reserved=1001,orders=[{"order_id":"O1","instrument_id":"F01","side":"buy","limit_price_ticks":1000,"remaining_quantity":1,"reserved_cash_minor":1001,"current_tick":841,"market_revision":10}]))
        self.assertEqual(o["actual_open_order_count"],1)
        self.assertEqual(o["category"],"no-own-fills")

    def test_zero_paid_actual_carry(self):
        rows=[receipt(1,100,1,0)]
        o=verify_local_completion_extension(**adapter_fixture(fixture(rows)))["execution_outcome"]
        self.assertEqual(o["category"],"own-fills-zero-paid-fee")
        self.assertEqual(o["actual_own_fee_remainder"],500)

    def test_positive_paid_buy_sell(self):
        first=receipt(1,2001,1,0)
        second=receipt(2,1999,1,first["remainder_after"],side="sell",passive=True)
        o=verify_local_completion_extension(**adapter_fixture(fixture([first,second])))["execution_outcome"]
        self.assertEqual(o["category"],"own-fills-positive-fee")
        self.assertEqual(o["actual_own_paid_fee_minor"],2)
        self.assertEqual(o["actual_positions"],{})

    def test_real_fee_and_cash_wrong(self):
        for mutate in (
            lambda f:f["receipts"][0].update(paid_fee_minor=0),
            lambda f:f["account"].update(cash_minor=INITIAL),
            lambda f:f["paid_audit"].update(verified_own_receipts=0),
            lambda f:f["terminal_fee_state"].update(own_fee_remainder=999),
            lambda f:f["paid_audit"].update(verified_cut_count=180),
        ):
            with self.subTest(mutate=mutate):
                f=fixture([receipt(1,2001,1,0)]);mutate(f)
                with self.assertRaises(CompletionRejected):derive_execution_outcome(**f)
    def test_fabricated_hold_cash_change(self):
        f=fixture([]);f["account"]["cash_minor"]-=1
        with self.assertRaises(CompletionRejected):derive_execution_outcome(**f)
    def test_no_ack_wrong_digest_exit_or_category(self):
        mutators=(
            lambda f:f["actual_server_ack"].update(actual_terminal_acknowledged=False),
            lambda f:f["client_ack_trace"].update(status=409),
            lambda f:f["actual_wrapped_terminal"]["execution_outcome"].update(category="own-fills-positive-fee"),
            lambda f:f.update(client_exit_code=1),
            lambda f:f["actual_contract"].update(qualification_only=True),
            lambda f:f["client_terminal_trace"].update(calculated_digest=H),
            lambda f:f["local_host_completion"].update(status="qualified-accelerated-research-unranked"),
        )
        for mutate in mutators:
            with self.subTest(mutate=mutate):
                f=copy.deepcopy(adapter_fixture(fixture([])));mutate(f)
                with self.assertRaises(CompletionRejected):verify_local_completion_extension(**f)
    def test_old_external_identity_not_new(self):
        f=adapter_fixture(fixture([]));f["expected_contract_core_sha256"]=base_records()["base_contract_sha256"]
        with self.assertRaises(CompletionRejected):verify_local_completion_extension(**f)
    def test_receipt_formal_tick_scope_and_monotonicity(self):
        for tick in (120,841):
            row=receipt(1,100,1,0);row["executed_at"]=tick
            with self.assertRaises(CompletionRejected):derive_execution_outcome(**fixture([row]))
        a=receipt(1,100,1,0);b=receipt(2,100,1,a["remainder_after"])
        a["executed_at"]=400;b["executed_at"]=300
        with self.assertRaises(CompletionRejected):derive_execution_outcome(**fixture([a,b]))

    def test_nonentrant_durable_order_id(self):
        row=receipt(1,100,1,0);row["order_id"]="background:other"
        with self.assertRaises(CompletionRejected):derive_execution_outcome(**fixture([row]))

    def test_actual_order_shape_and_exact_reserve(self):
        with self.assertRaises(CompletionRejected):derive_execution_outcome(**fixture([],reserved=1001,orders=[None]))
        order={"order_id":"O1","instrument_id":"F01","side":"buy","limit_price_ticks":1000,
               "remaining_quantity":1,"reserved_cash_minor":1000,"current_tick":841,"market_revision":10}
        with self.assertRaises(CompletionRejected):derive_execution_outcome(**fixture([],reserved=1000,orders=[order]))
        order["reserved_cash_minor"]=1001
        with self.assertRaises(CompletionRejected):derive_execution_outcome(**fixture([],reserved=1001,orders=[order,order]))
        sell={"order_id":"S1","instrument_id":"F01","side":"sell","limit_price_ticks":1000,
              "remaining_quantity":1,"reserved_cash_minor":0,"current_tick":841,"market_revision":10}
        f=fixture([receipt(1,100,1,0)],orders=[sell]);f["account"]["positions"][0]["reserved_quantity"]=1;f["account"]["positions"][0]["available_quantity"]=0
        self.assertEqual(derive_execution_outcome(**f)["actual_open_order_count"],1)
        f["account"]["positions"][0]["reserved_quantity"]=0;f["account"]["positions"][0]["available_quantity"]=1
        with self.assertRaises(CompletionRejected):derive_execution_outcome(**f)

    def test_exact_position_wire_available_quantity(self):
        sell={"order_id":"S1","instrument_id":"F01","side":"sell","limit_price_ticks":1000,
              "remaining_quantity":1,"reserved_cash_minor":0,"current_tick":841,"market_revision":10}
        f=fixture([receipt(1,100,1,0)],orders=[sell])
        f["account"]["positions"][0]["reserved_quantity"]=1
        f["account"]["positions"][0]["available_quantity"]=0
        self.assertEqual(derive_execution_outcome(**f)["actual_positions"],{"F01":1})
        for bad in (999,None):
            x=copy.deepcopy(f)
            if bad is None:x["account"]["positions"][0].pop("available_quantity")
            else:x["account"]["positions"][0]["available_quantity"]=bad
            with self.assertRaises(CompletionRejected):derive_execution_outcome(**x)

    def test_rehashed_nested_fee_identity(self):
        for key,value in (("plan_commitment",H),("transport_commitment",H),("fee_execution_binding",{"schema_version":2,"manifest_sha256":H,"edition_sha256":H})):
            f=fixture([]);state=f["terminal_fee_state"];state[key]=value
            state["fee_state_sha256"]=digest({k:v for k,v in state.items() if k!="fee_state_sha256"})
            with self.assertRaises(CompletionRejected):derive_execution_outcome(**f)
        f=fixture([]);f["terminal_fee_state"].pop("pages_sha256")
        f["terminal_fee_state"]["fee_state_sha256"]=digest({k:v for k,v in f["terminal_fee_state"].items() if k!="fee_state_sha256"})
        with self.assertRaises(CompletionRejected):derive_execution_outcome(**f)

    def test_rehashed_local_admission_core_or_internal_base_mismatch(self):
        import json
        for key in ("core_sha256","internal_base_admission_commitment"):
            f=adapter_fixture(fixture([]));a=json.loads(f["expected_admission_bytes"]);a[key]=H
            f["expected_admission_bytes"]=canonical(a);f["expected_admission_sha256"]=raw_sha(f["expected_admission_bytes"])
            f["actual_contract"]["admission_envelope"]=a;f["actual_contract"]["admission_commitment"]=f["expected_admission_sha256"]
            with self.assertRaises(CompletionRejected):verify_local_completion_extension(**f)

    def test_changed_base_identity_rejected(self):
        f=base_records();f["base_admission_bytes"]+=b" "
        with self.assertRaises(CompletionRejected):derive_local_admission_records(**f)

if __name__=="__main__":
    unittest.main()
