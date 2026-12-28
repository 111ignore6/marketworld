"""Focused pure public market diagnostic check; no actual B1 rows or market."""
from __future__ import annotations
import argparse
import copy
import hashlib
from pathlib import Path
from types import SimpleNamespace

SHA="e6436e9c477b9e5aa83ee80107d122f3161f60c123e24b650a36f7fa3bc6722c"

def check_source(source):
    assert hashlib.sha256(source).hexdigest()==SHA
    ns={"__name__":"_public_market_diagnostic_test","__file__":"verify_bound_external.py"}
    exec(compile(source,"verify_bound_external.py","exec"),ns)
    Acc=ns["PublicMarketDiagnostics"]; Reject=ns["Reject"]
    def side(px,first,total):
        return {"price_ticks":px,"first_fifo_quantity":first,"aggregate_quantity":total}
    def quote(sym,halt,bid,ask,vol,turn):
        return ({"instrument_id":sym,"trading_halted":halt,"best_bid":[bid["price_ticks"],bid["first_fifo_quantity"]] if bid else None,
                 "best_ask":[ask["price_ticks"],ask["first_fifo_quantity"]] if ask else None,
                 "cumulative_volume":vol,"cumulative_turnover_minor":turn},
                {"instrument_id":sym,"trading_halted":halt,"bid":bid,"ask":ask})
    def frame(w,seq,day,window,qs,refs):
        return {"cut":{"head_sequence":seq},"payload":{"market_window":w,"logical_tick":120+w,
             "world":{"day":day,"window":window,"reference_ticks":refs},
             "quotes":[q for q,_ in qs],"aggregate_top_depth":[d for _,d in qs]}}
    def trade(sym,tick,price,qty):
        return {"instrument_id":sym,"executed_at":tick,"price_ticks":price,"quantity":qty}
    refs=[["F01",100],["F02",100]]
    frames=[frame(1,1,0,0,[quote("F01",False,side(99,2,15),side(101,3,20),0,0),
                           quote("F02",False,None,side(101,2,9),0,0)],refs),
            frame(2,3,0,1,[quote("F01",False,side(100,1,30),None,2,200),
                           quote("F02",True,side(100,1,5),side(100,1,8),0,0)],refs),
            frame(3,5,0,2,[quote("F01",False,side(102,1,9),side(100,1,7),2,200),
                           quote("F02",False,None,None,3,297)],refs)]
    def drive(acc):
        for seq,tick,fills in [(1,121,[]),(2,121,[trade("F01",121,100,2)]),
                               (3,122,[]),(4,122,[trade("F02",122,99,3)]),(5,123,[])]:
            acc.event({"sequence":seq,"tick":tick,"trades":fills})
    profiles=[{"symbol":"F01","industry":"materials"},{"symbol":"F02","industry":"materials"}]
    acc=Acc(["F01","F02"],frames)
    drive(acc)
    report=acc.safe_summary(2,None,profiles)
    p=report["pooled_counts_and_paid_totals"];a=report["per_public_symbol_aggregate"]["F01"]
    assert p["public_symbol_window_points"]==6 and p["nonhalted_points"]==5
    assert p["nonhalted_ordered_two_sided_points"]==1 and p["locked_two_sided_points"]==1
    assert p["crossed_two_sided_points"]==1 and p["traded_symbol_window_cells"]==2
    assert p["distinct_market_windows_with_any_trade"]==2 and p["actual_trade_count"]==2
    assert p["actual_volume_shares"]==5 and p["actual_turnover_minor"]==497
    assert a["ordered_spread_centibps_floor"]=={"count":1,"min":20000,"median":20000,"max":20000}
    assert a["bid_gross_top_shares"]=={"count":3,"min":9,"median":15,"max":30}
    print("Synthetic public grid: one ordered nonhalted quote; missing, halt, locked and crossed counted separately.")
    print("Synthetic actual-flow fixture: exact cumulative cut reconciliation, once per trade, distinct market and symbol windows.")
    def denied(label,fn):
        try:fn()
        except Reject as e:print(label+": "+str(e))
        else:raise AssertionError(label)
    wrong=copy.deepcopy(frames);wrong[1]["payload"]["quotes"][0]["cumulative_volume"]+=1
    denied("wrong public traded cumulative",lambda:drive(Acc(["F01","F02"],wrong)))
    denied("wrong normalized trade count",lambda:acc.safe_summary(3,None,profiles))
    # One fixture window per day, used only to isolate fixed day grouping and
    # incomplete paired symbol support. Not a real market clock or source run.
    long_frames=[]; events=[];vol={"F01":0,"F02":0};turn={"F01":0,"F02":0}
    for day in range(13):
        tick=121+day; seq=3*day+1
        qs=[quote(s,False,side(99,1,15),side(101,1,15),vol[s],turn[s]) for s in ("F01","F02")]
        ref=120 if day>=10 else 100
        long_frames.append(frame(day+1,seq,day,0,qs,[["F01",ref],["F02",ref]]))
        events.append({"sequence":seq,"tick":tick,"trades":[]})
        for n,s in enumerate(("F01","F02"),1):
            fills=[]
            if day in (3,4,5,10,11,12) and not (s=="F02" and day==11):
                px=110 if day>=10 else 100;qty=10
                fills=[trade(s,tick,px,qty)]
                vol[s]+=qty;turn[s]+=px*qty
            events.append({"sequence":seq+n,"tick":tick,"trades":fills})
    target=Acc(["F01","F02"],long_frames,windows_per_day=1)
    for e in events:target.event(e)
    command=SimpleNamespace(accepted_after_day=5,effective_day=8,release_day=10,release_window=0,
                            target_kind="industry",target="materials")
    result=target.safe_summary(11,command,profiles)["descriptive_public_physical_target_response"]
    assert result["complete_actual_vwap_target_symbols"]==1 and result["equal_symbol_mean_actual_vwap_change_bps"] is None
    assert result["per_public_target_symbol"]["F01"]["actual_daily_vwap_pre_post_change_bps"]==1000.0
    assert result["per_public_target_symbol"]["F02"]["actual_daily_vwap_pre_post_change_bps"] is None
    assert result["equal_symbol_mean_published_reference_change_bps"]==2000.0
    assert result["causal_inference"] is False
    print("Synthetic target basket: missing paid target-day remains null, no basket fill/imputation; independently described reference change separate.")
    print("No B1 raw data, actual market, DB, SDK, ranking or causal inference.")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--verifier",type=Path,required=True)
    a=p.parse_args();check_source(a.verifier.read_bytes())

if __name__=="__main__":
    main()
