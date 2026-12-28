"""Pure arithmetic and exact archived source-bound anchor checks, no exchange.

Uses the actual public safe anchor solely as a fixed aggregate test vector.
Mock window projections are hypothetical, never claimed as a new actual DB.
"""
from pathlib import Path
from fractions import Fraction
from unittest.mock import patch
import unittest
import public_known_maker_center_metrics_v1 as m
from public_known_hold_pair_metrics_v1 import PaidWindows

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw=Path(__file__).with_name("archived-safe-result.json").read_bytes()
        cls.anchor=m.load_anchor(cls.raw)
    def test_exact_anchor_reject_raw_change(self):
        for raw in (self.raw+b" ",self.raw[:-1],self.raw.replace(b"314159265",b"314159266")):
            with self.assertRaises(ValueError):m.load_anchor(raw)
        with self.assertRaises(ValueError):m.load_anchor(self.raw,"0"*64)
    def compare(self,mode,**changes):
        proof={**self.anchor["H"],**changes}
        p=self.anchor["actual_market_causal_model_contrast"]["periods"]
        actual=PaidWindows(m.SYMBOLS,True,{}, {},proof["actual_all_history_formal_trades"],
          proof["actual_formal_trades"],proof["actual_formal_volume"],proof["actual_formal_turnover_minor"],
          m.PREFIX["semantic_pre_effect_public_sha256"],m.PREFIX["semantic_pre_effect_actor_sha256"],0,0)
        def mock_window(_,s,days):
            label=next(k for k,v in m.PERIODS.items() if v==days)
            row=p["after_public"]["per_symbol"][s] if label=="pre" else p[label]["per_symbol"][s]
            x={**row["pre_equal" if label=="pre" else "H"]};x["vwap"]=m._f(x["vwap"]);x["reference"]=m._f(x["reference"])
            if label!="pre":
                if mode=="null" and s==m.TARGET[0] and label=="after_public":x["vwap"]=None;x["covered"]-=1
                if mode=="equal-control":x["vwap"]=m._f(row["H0"]["vwap"])
                if mode=="reference-tamper":x["reference"]+=1
            return x
        with patch.object(m,"_window",side_effect=mock_window):
            return m.compare_mask(actual,proof,self.anchor["actual_nominal_physical_flow_contrast"],self.raw)
    def test_anchored_equal_h_and_control(self):
        for mode,atten in (("same-h",0),("equal-control",1)):
            a=self.compare(mode)["periods"]["after_public"]["groups"]["target"]
            self.assertEqual(a["masked_covered_symbols"],4)
            self.assertEqual(m._f(a["descriptive_signed_attenuation"]),Fraction(atten))
            if atten==1:self.assertEqual(m._f(a["masked_minus_archived_H0_bps"]),0)
        self.assertIsNone(self.compare("same-h")["periods"]["effective_before_public"]["groups"]["target"]["descriptive_signed_attenuation"])
    def test_missing_support_makes_group_null(self):
        x=self.compare("null")["periods"]["after_public"]["groups"]["target"]
        self.assertEqual(x["masked_covered_symbols"],3)
        self.assertIsNone(x["masked_minus_archived_H0_bps"])
        self.assertIsNone(x["descriptive_signed_attenuation"])
    def test_reject_changed_true_reference_or_actual_prefix(self):
        with self.assertRaises(ValueError):self.compare("reference-tamper")
        with self.assertRaises(ValueError):self.compare("same-h",semantic_pre_effect_paid_accounts_sha256="0"*64)
        with self.assertRaises(ValueError):self.compare("same-h",actual_own_actions=1)
if __name__=="__main__":unittest.main(verbosity=2)
