"""Pure external receipt/order/control boundary regressions, no market, no DB."""
from types import SimpleNamespace
from copy import deepcopy
import unittest
from verify_endogenous_local_external_v1 import (IndependentOwnArithmetic,verify_exact_orders,digest,
    verify_local_operational_group,verify_reported_operational_group,LOCAL_FORMAL_GROUP_POLICY,
    LOCAL_FORMAL_GROUP_POLICY_SHA256)
from endogenous_participant_actor_replay_v1 import exact_entrant_action,ParticipantPaidCoverage

def cut(seq,tick,cash,carry,paid,turnover,positions,reserved_cash=0,reserved_positions=()):
    return SimpleNamespace(sequence=seq,tick=tick,accounts=(SimpleNamespace(account_id="entrant",cash_minor=cash,
        fee_remainder=carry,cumulative_paid_fee_minor=paid,cumulative_turnover_minor=turnover,positions=positions,
        reserved_cash_minor=reserved_cash,reserved_positions=reserved_positions),))
def receipt(seq,side,price,qty,tick,carry,passive=False):
    n=price*qty;paid,rem=divmod(carry+n*5,10000)
    return {"sequence":seq,"trade_index":0,"trade_id":f"fixture-{seq}","order_id":"entrant:local",
        "instrument_id":"F01","executed_at":tick,"passive":passive,"side":side,"price_ticks":price,"quantity":qty,
        "notional_minor":n,"paid_fee_minor":paid,"remainder_before":carry,"remainder_after":rem}

class Tests(unittest.TestCase):
    def test_independent_optional_group_identity_and_actual_report(self):
        sha=LOCAL_FORMAL_GROUP_POLICY_SHA256
        self.assertEqual(sha,digest(LOCAL_FORMAL_GROUP_POLICY))
        self.assertEqual(verify_local_operational_group({}, {}, {}), {})
        p={"local_operational_policy_sha256":sha}
        c={"local_operational_policy":deepcopy(LOCAL_FORMAL_GROUP_POLICY)}
        a={"local_operational_policy_sha256":sha}
        wanted=verify_local_operational_group(p,c,a)
        self.assertEqual(wanted,{"local_operational_policy_sha256":sha,
                                "actual_history_group_traders":16,"actual_formal_group_traders":128})
        verify_reported_operational_group(wanted,wanted)
        for pc,cc,ac in (({},c,a),(p,c,{}),(p,{"local_operational_policy":dict(LOCAL_FORMAL_GROUP_POLICY,history_group_traders=128)},a)):
            with self.assertRaises(ValueError):verify_local_operational_group(pc,cc,ac)
        with self.assertRaises(ValueError):verify_reported_operational_group(dict(wanted,actual_formal_group_traders=16),wanted)
        with self.assertRaises(ValueError):verify_reported_operational_group(wanted,{})
    def test_receipts_actual_cash_positions_each_cut(self):
        a=IndependentOwnArithmetic(100000000)
        a.apply([],cut(100,121,100000000,0,0,0,()),"entrant")
        b=receipt(101,"buy",100,1,121,0);c=cut(200,125,99999900,500,0,100,(("F01",1),))
        a.apply([b],c,"entrant")
        s=receipt(201,"sell",2000,1,125,500,True)
        a.apply([s],cut(300,129,100001899,500,1,2100,()),"entrant")
        self.assertEqual(a.active,1);self.assertEqual(a.passive,1);self.assertEqual(a.cash,100001899)
        # False intermediate cash/qty would previously only be caught at terminal.
        for bad in (cut(200,125,99999901,500,0,100,(("F01",1),)),
                    cut(200,125,99999900,500,0,100,(("F01",2),))):
            t=IndependentOwnArithmetic(100000000)
            with self.assertRaises(ValueError):t.apply([b],bad,"entrant")
    def test_terminal_legitimate_no_fill_and_carry_only(self):
        fee=SimpleNamespace(config=SimpleNamespace(fee_execution_binding=SimpleNamespace(record=lambda:{"fixture":"binding"})))
        p={"core_sha256":"a"*64,"transport_commitment":"b"*64}
        for has_fill in (False,True):
            t=IndependentOwnArithmetic(100000000)
            legs=[receipt(101,"buy",100,1,121,0)] if has_fill else []
            t.apply(legs,cut(200,125,99999900 if has_fill else 100000000,500 if has_fill else 0,0,100 if has_fill else 0,(("F01",1),) if has_fill else ()),"entrant")
            for _ in range(180):t.apply([],cut(300,841,t.cash,t.carry,t.fees,t.turnover,tuple((k,v) for k,v in t.positions.items() if v)),"entrant")
            paid={"verified_own_receipts":t.receipts,"positive_paid_receipts":0,"active_own_receipts":t.active,"passive_own_receipts":t.passive,
                "actual_entrant_paid_fee_minor":0,"actual_entrant_remainder":t.carry,"own_receipts_sha256":digest(legs),
                "independent_terminal_fee_state_sha256":"f"*64}
            account={"cash_minor":t.cash,"positions":[{"instrument_id":"F01","quantity":1}] if has_fill else []}
            state={"own_cash_minor":t.cash,"own_cumulative_paid_fee_minor":0,"own_fee_remainder":t.carry}
            actual=t.outcome(paid,account,[],state,p,fee)
            self.assertEqual(actual["category"],"own-fills-zero-paid-fee" if has_fill else "no-own-fills")
            self.assertEqual(actual["actual_terminal_records_sha256"],digest({"version":"canonical-account-orders-fee-cut-v1",
                "account":account,"own_orders":[],"terminal_fee_state":state}))
    def test_per_order_reserve_forgery_cannot_hide_in_sum(self):
        orders={"entrant:a":SimpleNamespace(participant="entrant",symbol="F01",side="buy",price=1000,remaining=1),
                "entrant:b":SimpleNamespace(participant="entrant",symbol="F02",side="buy",price=2000,remaining=1),
                "entrant:c":SimpleNamespace(participant="entrant",symbol="F01",side="sell",price=100,remaining=2)}
        reducer=SimpleNamespace(orders=orders)
        own=SimpleNamespace(reserved_cash_minor=3002,reserved_positions=(("F01",2),))
        wire=[{"order_id":k[8:],"instrument_id":o.symbol,"side":o.side,"limit_price_ticks":o.price,
               "remaining_quantity":o.remaining,"current_tick":841,"market_revision":2,"reserved_cash_minor":r}
              for (k,o),r in zip(orders.items(),(1001,2001,0))]
        verify_exact_orders(wire,reducer,"entrant",841,2,own)
        forged=deepcopy(wire);forged[0]["reserved_cash_minor"]+=1;forged[1]["reserved_cash_minor"]-=1
        with self.assertRaisesRegex(ValueError,"individual-durable-own-order"):
            verify_exact_orders(forged,reducer,"entrant",841,2,own)
        own.reserved_positions=(("F01",1),("F02",1))
        with self.assertRaises(ValueError):verify_exact_orders(wire,reducer,"entrant",841,2,own)
    def test_entrant_command_origin_and_request_scoped(self):
        a={"kind":"submit","order_id":"x","instrument_id":"F01","side":"buy","quantity":1,"price_ticks":10}
        app={"decision":{"round":1,"actions":[a]},"receipts":[{}]}
        row={"participant_id":"entrant","action_id":"paced-http-full:1:0","event_type":"submit_order",
             "payload":{"action_type":"submit_order","order_id":"entrant:x","expected_revision":None,
                        "instrument_id":"F01","side":"buy","quantity":1,"price_ticks":10}}
        self.assertEqual(exact_entrant_action(app,0,row)[0],"paced-http-full:1:0")
        for key,val in (("action_id","paced-http-full:2:0"),("participant_id","bg-0001"),("event_type","cancel_order")):
            changed=dict(row,**{key:val})
            with self.assertRaises(ValueError):exact_entrant_action(app,0,changed)
        changed=deepcopy(row);changed["payload"]["quantity"]=2
        with self.assertRaises(ValueError):exact_entrant_action(app,0,changed)
    def test_actual_entrant_taker_and_resting_trade_count_once(self):
        symbols=tuple(f"F{i:02d}" for i in range(1,21))
        r=SimpleNamespace(participant_id="bg-1",role="maker",initial_cash_minor=100,initial_quantity=3)
        p=ParticipantPaidCoverage(symbols,(r,))
        a=SimpleNamespace(trade_id="actual-shaped-fixture-a",instrument_id="F01",buyer_id="entrant",seller_id="bg-1",
                         buy_order_id="e-buy",sell_order_id="m-sell",executed_at=121,quantity=1,price_ticks=10)
        b=SimpleNamespace(trade_id="actual-shaped-fixture-b",instrument_id="F01",buyer_id="bg-1",seller_id="entrant",
                         buy_order_id="m-buy",sell_order_id="e-sell",executed_at=125,quantity=2,price_ticks=15)
        p.trade(a,"entrant","e-buy",121,"buy");p.trade(b,"bg-1","m-buy",125,"buy")
        out=p.result()
        self.assertEqual(out["formal_paid_trades"],2);self.assertEqual(out["formal_paid_shares"],3)
        self.assertEqual(out["formal_role_paid_flow"]["entrant"]["taker_paid_trades"],1)
        self.assertEqual(out["formal_role_paid_flow"]["entrant"]["resting_paid_shares"],2)
        with self.assertRaises(ValueError):p.trade(a,"entrant","e-buy",121,"buy")
if __name__=="__main__":unittest.main()
