"""Fictional safe-result fixtures only; no new research seed/market."""
import unittest
from copy import deepcopy
from aggregate_endogenous_public_study_v2 import *

X="a"*64
def r(n,d=1):return frac(Fraction(n,d))
def day(day,price,paid=True):
    q=6 if paid else 0
    return {"day":day,"paid_trades":q,"paid_shares":q,"paid_turnover_minor":q*price,"paid_vwap":r(price) if q else None,
        "traded_windows":q,"windows":24,"paid_opportunity_blocks":q,"blocks":6,"two_sided_unhalted_windows":24,
        "paid_and_two_sided_windows":q,"median_spread_bps":r(1),"median_gross_bid_depth_shares":r(100),"median_gross_ask_depth_shares":r(100)}
def p(symbol,name,kind,scenario):
    rows=[day(d,99 if name=="after_public" and kind=="H" and scenario!="opposite" else
                 (101 if name=="after_public" and kind=="H" and scenario=="opposite" else 100),
              not (scenario=="missing" and kind=="H" and name=="after_public" and symbol=="F01" and d==10)) for d in PERIODS[name]]
    b=sum(x["paid_opportunity_blocks"] for x in rows);q=sum(x["paid_shares"] for x in rows)
    return {"day_rows":rows,"all_days_paid":all(x["paid_shares"]>0 for x in rows),"paid_opportunity_blocks":b,
            "blocks":18,"paid_opportunity_fraction":r(b,18),"meets_75_percent_blocks":b>=14,
            "two_sided_unhalted_windows":72,"paid_and_two_sided_windows":q,"median_spread_bps":r(1),
            "median_gross_bid_depth_shares":r(100),"median_gross_ask_depth_shares":r(100)}
def arm(kind,scenario):
    periods={}
    for name,days in PERIODS.items():
        symbols={s:p(s,name,kind,scenario) for s in SYMBOLS}
        periods[name]={"symbols":symbols,"target_all_days_paid":all(symbols[s]["all_days_paid"] for s in TARGET),
                       "target_all_75_percent_blocks":all(symbols[s]["meets_75_percent_blocks"] for s in TARGET)}
    whole={s:{"paid_symbol_days":30,"symbol_days":30,"traded_windows":180,"windows":720,
              "paid_trades":180,"paid_shares":180,"paid_turnover_minor":18000,"two_sided_unhalted_windows":720,
              "paid_and_two_sided_windows":180,"median_spread_bps":r(1),"median_gross_bid_depth_shares":r(100),
              "median_gross_ask_depth_shares":r(100)} for s in SYMBOLS}
    role_n={"maker":32,"value":20,"noise":16,"momentum":16,"liquidity":16}
    roles={};diag={};formal={};flow={};subs=0
    for role,n in role_n.items():
        maker=role=="maker";g=n*840;fg=n*720
        fs=3600 if maker else 900;historical=200 if maker else 50;total=fs+historical
        gross=0 if maker else total;positive=0 if maker else fs
        roles[role]={"generations":g,"no_intent":g-total,"intents":total,"submitted":total,
                     "accepted":total,"buy_submitted":total//2,"sell_submitted":total-total//2,
                     "submitted_quantity":total,"submitted_notional":100*total,"fills_on_actions":gross}
        diag[role]={"generations":g,"no_candidate":g-total,"submissions":total,"accepted":total,"rejected":0,
                    "accepted_with_immediate_fill":gross,"accepted_without_immediate_fill":total-gross}
        formal[role]={"generations":fg,"no_candidate":fg-fs,"submissions":fs,"accepted":fs,"rejected":0,
                      "accepted_with_immediate_fill":positive,"accepted_without_immediate_fill":fs-positive}
        if role=="value":
            formal[role]["value_immediate_paid_trades"]=900
            formal[role]["value_immediate_paid_shares"]=900
        flow[role]={"resting_paid_trades":3600,"resting_paid_shares":3600,"resting_paid_turnover_minor":360000} if maker else {
                   "taker_paid_trades":900,"taker_paid_shares":900,"taker_paid_turnover_minor":90000}
        subs+=total
    cov={"whole_formal":whole,"periods":periods,"formal_paid_trades":3600,"formal_paid_shares":3600,"formal_paid_turnover_minor":360000,
         "formal_role_paid_flow":flow}
    cp={"actor_information_sha256":X,"actor_audit":{},"actual_semantic_action_tape_sha256":X}
    actor={"actual_independent_actor_generations":84000,"actor_audit":{"profile":"endogenous-public-value-v1","logical_tick":840,"market_tick":840,
             "roles":roles},"actual_verified_submits":subs,"actual_verified_cancels":0,"actual_terminal_sequence":944+subs,
           "formal_720_actor_diagnostics":formal,"all_840_actor_diagnostics":diag,
           "independent_actor_replay_state_fingerprint":X,"independent_actor_replay_fee_state_sha256":X,
           "actual_paid_coverage":cov,"semantic_actual_checkpoints":{"312":cp,"360":cp}}
    return {"arm_kind":kind,"actual_completed_tick":841,"actual_market_windows":720,"actual_explicit_hold_applications":180,
            "verified_paid_cut_count":181,"actual_own_actions":0,"actual_own_fills":0,"actual_paid_fee_minor":0,"actual_cash_minor":100000000,
            "full_projection_verified":True,"external_endogenous_actor_intent_replay_verified":True,"prior_day_maps":30,
            "H_accepted_physical_branch":kind=="H","H0_verified_actual_null_boundary":kind=="H0",
            "actual_formal_trades":3600,"actual_formal_volume":3600,"actual_formal_turnover_minor":360000,
            "actual_all_history_formal_trades":3800,"history_counts":{},"actual_actor_replay":actor,
            **{k:X for k in ("sealed_db_sha256","independently_verified_history_bars_sha256","semantic_pre_effect_paid_accounts_sha256",
              "semantic_pre_effect_public_sha256","semantic_pre_effect_actor_sha256","semantic_pre_public_paid_accounts_sha256","semantic_pre_public_full_projection_sha256")},
            **{k:100 for k in ("sealed_db_bytes","peak_sampled_process_rss_bytes","peak_sampled_arm_workspace_bytes")}}
def _w(a,s,label,ref):
    rows=a["actual_actor_replay"]["actual_paid_coverage"]["periods"][label]["symbols"][s]["day_rows"]
    q=sum(d["paid_shares"] for d in rows);n=sum(d["paid_turnover_minor"] for d in rows);t=sum(d["paid_trades"] for d in rows)
    vs=[Fraction(d["paid_turnover_minor"],d["paid_shares"]) for d in rows if d["paid_shares"]]
    return {"days":list(PERIODS[label]),"covered":len(vs),"volume":q,"turnover":n,"trades":t,
            "vwap":frac(sum(vs,Fraction())/3) if len(vs)==3 else None,"reference":r(ref)}
def fixture(slot=1,scenario="valid"):
    a,a0=arm("H",scenario),arm("H0",scenario)
    target_ref=-10;dids=[];entries={}
    for s in SYMBOLS:
        pre=_w(a,s,"pre",1000);h=_w(a,s,"after_public",999);h0=_w(a0,s,"after_public",1000)
        paid=(10000*(ratio(h["vwap"])-ratio(h0["vwap"]))/ratio(pre["vwap"])) if h["vwap"] and h0["vwap"] and pre["vwap"] else None
        entries[s]={"pre_equal":pre,"H":h,"H0":h0,"paired_return_delta_bps":frac(paid),"reference_paired_return_delta_bps":r(-10)}
        if s in TARGET:dids.append(paid)
    covered=sum(v is not None for v in dids);paid=sum(dids,Fraction())/4 if covered==4 else None
    signed=-paid if paid is not None else None
    success=signed is not None and signed>=10
    c={"reference_numerator":-10,"reference_denominator":1,"paid_quantity_delta":0,"paid_payment_minor_delta":0,
       "quantity_diverged":True,"payment_diverged":True,"seller_rows_sha256":X}
    frozen={"nominal":{"material":{"seed":slot},"contrast":c}}
    prepub={"through_market_window":240,"through_logical_tick":360,"full_public_projection_equal":True,"actor_visible_information_equal":True,
            "actor_candidate_and_submission_audit_equal":True,"actual_semantic_action_tape_equal":True,"actual_paid_account_cut_equal":True}
    liq={}
    for side,ar in (("H",a),("H0",a0)):
        ps=ar["actual_actor_replay"]["actual_paid_coverage"]["periods"]
        liq[side]={name:{k:ps[name][k] for k in ("target_all_days_paid","target_all_75_percent_blocks")} for name in ("after_public","recovery")}
    liq["separate_all_arm_all_phase_screen"]=all(all(x.values()) for side in ("H","H0") for x in liq[side].values())
    liq["does_not_select_or_replace_slots"]=True
    res={"version":SAFE_VERSION,"status":SAFE_STATUS,"cohort_sha256":X,"design_sha256":X,"inventory_sha256":X,
        "slot":slot,"public_study_seed":slot,"H":a,"H0":a0,
        "actual_market_causal_model_contrast":{"semantic_pre_effect_equal":True,"pre_effect_market_windows":192,"pre_effect_tick":312,
            "target_symbols":list(TARGET),"non_target_symbols":[s for s in SYMBOLS if s not in TARGET],"pre_public_semantics":prepub,
            "periods":{"after_public":{"days":[10,11,12],"per_symbol":entries,"target":{"expected_symbols":4,"covered_symbols":covered,
              "paired_return_delta_bps":frac(paid),"reference_paired_return_delta_bps":r(-10)}}}},
        "actual_nominal_physical_flow_contrast":{"pre_effect_truth_equal":True,"true_effective_days":list(range(8,18)),
            "periods":{"whole_effective":{"H_minus_H0":{"target":{"internal_sold_units":0,"final_sold_units":0,
                "internal_receipts_minor":0,"final_receipts_minor":0}}}}},
        "actual_nominal_binding":{"binding":True,"frozen_reference_delta_bps":r(-10),"nominal_paid_quantity_delta":0,"nominal_paid_payment_minor_delta":0,
            "actual_quantity_component_divergence":True,"actual_payment_component_divergence":True,"actual_seller_rows_sha256":X,
            "frozen_direction":-1,"actual_signed_paid_delta_bps":frac(signed),"actual_complete_paired_target_paid_support":paid is not None,
            "primary_success":success},
        "primary_success":success,"liquidity_diagnostic":liq,"ranking_eligible":False,"score_eligible":False,"HTTP_session":False,
        "terminal_HTTP_ACK":None,"LLM_participant":False,"full_hour_completed":False,"scope":"fictional fixture"}
    return res,frozen
def v(slot=1,scenario="valid"):
    res,f=fixture(slot,scenario)
    return verify_result(res,f,design_sha=X,cohort_sha=X,slot=slot,inventory_sha=X)
def status_row(i,scenario="valid"):
    return {**v(i,scenario),"state":"verified","actual_host_exit_code":0,"actual_verifier_exit_code":0,
            "host_resource_sample":None,"verifier_resource_sample":None}

def external_fixture():
    rules={"profile":"endogenous-public-value-v1","allocation":"seeded-value-coverage-v1","slots":[1,2,3,4],
           "arm_order":["H0","H"],"target_symbols":list(TARGET),"preserve_all_outcomes":True,"no_replacement_or_reroll":True,
           "abort_remaining_only_shared_technical_integrity_failure":True,
           "primary":{"pre_days":[3,4,5],"post_days":[10,11,12],"all_four_valid":True,"minimum_successes":3,"signed_materiality_bps":10,
                      "binding_reference_magnitude_bps":10,"missing_paid_price":"null-not-reference-imputed"},
           "liquidity":{"post_days":[10,11,12],"monitor_days":[18,19,20],"minimum_paid_blocks_per_symbol_phase_arm":14,
                        "decision_stride":4,"blocks_per_symbol_phase":18},
           "grid":{"history_sessions":120,"market_windows":720,"decisions":180,"physical_effect":[193,313],"physical_public_release":[241,361]}}
    design={"version":"marketworld-public-hold-causal-preseed-v2","source_commit":"a"*40,"source_tree":"b"*40,"profile_policy_sha256":X,
            "independent_verifier_sha256":X,"metric_sha256":X,"driver_sha256":X,"workflow_sha256":X,"rules":rules}
    ds=sha(canon(design));slots=[]
    for i in range(1,5):
        _,f=fixture(i)
        n=f["nominal"];n["material"]={"slot":i,"seed":i,"nonce":str(i)*64,"counter":0}
        n.update(stimulus_sha256=X,baseline_ledger_sha256=X,shocked_ledger_sha256="b"*64)
        slots.append({"nominal":n,"common_manifest_sha256":X,"h0_edition_sha256":X,"h_edition_sha256":"b"*64})
    cohort={"version":"marketworld-public-hold-causal-cohort-v2","design_sha256":ds,"source_lock_sha256":X,
            "source_artifacts":{"source_commit":"a"*40,"source_tree":"b"*40,"source_zip_sha256":X,"host_wheel_sha256":X,"runtime_hash_lock_sha256":X},
            "slots":slots,"ranking_eligible":False,"score_eligible":False}
    return design,cohort,ds,sha(canon(cohort))

class Tests(unittest.TestCase):
    def test_external_four_slot_identity_and_pending_no_selection(self):
        design,cohort,ds,cs=external_fixture()
        self.assertEqual(len(fixed_study(design,cohort,ds,cs)),4)
        manifest={"version":ASSESS,"design_sha256":ds,"cohort_sha256":cs,"aggregator_sha256":X,
                  "slots":[{"slot":i,"seed":i,"state":"unattempted","reason":"not_yet_attempted","blocking_slot":None} for i in range(1,5)]}
        a=aggregate(design,cohort,manifest,None,design_sha=ds,cohort_sha=cs,assessment_sha=sha(canon(manifest)),reducer_sha=X)
        self.assertEqual(a["unattempted_slots"],4);self.assertFalse(a["primary_screen_passed"])
        manifest["slots"][-1]["reason"]="shared_technical_abort";manifest["slots"][-1]["blocking_slot"]=1
        with self.assertRaises(ValueError):aggregate(design,cohort,manifest,None,design_sha=ds,cohort_sha=cs,assessment_sha=sha(canon(manifest)),reducer_sha=X)
        cohort["slots"][-1]["nominal"]["material"]["seed"]=1
        with self.assertRaises(ValueError):fixed_study(design,cohort,ds,sha(canon(cohort)))
    def test_paid_and_opposite_and_missing_are_real_distinct_scientific(self):
        a=v();b=v(scenario="opposite");c=v(scenario="missing")
        self.assertTrue(a["actual_primary_success"]);self.assertFalse(b["actual_primary_success"])
        self.assertEqual(b["primary_outcome"],"opposite-paid-effect")
        self.assertIsNone(c["actual_paid_did_bps"]);self.assertEqual(c["primary_outcome"],"actual-paid-target-day-support-missing")
        self.assertFalse(c["liquidity_diagnostic"]["separate_all_arm_all_phase_screen"])
    def test_forged_primary_or_paid_price_or_liquidity_rejected(self):
        for mutation in ("success","price","liquidity","prefix"):
            s,f=fixture(scenario="missing")
            if mutation=="success":s["primary_success"]=True
            elif mutation=="price":s["H"]["actual_actor_replay"]["actual_paid_coverage"]["periods"]["after_public"]["symbols"]["F01"]["day_rows"][0]["paid_vwap"]=r(100)
            elif mutation=="liquidity":s["liquidity_diagnostic"]["separate_all_arm_all_phase_screen"]=True
            else:s["H"]["semantic_pre_effect_actor_sha256"]="b"*64
            with self.assertRaises(ValueError):verify_result(s,f,design_sha=X,cohort_sha=X,slot=1,inventory_sha=X)
    def test_fixed_four_denominator_and_incomplete_gate(self):
        rows=[status_row(i,"opposite" if i==4 else "valid") for i in range(1,5)]
        a=summarize(rows,design_sha=X,cohort_sha=X,assessment_sha=X,reducer_sha=X)
        self.assertTrue(a["primary_screen_passed"]);self.assertEqual(a["actual_primary_successes"],3)
        rows[-1]={"slot":4,"state":"technical_failed","actual_host_exit_code":1,"host_resource_sample":None,
                  "verifier_resource_sample":None,"actual_primary_success":None}
        a=summarize(rows,design_sha=X,cohort_sha=X,assessment_sha=X,reducer_sha=X)
        self.assertFalse(a["primary_screen_passed"]);self.assertEqual(a["fixed_primary_denominator"],4)
        self.assertEqual(a["technical_valid_slots"],3);self.assertEqual(a["conclusion"],"technically-incomplete-or-inconclusive")
        with self.assertRaises(ValueError):summarize(rows[:3],design_sha=X,cohort_sha=X,assessment_sha=X,reducer_sha=X)
    def test_14_blocks_threshold_and_no_quote_imputation(self):
        row=p("F01","after_public","H","missing")
        self.assertFalse(period_value(row,(10,11,12))["block_gate"])
        self.assertIsNone(period_value(row,(10,11,12))["value"])
        self.assertEqual(row["two_sided_unhalted_windows"],72)
        row=p("F01","after_public","H","valid")
        for d,count in zip(row["day_rows"],(4,5,5)):
            d["paid_opportunity_blocks"]=count;d["traded_windows"]=5 if count==4 else count
            d["paid_and_two_sided_windows"]=d["traded_windows"]
        row["paid_opportunity_blocks"]=14;row["paid_opportunity_fraction"]=r(14,18)
        row["paid_and_two_sided_windows"]=15
        self.assertTrue(period_value(row,(10,11,12))["block_gate"])
    def test_zero_whole_paid_and_zero_submit_old_false_accept_now_rejected(self):
        res,f=fixture()
        for side in ("H","H0"):
            ar=res[side];x=ar["actual_actor_replay"];cov=x["actual_paid_coverage"]
            for s in SYMBOLS:
                for k in ("paid_symbol_days","traded_windows","paid_trades","paid_shares","paid_turnover_minor","paid_and_two_sided_windows"):
                    cov["whole_formal"][s][k]=0
            for k in ("formal_paid_trades","formal_paid_shares","formal_paid_turnover_minor"):cov[k]=0
            for k in ("actual_formal_trades","actual_formal_volume","actual_formal_turnover_minor","actual_all_history_formal_trades"):ar[k]=0
            x["actual_verified_submits"]=0
            for role,c in x["actor_audit"]["roles"].items():
                for k in ("submitted","accepted","buy_submitted","sell_submitted","submitted_quantity","submitted_notional","fills_on_actions"):c[k]=0
        with self.assertRaises(ValueError):verify_result(res,f,design_sha=X,cohort_sha=X,slot=1,inventory_sha=X)
    def test_disjoint_selected_paid_periods_cannot_exceed_whole_even_if_totals_constant(self):
        res,f=fixture()
        cov=res["H"]["actual_actor_replay"]["actual_paid_coverage"]["whole_formal"]
        for k in ("traded_windows","paid_trades","paid_shares","paid_and_two_sided_windows"):
            cov["F01"][k]-=160;cov["F02"][k]+=160
        cov["F01"]["paid_turnover_minor"]-=16000;cov["F02"]["paid_turnover_minor"]+=16000
        cov["F01"]["paid_symbol_days"]=10
        with self.assertRaisesRegex(ValueError,"disjoint selected paid/quote periods exceed whole formal symbol"):
            verify_result(res,f,design_sha=X,cohort_sha=X,slot=1,inventory_sha=X)
    def test_receipt_gross_fills_can_exceed_submits_and_formal_side_reconciles(self):
        res,f=fixture()
        # One accepted historical order can match two trades; don't impose a
        # count inequality between trade receipts and submit count. Increment
        # the all-history trade count and actual taker gross fill count by one.
        a=res["H"];a["actual_all_history_formal_trades"]+=1
        a["actual_actor_replay"]["actor_audit"]["roles"]["value"]["fills_on_actions"]+=1
        self.assertTrue(verify_result(res,f,design_sha=X,cohort_sha=X,slot=1,inventory_sha=X)["actual_primary_success"])
        a["actual_actor_replay"]["actual_paid_coverage"]["formal_role_paid_flow"]["maker"]["resting_paid_turnover_minor"]-=1
        with self.assertRaisesRegex(ValueError,"actual paid taker/resting totals"):
            verify_result(res,f,design_sha=X,cohort_sha=X,slot=1,inventory_sha=X)
    def test_fixed_wave_first_pair_technical_outcome_controls_later(self):
        bad={"slot":1,"state":"technical_failed","shared_integrity_failure":True}
        early={"slot":2,"state":"verified","actual_primary_success":False}
        later=[{"slot":i,"state":"unattempted","reason":"shared_technical_abort","blocking_slot":1} for i in (3,4)]
        validate_wave([bad,early,*later])
        with self.assertRaises(ValueError):validate_wave([bad,dict(later[0],slot=2),*later])
        with self.assertRaises(ValueError):validate_wave([bad,early,{"slot":3,"state":"verified"},later[-1]])
        # Scientific failure alone must never block later slots; actual valid
        # result has technical state verified even if primary was unsuccessful.
        validate_wave([{"slot":1,"state":"verified","actual_primary_success":False},early,
                       {"slot":3,"state":"verified"},{"slot":4,"state":"verified"}])
    def test_zero_exit_outer_rejection_remains_technical_red(self):
        p={"label":"host","actual_process_exit_code":0,"resource_samples":2,"peak_sampled_tree_rss_bytes":100,
           "peak_pair_workspace_bytes":200,"peak_per_arm_workspace_bytes":{"H":20,"H0":20},"peak_per_arm_db_bytes":{"H":2,"H0":2},
           "wall_seconds":1.0,"failure":None,"measurement_scope":"fictional"}
        status={"version":NATIVE_STATUS,"cohort_sha256":X,"slot":1,"arm_order":["H0","H"],"actual_host_process":p,
                "actual_verifier_process":None,"status":"host-result-rejected-retained-no-retry","ranking_eligible":False,
                "score_eligible":False,"no_reroll":True}
        self.assertEqual(verified_receipt(status,X,1,0,None,verified=False)["actual_host_exit_code"],0)
        v=dict(p,label="verifier");status["actual_verifier_process"]=v;status["status"]="verifier-result-rejected-retained-no-retry"
        self.assertEqual(verified_receipt(status,X,1,0,0,verified=False)["actual_verifier_exit_code"],0)
        with self.assertRaises(ValueError):verified_receipt(status,X,1,0,0,verified=True)
    def test_technical_receipt_cannot_be_relabelled_verified(self):
        p={"label":"host","actual_process_exit_code":1,"resource_samples":2,"peak_sampled_tree_rss_bytes":100,
           "peak_pair_workspace_bytes":200,"peak_per_arm_workspace_bytes":{"H":0,"H0":20},"peak_per_arm_db_bytes":{"H":0,"H0":2},
           "wall_seconds":1.0,"failure":"failure","measurement_scope":"fictional"}
        status={"version":NATIVE_STATUS,"cohort_sha256":X,"slot":1,"arm_order":["H0","H"],"actual_host_process":p,
                "actual_verifier_process":None,"status":"host-failed-retained-no-retry","ranking_eligible":False,
                "score_eligible":False,"no_reroll":True}
        self.assertEqual(verified_receipt(status,X,1,1,None,verified=False)["actual_host_exit_code"],1)
        with self.assertRaises(ValueError):verified_receipt(status,X,1,0,0,verified=True)
