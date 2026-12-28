"""Reduce a trusted archived known-seed H/H0 causal pair into a board sidecar.

The v3 participant rows and digest are immutable. This does NOT replay raw DBs,
admit a cohort, rank participants, or evaluate fresh market evidence.
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from decimal import Decimal, localcontext
from fractions import Fraction
from typing import Any

VERSION = "marketworld-bound-native-causal-sidecar-v1"
BASE_COMMIT = "b97fa1e9b8aa1930f861b83c211764cfa5de0c7e"
BASE_DIGEST = "223a57d6c74cbb450dd42ff9dab0caaf12186abd0486566477ef120759a316ee"
BASE_RAW_SHA = "491764183cc9c01ec02c26c34f2821a84cbb66d2e0d77421eef8b4576ebee383"
PAIR_SHA = "32b127f5cbc991a3132c4d37250041f88de9324bf545e73d06328990bd9bce18"
PRECOMMIT_SHA = "ef88aea6b1be390b1c013ff3d3882e76643ef29d1f194834a39bb62c17dbc727"
ACTIVATION_SHA = "2961b5e5f68a59becb362de49114c811ee0ee32ea9f13c45233eacb4735e3a93"
INVENTORY_SHA = "885157be7bc1e6bdfe21b8464e610c57d3ae4337194439a65927c5397fdc1e20"
ZIP_SHA = "dcd5d09508a0921e0f0bb4da1c339ae977846fe69f30becd91a2ee992902e093"
MEMBERS = {
    "safe/safe-native-pair-status.json": (1493, "c28827c611a23abb41009861439d226e5557fc039171c4a72738a1e4fbddc1cb"),
    "safe/safe-independent-causal-result.json": (76891, "95839f7f34f8c042f1a37be975b817a16bc387b776eb2a8b0c57efe12f6f84f8"),
    "safe/safe-prelaunch-nominal-record.json": (13352, "7b3681025f4f760c1d92d27f996c0952dc092f8fc19cadbe3918a667e5586b79"),
    "safe-preimport.json": (148, "123ced8d14dad8ecc17b6b905378c5bb3b02367a3a133da10339ad9e1789ed87"),
}
TARGET = ("F01","F06","F11","F16")
OTHERS = tuple(f"F{i:02d}" for i in range(1,21) if f"F{i:02d}" not in TARGET)
PERIODS = {
    "effective_before_public": (8,9),
    "after_public": (10,11,12),
    "whole_effective": tuple(range(8,18)),
    "recovery": (18,19,20),
}
PROVENANCE = {
    "artifact_archive_commit": "2c3abb8aee46d7b3b2122abca17ad810bfd5c34f",
    "source_commit": "f1733a1bfb9fcb585a8c9145468eb2582d013d7d",
    "source_tree": "c123090bc43c367437ddc2bb6952364101430376",
    "verifier_source_commit": "d8efc22f025a0b284e99881e8191161573e13c37",
    "verifier_sha256": "2ba88b5efaea90ab69f8aede64e6e13e8a821ce2986e01cdde8fed935481712a",
    "metrics_sha256": "72b23955ef336167e39181b87328d5b7dad46dde28adc215e92e9f88c702a770",
    "source_lock_sha256": "05b3202beb740c568ecb67d4794bf4734553935407541be9b2e96ef9689bc719",
    "source_package_sha256": "0e38000e73c66b7559ea6eec52017ba3080fac673ae989826055daab17105b5c",
    "workflow_commit": "00248fefe3ced1830dab4ddb658cd55818a7442a",
    "workflow_run_id": 52389712506,
    "artifact_id": 18090602190,
    "artifact_zip_sha256": ZIP_SHA,
    "pair_sha256": PAIR_SHA,
    "activation_sha256": ACTIVATION_SHA,
    "external_precommit_sha256": PRECOMMIT_SHA,
    "retained_inventory_sha256": INVENTORY_SHA,
}
def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def _canon(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",",":"), ensure_ascii=False, allow_nan=False).encode()

def _require(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)

def _json(raw: bytes) -> dict[str, Any]:
    def pairs(rows: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k,v in rows:
            _require(k not in out, "duplicate JSON key")
            out[k] = v
        return out
    d = json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
    _require(isinstance(d,dict),"expected object")
    return d

def exact_evidence_anchor() -> dict[str, Any]:
    return {
        "version": "marketworld-bound-native-causal-sidecar-anchor-v1",
        "base_v3_commit": BASE_COMMIT, "base_v3_board_sha256": BASE_DIGEST, "base_v3_raw_sha256": BASE_RAW_SHA,
        "provenance": PROVENANCE, "zip_bytes":14557,
        "members": {k:{"bytes":v[0],"sha256":v[1]} for k,v in MEMBERS.items()},
    }

def _fraction(d: dict[str, Any]) -> Fraction:
    _require(set(d)=={"numerator","denominator"} and type(d["numerator"]) is int and type(d["denominator"]) is int and d["denominator"]>0,"invalid rational")
    f=Fraction(d["numerator"],d["denominator"])
    _require(f.numerator==d["numerator"] and f.denominator==d["denominator"],"noncanonical rational")
    return f

def _rat(f: Fraction) -> dict[str,str]:
    with localcontext() as c:
        c.prec=80
        decimal=format(Decimal(f.numerator)/Decimal(f.denominator),".8f")
    # Strings retain exact integers beyond JavaScript's Number range.
    return {"numerator":str(f.numerator),"denominator":str(f.denominator),"bps_display_decimal":decimal}

def reduce_causal_sidecar(base_v3_raw: bytes, safe_zip: bytes, anchor_raw: bytes, expected_anchor_sha256: str) -> dict[str,Any]:
    _require(_sha(anchor_raw)==expected_anchor_sha256,"untrusted evidence anchor")
    _require(anchor_raw==_canon(exact_evidence_anchor()),"incorrect pinned evidence anchor")
    _require(_sha(base_v3_raw)==BASE_RAW_SHA,"v3 board bytes altered")
    board=_json(base_v3_raw)
    _require(board["board_sha256"]==BASE_DIGEST and board["row_count"]==2 and board["independent_seed_count"]==1 and board["ranking_eligible"] is False and board["score_eligible"] is False and board["official_ranking"] is None and board["composite_score"] is None and len(board["rows"])==2 and all(x["seed"]==314159265 for x in board["rows"]),"base board trust boundary")
    _require(len(safe_zip)==14557 and _sha(safe_zip)==ZIP_SHA,"safe ZIP altered")
    with zipfile.ZipFile(io.BytesIO(safe_zip)) as z:
        _require(len(z.namelist())==len(MEMBERS) and set(z.namelist())==set(MEMBERS) and z.testzip() is None,"safe ZIP member boundary")
        docs={}
        for n,(size,sha) in MEMBERS.items():
            r=z.read(n);_require(len(r)==size and _sha(r)==sha,"safe member altered: "+n)
            docs[n]=_json(r)
    s=docs["safe/safe-native-pair-status.json"]
    e=docs["safe/safe-independent-causal-result.json"]
    n=docs["safe/safe-prelaunch-nominal-record.json"]
    i=docs["safe-preimport.json"]
    _require(s["activation_sha256"]==ACTIVATION_SHA and s["pair_sha256"]==e["pair_sha256"]==n["pair_sha256"]==PAIR_SHA and s["external_precommit_sha256"]==e["precommit_sha256"]==PRECOMMIT_SHA and s["retained_inventory_sha256"]==e["inventory_sha256"]==INVENTORY_SHA and s["verifier_result_sha256"]==MEMBERS["safe/safe-independent-causal-result.json"][1],"cross-evidence identity mismatch")
    _require(s["external_independent_verification"] is True and s["ranking_eligible"] is False and s["full_hour_completed"] is False and e["status"]=="independent-actual-public-known-pair-verified-unranked" and e["ranking_eligible"] is False and e["score_eligible"] is False and e["HTTP_session"] is False and e["LLM_participant"] is False and e["terminal_HTTP_ACK"] is None and e["full_hour_completed"] is False and e["public_known_seed"]==n["known_seed"]==314159265,"scope mismatch")
    _require(i=={"all_raw_package_files_equal":True,"package_files_checked":300,"package_sha256":PROVENANCE["source_package_sha256"]},"source preimport mismatch")
    for role in ("actual_host","actual_verifier"):
        r=s[role]
        _require(r["actual_process_exit_code"]==0 and r["failure"] is None and r["resource_samples"]>0 and r["wall_seconds"]>0 and r["peak_pair_workspace_bytes"]<=2**30 and r["peak_sampled_tree_rss_bytes"]<=2**30 and max(r["peak_per_arm_db_bytes"].values())<=2**30 and max(r["peak_per_arm_workspace_bytes"].values())<=2**30,"actual process/resource boundary")
    H,H0=e["H"],e["H0"]
    for role,x in (("H",H),("H0",H0)):
        _require(x["arm_kind"]==role and x["actual_completed_tick"]==841 and x["actual_market_windows"]==720 and x["actual_explicit_hold_applications"]==180 and x["verified_paid_cut_count"]==181 and x["prior_day_maps"]==30 and x["full_projection_verified"] is True and x["actual_own_actions"]==x["actual_own_fills"]==x["actual_paid_fee_minor"]==0 and x["actual_cash_minor"]==100000000 and x["H_accepted_physical_branch"] is (role=="H") and x["H0_verified_actual_null_boundary"] is (role=="H0") and x["actual_formal_trades"]>0 and x["actual_all_history_formal_trades"]-x["actual_formal_trades"]==x["history_counts"]["fills_on_actions"],"actual matched hold and paid tape boundary")
    prefix_keys=("semantic_pre_effect_actor_sha256","semantic_pre_effect_paid_accounts_sha256","semantic_pre_effect_public_sha256","independently_verified_history_bars_sha256")
    _require(all(H[k]==H0[k] for k in prefix_keys) and H["history_counts"]==H0["history_counts"],"pre-effect mismatch")
    m=e["actual_market_causal_model_contrast"]
    _require(m["semantic_pre_effect_equal"] is True and m["pre_effect_market_windows"]==192 and m["pre_effect_tick"]==312 and tuple(m["target_symbols"])==TARGET and tuple(m["non_target_symbols"])==OTHERS and set(m["periods"])==set(PERIODS) and m["non_target_interpretation"]=="descriptive network spillover, not untreated control basket","matched market scope")
    out={}
    for period, days in PERIODS.items():
        p=m["periods"][period];_require(tuple(p["days"])==days and set(p["per_symbol"])==set(TARGET+OTHERS),"period/symbol coverage")
        cells={}
        for symbol,v in p["per_symbol"].items():
            for arm in ("H","H0","pre_equal"):
                cell=v[arm];expected=(3,4,5) if arm=="pre_equal" else days
                _require(tuple(cell["days"])==expected and cell["covered"]==len(expected) and cell["trades"]>0 and cell["volume"]>0 and cell["turnover"]>0,"missing actual paid-day support")
            paid=10000*(_fraction(v["H"]["vwap"])-_fraction(v["H0"]["vwap"]))/_fraction(v["pre_equal"]["vwap"])
            ref=10000*(_fraction(v["H"]["reference"])-_fraction(v["H0"]["reference"]))/_fraction(v["pre_equal"]["reference"])
            _require(paid==_fraction(v["paired_return_delta_bps"]) and ref==_fraction(v["reference_paired_return_delta_bps"]),"per-symbol exact rational mismatch")
            cells[symbol]={"paid_vwap_did_bps":_rat(paid),"published_reference_did_bps":_rat(ref),"H_actual_trades":v["H"]["trades"],"H0_actual_trades":v["H0"]["trades"],"H_paid_volume":v["H"]["volume"],"H0_paid_volume":v["H0"]["volume"]}
        groups={}
        for group,symbols in (("target",TARGET),("non_target",OTHERS)):
            g=p[group];_require(g["covered_symbols"]==g["expected_symbols"]==len(symbols),"basket support")
            paid=sum((_fraction(p["per_symbol"][x]["paired_return_delta_bps"]) for x in symbols),Fraction())/len(symbols)
            ref=sum((_fraction(p["per_symbol"][x]["reference_paired_return_delta_bps"]) for x in symbols),Fraction())/len(symbols)
            _require(paid==_fraction(g["paired_return_delta_bps"]) and ref==_fraction(g["reference_paired_return_delta_bps"]),"group exact rational mismatch")
            groups[group]={"paid_vwap_did_bps":_rat(paid),"published_reference_did_bps":_rat(ref),"paid_minus_reference_bps":_rat(paid-ref),"covered_symbols":len(symbols),"expected_symbols":len(symbols)}
        out[period]={"days":list(days),**groups,"per_symbol":cells}
    _require(e["actual_nominal_physical_flow_contrast"]==n["actual_nominal_physical_flow_contrast"] and n["actual_nominal_physical_flow_contrast"]["pre_effect_truth_equal"] is True and n["binding_at_10bp"] is True and n["intended_direction"]==-1 and _fraction(n["reference_did_bp"])==_fraction(m["periods"]["after_public"]["target"]["reference_paired_return_delta_bps"]),"prelaunch versus actual physical/reference provenance")
    _require(_fraction(m["periods"]["effective_before_public"]["target"]["paired_return_delta_bps"])==0,"pre-public result changed")
    row={
        "evidence_class":"one-public-known-matched-hold-causal-pair-verified-unranked",
        "seed":314159265,"pair_arms":["H0","H"],"paired_study_count":1,"new_independent_seed_count":0,
        "scope":"accelerated deterministic controlled model pair; no entrant strategy score, no HTTP or LLM",
        "ranking_eligible":False,"score_eligible":False,"rank":None,"composite_score":None,
        "prelaunch_nominal_materiality":{"binding_at_10bp":n["binding_at_10bp"],"intended_direction":n["intended_direction"],"reference_did_bps":_rat(_fraction(n["reference_did_bp"])),"target_effect_quantity_changed_rows":n["target_effect_quantity_changed_rows"],"target_effect_payment_changed_rows":n["target_effect_payment_changed_rows"],"H_nominal_ledger_sha256":n["H_nominal_ledger_sha256"],"H0_nominal_ledger_sha256":n["H0_nominal_ledger_sha256"],"scope":"pre-exchange nominal modeled economic flow, not equity traded observations"},
        "pre_effect":{"verified_semantic_equal":True,"formal_market_windows":192,"logical_tick":312,**{k:H[k] for k in prefix_keys},"nominal_truth_equal":True},
        "actual_arms":{"H":H,"H0":H0},
        "actual_market":{"target_symbols":list(TARGET),"non_target_symbols":list(OTHERS),"non_target_interpretation":m["non_target_interpretation"],"periods":out,"method":"equal daily actual paid VWAP means and equal symbol weights, matched pre D3-5 denominator; H minus H0; bps; no reference substituted for actual paid price"},
        "actual_nominal_physical_flow_contrast":e["actual_nominal_physical_flow_contrast"],
        "operations":{"actual_host":s["actual_host"],"actual_independent_verifier":s["actual_verifier"],"external_independent_verification":True,"full_hour_completed":False,"HTTP_session":False,"LLM_participant":False,"terminal_HTTP_ACK":None},
        "scientific_limits":{"independent_price_discovery_proven":False,"blind_generalization_proven":False,"real_world_market_calibration_proven":False,"single_known_seed_only":True,"recovery_period_is_monitoring_not_claim_of_price_recovery":True,"full_role_policy_regeneration_proven":False,"market_ineffectiveness_falsified_scope":"nonzero adverse paid stock-price response in this matched model case after public release only; reference anchoring remains"},
        "provenance":{**PROVENANCE,"anchor_sha256":expected_anchor_sha256,"member_sha256":{k:v[1] for k,v in MEMBERS.items()},"scope":"trusted archived safe proof; native verifier replayed sealed data, reducer checks exact archived bytes and arithmetic, not fresh DB replay"},
    }
    sidecar={"version":VERSION,"base_v3_board_sha256":BASE_DIGEST,"base_v3_raw_sha256":BASE_RAW_SHA,"base_participant_rows_unchanged":True,"participant_delivery_observations":2,"causal_study_rows":1,"independent_seed_count":1,"causal_rows":[row],"ranking_eligible":False,"score_eligible":False,"official_ranking":None,"composite_score":None,"cross_seed_distribution":None,"scope":"additive unranked engineering evidence section; not a competitor leaderboard"}
    return {**sidecar,"sidecar_sha256":_sha(_canon(sidecar))}
