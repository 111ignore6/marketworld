"""Source-only adversarial scientific acceptance fixtures (no market or seeds)."""
from dataclasses import replace
from types import SimpleNamespace
from fractions import Fraction
import unittest
from verify_endogenous_public_study_v2 import nominal_binding,pre_public_semantics,TARGET
from public_known_hold_pair_metrics_v1 import canonical,sha

def create_fixture():
    h0=[];h=[]
    rows=[]
    for idx in range(150):
        day=idx-120
        def flow(sym, q):
            return SimpleNamespace(symbol=sym,output_produced_units=100,final_sold_units=q,
                          internal_sold_units=0,final_receipts_minor=q*2,internal_receipts_minor=0)
        h0.append(SimpleNamespace(day=idx,flows=[flow(s,10) for s in TARGET]))
        h.append(SimpleNamespace(day=idx,flows=[flow(s,11 if (day,s)==(8,TARGET[0]) else (9 if (day,s)==(17,TARGET[1]) else 10)) for s in TARGET]))
    for role,truth in (("H0",h0),("H",h)):
        for sym in TARGET:
            for day in range(8,18):
                f=next(x for x in truth[120+day].flows if x.symbol==sym)
                rows.append({"role":role,"symbol":sym,"day":day,"produced_units":f.output_produced_units,
                  "paid_final_units":f.final_sold_units,"paid_intercompany_units":f.internal_sold_units,
                  "paid_final_minor":f.final_receipts_minor,"paid_intercompany_minor":f.internal_receipts_minor})
    c=SimpleNamespace(reference_numerator=-25,reference_denominator=2,paid_quantity_delta=0,paid_payment_minor_delta=0,
                      quantity_diverged=True,payment_diverged=True,seller_rows_sha256=sha(canonical(rows)))
    m={"periods":{"after_public":{"target":{"reference_paired_return_delta_bps":{"numerator":-25,"denominator":2},
                  "paired_return_delta_bps":{"numerator":-10,"denominator":1}}}}}
    p={"periods":{"whole_effective":{"H_minus_H0":{"target":{"internal_sold_units":0,"final_sold_units":0,
                   "internal_receipts_minor":0,"final_receipts_minor":0}}}}}
    return m,p,c,h,h0

def proof(info="i",audit="a",actions="t",paid="p",pub="w"):
    return {"actual_actor_replay":{"semantic_actual_checkpoints":{
        "312":{"actor_information_sha256":"i","actor_audit":"a","actual_semantic_action_tape_sha256":"t"},
        "360":{"actor_information_sha256":info,"actor_audit":audit,"actual_semantic_action_tape_sha256":actions}}},
        "semantic_pre_public_paid_accounts_sha256":paid,"semantic_pre_public_full_projection_sha256":pub}

class OuterFixture(unittest.TestCase):
    def test_signed_materiality_and_zero_net_with_diverged_components(self):
        m,p,c,h,h0=create_fixture()
        self.assertTrue(nominal_binding(m,p,c,h,h0)["primary_success"])
        m["periods"]["after_public"]["target"]["paired_return_delta_bps"]={"numerator":10,"denominator":1}
        self.assertFalse(nominal_binding(m,p,c,h,h0)["primary_success"])
        m["periods"]["after_public"]["target"]["paired_return_delta_bps"]=None
        r=nominal_binding(m,p,c,h,h0)
        self.assertTrue(r["binding"]);self.assertFalse(r["primary_success"])
        self.assertIsNone(r["actual_signed_paid_delta_bps"])
    def test_wrong_day_and_frozen_arithmetic_rejected(self):
        m,p,c,h,h0=create_fixture()
        c.reference_numerator=-15
        with self.assertRaises(ValueError):nominal_binding(m,p,c,h,h0)
        m,p,c,h,h0=create_fixture()
        h[128].day=127
        with self.assertRaises(ValueError):nominal_binding(m,p,c,h,h0)
        m,p,c,h,h0=create_fixture()
        c.quantity_diverged=False
        with self.assertRaises(ValueError):nominal_binding(m,p,c,h,h0)
    def test_prepublic_same_information_must_match_actual_actions_and_paid(self):
        x=proof();y=proof(pub="different-only-normative-ref")
        r=pre_public_semantics(x,y)
        self.assertFalse(r["full_public_projection_equal"])
        self.assertTrue(r["actual_semantic_action_tape_equal"])
        with self.assertRaises(ValueError):pre_public_semantics(x,proof(actions="forged"))
        with self.assertRaises(ValueError):pre_public_semantics(x,proof(paid="forged"))
        # Explicitly marked difference, not an invented equality premise.
        r=pre_public_semantics(x,proof(info="genuine-different",audit="different",actions="different",paid="different"))
        self.assertFalse(r["actor_visible_information_equal"]);self.assertFalse(r["actual_semantic_action_tape_equal"])
