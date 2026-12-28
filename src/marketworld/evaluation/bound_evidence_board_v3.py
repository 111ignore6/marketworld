"""Known portable-repeat evidence adapter, not an independent seed or rank."""
from __future__ import annotations
import io
import math
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping
from .bound_evidence_board import (
    SOURCE_PROFILE, SUMMARY_SCOPE, absent, build_known_board, canonical,
    digest, equal, exact_fields, integer, parse, require, sha, _pct,
)

PORTABLE_FILES = (
    "safe-doctor-process.json", "safe-fresh-package-extract.json",
    "safe-doctor-commitments.json", "safe-doctor-owner-acl.json",
    "safe-external-preflight.json", "cmd-preflight/safe-cmd-quote-preflight.json",
    "actual-control/safe-actual-process.json", "safe-orchestrator-exit.json",
    "safe-actual-owner-acl.json", "safe-actual-preview-status.json",
    "safe-verifier-process-exit.json", "safe-independent-verifier-result.json",
)
PRECOMMIT_FILES = ("external-precommit.json", "external-verifier-precommit.json")

def read_portable_bundle(root: Path) -> dict[str,bytes]:
    return {p:(root/p).read_bytes() for p in (*PORTABLE_FILES,*PRECOMMIT_FILES)}

def finite(v:Any,label:str,*,maximum:float|None=None)->int|float:
    require(type(v) in (int,float) and math.isfinite(v) and v>=0 and (maximum is None or v<=maximum),f"{label}: invalid number")
    return v

def mdd(v:Any)->dict[str,Any]:
    n=finite(v,"complete-grid MDD",maximum=1)
    return {"reported_fraction":n,"percent_decimal":format(Decimal(str(n))*100,"f")}

def build_portable_repeat_board(*,b1_manifest_bytes:bytes,expected_b1_manifest_sha256:str,b1_file_bytes:Mapping[str,bytes],manifest_bytes:bytes,expected_manifest_sha256:str,file_bytes:Mapping[str,bytes],original_zip_bytes:bytes)->dict[str,Any]:
    """Revalidate both trusted archive anchors. Preserve original v1 row exactly.

    Raw ZIP membership and captured exits checked. Never accept arbitrary
    claimed evidence or infer a new independent seed from a usability repeat.
    """
    b1=build_known_board(manifest_bytes=b1_manifest_bytes,expected_manifest_sha256=expected_b1_manifest_sha256,file_bytes=b1_file_bytes)
    primary=b1["rows"][0]
    require(sha(manifest_bytes)==digest(expected_manifest_sha256,"portable anchor"),"portable anchor digest mismatch")
    anchor=parse(manifest_bytes,require_canonical=True)
    exact_fields(anchor,{"schema","artifact_archive_commit","precommit_archive_commit","workflow_run_id","workflow_commit","safe_zip_sha256","files","base_b1_board_sha256","profile","declared_independent_seed_count"},"portable anchor")
    require(anchor["schema"]=="marketworld-bound-portable-repeat-evidence-bundle-v3" and anchor["profile"]==SOURCE_PROFILE,"wrong portable profile")
    equal(anchor["base_b1_board_sha256"],b1["board_sha256"],"base B1 board changed")
    equal(anchor["declared_independent_seed_count"],1,"repeat is not independent seed")
    for k in ("artifact_archive_commit","precommit_archive_commit","workflow_commit"):digest(anchor[k],k,length=40)
    integer(anchor["workflow_run_id"],"run ID",minimum=1)
    require(set(anchor["files"])==set(file_bytes)==set((*PORTABLE_FILES,*PRECOMMIT_FILES)),"missing/unknown portable artifact")
    for p,b in file_bytes.items():require(sha(b)==digest(anchor["files"][p],p),f"raw artifact mismatch: {p}")
    require(sha(original_zip_bytes)==digest(anchor["safe_zip_sha256"],"portable ZIP"),"ZIP digest mismatch")
    with zipfile.ZipFile(io.BytesIO(original_zip_bytes)) as z:
        require(z.testzip() is None and len(z.namelist())==12 and set(z.namelist())==set(PORTABLE_FILES),"ZIP CRC/member mismatch")
        for p in PORTABLE_FILES:require(z.read(p)==file_bytes[p],f"ZIP member mismatch: {p}")
    d={p:parse(b,require_canonical=p in PRECOMMIT_FILES) for p,b in file_bytes.items()}
    doctor,fresh,c,acl0,pf,cmd,a,orch,acl1,preview,ve,r=(d[p] for p in PORTABLE_FILES)
    pc,vc=(d[p] for p in PRECOMMIT_FILES)
    prior=parse(b1_file_bytes["safe-independent-verifier-result.json"])
    oldpc=parse(b1_file_bytes["external-precommit.json"],require_canonical=True)
    psha=sha(file_bytes["external-precommit.json"]);vsha=sha(file_bytes["external-verifier-precommit.json"])
    require(pc["schema"]=="marketworld-bound-portable-preview-one-actual-v1" and pc["scope"]=="same-known-engineering-profile-portable-user-entry-verified-no-rank","precommit scope differs")
    require(pc["ranking_eligible"] is False and pc["score_eligible"] is False,"portable precommit cannot rank")
    equal(pc["prior_actual_proof_commit"],primary["provenance"]["artifact_archive_commit"],"prior proof identity differs")
    require(r["version"]==pc["external_verifier_output_version"]=="marketworld-bound-external-trace-evidence-v3","wrong result schema")
    require(r["scope"]==SUMMARY_SCOPE and r["status"]=="independent-external-trace-verified-unranked" and r["ranking_eligible"] is False and r["score_eligible"] is False and r["full_hour_completed"] is False,"actual scope differs")
    for k in ("source_artifacts","source_lock_sha256","risk_execution_sha256","sdk_sha256","reference_policy_sha256","seed","resource_budgets","private_file_sha256"):
        equal(pc[k],oldpc[k],f"not same qualification repeat: {k}")
    for k in ("source_artifacts","source_lock_sha256","risk_execution_sha256","sdk_sha256"):equal(pc[k],vc[k],f"verifier identity differs: {k}")
    for k in ("source_artifacts","source_lock_sha256","risk_execution_sha256"):equal(pc[k],c[k],f"Doctor source differs: {k}")
    equal(c["verified_runtime"],primary["source_identity"]["runtime_admission"],"exact runtime differs")
    equal(c["file_sha256"],pc["private_file_sha256"],"private commitment map differs")
    for field,key in {"admission_commitment":"admission-envelope.json","core_sha256":"private-core.json","edition_sha256":"fee-edition.json","manifest_sha256":"fee-manifest.json","public_contract_core_sha256":"public-contract-core.json","stimulus_sha256":"stimulus.json","transport_commitment":"transport-identity.json"}.items():
        equal(vc[field],c["file_sha256"][key],f"actual commitment differs: {field}")
    for k in ("admission_commitment","core_sha256","transport_commitment","source_lock_sha256","sdk_sha256","verifier_sha256"):equal(r[k],vc[k],f"result identity differs: {k}")
    equal(pc["external_verifier_sha256"],vc["verifier_sha256"],"verifier source changed")
    for v in (pc["external_verifier_precommit_sha256"],pf["external_verifier_precommit_sha256"],ve["external_verifier_precommit_sha256"],r["precommit_sha256"]):equal(v,vsha,"verifier precommit mismatch")
    for v in (cmd["external_precommit_sha256"],a["external_precommit_sha256"],orch["external_precommit_sha256"],pf["external_precommit_sha256"]):equal(v,psha,"orchestration precommit mismatch")
    equal(sha(file_bytes["safe-doctor-commitments.json"]),pc["private_commitments_sha256"],"Doctor B0 digest differs")
    equal(a["actual_b0_sha256"],pc["private_commitments_sha256"],"actual B0 differs")
    equal(a["actual_owner_acl_sha256"],sha(file_bytes["safe-actual-owner-acl.json"]),"actual ACL digest differs")
    for k in ("sdk_sha256","external_verifier_sha256","launcher_sha256"):equal(pf[k],pc[k],f"preflight identity differs: {k}")
    equal(pf["verified_frozen_private_inputs"],8,"incomplete preflight")
    require(pf["actual_process_exit_proof"] is False and pf["market_started"] is False and pf["database_created"] is False and pf["status"]=="independent-verifier-cli-and-input-preflight-only","preflight isn't actual")
    require(doctor["market_started"] is False and fresh["fresh_extraction_exact"] is True,"Doctor/fresh extraction proof differs")
    equal(fresh["package_manifest_sha256"],pc["package_manifest_sha256"],"package manifest differs")
    equal(fresh["verified_members"],1050,"package member count differs")
    for acl in (acl0,acl1):
        for k in ("owner_current","protected_dacl","full_control_inheritable_no_inherited_parent_aces","synthetic_child_inherited_private_only","synthetic_child_deleted"):require(acl[k] is True,"ACL proof differs")
        for k in ("credential_created","database_created","market_started"):require(acl[k] is False,"ACL probe must precede actual")
        equal(acl["exact_current_and_system_rules"],2,"ACL rules differ")
    require(cmd["market_started"] is False and cmd["credential_created"] is False and cmd["status"]=="native-cmd-quoting-preflight-only","CMD probe differs")
    equal(cmd["noarg_expected_exit"],37,"CMD noarg mismatch");equal(cmd["onearg_expected_exit"],39,"CMD arg mismatch")
    require(a["status"]=="portable-host-client-complete-independent-verifier-pending" and a["ranking_eligible"] is False,"actual process scope differs")
    for k in ("handoff_path_announced_after_acl","handoff_path_observed","handoff_removed"):require(a[k] is True,"handoff missing")
    require(a["credential_read_by_orchestrator"] is False,"credential boundary differs")
    require(preview["status"]=="operator-complete" and preview["external_independent_b1_verifier_claimed"] is False and preview["ranking_eligible"] is False and preview["score_eligible"] is False,"operator status differs")
    for v in (doctor["doctor_actual_exit_code"],a["host_cmd_exit_code"],a["reference_cmd_exit_code"],a["sdk_exit_code"],orch["orchestrator_actual_exit_code"],ve["verifier_actual_exit_code"],r["host_exit_code"],r["client_exit_code"]):equal(v,0,"actual process exit nonzero")
    equal(a["sdk_trace_sha256"],r["client_trace_sha256"],"actual trace different")
    for k in ("client_trace_sha256","sealed_database_sha256","terminal_receipt_sha256","own_paid_receipts_sha256"):digest(r[k],k)
    for k in ("actual_action_counts","actual_decisions","actual_financial_outcomes","actual_market_windows","actual_terminal_ack","active_receipts","passive_receipts","positive_paid_receipts","independently_verified_own_cuts","verified_own_receipts","verified_risk_paid_cuts","risk_coverage"):equal(r[k],prior[k],f"deterministic repeat outcome differs: {k}")
    require(r["actual_terminal_ack"] is True,"ACK missing")
    paid=r["actual_independent_paid_aggregate"];equal(paid["entrant_paid_fee_minor"],r["actual_financial_outcomes"]["actual_paid_fee_minor"],"paid fee differs")
    equal(paid["fee_denominator"],10000,"fee denominator differs")
    require(integer(paid["entrant_fee_remainder_numerator"],"carry")<10000 and integer(paid["all_accounts_system_paid_fee_total_minor"],"system fee")>=paid["entrant_paid_fee_minor"],"fee aggregate invalid")
    res=r["resources"]
    elapsed=finite(res["host_recorded_elapsed_wall_seconds"],"elapsed")
    predb=integer(res["host_recorded_pre_compaction_database_bytes"],"precompact DB",minimum=1)
    sealed=integer(res["independently_verified_sealed_database_bytes"],"sealed DB",minimum=1)
    rss=integer(res["host_sampled_peak_operator_process_rss_bytes"],"sampled RSS",minimum=1)
    ws=integer(res["host_sampled_peak_operator_root_workspace_bytes"],"sampled workspace",minimum=1)
    require(elapsed<=pc["resource_budgets"]["host_wall_seconds"] and rss<=pc["resource_budgets"]["rss_bytes"] and ws<=pc["resource_budgets"]["workspace_bytes"],"observed budgets exceeded")
    risk=r["risk_support_diagnostics"];coverage=r["risk_coverage"]
    require(risk["version"]=="marketworld-bound-risk-support-safe-diagnostic-v1","risk diagnostic schema differs")
    grids={}
    for short,name,n,support in (("market","market_grid",721,coverage["supported_quote_points"]),("decision","decision_grid",181,coverage["supported_quote_decision_points"])):
        g=risk[name];equal(g["grid_points"],n,"grid differs");equal(g["quote_supported_points_including_cash_only"],support,"support differs")
        held,cash,hs,hu,he,hne=(integer(g[k],k) for k in ("held_points","cash_only_points","held_quote_supported_points","held_quote_unsupported_points","held_fully_immediately_executable_points","held_not_fully_immediately_executable_points"))
        require(held+cash==n and hs+hu==held and hs+cash==support and he+hne==held and he+cash==g["fully_immediately_executable_points_including_cash_only"],"held/cash coverage accounting differs")
        if short=="market":equal(he+cash,coverage["fully_executable_points"],"exit coverage differs")
        reasons=g["nonexclusive_unsupported_reason_points"]
        for k,v in reasons.items():require(integer(v,k)<=hu,"reason exceeds unsupported points")
        q=risk["complete_grid_quote_mark_mdd"][short];e=risk["complete_grid_hypothetical_full_exit_mdd_not_realized"][short]
        if support!=n:require(q is None,"partial quote marks cannot populate complete MDD")
        if hne:require(e is None,"incomplete exit cannot populate complete MDD")
        grids[name]={"grid_points":n,"held_points":held,"cash_only_points":cash,"held_quote_supported_points":hs,"held_quote_unsupported_points":hu,"held_fully_immediately_executable_points":he,"held_not_fully_immediately_executable_points":hne,"nonexclusive_unsupported_reason_points":reasons,"own_inclusion_would_support_points_diagnostic_only":g["unsupported_points_that_would_pass_if_own_top_included_diagnostic_only"],"quote_support_including_cash_only":_pct(support,n),"quote_mark_mdd":absent("incomplete independent quote support") if q is None else mdd(q),"hypothetical_full_exit_mdd_not_realized":absent("incomplete full exit support") if e is None else mdd(e)}
    market=r["market_wide_diagnostics"]
    require(market["version"]=="marketworld-bound-public-market-diagnostic-v1" and market["public_depth_cut_scope"]=="post-background/pre-entrant","market diagnostic differs")
    equal(market["public_market_windows"],720,"market grid differs");equal(market["public_symbols"],20,"symbol roster differs")
    require(market["full_history_plus_formal_trade_count_matches_independent_trace"] is True and market["public_cut_cumulative_volume_turnover_reconciled"] is True,"paid market reconciliation missing")
    t=market["pooled_counts_and_paid_totals"]
    for k,v in t.items():integer(v,k)
    equal(t["public_symbol_window_points"],14400,"market cells differ");equal(t["actual_trade_count"],market["formal_actual_paid_trade_count_all_parties"],"paid trade count differs")
    require(t["traded_symbol_window_cells"]<=14400 and t["nonhalted_ordered_two_sided_points"]<=14400 and t["distinct_market_windows_with_any_trade"]<=720,"coverage exceeds grid")
    depth=market["pooled_nonhalted_symbol_window_quote_depth_distributions"]
    for x in depth.values():
        require(integer(x["count"],"distribution count")<=14400,"distribution count differs")
        require(finite(x["min"],"depth min")<=finite(x["median"],"depth median")<=finite(x["max"],"depth max"),"invalid depth distribution")
    target=market["descriptive_public_physical_target_response"]
    require(target["causal_inference"] is False and target["status"]=="descriptive_single_shocked_arm_not_causal","unsupported causal inference")
    repeat={"profile":SOURCE_PROFILE,"evidence_class":"portable-user-entry-repeat-same-known-engineering-seed-unranked","same_independent_seed_as_primary":True,"seed":primary["seed"],"ranking_eligible":False,"score_eligible":False,"participant_reference_policy_sha256":primary["participant_reference_policy_sha256"],"source_identity":primary["source_identity"],
        "provenance":{"external_artifact_manifest_sha256":expected_manifest_sha256,"artifact_archive_commit":anchor["artifact_archive_commit"],"precommit_archive_commit":anchor["precommit_archive_commit"],"workflow_run_id":anchor["workflow_run_id"],"workflow_commit":anchor["workflow_commit"],"safe_zip_sha256":anchor["safe_zip_sha256"],"file_sha256":anchor["files"],"precommit_sha256":psha,"verifier_precommit_sha256":vsha,"client_trace_sha256":r["client_trace_sha256"],"sealed_database_sha256":r["sealed_database_sha256"],"terminal_receipt_sha256":r["terminal_receipt_sha256"],"paid_receipts_sha256":r["own_paid_receipts_sha256"],"package_zip_sha256":pc["package_inner_sha256"],"package_manifest_sha256":pc["package_manifest_sha256"],"scope":"archived actual portable proof; not fresh replay or hostile process isolation"},
        "financial":{**primary["financial"],"actual_system_fees_minor":paid["all_accounts_system_paid_fee_total_minor"],"actual_final_fee_remainder":{"numerator":paid["entrant_fee_remainder_numerator"],"denominator":10000}},
        "risk":{**primary["risk"],"quote_market_drawdown":grids["market_grid"]["quote_mark_mdd"],"quote_decision_drawdown":grids["decision_grid"]["quote_mark_mdd"],"hypothetical_exit_drawdown":grids["market_grid"]["hypothetical_full_exit_mdd_not_realized"],"hypothetical_exit_decision_drawdown":grids["decision_grid"]["hypothetical_full_exit_mdd_not_realized"],"risk_support_diagnostics":grids,"scope":risk["scope"]},
        "operations":{**primary["operations"],"observed_host_elapsed_seconds":elapsed,"observed_peak_sampled_rss_bytes":rss,"observed_peak_sampled_workspace_bytes":ws,"observed_precompaction_database_bytes":predb,"observed_sealed_database_bytes":sealed,"resource_measurement_scope":res["scope"],"actual_doctor_exit":0,"actual_orchestrator_exit":0,"actual_host_cmd_exit":0,"actual_reference_cmd_exit":0,"fresh_package_verified_members":1050,"owner_only_acl_proof":True,"host_announced_protected_session_and_handoff_removed":True,"credential_read_by_orchestrator":False},
        "market_wide_diagnostics":{"public_market_windows":720,"public_symbols":20,"pooled_counts_and_paid_totals":t,"pooled_nonhalted_symbol_window_quote_depth_distributions":depth,"public_depth_cut_scope":market["public_depth_cut_scope"],"scope":market["scope"],"ordered_two_sided_coverage":_pct(t["nonhalted_ordered_two_sided_points"],14400),"traded_symbol_window_coverage":_pct(t["traded_symbol_window_cells"],14400),"descriptive_public_physical_target_response":target}}
    board={**{k:v for k,v in b1.items() if k not in ("version","scope","rows","row_count","board_sha256")},"version":"marketworld-bound-evidence-board-v3","scope":"two verified delivery/usability observations of same known seed/frozen reference; not two independent economic trials","rows":[primary,repeat],"row_count":2,"independent_seed_count":1,"primary_board_sha256":b1["board_sha256"],"deterministic_repeat_common_verified_outcomes_equal":True,"cross_seed_distribution":absent("one known seed repeated for portable usability")}
    return {**board,"board_sha256":sha(canonical(board))}
