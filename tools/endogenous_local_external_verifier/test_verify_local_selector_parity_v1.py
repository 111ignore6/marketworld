"""Source-only falsification: no SDK, market, DB, or random control key."""
import unittest
from types import SimpleNamespace
from verify_local_selector_parity_v1 import AsOf,Reject,digest,b_input

class Tests(unittest.TestCase):
    def setup(self):
        symbols=[f"S{i:02d}" for i in range(20)]
        c={"decisions":180,"market_windows":720,"fee_execution":{"fee_bps":5,"fee_denominator":10000,"reserve_rule":"unit-share-ceil-v1"}}
        h={"history_sessions":120,"history_sha256":"a"*64,"traded_history":[{"symbol":s,"day":d,"volume":1,"trade_count":1,"close_ticks":100+d+129} for s in symbols for d in range(-120,0)]}
        return symbols,AsOf(c,h)

    def frame(self,symbols,n):
        tick=121+4*(n-1);d=(n-1)//6;b=120+d*24
        p={s:{"price_ticks":228 if d==0 else 300,"last_trade_tick":120 if s=="S00" else b,"completed_through_tick":b} for s in symbols}
        return {"round":n,"tick":tick,"market_window":tick-120,"max_actions":16,
                "trading_rules":{"fee_bps":5,"fee_policy":"account-carry-fee-v1","lot_sizes":dict.fromkeys(symbols,1)},
                "prior_traded_closes":{"market_window":1+d*24,"boundary":b,"mapping":p,"sha256":digest(p)},
                "public_history":{"route":"/history","history_sha256":"a"*64,"sessions":120},
                "public_company_profiles":[{"symbol":s,"industry":"I"} for s in reversed(symbols)],
                "observation":{"market_revision":n,"current_tick":tick,"account":{"cash_minor":100,"reserved_cash_minor":1,"available_cash_minor":99,
                   "positions":[{"instrument_id":"S00","quantity":3,"reserved_quantity":1,"available_quantity":2}]},
                   "instruments":[{"instrument_id":s,"best_bid":[190,2],"best_ask":[200,3],"trading_halted":s=="S00"} for s in reversed(symbols)]},
                "execution_fee_state":{"market_revision":n},"own_orders":[],
                "world":{"reference_ticks":{"S00":999999},"news":[{"future":"poison"}]}}

    def test_actual_paid_close_window_and_halt(self):
        s,norm=self.setup()
        for n in range(1,8):
            f=self.frame(s,n);v,r=norm.normalized(f)
        # Day 1 historical close for S00 was stale, not real paid day.
        self.assertIsNone(v["instruments"][0]["traded_closes_ticks"][-1])
        self.assertEqual(v["instruments"][1]["traded_closes_ticks"][-1],300)
        self.assertEqual(len(v["instruments"][0]["traded_closes_ticks"]),121)
        self.assertIsNone(v["instruments"][0]["bid_ticks"])
        self.assertEqual(r["observation"]["instruments"][0]["best_bid"],[190,2])
        self.assertTrue(r["observation"]["instruments"][0]["trading_halted"])
        self.assertEqual(v["active_directional_facts"],[])
        self.assertNotIn("world",r)
        self.assertNotIn("traded_closes_ticks",r["observation"]["instruments"][1])

    def test_changed_close_inside_one_day_rejected(self):
        s,norm=self.setup();norm.normalized(self.frame(s,1));f=self.frame(s,2)
        f["prior_traded_closes"]["mapping"]["S00"]["price_ticks"]=301
        f["prior_traded_closes"]["sha256"]=digest(f["prior_traded_closes"]["mapping"])
        with self.assertRaises(Reject):norm.normalized(f)

    def test_forged_current_available_cash_rejected(self):
        s,norm=self.setup();f=self.frame(s,1)
        f["observation"]["account"]["available_cash_minor"]=100
        with self.assertRaises(Reject):norm.normalized(f)

if __name__=="__main__":unittest.main()
