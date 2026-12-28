import unittest
from dataclasses import dataclass, replace
from fractions import Fraction
from public_known_hold_pair_metrics_v1 import (
    derive_paid_windows, paired_report, check_truth_pair, canonical, sha, PERIODS,
)

SYMS=tuple(f"F{i:02d}" for i in range(1,21))
TARGET=SYMS[:4]
def fixture(price_delta=0, missing=None, early=False):
    rows=[];frames=[];cumulative={s:[0,0] for s in SYMS}
    for w in range(1,721):
        tick=120+w;day=(w-1)//24;seq=w
        trades=[]
        for s in SYMS:
            if missing==(s,day):continue
            p=100+int(s[1:])+(price_delta if s in TARGET and (day>=8 or early) else 0)
            trades.append({"trade_id":f"{s}-{w}","instrument_id":s,"buyer_id":"bg1","seller_id":"bg2","executed_at":tick,"quantity":2,"price_ticks":p})
            cumulative[s][0]+=2;cumulative[s][1]+=2*p
        event={"sequence":seq,"tick":tick,"event_type":"advance","participant_id":None,"action_id":None,"payload":{},"accepted":True,"response":{},"event_hash":bytes.fromhex("a"*64),"trades":trades}
        rows.append(event)
        news=[{"event_id":"physical-director-fixture"}] if w==241 and price_delta else []
        payload={"market_window":w,"logical_tick":tick,"market_revision":seq,"world":{"day":day,"window":(w-1)%24,"reference_ticks":[[s,100+int(s[1:])] for s in SYMS],"news":news},
          "quotes":[{"instrument_id":s,"cumulative_volume":cumulative[s][0],"cumulative_turnover_minor":cumulative[s][1]} for s in SYMS],
          "aggregate_top_depth":[],"prior_traded_close":{}}
        frames.append({"payload":payload,"cut":{"head_sequence":seq,"logical_tick":tick,"revision":seq,"head_sha256":"a"*64},"public_sha256":sha(canonical(payload))})
    rows.append({"sequence":721,"tick":841,"event_type":"advance","participant_id":None,"action_id":None,"payload":{},"accepted":True,"response":{},"trades":[]})
    return frames,rows
class Tests(unittest.TestCase):
    def test_exact_pair_positive_and_no_forced_sign(self):
        a,b=fixture(10),fixture()
        h=derive_paid_windows(*a,SYMS,shocked=True,expected_total_trade_count=14400)
        h0=derive_paid_windows(*b,SYMS,shocked=False,expected_total_trade_count=14400)
        out=paired_report(h,h0,TARGET)
        self.assertTrue(out["semantic_pre_effect_equal"])
        row=out["periods"]["effective_before_public"]["per_symbol"]["F01"]
        self.assertEqual(row["paired_return_delta_bps"],{"numerator":100000,"denominator":101})
        self.assertEqual(out["periods"]["effective_before_public"]["non_target"]["paired_return_delta_bps"],{"numerator":0,"denominator":1})
    def test_negative_response_not_rejected(self):
        a,b=fixture(-10),fixture()
        out=paired_report(derive_paid_windows(*a,SYMS,shocked=True,expected_total_trade_count=14400),derive_paid_windows(*b,SYMS,shocked=False,expected_total_trade_count=14400),TARGET)
        self.assertEqual(out["periods"]["effective_before_public"]["per_symbol"]["F01"]["paired_return_delta_bps"],{"numerator":-100000,"denominator":101})
    def test_nominal_truth_pair_and_early_difference(self):
        @dataclass(frozen=True)
        class Flow:
            symbol:str
            output_produced_units:int=100
            internal_sold_units:int=30
            final_sold_units:int=20
            internal_receipts_minor:int=300
            final_receipts_minor:int=200
            purchase_payments_minor:int=50
            conversion_payments_minor:int=100
            operating_payments_minor:int=5
            cogs_minor:int=100
        @dataclass(frozen=True)
        class Day:
            day:int
            flows:tuple
            capacity_limits:tuple
            total_external_service_receipts_minor:int=10
            total_final_payment_minor:int=20
            total_intercompany_payment_minor:int=30
        h0=tuple(Day(i,tuple(Flow(s) for s in SYMS),tuple((s,100) for s in SYMS)) for i in range(150))
        h=list(h0)
        for i in range(128,138):
            h[i]=replace(h[i],flows=tuple(replace(f,output_produced_units=50) if f.symbol in TARGET else f for f in h[i].flows),capacity_limits=tuple((s,60 if s in TARGET else 100) for s in SYMS))
        r=check_truth_pair(tuple(h),h0,SYMS,TARGET)
        self.assertEqual(r["periods"]["whole_effective"]["H_minus_H0"]["target"]["output_produced_units"],-2000)
        self.assertEqual(r["periods"]["whole_effective"]["H_minus_H0"]["non_target"]["output_produced_units"],0)
        h[127]=h[128]
        with self.assertRaises(ValueError):check_truth_pair(tuple(h),h0,SYMS,TARGET)
    def test_no_trade_is_null_and_not_imputed(self):
        a,b=fixture(10,missing=("F01",8)),fixture()
        h=derive_paid_windows(*a,SYMS,shocked=True,expected_total_trade_count=14376)
        h0=derive_paid_windows(*b,SYMS,shocked=False,expected_total_trade_count=14400)
        out=paired_report(h,h0,TARGET)
        self.assertIsNone(out["periods"]["effective_before_public"]["target"]["paired_return_delta_bps"])
        self.assertEqual(out["periods"]["effective_before_public"]["target"]["covered_symbols"],3)
    def test_reject_cumulative_and_prefix(self):
        a,b=fixture(10),fixture()
        a[0][0]["payload"]["quotes"][0]["cumulative_volume"]+=1
        a[0][0]["public_sha256"]=sha(canonical(a[0][0]["payload"]))
        with self.assertRaises(ValueError):derive_paid_windows(*a,SYMS,shocked=True,expected_total_trade_count=14400)
        a=fixture(10,early=True)
        with self.assertRaises(ValueError):paired_report(derive_paid_windows(*a,SYMS,shocked=True,expected_total_trade_count=14400),derive_paid_windows(*b,SYMS,shocked=False,expected_total_trade_count=14400),TARGET)
    def test_reject_own_trade_duplicate_or_missing_announcement(self):
        for mutation in ("own","duplicate","announce"):
            a,_=fixture(10),None
            if mutation=="own":a[1][0]["trades"][0]["buyer_id"]="entrant"
            elif mutation=="duplicate":a[1][1]["trades"][0]["trade_id"]=a[1][0]["trades"][0]["trade_id"]
            else:
                a[0][240]["payload"]["world"]["news"]=[];a[0][240]["public_sha256"]=sha(canonical(a[0][240]["payload"]))
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):derive_paid_windows(*a,SYMS,shocked=True,expected_total_trade_count=14400)
if __name__=="__main__":unittest.main(verbosity=2)
