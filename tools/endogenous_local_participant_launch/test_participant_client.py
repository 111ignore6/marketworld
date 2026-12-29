"""Wholly invented source-only fixtures. No SDK/network, market, DB or seed generation."""
from __future__ import annotations

import copy
import dataclasses
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from participant_client import (AdapterError, History, Normalizer, b_frame, canonical,
                                digest_bytes, load_exact, quote_side, check_actions)

SYMBOLS = [f"F{i:02}" for i in range(20)]


def opened():
    h = {"history_sessions": 120, "reference_history": [{"day": d, "reference_ticks": {s: 999999 for s in SYMBOLS}} for d in range(-120,0)],
         "basis": {"continuous_with_formal_exchange": True,"missing_trades_are_null":True,
                   "reference_is_not_traded_price":True,"volume_unit":"shares"},
         "traded_history":[{"symbol":s,"day":d,"close_ticks":None if s == "F01" else 10000+d,
                            "trade_count":0 if s=="F01" else 1,"volume":0 if s=="F01" else 4}
                           for s in SYMBOLS for d in range(-120,0)]}
    h["history_sha256"]=digest_bytes(canonical(h))
    return {"contract":{"decisions":180,"market_windows":720,"fee_execution":{"fee_bps":5,
        "fee_denominator":10000,"reserve_rule":"unit-share-ceil-v1"}},"history":h}


def packet(n):
    day=(n-1)//6
    boundary=120+day*24
    a={s:{"price_ticks":None,"last_trade_tick":None,"completed_through_tick":boundary}
       if s=="F01" else {"price_ticks": 9999 if day==0 or s=="F02" else 11000+day,
                         "last_trade_tick":120 if day==0 or s=="F02" else boundary-23,
                         "completed_through_tick":boundary} for s in SYMBOLS}
    w={"round":n,"tick":121+4*(n-1),"market_window":1+4*(n-1),"max_actions":16,
       "prior_traded_closes":{"market_window":1+day*24,"boundary":boundary,"mapping":a,
                             "sha256":digest_bytes(canonical(a))},
       "trading_rules":{"fee_bps":5,"fee_policy":"account-carry-fee-v1","lot_sizes":dict.fromkeys(SYMBOLS,1)},
       "public_history":{"route":"/history","history_sha256":opened()["history"]["history_sha256"],"sessions":120},
       "public_company_profiles":[{"symbol":s,"industry":"S"+str(i%5),"shares":1234} for i,s in enumerate(SYMBOLS)],
       "observation":{"market_revision":2*n,"current_tick":121+4*(n-1),
                      "account":{"cash_minor":1000000,"available_cash_minor":900000,"reserved_cash_minor":100000,
                                 "positions":[{"instrument_id":"F00","quantity":23,"reserved_quantity":2,"available_quantity":21}]},
                      "instruments":[{"instrument_id":s,"best_bid":[10000,3],"best_ask":[10010,4],
                                      "trading_halted":s=="F03","best_price_aggregate_quantity":500,
                                      "reference_ticks":909090} for s in SYMBOLS]},
       "own_orders":[{"instrument_id":"F00","order_id":"own-1","remaining_quantity":2,
                      "current_tick":121+4*(n-1),"market_revision":2*n}],
       "world":{"arbitrary_nominal_signal":0.99,"fact":{"direction":"adverse","symbol":"F00"}}}
    return {"window":w,"execution_fee_state":{"market_revision":2*n},"actual_fee_receipts":[]}


class Tests(unittest.TestCase):
    def test_no_hidden_reference_or_aggregate_depth_or_guessed_direction(self):
        left,right=Normalizer(opened()),Normalizer(opened())
        x,y=packet(1),packet(1)
        y["window"]["world"]={"future_private": [{"symbol":"F00","direction":"adverse"}]}
        for r in y["window"]["observation"]["instruments"]:
            r["reference_ticks"]=-123
            r["best_price_aggregate_quantity"]=10000000
        a,r=left.view(x)
        self.assertEqual((a,r),right.view(y))
        self.assertEqual(a["instruments"][0]["bid_fifo_quantity"],3)
        self.assertEqual(a["instruments"][0]["ask_fifo_quantity"],4)
        self.assertEqual(a["instruments"][1]["traded_closes_ticks"],[None]*120)
        self.assertEqual(a["active_directional_facts"],[])
        self.assertEqual(a["instruments"][3]["bid_ticks"],None)
        self.assertEqual(r["observation"]["instruments"][3]["best_bid"],[10000,3])
        self.assertTrue(r["observation"]["instruments"][3]["trading_halted"])
        self.assertNotIn("traded_closes_ticks",str(r))
        self.assertNotIn("reference",str(r))
        self.assertEqual(r["observation"]["account"]["positions"][0]["reserved_quantity"],2)

    def test_actual_completed_calendar_no_stale_imputation(self):
        norm=Normalizer(opened())
        for n in range(1,14):
            a,_=norm.view(packet(n))
            self.assertEqual(len(a["instruments"][0]["traded_closes_ticks"]),120+(n-1)//6)
        self.assertEqual(a["instruments"][0]["traded_closes_ticks"][-2:],[11001,11002])
        self.assertEqual(a["instruments"][2]["traded_closes_ticks"][-2:],[None,None])

    def test_invalid_tick_position_prior_and_missing_actual_data_fail(self):
        for mutate in [
            lambda w:w.update(tick=999),
            lambda w:w["observation"]["account"]["positions"][0].update(available_quantity=22),
            lambda w:w["own_orders"][0].update(current_tick=0),
            lambda w:w["prior_traded_closes"].update(sha256="0"*64),
            lambda w:w["public_company_profiles"].pop(),
            lambda w:w["observation"]["instruments"][0].update(best_bid=[10000,0]),
        ]:
            x=packet(1);mutate(x["window"])
            with self.assertRaises(AdapterError):
                Normalizer(opened()).view(x)
        x=opened();x["history"]["traded_history"].pop()
        with self.assertRaises(AdapterError):Normalizer(x)
        x=opened();x["history"]["traded_history"][0]["close_ticks"]=None
        with self.assertRaises(AdapterError):Normalizer(x)

    def test_daily_anchor_changed_even_if_self_rehashed(self):
        norm=Normalizer(opened());norm.view(packet(1))
        x=packet(2)
        p=x["window"]["prior_traded_closes"]
        p["mapping"]["F00"]["price_ticks"]+=1
        p["sha256"]=digest_bytes(canonical(p["mapping"]))
        with self.assertRaises(AdapterError):norm.view(x)

    def test_b_mapping_current_actual_first_fifo_and_own_reserves(self):
        p=SimpleNamespace(
            Frame=dataclasses.make_dataclass("Frame","round total_rounds max_actions fee_bps cash_minor available_cash_minor quotes positions active_orders adverse_fact_symbols".split()),
            Quote=dataclasses.make_dataclass("Quote","symbol bid ask bid_fifo ask_fifo".split()),
            Position=dataclasses.make_dataclass("Position","symbol quantity reserved".split()),
            OwnOrder=dataclasses.make_dataclass("OwnOrder","order_id symbol".split()))
        a,_=Normalizer(opened()).view(packet(1))
        fr=b_frame(p,a)
        self.assertEqual((fr.quotes[0].bid,fr.quotes[0].bid_fifo),(10000,3))
        self.assertIsNone(fr.quotes[3].ask)
        self.assertEqual(fr.positions[0].reserved,2)
        self.assertEqual(fr.active_orders[0].order_id,"own-1")
        self.assertEqual(fr.adverse_fact_symbols,())

    def test_hold_explicit_180_sequential_empty_without_seed(self):
        p=Path(__file__).with_name("policy-HOLD.py")
        m=load_exact("_test_frozen_hold",p.read_bytes(),p)
        h=m.HoldControl()
        for n in range(1,181):
            self.assertEqual(h.choose({"round":n,"observed_revision":n*2}),([],{"reason":"predeclared-hold"}))
        with self.assertRaises(ValueError):h.choose({"round":181,"observed_revision":362})

    def test_no_action_rewriting_and_canonical_sdk_record(self):
        actions=[{"kind":"cancel","order_id":"sub-1"}]
        self.assertIs(check_actions(actions,16),actions)
        with self.assertRaises(AdapterError):check_actions(actions,0)
        self.assertEqual(canonical({"kind":"ready","status":202}),b'{"kind":"ready","status":202}')
        self.assertEqual(quote_side(None),(None,None))

if __name__=="__main__":unittest.main()
