"""Strict external four-slot summary of verified public endogenous-study safe results.

No host/market/seed generation. The trusted external supervisor supplies exact
pre-seed design/cohort and preapproved reducer SHA, then a separate exact
post-attempt four-slot assessment manifest and safe result/RED receipt hashes.
The manifest is not a substitute for native verifier invocation and custody.
"""
from __future__ import annotations
import argparse
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import stat

VERSION="endogenous-public-study-four-slot-aggregate-v2"
ASSESS="endogenous-public-study-four-slot-assessment-v2"
SAFE_VERSION="endogenous-public-study-independent-evidence-v2"
SAFE_STATUS="independent-actual-public-study-slot-verified-unranked"
TARGET=("F01","F06","F11","F16")
SYMBOLS=tuple(f"F{i:02d}" for i in range(1,21))
PERIODS={"pre":(3,4,5),"after_public":(10,11,12),"recovery":(18,19,20)}
GIB=2**30

def need(ok,why):
    if not ok:raise ValueError(why)

def canon(v):
    return json.dumps(v,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def sha(raw):return sha256(raw).hexdigest()
def hx(x):return type(x) is str and len(x)==64 and all(c in "0123456789abcdef" for c in x)
def integer(v,minimum=0):return type(v) is int and v>=minimum
def keys(x,n):need(type(x) is dict and set(x)==set(n),"unexpected exact schema")
def eq(a,b,why):need(canon(a)==canon(b),why)

def ratio(v,*,nullable=False):
    if nullable and v is None:return None
    keys(v,{"numerator","denominator"})
    need(type(v["numerator"]) is int and integer(v["denominator"],1),"invalid exact rational")
    f=Fraction(v["numerator"],v["denominator"])
    need(f.numerator==v["numerator"] and f.denominator==v["denominator"],"noncanonical rational")
    return f

def frac(v):
    return None if v is None else {"numerator":v.numerator,"denominator":v.denominator}

def _unique(pairs):
    out={}
    for k,v in pairs:
        need(k not in out,"duplicate JSON key");out[k]=v
    return out

def parse(raw,lf=False):
    need(type(raw) is bytes and 0<len(raw)<=8*1024*1024,"bounded canonical safe record")
    obj=json.loads(raw,object_pairs_hook=_unique,parse_constant=lambda _:(_ for _ in ()).throw(ValueError("nonfinite JSON")))
    need(raw==canon(obj)+(b"\n" if lf else b""),"noncanonical exact JSON record")
    return obj

def guard(path,*,directory=False):
    for p in (path,*path.parents):
        st=p.lstat();need(not stat.S_ISLNK(st.st_mode) and not getattr(st,"st_file_attributes",0)&0x400,"link/reparse forbidden")
    need(path.is_dir() if directory else path.is_file(),"unexpected input path")

def rooted_file(root,name):
    need(type(name) is str and name.endswith(".json") and Path(name).name==name and "/" not in name and "\\" not in name,
         "safe evidence file name")
    p=root/name;guard(p);need(p.resolve(strict=True).parent==root,"outside safe evidence root")
    return p

def exact_file(path,expected,*,lf=False):
    guard(path);raw=path.read_bytes();need(hx(expected) and sha(raw)==expected,"external exact evidence SHA differs")
    return parse(raw,lf)

def fixed_study(design,cohort,design_sha,cohort_sha):
    keys(design,{"version","source_commit","source_tree","profile_policy_sha256","independent_verifier_sha256",
                 "metric_sha256","driver_sha256","workflow_sha256","rules"})
    need(design["version"]=="marketworld-public-hold-causal-preseed-v2","unsupported exact design version")
    rules=design["rules"];primary=rules["primary"];liq=rules["liquidity"];grid=rules["grid"]
    need(rules["profile"]=="endogenous-public-value-v1" and rules["allocation"]=="seeded-value-coverage-v1"
         and rules["slots"]==[1,2,3,4] and rules["arm_order"]==["H0","H"] and rules["target_symbols"]==list(TARGET)
         and primary["pre_days"]==[3,4,5] and primary["post_days"]==[10,11,12] and primary["all_four_valid"] is True
         and primary["minimum_successes"]==3 and primary["signed_materiality_bps"]==10
         and primary["binding_reference_magnitude_bps"]==10 and primary["missing_paid_price"]=="null-not-reference-imputed"
         and liq["post_days"]==[10,11,12] and liq["monitor_days"]==[18,19,20] and liq["minimum_paid_blocks_per_symbol_phase_arm"]==14
         and liq["decision_stride"]==4 and liq["blocks_per_symbol_phase"]==18
         and grid["history_sessions"]==120 and grid["market_windows"]==720 and grid["decisions"]==180
         and grid["physical_effect"]==[193,313] and grid["physical_public_release"]==[241,361]
         and rules["preserve_all_outcomes"] is True and rules["no_replacement_or_reroll"] is True
         and rules["abort_remaining_only_shared_technical_integrity_failure"] is True,
         "fixed immutable public study rule differs")
    need(sha(canon(design))==design_sha and sha(canon(cohort))==cohort_sha,"exact external design/cohort digest differs")
    keys(cohort,{"version","design_sha256","source_lock_sha256","source_artifacts","slots","ranking_eligible","score_eligible"})
    need(cohort["version"]=="marketworld-public-hold-causal-cohort-v2" and cohort["design_sha256"]==design_sha and cohort["ranking_eligible"] is False and cohort["score_eligible"] is False
         and hx(cohort["source_lock_sha256"]) and type(cohort["slots"]) is list and len(cohort["slots"])==4,"exact public cohort identity")
    art=cohort["source_artifacts"];keys(art,{"source_commit","source_tree","source_zip_sha256","host_wheel_sha256","runtime_hash_lock_sha256"})
    need(art["source_commit"]==design["source_commit"] and art["source_tree"]==design["source_tree"] and all(hx(art[k]) for k in ("source_zip_sha256","host_wheel_sha256","runtime_hash_lock_sha256")),"frozen exact source artifact identity differs")
    result={}
    for index,slot in enumerate(cohort["slots"],1):
        keys(slot,{"nominal","common_manifest_sha256","h0_edition_sha256","h_edition_sha256"})
        need(all(hx(slot[k]) for k in ("common_manifest_sha256","h0_edition_sha256","h_edition_sha256"))
             and slot["h0_edition_sha256"]!=slot["h_edition_sha256"],"frozen matched manifest/distinct fee editions")
        n=slot["nominal"];keys(n,{"material","stimulus_sha256","baseline_ledger_sha256","shocked_ledger_sha256","contrast"})
        material=n["material"];keys(material,{"slot","seed","nonce","counter"})
        need(type(material["slot"]) is int and material["slot"]==index and integer(material["seed"],1)
             and material["seed"]<=2**31-1 and material["seed"]!=314159265 and hx(material["nonce"]) and integer(material["counter"]) and material["counter"]<2**32
             and all(hx(n[k]) for k in ("stimulus_sha256","baseline_ledger_sha256","shocked_ledger_sha256"))
             and n["baseline_ledger_sha256"]!=n["shocked_ledger_sha256"],"frozen slot seed/nominal identity")
        c=n["contrast"];keys(c,{"reference_numerator","reference_denominator","paid_quantity_delta","paid_payment_minor_delta",
                              "quantity_diverged","payment_diverged","seller_rows_sha256"})
        ratio({"numerator":c["reference_numerator"],"denominator":c["reference_denominator"]})
        need(type(c["paid_quantity_delta"]) is int and type(c["paid_payment_minor_delta"]) is int
             and type(c["quantity_diverged"]) is bool and type(c["payment_diverged"]) is bool
             and (c["paid_quantity_delta"]==0 or c["quantity_diverged"])
             and (c["paid_payment_minor_delta"]==0 or c["payment_diverged"]) and hx(c["seller_rows_sha256"]),
             "frozen actual nominal component contrast")
        result[index]=slot
    need(len({x["nominal"]["material"]["seed"] for x in result.values()})==4
         and len({x["nominal"]["material"]["nonce"] for x in result.values()})==4,"duplicate frozen slot material")
    return result

def quote_support(d,windows,traded):
    two=d["two_sided_unhalted_windows"];paid=d["paid_and_two_sided_windows"]
    need(integer(two) and two<=windows and integer(paid) and paid<=min(two,traded),"impossible paid/quote coverage")
    for k in ("median_spread_bps","median_gross_bid_depth_shares","median_gross_ask_depth_shares"):
        f=ratio(d[k],nullable=True);need((f is None)==(two==0) and (f is None or f>0),"invalid quote depth/spread support")
    return two,paid

def day_value(d,day):
    keys(d,{"day","paid_trades","paid_shares","paid_turnover_minor","paid_vwap","traded_windows","windows",
            "paid_opportunity_blocks","blocks","two_sided_unhalted_windows","paid_and_two_sided_windows",
            "median_spread_bps","median_gross_bid_depth_shares","median_gross_ask_depth_shares"})
    t,q,n,w,b=(d[k] for k in ("paid_trades","paid_shares","paid_turnover_minor","traded_windows","paid_opportunity_blocks"))
    need(type(d["day"]) is int and d["day"]==day and d["windows"]==24 and d["blocks"]==6
         and all(integer(x) for x in (t,q,n,w,b)) and (t==0)==(q==0)==(n==0)==(w==0)==(b==0)
         and q>=t and n>=q and w<=min(24,t) and (w+3)//4<=b<=min(6,w),"impossible actual paid day support")
    v=Fraction(n,q) if q else None
    need(ratio(d["paid_vwap"],nullable=True)==v,"paid day VWAP must derive actual turnover/shares; no imputation")
    quote_support(d,24,w)
    return v

def period_value(row,days):
    keys(row,{"day_rows","all_days_paid","paid_opportunity_blocks","blocks","paid_opportunity_fraction",
              "meets_75_percent_blocks","two_sided_unhalted_windows","paid_and_two_sided_windows",
              "median_spread_bps","median_gross_bid_depth_shares","median_gross_ask_depth_shares"})
    rows=row["day_rows"];need(type(rows) is list and len(rows)==len(days),"incomplete per-symbol/day paid coverage")
    values=[day_value(d,day) for d,day in zip(rows,days,strict=True)]
    support=all(x is not None for x in values)
    blocks=sum(d["paid_opportunity_blocks"] for d in rows);total=6*len(days)
    passed=blocks*4>=total*3
    need(row["all_days_paid"] is support and row["blocks"]==total and row["paid_opportunity_blocks"]==blocks
         and ratio(row["paid_opportunity_fraction"])==Fraction(blocks,total)
         and row["meets_75_percent_blocks"] is passed,"actual paid opportunity aggregate differs")
    two,paid=quote_support(row,24*len(days),sum(d["traded_windows"] for d in rows))
    need(two==sum(d["two_sided_unhalted_windows"] for d in rows)
         and paid==sum(d["paid_and_two_sided_windows"] for d in rows),"actual quote-period coverage differs")
    return {"value":sum(values,Fraction())/len(values) if support else None,
            "days":days,"covered":sum(v is not None for v in values),"volume":sum(d["paid_shares"] for d in rows),
            "turnover":sum(d["paid_turnover_minor"] for d in rows),"trades":sum(d["paid_trades"] for d in rows),
            "blocks":blocks,"paid_days":support,"block_gate":passed,"traded_windows":sum(d["traded_windows"] for d in rows),
            "two_sided_unhalted_windows":two,"paid_and_two_sided_windows":paid}

def paired_window(w,expected):
    keys(w,{"days","covered","volume","turnover","trades","vwap","reference"})
    for k in ("covered","volume","turnover","trades"):need(w[k]==expected[k],"old paid paired sum differs from actor actual coverage")
    need(w["days"]==list(expected["days"]) and ratio(w["vwap"],nullable=True)==expected["value"],"old paired paid VWAP/day support differs")
    ref=ratio(w["reference"]);need(ref>0,"invalid verified nominal reference")
    return ref

def verify_arm(a,kind):
    need(a["arm_kind"]==kind and a["actual_completed_tick"]==841 and a["actual_market_windows"]==720
         and a["actual_explicit_hold_applications"]==180 and a["verified_paid_cut_count"]==181
         and a["actual_own_actions"]==a["actual_own_fills"]==a["actual_paid_fee_minor"]==0
         and a["actual_cash_minor"]==100000000 and a["full_projection_verified"] is True
         and a["external_endogenous_actor_intent_replay_verified"] is True and a["prior_day_maps"]==30
         and a["H_accepted_physical_branch"] is (kind=="H") and a["H0_verified_actual_null_boundary"] is (kind=="H0"),
         "actual independently verified arm coverage/hold/physical differs")
    resource={}
    for k in ("sealed_db_bytes","peak_sampled_process_rss_bytes","peak_sampled_arm_workspace_bytes"):
        need(integer(a[k],1) and a[k]<=GIB,"resource evidence missing or exceeds sampled ceiling");resource[k]=a[k]
    for k in ("sealed_db_sha256","independently_verified_history_bars_sha256","semantic_pre_effect_paid_accounts_sha256",
              "semantic_pre_effect_public_sha256","semantic_pre_effect_actor_sha256","semantic_pre_public_paid_accounts_sha256",
              "semantic_pre_public_full_projection_sha256"):
        need(hx(a[k]),"actual independent arm semantic SHA missing")
    x=a["actual_actor_replay"];audit=x["actor_audit"]
    need(x["actual_independent_actor_generations"]==84000 and audit["profile"]=="endogenous-public-value-v1"
         and audit["logical_tick"]==audit["market_tick"]==840
         and set(audit["roles"])=={"maker","value","momentum","noise","liquidity"}
         and sum(y["generations"] for y in audit["roles"].values())==84000
         and x["actual_verified_submits"]==sum(y.get("submitted",0) for y in audit["roles"].values())
         and integer(x["actual_verified_cancels"]) and integer(x["actual_terminal_sequence"],1)
         and all(hx(x[k]) for k in ("independent_actor_replay_state_fingerprint","independent_actor_replay_fee_state_sha256")),
         "actual full actor replay certificate differs")
    cov=x["actual_paid_coverage"];whole=cov["whole_formal"];need(set(whole)==set(SYMBOLS),"actual full formal symbol coverage")
    totals=[0,0,0]
    for s in SYMBOLS:
        r=whole[s]
        need(r["windows"]==720 and r["symbol_days"]==30 and integer(r["paid_symbol_days"])
             and r["paid_symbol_days"]<=30 and integer(r["traded_windows"]) and r["traded_windows"]<=720
             and (r["traded_windows"]+23)//24<=r["paid_symbol_days"]<=r["traded_windows"],
             "whole-formal paid coverage")
        quote_support(r,720,r["traded_windows"])
        for i,k in enumerate(("paid_trades","paid_shares","paid_turnover_minor")):
            need(integer(r[k]),"actual formal paid total");totals[i]+=r[k]
        need((r["paid_turnover_minor"]==0)==(r["paid_shares"]==0)==(r["paid_trades"]==0)==(r["traded_windows"]==0)==(r["paid_symbol_days"]==0)
             and r["paid_turnover_minor"]>=r["paid_shares"]>=r["paid_trades"]>=r["traded_windows"],
             "impossible whole-formal matched quantities")
    need(totals==[a["actual_formal_trades"],a["actual_formal_volume"],a["actual_formal_turnover_minor"]]
         ==[cov["formal_paid_trades"],cov["formal_paid_shares"],cov["formal_paid_turnover_minor"]]
         and integer(a["actual_all_history_formal_trades"]) and a["actual_all_history_formal_trades"]>=totals[0],
         "cross-verifier actual paid total differs")
    # Reconcile the exact actor audit with actual settled receipts. Each fill
    # counted in fills_on_actions is a newly matched Trade in the taker submit
    # receipt, not a buy/sell double count. A single submit can match many fills.
    role_count={"maker":32,"value":20,"momentum":16,"noise":16,"liquidity":16}
    formal_diag=x["formal_720_actor_diagnostics"];all_diag=x["all_840_actor_diagnostics"]
    flow=cov["formal_role_paid_flow"]
    need(set(formal_diag)==set(all_diag)==set(flow)==set(role_count),"exact role evidence coverage")
    all_submits=all_accepted=all_fills=0
    formal_submits=formal_accepted=formal_positive_actions=0
    for role,role_n in role_count.items():
        c=audit["roles"][role];d=all_diag[role];fd=formal_diag[role]
        need(all(integer(y) for y in c.values()) and all(integer(y) for y in d.values()) and all(integer(y) for y in fd.values()),
             "negative or noninteger actual role counters")
        gens=role_n*840;fgens=role_n*720
        no=c["no_intent"];intents=c["intents"];sub=c.get("submitted",0);accept=c.get("accepted",0);fills=c.get("fills_on_actions",0)
        need(c["generations"]==gens and 0<=no<=gens and gens-no<=intents<=(gens-no)*(2 if role=="maker" else 1)
             and 0<=accept<=sub<=intents and c.get("buy_submitted",0)+c.get("sell_submitted",0)==sub
             and c.get("submitted_quantity",0)>=sub and c.get("submitted_notional",0)>=c.get("submitted_quantity",0)
             and (accept>0 or fills==0),"actual role candidate/submission/receipt arithmetic differs")
        need(d["generations"]==gens and d["no_candidate"]==no
             and d.get("submissions",0)==sub and d.get("accepted",0)==accept
             and d.get("rejected",0)==sub-accept
             and d.get("accepted_with_immediate_fill",0)+d.get("accepted_without_immediate_fill",0)==accept
             and d.get("accepted_with_immediate_fill",0)<=fills,
             "all history and formal actual role diagnostics disagree")
        need(fd["generations"]==fgens and fd["no_candidate"]<=no
             and fd.get("submissions",0)<=sub and fd.get("accepted",0)<=accept
             and fd.get("rejected",0)<=d.get("rejected",0)
             and fd.get("accepted",0)+fd.get("rejected",0)==fd.get("submissions",0)
             and fd.get("accepted_with_immediate_fill",0)+fd.get("accepted_without_immediate_fill",0)==fd.get("accepted",0)
             and fd.get("accepted_with_immediate_fill",0)<=d.get("accepted_with_immediate_fill",0)
             and fd.get("accepted_without_immediate_fill",0)<=d.get("accepted_without_immediate_fill",0),
             "formal subset actual role diagnostics disagree")
        f=flow[role]
        need(set(f)<={"taker_paid_trades","taker_paid_shares","taker_paid_turnover_minor",
                      "resting_paid_trades","resting_paid_shares","resting_paid_turnover_minor"}
             and all(integer(y) for y in f.values()),"actual paid role flow schema")
        for side in ("taker","resting"):
            ft,fq,fn=[f.get(side+"_"+q,0) for q in ("paid_trades","paid_shares","paid_turnover_minor")]
            need((ft==0)==(fq==0)==(fn==0) and fn>=fq>=ft,
                 "impossible paid taker/resting role flow")
            # A fill received by a resting order may originate at a preceding
            # history cut. Require an actual accepted submit in the whole arm.
            need(not ft or accept>0,"positive role paid flow without accepted historical/formal order")
        need(fd.get("accepted_with_immediate_fill",0)<=f.get("taker_paid_trades",0)<=fills
             and (f.get("taker_paid_trades",0)>0)==(fd.get("accepted_with_immediate_fill",0)>0),
             "formal taker trade count disagrees with actual immediate-fill actions")
        if role=="value":
            need(fd.get("value_immediate_paid_trades",0)==f.get("taker_paid_trades",0)
                 and fd.get("value_immediate_paid_shares",0)==f.get("taker_paid_shares",0),
                 "formal value taking flow differs from actual receipt trades")
        all_submits+=sub;all_accepted+=accept;all_fills+=fills
        formal_submits+=fd.get("submissions",0);formal_accepted+=fd.get("accepted",0)
        formal_positive_actions+=fd.get("accepted_with_immediate_fill",0)
    need(all_submits==x["actual_verified_submits"] and all_fills==a["actual_all_history_formal_trades"]
         and (all_fills==0 or all_accepted>0) and sum(r["traded_windows"] for r in whole.values())<=formal_positive_actions<=totals[0]
         and formal_positive_actions<=formal_accepted<=formal_submits<=all_submits,
         "actual gross paid trade count, paid symbol-window cells and actor submits disagree")
    for side in ("taker","resting"):
        need([sum(flow[r].get(side+"_"+k,0) for r in role_count) for k in ("paid_trades","paid_shares","paid_turnover_minor")]==totals,
             "actual paid taker/resting totals differ from actual matched paid totals")
    # Full timeline has genesis, registration, start, 841 advances, and every
    # verified action; additional checkpoint events may increase the sequence.
    need(x["actual_terminal_sequence"] >= 1+101+1+841+all_submits+x["actual_verified_cancels"],
         "actual terminal sequence cannot contain all verified lifecycle/actions")
    coverage={}
    for label,days in PERIODS.items():
        p=cov["periods"][label];need(set(p["symbols"])==set(SYMBOLS),"paid period universe")
        mapping={s:period_value(p["symbols"][s],days) for s in SYMBOLS}
        need(p["target_all_days_paid"] is all(mapping[s]["paid_days"] for s in TARGET)
             and p["target_all_75_percent_blocks"] is all(mapping[s]["block_gate"] for s in TARGET),
             "target paid/quote diagnostic boolean differs")
        coverage[label]=mapping
    # These three date ranges are disjoint. Their positive support and paid
    # quantities must be subsets of the independently certified whole horizon,
    # never a separate internally-plausible but contradictory result island.
    for symbol in SYMBOLS:
        per=[coverage[name][symbol] for name in PERIODS]
        limits={"trades":"paid_trades","volume":"paid_shares","turnover":"paid_turnover_minor",
                "traded_windows":"traded_windows","covered":"paid_symbol_days",
                "two_sided_unhalted_windows":"two_sided_unhalted_windows",
                "paid_and_two_sided_windows":"paid_and_two_sided_windows"}
        for k,whole_key in limits.items():
            need(sum(d[k] for d in per)<=whole[symbol][whole_key],
                 "disjoint selected paid/quote periods exceed whole formal symbol "+symbol+" "+k)
    return coverage,resource

def verify_result(result,slot_record,*,design_sha,cohort_sha,slot,inventory_sha):
    keys(result,{"version","status","cohort_sha256","design_sha256","inventory_sha256","slot","public_study_seed",
                 "H","H0","actual_market_causal_model_contrast","actual_nominal_physical_flow_contrast","actual_nominal_binding",
                 "primary_success","liquidity_diagnostic","ranking_eligible","score_eligible","HTTP_session","terminal_HTTP_ACK",
                 "LLM_participant","full_hour_completed","scope"})
    n=slot_record["nominal"]
    need(result["version"]==SAFE_VERSION and result["status"]==SAFE_STATUS and result["design_sha256"]==design_sha
         and result["cohort_sha256"]==cohort_sha and result["inventory_sha256"]==inventory_sha
         and type(result["slot"]) is int and result["slot"]==slot and type(result["public_study_seed"]) is int
         and result["public_study_seed"]==n["material"]["seed"]
         and all(result[k] is False for k in ("ranking_eligible","score_eligible","HTTP_session","LLM_participant","full_hour_completed"))
         and result["terminal_HTTP_ACK"] is None and type(result["scope"]) is str,"exact external independently verified slot result scope")
    a=result["H"];a0=result["H0"]
    cov,resources=verify_arm(a,"H");cov0,resources0=verify_arm(a0,"H0")
    for k in ("independently_verified_history_bars_sha256","history_counts","semantic_pre_effect_public_sha256",
              "semantic_pre_effect_actor_sha256","semantic_pre_effect_paid_accounts_sha256"):
        eq(a[k],a0[k],"actual pre-effect pair semantic prefix differs")
    ac=a["actual_actor_replay"]["semantic_actual_checkpoints"];ac0=a0["actual_actor_replay"]["semantic_actual_checkpoints"]
    eq(ac["312"],ac0["312"],"actual preeffect actor/action checkpoint differs")
    market=result["actual_market_causal_model_contrast"]
    need(market["semantic_pre_effect_equal"] is True and market["pre_effect_market_windows"]==192 and market["pre_effect_tick"]==312
         and market["target_symbols"]==list(TARGET) and set(market["non_target_symbols"])==set(SYMBOLS)-set(TARGET),
         "actual independently verified paired scope")
    prepub={"through_market_window":240,"through_logical_tick":360,
            "full_public_projection_equal":a["semantic_pre_public_full_projection_sha256"]==a0["semantic_pre_public_full_projection_sha256"],
            "actor_visible_information_equal":ac["360"]["actor_information_sha256"]==ac0["360"]["actor_information_sha256"],
            "actor_candidate_and_submission_audit_equal":ac["360"]["actor_audit"]==ac0["360"]["actor_audit"],
            "actual_semantic_action_tape_equal":ac["360"]["actual_semantic_action_tape_sha256"]==ac0["360"]["actual_semantic_action_tape_sha256"],
            "actual_paid_account_cut_equal":a["semantic_pre_public_paid_accounts_sha256"]==a0["semantic_pre_public_paid_accounts_sha256"]}
    eq(prepub,market["pre_public_semantics"],"actual prepublic semantic pair evidence differs")
    if prepub["actor_visible_information_equal"]:
        need(prepub["actor_candidate_and_submission_audit_equal"] and prepub["actual_semantic_action_tape_equal"]
             and prepub["actual_paid_account_cut_equal"],"same prepublic input but different actual semantics")
    period=market["periods"]["after_public"]
    need(period["days"]==[10,11,12] and set(period["per_symbol"])==set(SYMBOLS),"actual primary paired coverage shape")
    paid=[];refs=[];detail={}
    for s in TARGET:
        pre=cov["pre"][s];pre0=cov0["pre"][s]
        eq({k:frac(v) if k=="value" else v for k,v in pre.items()},
           {k:frac(v) if k=="value" else v for k,v in pre0.items()},"actual matched pre-period support differs")
        h=cov["after_public"][s];h0=cov0["after_public"][s]
        row=period["per_symbol"][s]
        pre_ref=paired_window(row["pre_equal"],pre)
        ra=paired_window(row["H"],h);rb=paired_window(row["H0"],h0)
        r=10000*(ra-rb)/pre_ref
        value=10000*(h["value"]-h0["value"])/pre["value"] if all(x["value"] is not None for x in (pre,h,h0)) else None
        need(ratio(row["paired_return_delta_bps"],nullable=True)==value
             and ratio(row["reference_paired_return_delta_bps"])==r,"per-symbol paid/reference paired contrast differs")
        paid.append(value);refs.append(r);detail[s]={"paid_did_bps":frac(value),"reference_did_bps":frac(r),
            "pre_complete":pre["paid_days"],"H_post_complete":h["paid_days"],"H0_post_complete":h0["paid_days"]}
    covered=sum(x is not None for x in paid)
    primary=sum(paid,Fraction())/4 if covered==4 else None
    reference=sum(refs,Fraction())/4
    tg=period["target"]
    need(tg["expected_symbols"]==4 and tg["covered_symbols"]==covered
         and ratio(tg["paired_return_delta_bps"],nullable=True)==primary
         and ratio(tg["reference_paired_return_delta_bps"])==reference,"paid target equal-weight aggregate differs")
    frozen=n["contrast"];frozen_ref=Fraction(frozen["reference_numerator"],frozen["reference_denominator"])
    need(reference==frozen_ref,"actual reference contrast mismatches frozen external slot")
    binding=abs(reference)>=10 and frozen["quantity_diverged"] and frozen["payment_diverged"]
    physical=result["actual_nominal_physical_flow_contrast"];delta=physical["periods"]["whole_effective"]["H_minus_H0"]["target"]
    need(physical["pre_effect_truth_equal"] is True and physical["true_effective_days"]==list(range(8,18))
         and delta["internal_sold_units"]+delta["final_sold_units"]==frozen["paid_quantity_delta"]
         and delta["internal_receipts_minor"]+delta["final_receipts_minor"]==frozen["paid_payment_minor_delta"],
         "actual nominal seller paid aggregate differs from frozen external slot")
    sign=(1 if reference>0 else -1) if binding else None
    signed=sign*primary if sign is not None and primary is not None else None
    success=bool(binding and signed is not None and signed>=10)
    expected_binding={"binding":binding,"frozen_reference_delta_bps":frac(reference),
                      "nominal_paid_quantity_delta":frozen["paid_quantity_delta"],"nominal_paid_payment_minor_delta":frozen["paid_payment_minor_delta"],
                      "actual_quantity_component_divergence":frozen["quantity_diverged"],"actual_payment_component_divergence":frozen["payment_diverged"],
                      "actual_seller_rows_sha256":frozen["seller_rows_sha256"],"frozen_direction":sign,
                      "actual_signed_paid_delta_bps":frac(signed),"actual_complete_paired_target_paid_support":primary is not None,
                      "primary_success":success}
    eq(result["actual_nominal_binding"],expected_binding,"actual independent nominal/paid binding result differs")
    need(result["primary_success"] is success,"forged scientific success flag")
    liq={}
    details={}
    for side,coverage in (("H0",cov0),("H",cov)):
        liq[side]={};details[side]={}
        for name in ("after_public","recovery"):
            rr=coverage[name];paid_days=all(rr[s]["paid_days"] for s in TARGET);blocks=all(rr[s]["blocks"]>=14 for s in TARGET)
            liq[side][name]={"target_all_days_paid":paid_days,"target_all_75_percent_blocks":blocks}
            details[side][name]={s:{"traded_windows":rr[s]["traded_windows"],"paid_opportunity_blocks":rr[s]["blocks"],
                "complete_paid_days":rr[s]["paid_days"],"meets_14_of_18_blocks":rr[s]["blocks"]>=14,
                "two_sided_unhalted_windows":rr[s]["two_sided_unhalted_windows"],
                "paid_and_two_sided_windows":rr[s]["paid_and_two_sided_windows"]} for s in TARGET}
    liq["separate_all_arm_all_phase_screen"]=all(all(x.values()) for side in ("H0","H") for x in liq[side].values())
    liq["does_not_select_or_replace_slots"]=True
    eq(result["liquidity_diagnostic"],liq,"forged liquidity diagnostic")
    if success:reason="signed-material-paid-effect"
    elif not binding:reason="nominal-nonbinding"
    elif primary is None:reason="actual-paid-target-day-support-missing"
    elif signed<0:reason="opposite-paid-effect"
    else:reason="paid-effect-below-10bp"
    return {"slot":slot,"public_study_seed":n["material"]["seed"],"technical_valid":True,
            "actual_primary_success":success,"primary_outcome":reason,"binding":binding,
            "covered_target_symbols":covered,"planned_target_symbols":4,"actual_paid_did_bps":frac(primary),
            "frozen_reference_did_bps":frac(reference),"signed_paid_did_bps":frac(signed),"per_target_symbol":detail,
            "pre_public_semantics":prepub,"liquidity_diagnostic":liq,"liquidity_per_target":details,
            "actual_formal_paid_trades":{"H":a["actual_formal_trades"],"H0":a0["actual_formal_trades"]},
            "actual_formal_paid_shares":{"H":a["actual_formal_volume"],"H0":a0["actual_formal_volume"]},
            "arm_resource_samples":{"H":resources,"H0":resources0}}

NATIVE_STATUS="endogenous-public-study-native-slot-status-v2"

def process_exit(p):
    if p is None:return None
    need(type(p) is dict and "actual_process_exit_code" in p and (p["actual_process_exit_code"] is None or type(p["actual_process_exit_code"]) is int),"actual supervisor process exit missing")
    return p["actual_process_exit_code"]

def process_resource(p,*,success):
    if p is None:return None
    exact_fields={"label","actual_process_exit_code","resource_samples","peak_sampled_tree_rss_bytes","peak_pair_workspace_bytes",
                  "peak_per_arm_workspace_bytes","peak_per_arm_db_bytes","wall_seconds","failure","measurement_scope"}
    keys(p,exact_fields)
    need(type(p["label"]) is str and integer(p["resource_samples"]) and type(p["wall_seconds"]) in (int,float)
         and p["wall_seconds"]>=0 and type(p["measurement_scope"]) is str,"actual supervisor resource sample shape")
    for k in ("peak_sampled_tree_rss_bytes","peak_pair_workspace_bytes"):
        need(integer(p[k]),"actual process peak resource shape")
    for k in ("peak_per_arm_workspace_bytes","peak_per_arm_db_bytes"):
        v=p[k]
        need(type(v) is dict and set(v)=={"H0","H"} and all(integer(i) for i in v.values()),
             "actual per-arm resource sample shape")
    if success:
        need(process_exit(p)==0 and p["resource_samples"]>0 and p["failure"] is None
             and all(0<p[k]<=GIB for k in ("peak_sampled_tree_rss_bytes","peak_pair_workspace_bytes"))
             and all(0<v<=GIB for k in ("peak_per_arm_workspace_bytes","peak_per_arm_db_bytes") for v in p[k].values()),
             "process not successful or actual resource ceiling failed despite verified slot")
    return {k:p[k] for k in ("resource_samples","peak_sampled_tree_rss_bytes","peak_pair_workspace_bytes",
            "peak_per_arm_workspace_bytes","peak_per_arm_db_bytes","wall_seconds","measurement_scope")}

def verified_receipt(r,cohort,slot,host_exit,verifier_exit,*,verified):
    keys(r,{"version","cohort_sha256","slot","arm_order","actual_host_process","actual_verifier_process","status",
            "ranking_eligible","score_eligible","no_reroll"})
    need(r["version"]==NATIVE_STATUS and r["cohort_sha256"]==cohort and type(r["slot"]) is int and r["slot"]==slot
         and r["arm_order"]==["H0","H"] and r["ranking_eligible"] is False and r["score_eligible"] is False
         and r["no_reroll"] is True and process_exit(r["actual_host_process"])==host_exit
         and process_exit(r["actual_verifier_process"])==verifier_exit,"external actual supervisor attempt identity differs")
    status=r["status"]
    if verified:
        need(host_exit==verifier_exit==0 and status=="independently-replayed-engineering-slot","actual native verification did not complete")
    else:
        need(status in ("host-failed-retained-no-retry","verifier-failed-retained-no-retry",
                        "host-result-rejected-retained-no-retry","verifier-result-rejected-retained-no-retry"),"technical failure receipt status differs")
        if status=="host-failed-retained-no-retry":
            need((host_exit!=0 or r["actual_host_process"]["failure"] is not None) and verifier_exit is None,"host failure actual exit/measurement differs")
        elif status=="verifier-failed-retained-no-retry":
            need(host_exit==0 and (verifier_exit!=0 or r["actual_verifier_process"]["failure"] is not None),
                 "actual verifier failure exit/measurement differs")
        elif status=="host-result-rejected-retained-no-retry":
            need(host_exit==0 and r["actual_host_process"]["failure"] is None and r["actual_verifier_process"] is None,
                 "actual zero-exit host artifact rejection differs")
        else:
            need(host_exit==verifier_exit==0 and r["actual_host_process"]["failure"] is None
                 and r["actual_verifier_process"]["failure"] is None,"actual zero-exit verifier result rejection differs")
    return {"actual_host_exit_code":host_exit,"actual_verifier_exit_code":verifier_exit,
            "native_supervisor_status":status,"host_resource_sample":process_resource(r["actual_host_process"],success=verified),
            "verifier_resource_sample":process_resource(r["actual_verifier_process"],success=verified)}

def load_failure(path,expected_sha,record,cohort):
    guard(path);raw=path.read_bytes()
    need(hx(expected_sha) and sha(raw)==expected_sha and 0<len(raw)<=1024*1024,"external exact RED receipt differs")
    r=json.loads(raw,object_pairs_hook=_unique,parse_constant=lambda _:(_ for _ in ()).throw(ValueError("nonfinite JSON")))
    if r.get("version")==NATIVE_STATUS:
        # Native supervisor success/failure always produces canonical noLF.
        eq(raw.decode(),canon(r).decode(),"native RED receipt noncanonical")
        return verified_receipt(r,cohort,record["slot"],record["actual_host_exit_code"],record["actual_verifier_exit_code"],verified=False)
    # An outer admission/toolchain error may prevent process measurement from
    # existing at all. Preserve actual receipt, not a fictional exit code.
    need(record["actual_host_exit_code"] is None and record["actual_verifier_exit_code"] is None,
         "pre-supervisor RED cannot invent process exits")
    base={"version","slot","failure_class","ranking_eligible","score_eligible","no_reroll"}
    need(type(r) is dict and type(r.get("slot")) is int and r.get("slot")==record["slot"]
         and r.get("no_reroll") is True and r.get("ranking_eligible") is False and r.get("score_eligible") is False
         and type(r.get("failure_class")) is str,"unrecognized pre-supervisor technical RED receipt")
    if r.get("version")=="endogenous-public-study-stage-b-failure-v2":
        keys(r,base|{"stage"});need(r["stage"]==record["phase"] and r["stage"] in ("exact-artifact-preflight","actual-fresh-isolated-runtime-install","actual-slot-host-and-independent-verifier"),"pre-supervisor failure stage differs")
    else:
        keys(r,base);need(r.get("version")=="endogenous-native-outer-stage-b-red-v2" and record["phase"]=="outer-stage-b-preflight","outer Stage B technical RED identity differs")
    return {"actual_host_exit_code":None,"actual_verifier_exit_code":None,
            "native_supervisor_status":"pre-supervisor-failure-receipt","host_resource_sample":None,"verifier_resource_sample":None}

def describe(values):
    n=len(values);xs=sorted(values)
    if not n:return {"covered_slots":0,"planned_slots":4,"median":None,"range":None,"mad":None}
    def med(seq):
        seq=sorted(seq);m=len(seq)
        return (seq[m//2]+seq[(m-1)//2])/2
    center=med(xs)
    return {"covered_slots":n,"planned_slots":4,"median":frac(center),"range":[frac(xs[0]),frac(xs[-1])],
            "mad":frac(med([abs(x-center) for x in xs]))}

def summarize(rows,*,design_sha,cohort_sha,assessment_sha,reducer_sha):
    need(type(rows) is list and [r["slot"] for r in rows]==[1,2,3,4],"complete fixed ordered four slot denominator")
    verified=[r for r in rows if r["state"]=="verified"]
    failed=[r for r in rows if r["state"]=="technical_failed"]
    pending=[r for r in rows if r["state"]=="unattempted"]
    need(len(verified)+len(failed)+len(pending)==4,"unknown slot state")
    successes=sum(r["actual_primary_success"] is True for r in verified)
    valid=len(verified)
    scientific=valid==4 and successes>=3
    conclusion="fixed-four-slot-engineering-screen-passed" if scientific else (
       "scientific-nonreplication-in-four-valid-slots" if valid==4 else "technically-incomplete-or-inconclusive")
    # Both supported and unbound outcomes remain in denominator; signed stats are
    # descriptive and coverage-explicit, never substitute for fixed 3/4 gate.
    paid=[ratio(r["actual_paid_did_bps"]) for r in verified if r["actual_paid_did_bps"] is not None]
    signed=[ratio(r["signed_paid_did_bps"]) for r in verified if r["signed_paid_did_bps"] is not None]
    rs=[v for r in verified for v in r["arm_resource_samples"].values()]
    native_samples=[r[k] for r in rows if r["state"]!="unattempted" for k in ("host_resource_sample","verifier_resource_sample") if r[k] is not None]
    res={"verified_arm_count":len(rs),"max_sampled_arm_process_rss_bytes":max((v["peak_sampled_process_rss_bytes"] for v in rs),default=None),
         "max_sampled_arm_workspace_bytes":max((v["peak_sampled_arm_workspace_bytes"] for v in rs),default=None),
         "max_sealed_db_bytes":max((v["sealed_db_bytes"] for v in rs),default=None),
         "sum_verified_sealed_db_bytes":sum(v["sealed_db_bytes"] for v in rs),
         "actual_measured_native_processes":len(native_samples),
         "max_sampled_native_tree_rss_bytes":max((v["peak_sampled_tree_rss_bytes"] for v in native_samples),default=None),
         "max_sampled_native_pair_workspace_bytes":max((v["peak_pair_workspace_bytes"] for v in native_samples),default=None),
         "sum_measured_process_wall_seconds_not_elapsed_wall":sum(v["wall_seconds"] for v in native_samples),
         "scope":"sampled maxima over separate hosted processes, not simultaneous total system storage/memory and not user PC or real time"}
    return {"version":VERSION,"design_sha256":design_sha,"cohort_sha256":cohort_sha,
            "assessment_manifest_sha256":assessment_sha,"reducer_sha256":reducer_sha,
            "planned_slots":4,"attempted_or_technical_preflight_slots":valid+len(failed),
            "actual_host_process_exit_observed_slots":sum(r["state"]!="unattempted" and r["actual_host_exit_code"] is not None for r in rows),
            "technical_valid_slots":valid,"technical_failed_slots":len(failed),"unattempted_slots":len(pending),
            "actual_primary_successes":successes,"fixed_primary_denominator":4,"primary_screen_passed":scientific,"conclusion":conclusion,
            "separate_liquidity_screen":all(r["liquidity_diagnostic"]["separate_all_arm_all_phase_screen"] for r in verified) if valid==4 else None,
            "descriptive_supported_paid_did_bps":describe(paid),"descriptive_binding_signed_paid_did_bps":describe(signed),
            "slots":rows,"resources":res,"ranking_eligible":False,"score_eligible":False,"real_hour":False,
            "scope":"four fixed prospective public model-engineering pairs; no replacement, no outcome selection, no hidden benchmark, no population significance or live agent decision-value qualification"}

def validate_wave(rows):
    need([r["slot"] for r in rows]==[1,2,3,4],"fixed wave identity")
    for r in rows[:2]:
        if r["state"]=="unattempted":
            need(r["reason"]=="not_yet_attempted" and r["blocking_slot"] is None,
                 "first-wave slot cannot be canceled solely by peer technical rejection")
    if not all(r["state"]=="verified" for r in rows[:2]):
        need(all(r["state"]=="unattempted" for r in rows[2:]),"later wave attempted before both first-wave technical certifications")
    for r in rows[2:]:
        if r["state"]=="unattempted" and r["reason"]=="shared_technical_abort":
            b=r["blocking_slot"]
            need(type(b) is int and b in (1,2) and rows[b-1]["state"]=="technical_failed" and rows[b-1]["shared_integrity_failure"],
                 "later wave shared abort lacks first-wave shared technical defect")

def aggregate(design,cohort,manifest,root,*,design_sha,cohort_sha,assessment_sha,reducer_sha):
    frozen=fixed_study(design,cohort,design_sha,cohort_sha)
    keys(manifest,{"version","design_sha256","cohort_sha256","aggregator_sha256","slots"})
    need(manifest["version"]==ASSESS and manifest["design_sha256"]==design_sha and manifest["cohort_sha256"]==cohort_sha
         and manifest["aggregator_sha256"]==reducer_sha and sha(canon(manifest))==assessment_sha
         and type(manifest["slots"]) is list and len(manifest["slots"])==4,"external four-slot assessment manifest differs")
    rows=[];used=set()
    for slot,r in enumerate(manifest["slots"],1):
        n=frozen[slot]["nominal"]["material"]
        need(type(r["slot"]) is int and r["slot"]==slot and type(r["seed"]) is int and r["seed"]==n["seed"],
             "assessment slot/seed differs from fixed cohort")
        state=r["state"]
        if state=="verified":
            keys(r,{"slot","seed","state","result_file","result_sha256","inventory_sha256","receipt_file","receipt_sha256",
                    "actual_host_exit_code","actual_verifier_exit_code"})
            need(type(r["actual_host_exit_code"]) is int and r["actual_host_exit_code"]==0
                 and type(r["actual_verifier_exit_code"]) is int and r["actual_verifier_exit_code"]==0
                 and hx(r["inventory_sha256"]),"verified slot lacks actual host/verifier exits")
            for f in ("receipt_file","result_file"):
                need(r[f] not in used,"duplicate slot evidence path");used.add(r[f])
            result=exact_file(rooted_file(root,r["result_file"]),r["result_sha256"],lf=True)
            receipt=exact_file(rooted_file(root,r["receipt_file"]),r["receipt_sha256"],lf=False)
            row=verify_result(result,frozen[slot],design_sha=design_sha,cohort_sha=cohort_sha,slot=slot,inventory_sha=r["inventory_sha256"])
            row.update(verified_receipt(receipt,cohort_sha,slot,0,0,verified=True))
            row.update(state=state,result_sha256=r["result_sha256"],receipt_sha256=r["receipt_sha256"],inventory_sha256=r["inventory_sha256"])
        elif state=="technical_failed":
            keys(r,{"slot","seed","state","receipt_file","receipt_sha256","phase","actual_host_exit_code","actual_verifier_exit_code","shared_integrity_failure"})
            need(type(r["shared_integrity_failure"]) is bool and type(r["phase"]) is str and r["phase"]
                 and all(v is None or type(v) is int for v in (r["actual_host_exit_code"],r["actual_verifier_exit_code"])),
                 "technical failure record shape")
            need(r["receipt_file"] not in used,"duplicate slot RED path");used.add(r["receipt_file"])
            native=load_failure(rooted_file(root,r["receipt_file"]),r["receipt_sha256"],r,cohort_sha)
            row={"slot":slot,"public_study_seed":n["seed"],"state":state,"technical_valid":False,"actual_primary_success":None,
                 "phase":r["phase"],"shared_integrity_failure":r["shared_integrity_failure"],"receipt_sha256":r["receipt_sha256"],**native}
        elif state=="unattempted":
            keys(r,{"slot","seed","state","reason","blocking_slot"})
            if r["reason"]=="shared_technical_abort":
                b=r["blocking_slot"]
                need(type(b) is int and b in (1,2) and slot in (3,4) and any(x["slot"]==b and x["state"]=="technical_failed" and x["shared_integrity_failure"] for x in rows),
                     "unattempted slot has no prior shared technical barrier")
            else:
                need(r["reason"]=="not_yet_attempted" and r["blocking_slot"] is None,"unattempted slot reason not allowed")
            row={"slot":slot,"public_study_seed":n["seed"],"state":state,"technical_valid":False,"actual_primary_success":None,
                 "reason":r["reason"],"blocking_slot":r["blocking_slot"]}
        else:raise ValueError("unknown fixed slot disposition")
        rows.append(row)
    validate_wave(rows)
    return summarize(rows,design_sha=design_sha,cohort_sha=cohort_sha,assessment_sha=assessment_sha,reducer_sha=reducer_sha)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for n in ("design","cohort","assessment-manifest","safe-evidence-root","output"):ap.add_argument("--"+n,type=Path,required=True)
    for n in ("design-sha256","cohort-sha256","assessment-sha256","expected-aggregator-sha256"):ap.add_argument("--"+n,required=True)
    a=ap.parse_args()
    me=Path(__file__);guard(me);need(sha(me.read_bytes())==a.expected_aggregator_sha256,"exact pre-seed approved reducer bytes differ")
    root=a.safe_evidence_root.absolute();guard(root,directory=True);root=root.resolve(strict=True)
    for name in ("design","cohort","assessment_manifest"):
        need(not getattr(a,name).absolute().resolve(strict=True).is_relative_to(root),"external commitment inside safe evidence root")
    out=a.output.absolute();guard(out.parent,directory=True);need(not out.parent.resolve(strict=True).is_relative_to(root),"aggregate output inside evidence root")
    design=exact_file(a.design,a.design_sha256);cohort=exact_file(a.cohort,a.cohort_sha256);manifest=exact_file(a.assessment_manifest,a.assessment_sha256)
    report=aggregate(design,cohort,manifest,root,design_sha=a.design_sha256,cohort_sha=a.cohort_sha256,
                     assessment_sha=a.assessment_sha256,reducer_sha=a.expected_aggregator_sha256)
    with out.open("xb") as f:f.write(canon(report)+b"\n")

if __name__=="__main__":main()
