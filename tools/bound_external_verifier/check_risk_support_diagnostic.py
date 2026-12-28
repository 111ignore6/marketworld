"""Pure diagnostic boundary fixtures only: never actual B1 data or a market."""
from __future__ import annotations
import argparse
import copy
import hashlib
from pathlib import Path
from types import SimpleNamespace

VERIFIER_SHA256="2da05c73e9279064d570cf1eb47377b234ba8648a466cdf705e8e0f840261be4"

def check_source(source):
    assert hashlib.sha256(source).hexdigest()==VERIFIER_SHA256
    ns={"__name__":"_risk_diagnostic_probe","__file__":"verify_bound_external.py"}
    exec(compile(source,"verify_bound_external.py","exec"),ns)
    check=ns["risk_grid_diagnostics"];summary=ns["safe_risk_diagnostics"]
    reject=ns["Reject"]
    policy={"decision_stride":4,"maximum_quote_age_ticks":4,"minimum_fresh_top_depth_bps_of_held_quantity":500,
            "small_print_bps_of_held_quantity":100}
    def top(price,qty,fresh,oldest=0,newest=0):
        return {"price_ticks":price,"quantity":qty,"fresh_quantity":fresh,
                "oldest_age_ticks":oldest,"newest_age_ticks":newest}
    def item(sym,bid,ask,gross,fee,supported,own_ask=None,residual=0,halted=False):
        return {"instrument_id":sym,"held_quantity":100,"needed_fresh_depth":5,"independent_bid":bid,
                "independent_ask":ask,"own_bid_excluded":None,"own_ask_excluded":own_ask,
                "trading_halted":halted,"quote_supported":supported,
                "quote_midpoint_ticks_x2":bid["price_ticks"]+ask["price_ticks"] if supported else None,
                "flags":[],"immediate_sale_quantity":100-residual,"residual_unsold_quantity":residual,
                "counterfactual_gross_minor":gross,"counterfactual_fee_minor":fee}
    def row(tick,pos=None):
        cash=100000 if pos is None else 90000
        supported=pos is None or pos["quote_supported"]; full=pos is None or not pos["residual_unsold_quantity"]
        exit_cash=cash+(pos["counterfactual_gross_minor"]-pos["counterfactual_fee_minor"] if pos else 0)
        quote=cash*2+(100*pos["quote_midpoint_ticks_x2"] if pos and supported else 0)
        return {"tick":tick,"positions_and_prints":[] if pos is None else [pos],
                "settled_cash_minor":cash,"old_last_trade_mark_equity_minor":100100 if pos else 100000,
                "quote_supported":supported,"quote_mark_equity_minor_x2":quote if supported else None,
                "fully_immediately_executable":full,"counterfactual_full_equity_minor":exit_cash if full else None,
                "counterfactual_partial_cash_minor_not_bound":exit_cash,"counterfactual_exit_fee_minor":pos["counterfactual_fee_minor"] if pos else 0}
    rows=[row(120),
          # Whole position can hypothetically sell to sufficient old bids; no
          # fresh independent bid, hence a different zero-freshness mark result.
          row(121,item("F01",top(90,150,0,6,5),top(92,10,10),9000,4,False)),
          # Missing independent ask. Own ask would create a two-sided mark if
          # wrongly included; diagnostic demonstrates that exclusion matters.
          row(122,item("F02",top(99,150,150),None,9900,4,False,own_ask=top(101,10,10))),
          # Both best levels too thin despite sufficient deeper buy ladder.
          row(123,item("F01",top(101,3,3),top(103,4,4),10003,5,False)),
          row(124,item("F01",top(100,100,100),top(104,10,10),10000,5,True))]
    def declared(points):
        values=[r["counterfactual_full_equity_minor"] for r in points]
        peak=values[0];mdd=0.0
        for v in values:
            peak=max(peak,v);mdd=max(mdd,(peak-v)/peak)
        return {"observation_count":len(values),"initial_equity_scaled_minor":values[0],
                "final_equity_scaled_minor":values[-1],"maximum_drawdown":mdd}
    risk={"policy":policy,"rows":rows,"rows_sha256":ns["digest"](rows),
          "quote_market_curve":None,"quote_decision_curve":None,
          "counterfactual_full_execution_market_curve":declared(rows),
          "counterfactual_full_execution_decision_curve":declared(rows[::4])}
    coverage={"expected_market_points":5,"expected_decision_points":2,"supported_quote_points":2,
              "supported_quote_decision_points":2,"fully_executable_points":5}
    diag=summary(risk,coverage,{"F01":1,"F02":1},ns["digest"](policy))
    market=diag["market_grid"]
    assert market["cash_only_points"]==1 and market["held_points"]==4
    assert market["held_quote_supported_points"]==1 and market["held_fully_immediately_executable_points"]==4
    assert market["nonexclusive_unsupported_reason_points"]["bid_age_only_best_level_below_required"]==1
    assert market["nonexclusive_unsupported_reason_points"]["ask_missing"]==1
    assert market["nonexclusive_unsupported_reason_points"]["bid_total_best_level_below_required"]==1
    assert market["nonexclusive_unsupported_reason_points"]["ask_total_best_level_below_required"]==1
    assert market["unsupported_held_symbol_cells_that_would_pass_if_own_top_included_diagnostic_only"]==1
    assert diag["complete_grid_quote_mark_mdd"]=={"market":None,"decision":None}
    assert diag["complete_grid_hypothetical_full_exit_mdd_not_realized"]["market"]==declared(rows)["maximum_drawdown"]
    assert market["independent_quote_mark_less_full_hypothetical_exit_twice_minor_per_held_joint_point"]["count"]==1
    print("Synthetic diagnostic: 4 held points; 1 independent mark-supported and 4 full hypothetical exits.")
    print("Synthetic diagnostic: age-only, missing ask, thin two-sided best-level depth and own-exclusion distinguished; quote MDD remains null.")
    partial=row(121,item("F02",None,None,0,0,False,residual=100))
    diag_partial=check([partial],policy,{"F02":1})
    assert diag_partial["held_not_fully_immediately_executable_points"]==1
    assert diag_partial["residual_fraction_floored_bps_per_held_symbol_cell"]["max"]==10000
    assert diag_partial["signed_last_trade_mark_less_full_hypothetical_exit_minor_per_held_full_point"]["count"]==0
    print("Synthetic missing-bid residual cannot produce full hypothetical exit.")
    def denies(label,fn):
        try:
            fn()
        except reject as exc:
            print(label+": "+str(exc))
        else:
            raise AssertionError(label)
    wrong=copy.deepcopy(rows)
    wrong[1]["positions_and_prints"][0]["quote_supported"]=True
    denies("incorrect mark eligibility",lambda:check(wrong,policy,{"F01":1,"F02":1}))
    wrong2=copy.deepcopy(risk)
    wrong2["counterfactual_full_execution_market_curve"]["maximum_drawdown"]=0
    denies("incorrect executable MDD",lambda:summary(wrong2,coverage,{"F01":1,"F02":1},ns["digest"](policy)))
    db=SimpleNamespace(stat=lambda:SimpleNamespace(st_size=123))
    evidence={"actual_db_bytes":123,"pre_compaction_db_bytes":321,"peak_sampled_rss_bytes":1000,
              "peak_sampled_workspace_bytes":2000,"wall_seconds":12.3}
    paid={"actual_entrant_remainder":5,"actual_system_fee_minor":200,"actual_entrant_paid_fee_minor":10}
    info=ns["safe_resource_and_paid_diagnostics"](db,evidence,{"actual_db_bytes":123},paid,10000)
    assert info["resources"]["independently_verified_sealed_database_bytes"]==123
    denies("mismatched sealed size claim",lambda:ns["safe_resource_and_paid_diagnostics"](
        db,evidence,{"actual_db_bytes":122},paid,10000))
    print("No actual B1 rows used; no market, DB, source/runtime install or score.")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--verifier",type=Path,required=True)
    a=p.parse_args()
    check_source(a.verifier.read_bytes())

if __name__=="__main__":
    main()
