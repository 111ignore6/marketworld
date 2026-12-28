"""Pure anchored comparison for one public-known H maker-center mask.

No old raw H/H0 ledger is claimed to be replayed. Inputs: exact published
old safe result and freshly derived new actual paid-window metrics from
the separate independent sealed H-mask verifier. No market creation.
"""
from __future__ import annotations
from fractions import Fraction
import json
from typing import Any
from public_known_hold_pair_metrics_v1 import PaidWindows, PERIODS, canonical, sha, require, _window, _ratio

ANCHOR_SHA="95839f7f34f8c042f1a37be975b817a16bc387b776eb2a8b0c57efe12f6f84f8"
ANCHOR_BYTES=76891
ANCHOR_COMMIT="2c3abb8aee46d7b3b2122abca17ad810bfd5c34f"
ANCHOR_PAIR="32b127f5cbc991a3132c4d37250041f88de9324bf545e73d06328990bd9bce18"
ANCHOR_PRECOMMIT="ef88aea6b1be390b1c013ff3d3882e76643ef29d1f194834a39bb62c17dbc727"
TARGET=("F01","F06","F11","F16")
SYMBOLS=tuple(f"F{i:02d}" for i in range(1,21))
OTHER=tuple(s for s in SYMBOLS if s not in TARGET)
PREFIX={
"semantic_pre_effect_public_sha256":"8efbc8c9bcd0748ccbcb3ab7ac677e370b76772d7af48c4872e9a3e6ba5dba3b",
"semantic_pre_effect_actor_sha256":"21b75fd13b52df03b80e4531b248a6d256ae854ee72e7a68523c0388bb9f2174",
"semantic_pre_effect_paid_accounts_sha256":"236714781582b88d9f66ade8d0901c34b89f6663bc6bca15c087876dec22635d",
"independently_verified_history_bars_sha256":"b45ed7f8d17de67b004a0050f12e2a084d22f5967bffeb73e2dc1f9a85e2d807",
}
HISTORY={"accepted":14475,"cancelled":9806,"cancelled_accepted":9806,"fills_on_actions":4540,"rejected":0,"submitted":14475}

def _unique(pairs):
    result={}
    for k,v in pairs:
        require(k not in result,"duplicate archived JSON key")
        result[k]=v
    return result

def _f(x):
    if x is None:return None
    require(type(x) is dict and set(x)=={"numerator","denominator"} and type(x["numerator"]) is int and type(x["denominator"]) is int and x["denominator"]>0,"invalid exact rational")
    v=Fraction(x["numerator"],x["denominator"])
    require(_ratio(v)==x,"nonnormalized rational")
    return v

def load_anchor(raw:bytes, expected_sha256:str=ANCHOR_SHA)->dict:
    require(type(raw) is bytes and len(raw)==ANCHOR_BYTES and expected_sha256==ANCHOR_SHA and sha(raw)==ANCHOR_SHA,
            "exact previously verified immutable H/H0 safe anchor required")
    v=json.loads(raw,object_pairs_hook=_unique,parse_constant=lambda _:(_ for _ in ()).throw(ValueError("nonfinite anchor")))
    require(raw==canonical(v)+b"\n","archived raw canonical bytes differ")
    require(v["version"]=="marketworld-public-known-hold-pair-independent-evidence-v1"
          and v["status"]=="independent-actual-public-known-pair-verified-unranked"
          and v["pair_sha256"]==ANCHOR_PAIR and v["precommit_sha256"]==ANCHOR_PRECOMMIT and v["public_known_seed"]==314159265
          and all(v[k] is False for k in ("ranking_eligible","score_eligible","HTTP_session","LLM_participant","full_hour_completed"))
          and v["terminal_HTTP_ACK"] is None,"archived actual scope differs")
    for k,r in (("H",True),("H0",False)):
        a=v[k]
        require(a["H_accepted_physical_branch"] is r and a["H0_verified_actual_null_boundary"] is not r
                and a["actual_market_windows"]==720 and a["actual_explicit_hold_applications"]==180
                and a["verified_paid_cut_count"]==181 and a["full_projection_verified"] is True
                and a["actual_completed_tick"]==841 and a["history_counts"]==HISTORY
                and all(a[k]==val for k,val in PREFIX.items()),"archived baseline actual proof differs")
    m=v["actual_market_causal_model_contrast"]
    require(m["semantic_pre_effect_equal"] is True and m["pre_effect_market_windows"]==192 and m["pre_effect_tick"]==312
            and tuple(m["target_symbols"])==TARGET and tuple(m["non_target_symbols"])==OTHER
            and set(m["periods"])==set(PERIODS)-{"pre"},"archived target/horizon/prefix differs")
    return v

def _record(x):
    return {**x,"days":list(x["days"]),"vwap":_ratio(x["vwap"]),"reference":_ratio(x["reference"])}

def _mean(values):
    require(bool(values),"empty basket")
    return None if any(v is None for v in values) else sum(values,Fraction())/len(values)

def _delta(a,b):
    return None if a is None or b is None else a-b

def _comparisons(cmask,orig,ref):
    return {"masked_minus_archived_H0_bps":_ratio(cmask),"archived_H_minus_H0_bps":_ratio(orig),
            "masked_minus_archived_H_bps":_ratio(_delta(cmask,orig)),
            "true_H_reference_minus_archived_H0_bps":_ratio(ref),
            "masked_paid_minus_true_reference_contrast_bps":_ratio(_delta(cmask,ref)),
            "descriptive_signed_attenuation":_ratio(None if cmask is None or orig is None or orig==0 else 1-cmask/orig)}

def compare_mask(mask:PaidWindows, proof:dict, nominal:dict, anchor_raw:bytes, *, expected_anchor_sha256:str=ANCHOR_SHA)->dict:
    """Use verified new actual observations only; exact old aggregates are anchors.

    This pure layer is not the source-lock or independent new DB verifier. It
    requires that verifier's actual proof dictionary and independently derived
    nominal physical comparison. The latter must independently match the
    old exact physical report; no old raw DB is read or reconstructed.
    """
    anchor=load_anchor(anchor_raw,expected_anchor_sha256)
    require(type(mask) is PaidWindows and mask.shocked is True and mask.symbols==SYMBOLS
            and mask.prefix_digest==PREFIX["semantic_pre_effect_public_sha256"]
            and mask.semantic_actor_prefix_sha256==PREFIX["semantic_pre_effect_actor_sha256"],"new actual mask prefix/universe differs")
    require(all(proof.get(k)==v for k,v in PREFIX.items()) and proof.get("history_counts")==HISTORY,
            "new independently replayed history/account/actor/public prefix differs")
    require(proof.get("full_projection_verified") is True and proof.get("actual_market_windows")==720
            and proof.get("actual_explicit_hold_applications")==180 and proof.get("verified_paid_cut_count")==181
            and proof.get("actual_completed_tick")==841 and proof.get("H_accepted_physical_branch") is True
            and proof.get("H0_verified_actual_null_boundary") is False and proof.get("actual_cash_minor")==100000000
            and all(proof.get(k)==0 for k in ("actual_own_actions","actual_own_fills","actual_paid_fee_minor"))
            and proof.get("actual_formal_trades")==mask.formal_trade_count
            and proof.get("actual_formal_volume")==mask.formal_volume
            and proof.get("actual_formal_turnover_minor")==mask.formal_turnover_minor
            and proof.get("actual_all_history_formal_trades")==mask.total_trade_count,
            "new independent actual H-mask exchange/hold/coverage differs")
    require(canonical(nominal)==canonical(anchor["actual_nominal_physical_flow_contrast"]),
            "new true H nominal physical ledger contrast differs from frozen anchor")
    old=anchor["actual_market_causal_model_contrast"]["periods"];periods={}
    for label,days in PERIODS.items():
        if label=="pre":continue
        prior=old[label]
        require(prior["days"]==list(days) and set(prior["per_symbol"])==set(SYMBOLS),"archived horizon/universe differs")
        rows={}
        for s in SYMBOLS:
            p=prior["per_symbol"][s];pre=_record(_window(mask,s,PERIODS["pre"]));new=_record(_window(mask,s,days))
            require(pre==p["pre_equal"],"new actual paid pre-period differs from matched anchor")
            require(new["reference"]==p["H"]["reference"],"new true public H reference differs")
            pbase=_f(pre["vwap"]);h0=_f(p["H0"]["vwap"]);h=_f(p["H"]["vwap"]);x=_f(new["vwap"])
            orig=None if any(y is None for y in (pbase,h0,h)) else 10000*(h-h0)/pbase
            cmask=None if any(y is None for y in (pbase,h0,x)) else 10000*(x-h0)/pbase
            ref=10000*(_f(new["reference"])-_f(p["H0"]["reference"]))/_f(pre["reference"])
            require(_ratio(orig)==p["paired_return_delta_bps"] and _ratio(ref)==p["reference_paired_return_delta_bps"],
                    "archived exact rational contrast inconsistency")
            rows[s]={"pre_equal":pre,"H_mask_actual":new,"H_archived":p["H"],"H0_archived":p["H0"],**_comparisons(cmask,orig,ref)}
        groups={}
        for group,syms in (("target",TARGET),("non_target",OTHER)):
            cm=[_f(rows[s]["masked_minus_archived_H0_bps"]) for s in syms]
            orig=[_f(rows[s]["archived_H_minus_H0_bps"]) for s in syms]
            ref=[_f(rows[s]["true_H_reference_minus_archived_H0_bps"]) for s in syms]
            o,r=_mean(orig),_mean(ref)
            require(_ratio(o)==prior[group]["paired_return_delta_bps"] and _ratio(r)==prior[group]["reference_paired_return_delta_bps"],
                    "archived exact basket inconsistency")
            groups[group]={"expected_symbols":len(syms),"masked_covered_symbols":sum(x is not None for x in cm),
                           "archived_covered_symbols":sum(x is not None for x in orig),**_comparisons(_mean(cm),o,r)}
        periods[label]={"days":list(days),"groups":groups,"per_symbol":rows}
    return {"version":"marketworld-public-known-maker-center-mask-anchored-contrast-v1",
            "archived_actual_H_H0_safe_result_sha256":ANCHOR_SHA,"archived_actual_H_H0_commit":ANCHOR_COMMIT,
            "old_raw_H_H0_replayed":False,"new_actual_H_mask_sealed_replay_required":True,
            "semantic_pre_effect_equal_to_archived":True,"true_H_reference_period_means_equal_to_archived":True,
            "true_H_nominal_physical_contrast_equal_to_archived":True,"target_symbols":TARGET,"non_target_symbols":OTHER,
            "non_target_interpretation":"descriptive network spillover, not untreated control",
            "primary_period":"after_public","periods":periods,"ranking_eligible":False,
            "scope":"one new deterministic H-mask arm vs exact anchored archived H/H0 aggregate observations; no threshold, no p-value, no re-run of old raw arms, no real-world generalization"}
