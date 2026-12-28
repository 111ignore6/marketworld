"""Offline archived B1 evidence and hostile mutation guard; no market."""
from __future__ import annotations

import json
import sys
from copy import deepcopy
from pathlib import Path

# Source-only archive reproducible; module can be loaded from checkout's src.
try:
    from marketworld.evaluation.bound_evidence_board import (
        EvidenceAdmissionError, build_known_board, canonical, read_bundle, sha,
        validate_future_cohort_plan, require_complete_future_terminal_census,
    )
except ModuleNotFoundError:
    from bound_evidence_board import (
        EvidenceAdmissionError, build_known_board, canonical, read_bundle, sha,
        validate_future_cohort_plan, require_complete_future_terminal_census,
    )

EXPECTED_ANCHOR = "3456eda264e9e0a570914f0b09066ae41a77a1c70f425c69a9802bda87ffa625"
EXPECTED_BOARD = "80062383812f6c2b64fd35ec48938f7804bd90caa527e2213b6674a1cf8bf1fa"

def main() -> None:
    bundle_root, anchor_path, expected_board_path = map(Path, sys.argv[1:])
    files = read_bundle(bundle_root)
    raw = anchor_path.read_bytes()
    board = build_known_board(manifest_bytes=raw, expected_manifest_sha256=EXPECTED_ANCHOR, file_bytes=files)
    assert board["board_sha256"] == EXPECTED_BOARD and canonical(board) == expected_board_path.read_bytes()
    row = board["rows"][0]
    assert row["financial"]["realized_flat_cash_return"]["percent_decimal"] == "2.762856"
    assert row["financial"]["last_trade_mark_return"]["percent_decimal"] == "2.762856"
    assert row["financial"]["hypothetical_exit_return"]["percent_decimal"] == "2.762856"
    assert row["financial"]["hypothetical_exit_is_realized"] is False
    assert row["risk"]["quote_market_support"]["numerator"] == 83
    assert row["risk"]["fully_executable_counterfactual_support"]["numerator"] == 721
    assert row["risk"]["quote_market_drawdown"]["value"] is None
    assert row["risk"]["hypothetical_exit_drawdown"]["value"] is None
    assert row["operations"]["observed_sealed_database_bytes"]["value"] is None
    assert board["official_ranking"] is None and board["composite_score"] is None
    assert board["cross_seed_distribution"]["value"] is None and board["baseline_excess_return"]["value"] is None
    denied = []
    def reject(label, fn):
        try:
            fn()
        except EvidenceAdmissionError:
            denied.append(label)
        else:
            raise AssertionError("accepted invalid case " + label)
    def check(o, fs, *, anchor=None):
        data = canonical(o) if isinstance(o,dict) else o
        return build_known_board(manifest_bytes=data, expected_manifest_sha256=anchor or sha(data), file_bytes=fs)
    reject("untrusted_anchor", lambda: check(raw, files, anchor="0"*64))
    reject("missing_verifier_exit_file", lambda: check(raw, {k:v for k,v in files.items() if k!="safe-verifier-process-exit.json"}))
    reject("extra_unallowlisted_file", lambda: check(raw, {**files,"raw-trace.json": b"{}"}))
    reject("changed_actual_summary_raw_bytes", lambda: check(raw,{**files,"safe-independent-verifier-result.json": files["safe-independent-verifier-result.json"]+b"\n"}))
    def mutate(label, name, f):
        altered = deepcopy(dict(files))
        value=json.loads(altered[name])
        f(value)
        altered[name]=canonical(value)
        manifest=json.loads(raw)
        manifest["files"][name]=sha(altered[name])
        # Re-anchoring an internally inconsistent mutation is *not* a
        # production trust substitute. This exercises cross-identity rejection.
        reject(label, lambda: check(manifest,altered))
    summary="safe-independent-verifier-result.json"
    mutate("forged_ranking_eligible", summary, lambda x:x.update(ranking_eligible=True))
    mutate("forged_official_score", summary, lambda x:x.update(score_eligible=True))
    mutate("known_blind_scope_mixed", summary, lambda x:x.update(scope="blind"))
    mutate("wrong_verifier_process_exit", "safe-verifier-process-exit.json", lambda x:x.update(verifier_process_exit_code=1))
    mutate("preflight_as_actual_process", "safe-external-preflight.json", lambda x:x.update(actual_process_exit_proof=True))
    mutate("trace_commitment_changed", summary, lambda x:x.update(client_trace_sha256="0"*64))
    mutate("wrong_sdk", summary, lambda x:x.update(sdk_sha256="0"*64))
    mutate("wrong_transport", summary, lambda x:x.update(transport_commitment="0"*64))
    mutate("wrong_own_fill_total", summary, lambda x:x.update(verified_own_receipts=287))
    mutate("wrong_action_accounting", summary, lambda x:x["actual_action_counts"].update(entrant_actions=289))
    mutate("missing_terminal_ACK", summary, lambda x:x.update(actual_terminal_ack=False))
    mutate("wrong_initial_cash_via_flat_pnl", summary, lambda x:x["actual_financial_outcomes"].update(actual_cash_only_pnl_minor=0))
    mutate("changed_mark_flat", summary, lambda x:x["actual_financial_outcomes"].update(actual_last_trade_mark_equity_minor=10))
    mutate("independent_coverage_overcount", summary, lambda x:x["risk_coverage"].update(supported_quote_points=722))
    mutate("wrong_profile_forged_edition", "external-verifier-precommit.json", lambda x:x.update(edition_sha256="0"*64))
    # Test only a future plan shape with dummy hashed identifiers; no outcome
    # has been created and no synthetic row is admitted as actual evidence.
    h=lambda k:sha(k.encode())
    common={k:h(k) for k in ("source_artifact_sha256","source_lock_sha256","profile_sha256","economic_plan_family_sha256","entitlement_policy_sha256","budget_sha256","verifier_sha256","evidence_schema_sha256","evaluation_spec_sha256")}
    seeds=sorted([h("seed-commit-1"),h("seed-commit-2")])
    ps={pid:{"artifact_sha256":h(pid),"invocation_sha256":h(pid+"invoke")} for pid in ("A","B")}
    arms=[]
    for seed in seeds:
        for pid,p in ps.items():
            arm_id=pid+seed[:8]
            arms.append({"arm_id":arm_id,"arm_class":"entrant","seed_commitment":seed,"participant_id":pid,"common_sha256":sha(canonical(common)),"participant_artifact_sha256":p["artifact_sha256"],"participant_invocation_sha256":p["invocation_sha256"],"admission_commitment":h(arm_id+"admission"),"manifest_sha256":h(arm_id+"manifest"),"core_sha256":h(arm_id+"core"),"stimulus_sha256":h(arm_id+"stimulus"),"transport_commitment":h(arm_id+"transport"),"coupling_commitment":h(seed+"coupling")})
    future={"schema":"marketworld-bound-blind-research-cohort-plan-v1","profile_scope":"blind-research-only","common":common,"seed_commitments":seeds,"seed_set_sha256":sha(canonical(seeds)),"participants":ps,"arms":arms,"ranking_eligible":False}
    def validate(plan):
        raw=canonical(plan)
        return validate_future_cohort_plan(raw=raw,expected_sha256=sha(raw))
    assert validate(future)==future
    reject("omitted_planned_entrant_seed",lambda:validate({**future,"arms":arms[:-1]}))
    reject("known_plan_in_blind_cohort",lambda:validate({**future,"profile_scope":"known-engineering"}))
    reject("mixed_arm_entitlement_identity",lambda:validate({**future,"arms":[{**arms[0],"common_sha256":"0"*64},*arms[1:]]}))
    reject("duplicate_entrant_seed",lambda:validate({**future,"arms":[{**arms[0],"arm_id":"dup","admission_commitment":h("dup")},*arms]}))
    fraw=canonical(future);sha_f=sha(fraw)
    seals={a["arm_id"]:{"status":"verified-success","arm_commitment_sha256":sha(canonical(a)),"independent_evidence_sha256":h(a["arm_id"]+"fake")} for a in arms}
    seals[arms[0]["arm_id"]]["status"]="verified-sealed-failure"
    reject("omitted_sealed_failure",lambda:require_complete_future_terminal_census(plan_bytes=fraw,expected_plan_sha256=sha_f,outcome_seals={k:v for k,v in seals.items() if k!=arms[0]["arm_id"]}))
    reject("unimplemented_blind_result_adapter_even_complete_shape",lambda:require_complete_future_terminal_census(plan_bytes=fraw,expected_plan_sha256=sha_f,outcome_seals=seals))
    print(json.dumps({"actual_archive_row_count":1,"actual_board_sha256":board["board_sha256"],"realized_flat_return_percent":row["financial"]["realized_flat_cash_return"]["percent_decimal"],"quote_market_support":row["risk"]["quote_market_support"],"denied":denied,"future_plan_shape_only":True,"ranking_eligible":False,"scope":"offline reducer of actual independently verified archived B1 bytes; mutation guards; no new market, no synthetic results"},sort_keys=True))

if __name__=="__main__":
    main()
