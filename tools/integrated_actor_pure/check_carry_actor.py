"""Pure carry affordability counterexamples. No RunManager, store, orders or market."""
from marketworld.market.accounting import AccountState
from marketworld.market.fee_policy import unit_lot_buy_reserve
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import MarketSnapshot
from marketworld.market.models import Side
from marketworld.scenarios import background_market_carry_actor_research as a

P=1972
F=5
CASH=31567
SPEC=InstrumentSpec("F","F",initial_price_ticks=P)

def main():
    assert 16*P+(16*P*F//10000)==CASH
    assert unit_lot_buy_reserve(P,16,F)==31568
    assert unit_lot_buy_reserve(P,15,F)==29595
    assert a._carry_affordable_units(SPEC,P,CASH,F)==15
    assert a._carry_affordable_units(SPEC,P,1972,F)==0
    print("exact legacy16 / carry15",CASH,unit_lot_buy_reserve(P,16,F),unit_lot_buy_reserve(P,15,F))

    maker=a.BackgroundTrader("m","F","maker",16,10_000_000,100000)
    acct=AccountState("m",CASH,{"F":100000})
    q=MarketSnapshot("F","F",0,None,None,1972,None,None,None,0,0,None)
    intents=a._inventory_maker_intents(maker,SPEC,q,1977,5,acct,F)
    bid=next(x for x in intents if x.side is Side.BUY)
    ask=next(x for x in intents if x.side is Side.SELL)
    assert bid.price_ticks==P and bid.quantity==15
    assert ask.quantity==24
    print("maker exact bid/unchanged sell",bid,ask)

    for role in ("liquidity","momentum"):
        tr=a.BackgroundTrader(role,"F",role,16,10_000_000,100000)
        intent=a.Intent("act",Side.BUY,P,16)
        ac=AccountState(role,CASH,{"F":100000})
        result=a._bounded_price_taker(tr,SPEC,intent,P,61,121,ac,F)
        assert len(result)==1 and result[0].quantity==15
        print("bounded taker",role,result[0].quantity)

    for role in ("maker","value","momentum","noise","liquidity"):
        tr=a.BackgroundTrader(role,"F",role,16,10_000_000,100000)
        raw=a.Intent("bid" if role=="maker" else "act",Side.BUY,P,16)
        # Pure group-state analogue, not actual grouped commit: every read
        # returns current memorandum reservation, not earlier cached balances.
        state=AccountState(role,CASH,{"F":100000})
        seen=[]
        def fresh(pid):
            assert pid==role
            seen.append(state.available_cash_minor)
            return state.detached_copy()
        first=a._fresh_cash_submission(raw,tr,SPEC,F,fresh)
        assert first is not None and first.quantity==15
        state.reserved_cash_minor=29595 # previous in-group commitment leaves 1972
        after=a._fresh_cash_submission(raw,tr,SPEC,F,fresh)
        assert after is None and seen==[31567,1972]
        sell=a.Intent("ask" if role=="maker" else "act",Side.SELL,P,16)
        assert a._fresh_cash_submission(sell,tr,SPEC,F,fresh)==sell and seen==[31567,1972]
        print("fresh final gate",role,"15 then skip",seen)

    for role in ("value","momentum","noise","liquidity"):
        tr=a.BackgroundTrader(role,"F",role,16,10_000_000,100000)
        raw=a.Intent("act",Side.BUY,P,16)
        ac=AccountState(role,CASH,{"F":100000})
        audit={}
        result=a._size_nonmaker_intents((raw,),tr,SPEC,P,61,ac,F,audit)
        assert len(result)==1 and result[0].quantity==15
        assert audit[role]["sized_intents"]==1 and "emitted_intents" not in audit[role]
        exact7=7*unit_lot_buy_reserve(P,1,F)
        later=AccountState(role,CASH,{"F":100000},reserved_cash_minor=CASH-exact7)
        final=a._fresh_cash_submission(result[0],tr,SPEC,F,lambda _:later)
        assert final is not None and final.quantity==7
        a._record_final_role_intent(role,raw.quantity,result[0],final,audit)
        counters=audit[role]
        assert counters["emitted_intents"]==1 and counters["emitted_quantity"]==7
        assert counters["emitted_notional"]==7*P and counters["fresh_cash_capped"]==1
        skip={}
        result2=a._size_nonmaker_intents((raw,),tr,SPEC,P,61,ac,F,skip)
        later.reserved_cash_minor=29595
        final2=a._fresh_cash_submission(result2[0],tr,SPEC,F,lambda _:later)
        assert final2 is None
        a._record_final_role_intent(role,raw.quantity,result2[0],final2,skip)
        assert skip[role]["sizing_skips"]==1 and skip[role]["skip_cash"]==1
        assert skip[role]["fresh_cash_skipped"]==1 and "emitted_quantity" not in skip[role]
        print("formal role sizing and final audit",role,counters,skip[role])
    try:
        a._carry_affordable_units(InstrumentSpec("F","F",lot_size=2),P,CASH,F)
    except ValueError:
        pass
    else:
        raise AssertionError("nonunit lot entered carry sizing")
    print("pure_account_carry_sizing_counterexamples",True,"actual_market_runs",False)

if __name__=="__main__":
    main()
