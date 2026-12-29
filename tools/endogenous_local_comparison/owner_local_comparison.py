"""Owner-local, read-only descriptive comparison of retained completed MarketWorld sessions.

No market launch, no score, no official leaderboard. Uses the exact delivered
runner and its original independent safe-result verifier. Windows-only CLI.
"""
from __future__ import annotations
import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import types
from typing import Any

VERSION="marketworld-owner-local-comparison-v1"
INPUT_VERSION="marketworld-owner-local-comparison-input-v1"
RUNNER_SHA="ad6c63741221a63f1969d69a22205af47ea295b518abe5db75da42e89b67add4"
GATEWAY_SHA="acdf128ce2c5e971fc6821dc0c4ad3ac5e53fa31abc1a7ef7c50ca3aa1741551"
HEX=re.compile(r"^[0-9a-f]{64}$")
IDENT=re.compile(r"^[A-Za-z0-9_-]{1,48}$")
class Reject(ValueError):pass
def need(ok:object,reason:str)->None:
    if not ok:raise Reject(reason)
def digest(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()
def canonical(value:Any)->bytes:
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def sha(value:Any)->str:return digest(canonical(value))
def exact(value:Any,keys:set[str])->None:
    need(type(value) is dict and set(value)==keys,"unexpected-comparison-record-shape")
def omit(value:dict,keys:set[str])->dict:
    need(keys<=set(value),"missing-normalized-identity-field")
    return {k:v for k,v in value.items() if k not in keys}
def local_absolute(path:Path)->bool:
    return (path.is_absolute() and re.fullmatch(r"[A-Za-z]:",path.drive) is not None
        and ".." not in path.parts and all(":" not in p for p in path.parts[1:]))
def local_disk(path:Path)->bool:
    if sys.platform!="win32" or not local_absolute(path):return False
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(path.anchor)) in (2,3)

def input_manifest(raw:bytes)->list[dict]:
    need(0<len(raw)<=256*1024,"comparison-input-size")
    def unique(pairs):
        out={}
        for key,value in pairs:
            need(key not in out,"duplicate-input-json-key")
            out[key]=value
        return out
    obj=json.loads(raw,object_pairs_hook=unique,parse_constant=lambda _:(_ for _ in ()).throw(Reject("nonfinite-json")))
    exact(obj,{"version","sessions"})
    need(obj["version"]==INPUT_VERSION and type(obj["sessions"]) is list and 1<=len(obj["sessions"])<=64,
         "comparison-input-count-or-version")
    seen=set();paths=set();commitments=set()
    for item in obj["sessions"]:
        exact(item,{"id","session_path","precommit_sha256","activation_sha256"})
        need(type(item["id"]) is str and IDENT.fullmatch(item["id"]) and item["id"] not in seen,
             "duplicate-or-invalid-display-id")
        need(type(item["session_path"]) is str and 0<len(item["session_path"])<=4096,
             "bounded-session-path")
        need(all(type(item[k]) is str and HEX.fullmatch(item[k]) for k in ("precommit_sha256","activation_sha256")),
             "invalid-expected-session-identity")
        key=item["session_path"].replace("/","\\").casefold()
        commitment=(item["precommit_sha256"],item["activation_sha256"])
        need(key not in paths and commitment not in commitments,"duplicate-session-evidence")
        seen.add(item["id"]);paths.add(key);commitments.add(commitment)
    return obj["sessions"]

def wire_id(pre:dict,seal:dict)->str:
    # Exact identity, except arbitrary entrant manifest; includes unique nonce
    # indirectly through precommit. Never conflate distinct wire commitments.
    return sha({"common_precommit":omit(pre,{"policy_sha256"}),"runner_code_sha256":seal["code_sha256"]})

def economic_identity(pre:dict,seal:dict,files:dict)->tuple[str,dict]:
    """Fail closed unless explicit identity-only links are verified.

    All unrecognized retained fields are hashed; only the *listed* derived
    cryptographic identity links are normalized. The original session and its
    result still track the untouched full wire identity. Seed nonce itself is
    a commitment salt, not an economic configuration input on exact2d1b98.
    """
    core,stim,edition,t,bc,ba,lc,la=(files[n] for n in (
        "private-core.json","stimulus.json","fee-edition.json","transport-identity.json",
        "public-contract-core.json","admission-envelope.json","local-public-contract-core.json",
        "local-admission-envelope.json"))
    # Verify canonical raw identities against already independently verified
    # precommit. Stimulus record alone has canonical trailing LF.
    for record,key in ((core,"core_sha256"),(edition,"edition_sha256"),(t,"transport_commitment"),
            (bc,"base_public_contract_core_sha256"),(ba,"base_admission_commitment"),
            (lc,"public_contract_core_sha256"),(la,"admission_commitment")):
        need(sha(record)==pre[key],"retained-comparison-commitment-differs")
    need(digest(canonical(stim)+b"\n")==pre["stimulus_sha256"],"stimulus-commitment-differs")
    exact(stim,{"edition_sha256","engine_base_commit","events","fact_grant","mode","physical_command",
                "profile","ranking_eligible","scenario","script_sha256","seed","seed_commitment","seed_nonce",
                "seed_visibility","version"})
    exact(core,{"actual_source_lock_sha256","nominal_baseline_ledger_sha256","physical_shock_sha256","policies",
                "profile","seed_commitment","source_artifacts","stimulus_manifest_sha256","version","world_config"})
    need(type(stim["seed"]) is int and type(stim["seed_nonce"]) is str and HEX.fullmatch(stim["seed_nonce"])
        and sha({"domain":stim["version"],"seed":stim["seed"],"nonce":stim["seed_nonce"]})==stim["seed_commitment"]
        and stim["seed_commitment"]==core["seed_commitment"]
        and stim["seed"]==core["world_config"]["seed"]
        and core["stimulus_manifest_sha256"]==pre["stimulus_sha256"]
        and stim["ranking_eligible"] is False and stim["seed_visibility"]=="public-known-engineering"
        and core["profile"]=="endogenous-public-value-v1" and core["source_artifacts"]==pre["source_artifacts"]
        and core["actual_source_lock_sha256"]==pre["source_lock_sha256"]
        and core["nominal_baseline_ledger_sha256"]==seal["nominal_baseline_sha256"]
        and type(seal["nominal_shocked_sha256"]) is str and HEX.fullmatch(seal["nominal_shocked_sha256"])
        and sha({k:stim[k] for k in ("events","physical_command","fact_grant")})==stim["script_sha256"],
        "seed-script-or-nominal-commitment-differs")
    need(core["world_config"]["initial_participant_cash_minor"]==100_000_000,
         "unsupported-initial-cash")
    need(edition["economic_plan_sha256"]==pre["core_sha256"]
        and edition["execution_manifest_sha256"]==pre["manifest_sha256"]
        and edition["actual_source_sha256"]==pre["source_lock_sha256"]
        and edition["ranking_eligible"] is False,"fee-edition-link-differs")
    def normalized_binding(binding):
        exact(binding,{"schema_version","manifest_sha256","edition_sha256"})
        need(binding["schema_version"]==2 and binding["manifest_sha256"]==pre["manifest_sha256"]
             and binding["edition_sha256"]==pre["edition_sha256"],"fee-binding-differs")
        return omit(binding,{"edition_sha256"})
    need(t["plan_commitment"]==pre["core_sha256"]
        and t["fee_bps"]==edition["fee_bps"]==core["world_config"]["fee_bps"]==5
        and t["fee_denominator"]==edition["fee_denominator"]==10000
        and t["fee_policy"]==edition["fee_policy"]=="account-carry-fee-v1"
        and t["reserve_rule"]==edition["reserve_rule"]=="unit-share-ceil-v1"
        and t["actual_decision_budget_seconds"]==2,"fee-or-clock-scope-differs")
    # Explicitly prove the identity-only fields removed below are exact linked
    # digests, rather than discarding unknown economic fields.
    def norm_contract(c,local):
        p=c["private_core_commitment"]
        exact(p,{"version","profile","core_sha256","seed_commitment","ranking_eligible","score_eligible"})
        need(p["core_sha256"]==c["plan_commitment"]==pre["core_sha256"]
          and p["seed_commitment"]==core["seed_commitment"] and p["profile"]==core["profile"]
          and c["transport_commitment"]==pre["transport_commitment"]
          and c["ranking_eligible"] is False and c["score_eligible"] is False
          and p["ranking_eligible"] is False and p["score_eligible"] is False
          and c["actual_decision_budget_seconds"]==2 and c["market_windows"]==720 and c["decisions"]==180,
          "contract-commitment-or-clock-differs")
        normalized=omit(c,{"plan_commitment","transport_commitment"})
        normalized["private_core_commitment"]=omit(p,{"core_sha256","seed_commitment"})
        normalized["fee_execution_binding"]=normalized_binding(c["fee_execution_binding"])
        if local:
            need(c["participant_profile"]=="endogenous-local-participant-v1" and c["trusted_owner_local"] is True
                and c["qualification_only"] is False
                and c["internal_base_contract_core_sha256"]==pre["base_public_contract_core_sha256"]
                and c["internal_base_admission_commitment"]==pre["base_admission_commitment"]
                and sha(c["local_operational_policy"])==pre["local_operational_policy_sha256"],
                "local-contract-scope-differs")
            normalized=omit(normalized,{"internal_base_contract_core_sha256","internal_base_admission_commitment"})
        return normalized
    def norm_admission(a,local):
        need(a["core_sha256"]==pre["core_sha256"] and a["source_lock_sha256"]==pre["source_lock_sha256"]
            and a["manifest_sha256"]==pre["manifest_sha256"] and a["fee_edition_sha256"]==pre["edition_sha256"]
            and a["transport_commitment"]==pre["transport_commitment"]
            and a["risk_execution_sha256"]==pre["risk_execution_sha256"]
            and a["risk_policy_sha256"]==lc["risk_policy_sha256"]==bc["risk_policy_sha256"]
            and a["public_contract_core_sha256"]==pre["public_contract_core_sha256" if local else "base_public_contract_core_sha256"]
            and a["ranking_eligible"] is False and a["score_eligible"] is False
            and type(a["bound_config_fingerprint"]) is str and HEX.fullmatch(a["bound_config_fingerprint"]),
            "admission-identity-differs")
        # Bound-config fingerprint and risk execution hash include the exact fee
        # edition/core identity. Retain underlying fee manifest and risk policy,
        # all other admission semantics, and require exact linked digests.
        keys={"core_sha256","fee_edition_sha256","transport_commitment","risk_execution_sha256",
              "public_contract_core_sha256","bound_config_fingerprint"}
        if local:
            need(a["internal_base_admission_commitment"]==pre["base_admission_commitment"]
                and a["trusted_owner_local"] is True and a["qualification_only"] is False
                and a["participant_profile"]==lc["participant_profile"]
                and a["local_operational_policy_sha256"]==pre["local_operational_policy_sha256"]
                and a["terminal_completion_profile_sha256"]==sha(lc["terminal_completion_profile"])
                and a["endogenous_actor_policy_sha256"]==lc["endogenous_actor_policy_sha256"]
                and a["bound_config_fingerprint"]==ba["bound_config_fingerprint"],
                "local-admission-scope-differs")
            keys.add("internal_base_admission_commitment")
        else:need(a["qualification_only"] is True,"base-admission-scope-differs")
        return omit(a,keys)
    normalized_transport=omit(t,{"plan_commitment"})
    normalized_transport["fee_execution_binding"]=normalized_binding(t["fee_execution_binding"])
    material={"version":"marketworld-local-economic-comparison-identity-v1",
        "core":omit(core,{"seed_commitment","stimulus_manifest_sha256"}),
        "stimulus":omit(stim,{"seed_nonce","seed_commitment"}),
        "nominal_shocked_sha256":seal["nominal_shocked_sha256"],
        "fee_genesis_manifest_sha256":pre["manifest_sha256"],
        "fee_edition":omit(edition,{"economic_plan_sha256"}),
        "transport":normalized_transport,"base_contract":norm_contract(bc,False),
        "base_admission":norm_admission(ba,False),"local_contract":norm_contract(lc,True),
        "local_admission":norm_admission(la,True),
        "exact_source_sdk_verifier":{k:pre[k] for k in ("source_artifacts","source_lock_sha256",
            "sdk_sha256","base_sdk_sha256","verifier_sha256","local_operational_policy_sha256")},
        "runner_code_sha256":seal["code_sha256"]}
    public={"seed":stim["seed"],"profile":core["profile"],"initial_cash_minor":core["world_config"]["initial_participant_cash_minor"],
        "market_windows":lc["market_windows"],"decisions":lc["decisions"],"actual_decision_budget_seconds":2,
        "fee_bps":t["fee_bps"],"fee_denominator":t["fee_denominator"],"source_commit":pre["source_artifacts"]["source_commit"]}
    return sha(material),public

def verify_derived_fee_risk(pre:dict,files:dict,manifest_raw:bytes,edition_raw:bytes)->None:
    """Reconstruct the exact fee-bound config and risk link without any market I/O.
    This independently checks the two config-bound hashes we normalize away.
    """
    from marketworld.storage.fee_execution_init import PreparedFeeExecution
    from marketworld.runs.checkpoint import config_fingerprint
    from marketworld.scenarios.bound_policy_core import _risk,ENTRANT
    from marketworld.evaluation.intraday_bound_quote_risk_v2 import risk_execution_identity
    context=PreparedFeeExecution(manifest_bytes=manifest_raw,edition_bytes=edition_raw,
        expected_edition_sha256=pre["edition_sha256"],expected_economic_plan_sha256=pre["core_sha256"],
        expected_actual_source_sha256=pre["source_lock_sha256"])
    risk=_risk()
    fingerprint=config_fingerprint(context.config)
    ba,la=files["admission-envelope.json"],files["local-admission-envelope.json"]
    need(fingerprint==ba["bound_config_fingerprint"]==la["bound_config_fingerprint"]
        and risk.commitment==ba["risk_policy_sha256"]==la["risk_policy_sha256"]
        and sha(risk_execution_identity(context,ENTRANT,risk))==pre["risk_execution_sha256"],
        "reconstructed-bound-config-risk-identity-differs")

def comparison_row(item_id:str,result:dict,initial_cash:int,wire:str,policy_hash:str)->dict:
    need(result["actual_market_windows"]==720 and result["actual_decisions"]==180
        and result["independently_verified_own_cuts"]==181 and result["verified_risk_paid_cuts"]==721
        and result["actual_terminal_ack"] is True and result["independent_actual_projection_verified"] is True
        and result["external_endogenous_actor_intent_replay_verified"] is True
        and all(result[k] is False for k in ("ranking_eligible","score_eligible","full_hour_completed")),
        "not-complete-independent-actual-proof")
    f=result["actual_financial_outcomes"];x=result["actual_execution_summary"];a=result["actual_action_counts"]
    r=result["risk_support_diagnostics"];m=r["market_grid"];d=r["decision_grid"]
    paid=result["verified_own_receipts"];positive=result["positive_paid_receipts"]
    need(type(paid) is int and type(positive) is int and 0<=positive<=paid
        and result["active_receipts"]+result["passive_receipts"]==paid
        and f["actual_paid_fee_minor"]==x["actual_own_paid_fee_minor"]==result["actual_independent_paid_aggregate"]["entrant_paid_fee_minor"]
        and f["actual_settled_cash_minor"]==x["actual_cash_minor"]
        and f["fully_flat"]==(f["holdings_flat"] and f["orders_flat"])
        and type(f["fully_flat"]) is bool,"actual-settlement-or-receipts-differ")
    pnl=f["actual_cash_only_pnl_minor"]
    need((f["fully_flat"] and type(pnl) is int and pnl==f["actual_settled_cash_minor"]-initial_cash)
         or (not f["fully_flat"] and pnl is None),"cash-only-pnl-flat-semantics")
    def grid(g):
        held=g["held_points"];quotes=g["held_quote_supported_points"];exits=g["held_fully_immediately_executable_points"]
        need(all(type(v) is int for v in (held,quotes,exits)) and 0<=quotes<=held and 0<=exits<=held,
             "held-risk-coverage-differs")
        return {"grid_points":g["grid_points"],"held_points":held,"cash_only_points":g["cash_only_points"],
            "held_quote_supported_points":quotes,"held_fully_immediately_executable_points":exits,
            "held_quote_coverage":quotes/held if held else None,"held_full_exit_coverage":exits/held if held else None}
    market=result["market_wide_diagnostics"]["pooled_counts_and_paid_totals"]
    return {"id":item_id,"wire_group_id":wire,"policy_manifest_sha256":policy_hash,
        "actual_720_180_181_721_ack":[720,180,181,721,True],"ranking_eligible":False,"score_eligible":False,
        "selector_verified":False,"initial_cash_minor":initial_cash,"actual_settled_cash_minor":f["actual_settled_cash_minor"],
        "fully_flat":f["fully_flat"],"holdings_flat":f["holdings_flat"],"orders_flat":f["orders_flat"],
        "actual_cash_only_pnl_minor":pnl,"actual_cash_only_return_percent":pnl*100/initial_cash if pnl is not None else None,
        "actual_last_trade_mark_equity_minor":f["actual_last_trade_mark_equity_minor"],
        "hypothetical_exit_equity_minor":f["hypothetical_exit_equity_minor"],
        "terminal_quote_supported":f["terminal_quote_supported"],
        "terminal_fully_immediately_executable":f["terminal_fully_immediately_executable"],
        "actual_paid_fee_minor":f["actual_paid_fee_minor"],"actual_paid_turnover_minor":f["actual_paid_turnover_minor"],
        "actual_actions":a["entrant_actions"],"actual_accepted_actions":a["entrant_accepted"],
        "actual_rejected_actions":a["entrant_rejected"],"actual_entrant_party_fills":a["entrant_party_fills"],
        "verified_own_receipts":paid,"positive_paid_receipts":positive,"active_receipts":result["active_receipts"],
        "passive_receipts":result["passive_receipts"],"market_grid":grid(m),"decision_grid":grid(d),
        "complete_grid_quote_mark_mdd":r["complete_grid_quote_mark_mdd"],
        "complete_grid_hypothetical_exit_mdd_not_realized":r["complete_grid_hypothetical_full_exit_mdd_not_realized"],
        "all_market_trades":market["actual_trade_count"],"all_market_shares":market["actual_volume_shares"],
        "paid_symbol_window_cells":market["traded_symbol_window_cells"],
        "two_sided_symbol_window_points":market["two_sided_points"],
        "public_symbol_window_points":market["public_symbol_window_points"],
        "sealed_db_bytes":result["resources"]["independently_verified_sealed_database_bytes"],
        "host_recorded_elapsed_wall_seconds":result["resources"]["host_recorded_elapsed_wall_seconds"]}

def assemble(entries:list[dict],technical:list[dict])->dict:
    groups={}
    for entry in entries:
        group=groups.setdefault(entry["group_id"],{"group_id":entry["group_id"],"semantic_group_verified":entry["semantic_group_verified"],
            "economic_scope":entry["economic_scope"],"rows":[]})
        need(group["semantic_group_verified"]==entry["semantic_group_verified"] and group["economic_scope"]==entry["economic_scope"],
             "comparison-group-collision")
        group["rows"].append(entry["row"])
    output=[]
    for key,g in sorted(groups.items()):
        g["rows"].sort(key=lambda row:row["id"])
        wire={}
        for row in g["rows"]:wire.setdefault(row["wire_group_id"],[]).append(row["id"])
        g["wire_groups"]=[{"wire_group_id":k,"session_ids":v} for k,v in sorted(wire.items())]
        g["distinct_wire_identities"]=len(wire)
        g["commitment_salts_may_differ"]=len(wire)>1
        # Descriptive display order only, no ordinal score/rank. Do not sort
        # nonflat cases; never compare across groups or unverified singletons.
        flat=[r for r in g["rows"] if r["fully_flat"] and r["actual_cash_only_pnl_minor"] is not None]
        g["cash_return_desc_session_ids"]=[r["id"] for r in sorted(flat,key=lambda r:(-r["actual_cash_only_pnl_minor"],r["id"]))] if g["semantic_group_verified"] else []
        g["nonflat_not_sorted_session_ids"]=[r["id"] for r in g["rows"] if not r["fully_flat"]]
        g["ranking_eligible"]=False
        output.append(g)
    return {"version":VERSION,"scope":"owner-local-descriptive-independent-actual-results-only",
        "ranking_eligible":False,"score_eligible":False,"selector_verified":False,
        "groups":output,"technical_or_unverified_sessions":sorted(technical,key=lambda r:r["id"]),
        "notes":["separate single-entrant worlds; not a formal matched competition or model-skill claim",
            "semantic groups bind committed economics, seed, source, fee and contract; different wire commitment salts can be observable",
            "cash-only return is sortable only when flat; last-trade mark and hypothetical exit are not realized P/L",
            "cash-only risk coverage denominator is N/A; incomplete full-grid MDD stays null; no imputation or cross-group rank"]}

def load_runner(package:Path):
    need(sys.platform=="win32" and sys.version_info[:3]==(3,12,10) and sys.flags.isolated
         and sys.dont_write_bytecode and sys.flags.optimize==0,"exact-windows-runtime-required")
    need(local_disk(package) and package.is_dir() and Path(sys.executable).absolute()==package/"endogenous-runtime/python.exe",
         "exact-local-package-runtime-required")
    path=package/"endogenous/operator_local_product.py"
    for p in (path,*path.parents):
        st=p.lstat();need(not p.is_symlink() and not getattr(st,"st_file_attributes",0)&0x400,"package-reparse-refused")
    raw=path.read_bytes();need(digest(raw)==RUNNER_SHA,"delivered-runner-differs")
    mod=types.ModuleType("_mw_exact_comparison_runner");mod.__file__=str(path);sys.modules[mod.__name__]=mod
    exec(compile(raw,str(path),"exec"),mod.__dict__)
    h=mod.launch_helpers();expected,artifacts=mod.checked_package(h)
    h.check(path.parent/"owner_agent_gateway.py",GATEWAY_SHA)
    return mod,h,expected,artifacts

class Reader:
    def __init__(self,package):
        self.runner,self.h,self.expected,self.artifacts=load_runner(package)
        self.acl=self.runner.acl_helper(self.h)
    def protected(self,path,sid,expected=None,maximum=16<<20):
        self.acl.no_reparse(path)
        need(path.is_file() and self.acl.inherited_file_acl_ok(self.acl.read_acl(path,sid,file=True),sid),"protected-file-acl")
        before=path.lstat();need(0<before.st_size<=maximum,"protected-file-size")
        raw=path.read_bytes();after=path.lstat()
        need((before.st_size,before.st_ino,before.st_mtime_ns)==(after.st_size,after.st_ino,after.st_mtime_ns)
             and len(raw)==before.st_size,"protected-file-changed")
        if expected is not None:need(digest(raw)==expected,"protected-file-digest")
        return raw
    def read(self,item:dict)->dict:
        h=self.h;root=Path(item["session_path"])
        need(local_disk(root),"local-owner-session-required")
        sid=self.runner.check_root(self.acl,root)
        ph=item["precommit_sha256"];ah=item["activation_sha256"]
        pre=h.parse(self.protected(root/"private-precommit.json",sid,ph))
        seal=h.parse(self.protected(root/"private-activation-seal.json",sid,ah))
        exact(pre,set(self.runner.FILE_KEYS.values())|{"version","source_artifacts","risk_execution_sha256","sdk_sha256",
            "base_sdk_sha256","verifier_sha256","local_operational_policy_sha256"})
        exact(seal,{"version","precommit_sha256","code_sha256","proof_scope","selector_verified",
            "nominal_baseline_sha256","nominal_shocked_sha256","no_exchange_no_database","no_blind_rank"})
        need(pre["version"]==h.PRECOMMIT_VERSION and pre["source_artifacts"]==asdict(self.expected)
             and pre["sdk_sha256"]==self.runner.SDK_SHA and pre["base_sdk_sha256"]==self.runner.BASE_SDK_SHA
             and pre["verifier_sha256"]==self.runner.VERIFIER_SHA
             and pre["local_operational_policy_sha256"]==h.LOCAL_FORMAL_GROUP_POLICY_SHA256
             and seal["version"]==self.runner.SEAL_VERSION and seal["precommit_sha256"]==ph
             and seal["code_sha256"]==self.runner.code_identity(h) and seal["selector_verified"] is False
             and seal["proof_scope"]=="explicit-owner-local-unranked"
             and seal["no_exchange_no_database"] is True and seal["no_blind_rank"] is True,
             "exact-delivered-precommit-or-seal-differs")
        # No raw private data in output. Only commitments and selected safe
        # verified fields. Missing/partial/stopped attempts are not scored.
        state,status=h._protected_record(root/"safe-local-product-status.json",self.acl,sid,lambda r:r)
        if state=="missing":return {"technical":{"id":item["id"],"status":"incomplete-or-not-started"}}
        need(state=="validated-shape" and status["version"]==self.runner.STATUS_VERSION
             and status["precommit_sha256"]==ph and status["activation_sha256"]==ah
             and status["scope"]=="owner-local-trusted-process-not-hostile-sandbox"
             and status["ranking_eligible"] is False and status["score_eligible"] is False
             and status["selector_verified"] is False and status["blind_seed"] is False
             and status["independent_policy_selection"]=="not-verified-arbitrary-owner-agent",
             "safe-status-identity")
        if status["status"]!="owner-session-independently-replayed-unranked":
            category={"owner-session-stopped-retained":"stopped-retained","owner-session-failed-retained":"failed-retained",
                "owner-session-running":"incomplete","owner-session-independent-replay-running":"independent-replay-incomplete"}
            need(status["status"] in category,"unknown-owner-status")
            return {"technical":{"id":item["id"],"status":category[status["status"]]}}
        args=types.SimpleNamespace(session=root,precommit_sha256=ph,activation_sha256=ah)
        attempt=h.parse(self.protected(root/"private-attempt.json",sid,maximum=4096))
        need(attempt=={"precommit_sha256":ph,"activation_sha256":ah,"ranking_eligible":False}
             and self.runner.gate_decision(args,h,root,self.acl,sid)=="complete"
             and status["credential_cleanup_verified"] is True and status["owner_stop_requested"] is False
             and status["actual_terminal_ack"] is True and status["independent_actual_settlement_verified"] is True
             and not any((root/n).exists() for n in ("private-session.json","private-session.json.tmp"))
             and all(status[k]["actual_process_exit_code"]==0 and status[k]["failure"] is None
                     for k in ("actual_host_process","actual_verifier_process")),
             "owner-terminal-gate-or-cleanup-differs")
        iv_raw=self.protected(root/"private-local-external-inventory.json",sid,maximum=1<<20);iv=h.parse(iv_raw)
        need(iv["version"]==h.INVENTORY_VERSION and iv["precommit_sha256"]==ph
            and iv["actual_host_exit_code"]==iv["actual_participant_exit_code"]==0,
            "independent-inventory-identity")
        result_raw=self.protected(root/"safe-independent-local-result.json",sid,status["independent_result_sha256"],1<<20)
        result=h.verify_safe_result(result_raw,pre,ph,iv,digest(iv_raw))
        # Read only hashes, never parse protected raw market/Agent traces.
        operator=root/"operator";self.acl.no_reparse(operator)
        need(self.acl.directory_acl_ok(self.acl.read_acl(operator,sid),sid)
             and h.inventory(operator)==iv["files"]
             and h.file_sha(operator/"full.sqlite3")==result["sealed_database_sha256"],
             "retained-operator-inventory-changed")
        for path,expected in ((root/"participant/private-sdk-trace.jsonl",iv["client_trace_sha256"]),
                              (root/"private-callback-binding.json",iv["callback_binding_sha256"])):
            self.acl.no_reparse(path)
            need(self.acl.inherited_file_acl_ok(self.acl.read_acl(path,sid,file=True),sid)
                 and h.file_sha(path)==expected,"retained-trace-or-callback-changed")
        parsed={};retained={}
        for name,key in self.runner.FILE_KEYS.items():
            raw=self.protected(root/name,sid,pre[key])
            if name in ("source-lock.json","fee-manifest.json","fee-edition.json"):retained[name]=raw
            if name in ("private-core.json","stimulus.json","fee-edition.json","transport-identity.json",
                    "public-contract-core.json","admission-envelope.json","local-public-contract-core.json","local-admission-envelope.json"):
                parsed[name]=h.parse(raw,lf=name=="stimulus.json")
        wire=wire_id(pre,seal)
        initial=parsed["private-core.json"]["world_config"]["initial_participant_cash_minor"]
        # Singleton on uncertain semantic normalization; still show only the
        # independently verified result, not an invented comparison.
        try:
            from marketworld.scenarios.runtime_source_lock_v1 import verify_runtime_source_lock_v1
            verified=verify_runtime_source_lock_v1(retained["source-lock.json"],pre["source_lock_sha256"],
                artifacts=self.artifacts,expected_artifacts=self.expected)
            need(verified.runtime_wheels_checked==20,"comparison-runtime-source-lock-differs")
            verify_derived_fee_risk(pre,parsed,retained["fee-manifest.json"],retained["fee-edition.json"])
            group,public=economic_identity(pre,seal,parsed);semantic=True
        except (Reject,KeyError,TypeError,ValueError,RuntimeError,OSError):
            group=sha({"unverified_semantic_singleton":wire,"id":item["id"],"precommit":ph,"activation":ah})
            public={"comparison_scope":"unverified-semantic-singleton","initial_cash_minor":initial}
            semantic=False
        return {"entry":{"group_id":group,"semantic_group_verified":semantic,"economic_scope":public,
            "row":comparison_row(item["id"],result,initial,wire,pre["policy_sha256"])}}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--package-root",type=Path,required=True)
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    try:
        reader=Reader(a.package_root)
        need(local_disk(a.input) and local_disk(a.output) and a.input.is_file() and
             a.output.parent.is_dir() and not a.output.exists(),"local-input-new-output-required")
        reader.acl.no_reparse(a.input);reader.acl.no_reparse(a.output)
        need(a.input.stat().st_size<=256*1024,"comparison-input-size")
        items=input_manifest(a.input.read_bytes())
        entries=[];technical=[]
        for item in items:
            try:
                record=reader.read(item)
                if "entry" in record:entries.append(record["entry"])
                else:technical.append(record["technical"])
            except Exception:
                # No arbitrary exception text, path, manifest, private row or bearer.
                technical.append({"id":item["id"],"status":"invalid-or-unavailable-independent-evidence"})
        out=assemble(entries,technical)
        raw=canonical(out)+b"\n"
        reader.h.write(a.output,raw)
        print(json.dumps({"status":"comparison-exported-unranked","groups":len(out["groups"]),
            "verified_sessions":len(entries),"technical_or_unverified_sessions":len(technical),"sha256":digest(raw),
            "ranking_eligible":False}),flush=True)
        return 0
    except Exception as exc:
        print("comparison export failed:",type(exc).__name__,file=sys.stderr,flush=True)
        return 1

if __name__=="__main__":raise SystemExit(main())
