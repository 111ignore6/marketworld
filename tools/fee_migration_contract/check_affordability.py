"""Arithmetic and old identity proof; no market opens."""
from __future__ import annotations

import json
import random
from pathlib import Path

from fee_affordability import max_buy_quantity
from marketworld.market.fee_policy import (
    ACCOUNT_CARRY_FEE_POLICY, LEGACY_FEE_POLICY, unit_lot_buy_reserve,
)
from marketworld.scenarios.paced_http_full_plan import Plan
from marketworld.scenarios.paced_http_full_runtime import KNOWN_PLANS


def main() -> None:
    rng = random.Random(20261229)
    counts = {"legacy_maker": 0, "legacy_bounded": 0, "carry_maximal": 0}
    for _ in range(12000):
        price = rng.randrange(1, 1000001)
        lot = rng.choice((1, 2, 10, 100, 10000))
        rate = rng.choice((0,1,5,100,10000,rng.randrange(10001)))
        cash = rng.randrange(10**10)
        unit = price * lot
        expected = cash * 10000 // (unit * (10000 + rate))
        n = (expected + 1) * unit
        if n + n * rate // 10000 <= cash:
            expected += 1
        maker = max_buy_quantity(cash_minor=cash,price_ticks=price,lot_size=lot,
            fee_bps=rate,fee_policy=LEGACY_FEE_POLICY,legacy_intent_sizing="inventory-maker-v1")
        assert maker == expected * lot
        assert maker * price + maker * price * rate // 10000 <= cash
        n=(maker+lot)*price
        assert n+n*rate//10000 > cash
        counts['legacy_maker']+=1
        bounded=max_buy_quantity(cash_minor=cash,price_ticks=price,lot_size=lot,
            fee_bps=rate,fee_policy=LEGACY_FEE_POLICY,legacy_intent_sizing="bounded-taker-v1")
        old=cash*10000//(price*(10000+rate))//lot*lot
        assert bounded==old
        counts['legacy_bounded']+=1
        carry=max_buy_quantity(cash_minor=cash,price_ticks=price,lot_size=1,
            fee_bps=rate,fee_policy=ACCOUNT_CARRY_FEE_POLICY,legacy_intent_sizing="inventory-maker-v1")
        assert carry==max_buy_quantity(cash_minor=cash,price_ticks=price,lot_size=1,
            fee_bps=rate,fee_policy=ACCOUNT_CARRY_FEE_POLICY,legacy_intent_sizing="bounded-taker-v1")
        assert carry==0 or unit_lot_buy_reserve(price,carry,rate)<=cash
        assert unit_lot_buy_reserve(price,carry+1,rate)>cash
        counts['carry_maximal']+=1
    common=dict(cash_minor=31567,price_ticks=1972,lot_size=1,fee_bps=5)
    legacy=max_buy_quantity(**common,fee_policy=LEGACY_FEE_POLICY,legacy_intent_sizing="inventory-maker-v1")
    carry=max_buy_quantity(**common,fee_policy=ACCOUNT_CARRY_FEE_POLICY,legacy_intent_sizing="inventory-maker-v1")
    assert (legacy,carry)==(16,15)
    assert unit_lot_buy_reserve(1972,16,5)==31568
    rejected=0
    for override in ({"lot_size":2},{"cash_minor":-1},{"fee_bps":True},{"price_ticks":0},{"fee_policy":"unknown"}):
        try:max_buy_quantity(**{**common,"fee_policy":ACCOUNT_CARRY_FEE_POLICY,"legacy_intent_sizing":"inventory-maker-v1",**override})
        except ValueError:rejected+=1
        else:raise AssertionError('invalid input admitted')
    fixture=Path(__import__('marketworld.scenarios.paced_http_full_plan',fromlist=['__file__']).__file__).resolve().parent/'fixtures'/'exam_stimulus_known_demo.json'
    ids={p:Plan(p,fixture).commitment for p in KNOWN_PLANS}
    assert ids==KNOWN_PLANS
    print(json.dumps({'scope':'arithmetic helper only, no changes to live actor or market, no market execution','cases':counts,'counterexample':{'cash_minor':31567,'price_ticks':1972,'fee_bps':5,'legacy_maker_quantity':legacy,'carry_quantity':carry,'carry_reserve_for_16':31568},'invalid_rejected':rejected,'exact_known_plan_ids':ids,'legacy_fee_default_unchanged':True},sort_keys=True))

if __name__=='__main__':main()
