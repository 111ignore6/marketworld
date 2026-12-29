"""Independent external trusted-local endogenous participant replay, prospective source.
No launch/seed selection/market; exact externally committed local and base wire
identities, raw installed source, sealed actual ledger and private SDK trace.
Only deidentified aggregate leaves the operator environment.
"""
from __future__ import annotations
import argparse
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
import json,stat,sys

from verify_bound_external_v3 import (
    Reject,check,canonical,sha,digest,equal,subset,fieldset,hexhash,parse,file_bytes,file_sha,record,rows,
    unwrap,terminal_digest,read_trace,verify_ready,public_receipt,verify_fee_group,verify_window_pages,
    verify_terminal_pages,verify_orders,verify_risk_row,verify_terminal_financial,
    safe_risk_diagnostics,safe_resource_and_paid_diagnostics,PublicMarketDiagnostics,N,PROTOCOL,ARTIFACT_KEYS,
)
from endogenous_participant_actor_replay_v1 import verify_participant_actor_timeline

VERSION="marketworld-endogenous-local-independent-external-v1"
INPUT_VERSION="marketworld-endogenous-local-external-precommit-v1"
INVENTORY_VERSION="marketworld-endogenous-local-external-inventory-v1"
PROFILE="endogenous-local-participant-v1"
BASE_CORE="marketworld-bound-admission-public-contract-core-v1"
BASE_ADMISSION="marketworld-bound-admission-envelope-v1"
LOCAL_CORE="marketworld-endogenous-local-participant-public-contract-core-v1"
LOCAL_ADMISSION="marketworld-endogenous-local-participant-admission-envelope-v1"
LOCAL_FORMAL_GROUP_POLICY={
    "version":"marketworld-local-formal-durable-group-v1",
    "history_group_traders":16,"formal_group_traders":128,
    "scope":"local-formal-durable-transaction-grouping-only"}
LOCAL_FORMAL_GROUP_POLICY_SHA256="d6621fa5ae3275bafd8a5cba1c7899e451c90c8f8151e13a0f96ca9e8bb50ad3"
LOCAL_HOST_RESULT="marketworld-endogenous-local-participant-result-v1"
LOCAL_HOST_STATUS="completed-endogenous-local-participant-unranked"
BUNDLE=("verify_endogenous_local_external_v1.py","endogenous_participant_actor_replay_v1.py",
        "endogenous_actor_replay_v1.py","verify_bound_external_v3.py")
FILES={
 "private-policy-core.json":"core_sha256","private-source-lock.json":"source_lock_sha256",
 "private-stimulus.json":"stimulus_sha256","private-market-manifest.json":"manifest_sha256",
 "private-fee-edition.json":"edition_sha256","private-transport-identity.json":"transport_commitment",
 "private-public-contract-core.json":"base_public_contract_core_sha256",
 "private-admission-envelope.json":"base_admission_commitment",
 "private-endogenous-local-contract-core.json":"public_contract_core_sha256",
 "private-endogenous-local-admission-envelope.json":"admission_commitment",
}
COMMIT_KEYS=set(FILES.values())|{"risk_execution_sha256","sdk_sha256","base_sdk_sha256","policy_sha256","verifier_sha256"}
HOST_FILES=set(FILES)|{
 "full.sqlite3","private-nominal-baseline-ledger.jsonl","private-nominal-physical-ledger.jsonl",
 "private-nominal-physical-receipt.json","private-bound-history-report.json","history-bars.json",
 "public-market-tape.jsonl","private-frozen-public-frames.jsonl","private-actual-decision-applications.jsonl",
 "private-actual-own-fee-pages.jsonl","private-actual-readiness-evidence.json","private-bound-risk-evidence.json",
 "private-actual-transport-evidence.json","private-actual-fill-coverage-evidence.json",
 "private-bound-projection-audit.json","private-actual-live-paid-audit.json","private-actual-wrapped-terminal.json",
 "private-endogenous-actor-audit.json","private-replayed-before-terminal-ack.json","private-terminal-receipt-evidence.json",
 "private-full-local-participant-evidence.json","public-result.json","private-local-background-windows.jsonl",
 "private-local-role-sizing-audit.json","private-local-protected-inventory.json",
}

LOCAL_ACTOR_FILES = (
    "private-local-background-windows.jsonl",
    "private-local-role-sizing-audit.json",
    "private-endogenous-actor-audit.json",
)
PROTECTED_FILES = (
    "private-policy-core.json", "private-source-lock.json", "private-stimulus.json",
    "private-market-manifest.json", "private-fee-edition.json", "private-transport-identity.json",
    "private-public-contract-core.json", "private-admission-envelope.json",
    "private-endogenous-local-contract-core.json", "private-endogenous-local-admission-envelope.json",
    "private-nominal-baseline-ledger.jsonl", "private-nominal-physical-ledger.jsonl",
    "private-nominal-physical-receipt.json", "history-bars.json", "private-bound-history-report.json",
    "public-market-tape.jsonl", "private-frozen-public-frames.jsonl",
    "private-actual-decision-applications.jsonl", "private-actual-own-fee-pages.jsonl",
    "private-actual-readiness-evidence.json", "private-bound-risk-evidence.json",
    "private-actual-transport-evidence.json", "private-actual-fill-coverage-evidence.json",
    "private-bound-projection-audit.json", "private-actual-live-paid-audit.json",
    "private-actual-wrapped-terminal.json", "private-replayed-before-terminal-ack.json",
    "private-terminal-receipt-evidence.json", "private-full-local-participant-evidence.json",
    "full.sqlite3", *LOCAL_ACTOR_FILES,
)
LOCAL_RETENTION_SCOPE = "owner-protected-local-files-owner-managed; hosted-ephemeral-until-runner-cleanup;no-raw-public-upload-or-durable-hosted-retention-claim"

def check_local_inventory(root,retained,evidence,previous,public):
    name="private-local-protected-inventory.json"
    item=retained["files"][name]
    raw,actual=raw_canonical(root/name,item["sha256"],lf=True)
    check(len(raw)==item["bytes"] and set(PROTECTED_FILES)==HOST_FILES-{name,"public-result.json"}
          and len(set(PROTECTED_FILES))==len(PROTECTED_FILES),"local-protected-inventory-fixed-source-coverage")
    expected_files=[{"name":n,**retained["files"][n]} for n in PROTECTED_FILES]
    equal(actual,{"version":"marketworld-endogenous-local-protected-inventory-v1","scope":LOCAL_RETENTION_SCOPE,
                  "actual_market_windows":720,"actual_terminal_ack":True,"files":expected_files,
                  "excluded_generated":[name,"public-result.json"],"raw_public_upload":False},
          "actual-local-protected-inventory-vs-external-inventory")
    expected_summary={"inventory_sha256":item["sha256"],"inventory_bytes":item["bytes"],
                      "protected_file_count":len(PROTECTED_FILES),"retention_scope":LOCAL_RETENTION_SCOPE,
                      "raw_public_upload":False}
    expected_audit=[{"name":n,**retained["files"][n]} for n in LOCAL_ACTOR_FILES]
    subset(public,{"local_protected_inventory":expected_summary,"local_actor_audit_artifacts":expected_audit},
           "public-protected-inventory-and-actor-audit-link")
    for evid in (previous,evidence):
        subset(evid,{"local_actor_audit_artifacts":expected_audit,"local_actor_audit_market_windows":720,
                     "local_raw_artifact_retention_scope":LOCAL_RETENTION_SCOPE},
               "private-protected-actor-audit-link")
    role=root/"private-local-role-sizing-audit.json"
    raw_canonical(role,retained["files"][role.name]["sha256"])

def guard(path,directory=False):
    for p in (path,*path.parents):
        st=p.lstat();check(not stat.S_ISLNK(st.st_mode) and not getattr(st,"st_file_attributes",0)&0x400,"symlink-or-reparse")
    check(path.is_dir() if directory else path.is_file(),"actual-file-shape")

def exterior(args,root):
    for attr in ("client_trace","sdk_file","base_sdk_file","policy_file","callback_binding","precommit","inventory",
                 "source_zip","host_wheel","wheelhouse","runtime_hash_lock"):
        p=getattr(args,attr).absolute();guard(p,directory=attr=="wheelhouse")
        check(not p.resolve(strict=True).is_relative_to(root),"external-input-in-operator-root")
    out=args.output.absolute();guard(out.parent,directory=True)
    path=out.parent.resolve(strict=True)/out.name
    check(not path.is_relative_to(root),"output-inside-retained-root")
    try:out.lstat()
    except FileNotFoundError:pass
    else:raise Reject("output-must-be-new")
    return path

def raw_canonical(path,expected,*,lf=False):
    raw=file_bytes(path);x=parse(raw)
    check(hexhash(expected) and sha(raw)==expected and raw==canonical(x)+(b"\n" if lf else b""),"actual-exact-raw-commitment")
    return raw,x

def bundle_sha():
    root=Path(__file__).resolve(strict=True).parent
    for n in BUNDLE:guard(root/n)
    return digest({n:file_sha(root/n) for n in BUNDLE})

def precommit(args):
    _,p=raw_canonical(args.precommit,args.precommit_sha256)
    operational={"local_operational_policy_sha256"} if "local_operational_policy_sha256" in p else set()
    fieldset(p,COMMIT_KEYS|{"version","source_artifacts"}|operational,"external-local-precommit-fields")
    if operational:check(p["local_operational_policy_sha256"]==LOCAL_FORMAL_GROUP_POLICY_SHA256,"external-local-operational-policy")
    check(p["version"]==INPUT_VERSION and all(hexhash(p[k]) for k in COMMIT_KEYS),"external-local-input-identity")
    fieldset(p["source_artifacts"],ARTIFACT_KEYS,"source-artifact-fields")
    check(all(hexhash(v,40 if k in ("source_commit","source_tree") else 64) for k,v in p["source_artifacts"].items()),
          "source-artifact-digests")
    check(bundle_sha()==p["verifier_sha256"] and file_sha(args.sdk_file)==p["sdk_sha256"]
          and file_sha(args.base_sdk_file)==p["base_sdk_sha256"] and file_sha(args.policy_file)==p["policy_sha256"],
          "external-source-policy-sdk-digests")
    for arg,key in ((args.source_zip,"source_zip_sha256"),(args.host_wheel,"host_wheel_sha256"),
                    (args.runtime_hash_lock,"runtime_hash_lock_sha256")):
        check(file_sha(arg)==p["source_artifacts"][key],"external-runtime-artifact-digest")
    frozen={}
    for path,key in FILES.items():
        raw,_=raw_canonical(args.operator_root/path,p[key],lf=key=="stimulus_sha256")
        frozen[key]=raw
    return p,frozen

def verify_local_operational_group(p,co,a):
    """Independently bind optional durable grouping to exact precommit and wire records."""
    if "local_operational_policy_sha256" not in p:
        check("local_operational_policy" not in co and "local_operational_policy_sha256" not in a,
              "uncommitted-local-operational-policy")
        return {}
    fieldset(co["local_operational_policy"],set(LOCAL_FORMAL_GROUP_POLICY),"local-operational-policy-fields")
    equal(co["local_operational_policy"],LOCAL_FORMAL_GROUP_POLICY,"local-operational-policy-content")
    wanted=LOCAL_FORMAL_GROUP_POLICY_SHA256
    check(digest(co["local_operational_policy"])==wanted==p["local_operational_policy_sha256"]
          and a.get("local_operational_policy_sha256")==wanted,"local-operational-policy-digest")
    return {"local_operational_policy_sha256":wanted,"actual_history_group_traders":16,
            "actual_formal_group_traders":128}


def verify_reported_operational_group(record,expected):
    if expected:
        subset(record,expected,"actual-local-operational-group")
    else:
        check(not any(k in record for k in ("local_operational_policy_sha256","actual_history_group_traders",
                                            "actual_formal_group_traders")),"unexpected-local-operational-group")


def inventory(args,p):
    _,r=raw_canonical(args.inventory,args.inventory_sha256)
    fieldset(r,{"version","precommit_sha256","actual_host_exit_code","actual_participant_exit_code","client_trace_sha256",
                "callback_binding_sha256","files"},"actual-retained-local-inventory-fields")
    check(r["version"]==INVENTORY_VERSION and r["precommit_sha256"]==args.precommit_sha256
          and type(r["actual_host_exit_code"]) is int and type(r["actual_participant_exit_code"]) is int
          and r["actual_host_exit_code"]==r["actual_participant_exit_code"]==0
          and hexhash(r["client_trace_sha256"]) and r["client_trace_sha256"]==file_sha(args.client_trace)
          and hexhash(r["callback_binding_sha256"]) and r["callback_binding_sha256"]==file_sha(args.callback_binding),
          "actual-external-process-trace-callback-identity")
    root=args.operator_root
    actual=set()
    for q in root.iterdir():
        guard(q);actual.add(q.name)
    check(actual==HOST_FILES==set(r["files"]),"retained-operator-exact-file-coverage")
    for name,v in r["files"].items():
        fieldset(v,{"bytes","sha256"},"retained-file-record")
        q=root/name
        check(type(v["bytes"]) is int and 0<v["bytes"]==q.stat().st_size and hexhash(v["sha256"]) and file_sha(q)==v["sha256"],
              "actual-retained-operator-file-digest")
    _,cb=raw_canonical(args.callback_binding,r["callback_binding_sha256"])
    fieldset(cb,{"version","precommit_sha256","url","plan_commitment","transport_commitment","admission_commitment",
                 "public_contract_core_sha256","participant_profile","qualification_only","ranking_eligible",
                 "owner_dacl_verified","actual_session_file_owner_system_inherited","bearer_present","bearer_sha256"},
                 "actual-callback-binding-fields")
    subset(cb,{"version":"marketworld-endogenous-local-callback-binding-v1","precommit_sha256":args.precommit_sha256,
               "plan_commitment":p["core_sha256"],"transport_commitment":p["transport_commitment"],
               "admission_commitment":p["admission_commitment"],"public_contract_core_sha256":p["public_contract_core_sha256"],
               "participant_profile":PROFILE,"qualification_only":False,"ranking_eligible":False,
               "owner_dacl_verified":True,"actual_session_file_owner_system_inherited":True,"bearer_present":True},
                "actual-callback-external-identity")
    url=urlsplit(cb["url"])
    check(url.scheme=="http" and url.hostname=="127.0.0.1" and type(url.port) is int and 1<=url.port<=65535
          and url.netloc==f"127.0.0.1:{url.port}" and not any((url.path,url.query,url.fragment,url.username,url.password))
          and hexhash(cb["bearer_sha256"]),"actual-protected-bound-loopback-binding")
    return r

class IndependentOwnArithmetic:
    """Absolute own cash/position/fee carry replay from independently verified
    paid receipt legs, reconciled at each of 181 actual own cuts."""
    def __init__(self,initial):
        self.cash=initial;self.positions={};self.carry=0;self.fees=0;self.turnover=0
        self.receipts=0;self.positive=0;self.active=0;self.passive=0;self.active_shares=0;self.passive_shares=0
        self.previous=(0,0);self.last_tick=120;self.ids=set();self.cuts=0

    def apply(self,receipts,cut,entrant):
        for r in receipts:
            coord=(r["sequence"],r["trade_index"]);qty=r["quantity"];price=r["price_ticks"];t=r["executed_at"]
            check(all(type(v) is int for v in (*coord,qty,price,t)) and self.previous<coord and coord[0]<=cut.sequence
                  and coord[0]>0 and coord[1]>=0 and 121<=t<=min(840,cut.tick) and self.last_tick<=t
                  and 0<qty<=2**31-1 and 0<price<=2**31-1 and type(r["passive"]) is bool and r["side"] in ("buy","sell")
                  and type(r["trade_id"]) is str and bool(r["trade_id"]) and r["trade_id"] not in self.ids
                  and type(r["order_id"]) is str and r["order_id"].startswith("entrant:")
                  and type(r["instrument_id"]) is str and bool(r["instrument_id"]),"actual-per-cut-own-receipt-domain")
            self.ids.add(r["trade_id"]);self.previous=coord;self.last_tick=t
            notional=price*qty;fee,after=divmod(self.carry+notional*5,10000)
            subset(r,{"notional_minor":notional,"paid_fee_minor":fee,"remainder_before":self.carry,"remainder_after":after},
                   "independent-own-fee-integer-continuity")
            symbol=r["instrument_id"];signed=qty if r["side"]=="buy" else -qty
            self.positions[symbol]=self.positions.get(symbol,0)+signed
            self.cash+=(-notional if signed>0 else notional)-fee
            check(self.cash>=0 and self.positions[symbol]>=0,"independent-own-cash-inventory-underflow")
            self.carry=after;self.fees+=fee;self.turnover+=notional;self.receipts+=1;self.positive+=int(fee>0)
            self.passive+=int(r["passive"]);self.active+=int(not r["passive"])
            self.passive_shares+=qty if r["passive"] else 0;self.active_shares+=qty if not r["passive"] else 0
        own=next(a for a in cut.accounts if a.account_id==entrant)
        check(self.cash==own.cash_minor and self.carry==own.fee_remainder and self.fees==own.cumulative_paid_fee_minor
              and self.turnover==own.cumulative_turnover_minor and {s:q for s,q in self.positions.items() if q}==dict(own.positions),
              "independent-own-receipts-vs-durable-per-cut")
        self.cuts+=1

    def outcome(self,paid,account,orders,state,p,fee):
        check(self.cuts==181 and self.receipts==paid["verified_own_receipts"] and self.positive==paid["positive_paid_receipts"]
              and self.active==paid["active_own_receipts"] and self.passive==paid["passive_own_receipts"]
              and self.fees==paid["actual_entrant_paid_fee_minor"] and self.carry==paid["actual_entrant_remainder"]
              and self.cash==account["cash_minor"]==state["own_cash_minor"] and self.fees==state["own_cumulative_paid_fee_minor"]
              and self.carry==state["own_fee_remainder"],"independent-terminal-own-arithmetic-coverage")
        positions={s:q for s,q in self.positions.items() if q}
        if self.receipts==0:
            check(self.turnover==self.fees==self.carry==0 and self.cash==100000000 and not positions,"contradictory-no-own-fills")
            category="no-own-fills"
        elif self.fees==0:
            check(self.turnover>0 and self.positive==0 and 0<self.carry<10000,"contradictory-zero-paid-own-fills")
            category="own-fills-zero-paid-fee"
        else:
            check(self.positive>0 and self.turnover>0 and 0<=self.carry<10000,"contradictory-positive-paid-own-fills")
            category="own-fills-positive-fee"
        return {"version":"marketworld-bound-local-preview-actual-outcome-v1",
                "terminal_completion_profile":"trusted-owner-bound-preview-completion-v1","category":category,
                "plan_commitment":p["core_sha256"],"transport_commitment":p["transport_commitment"],
                "fee_execution_binding_sha256":digest(fee.config.fee_execution_binding.record()),
                "actual_own_receipt_count":self.receipts,"actual_own_turnover_minor":self.turnover,
                "actual_positive_paid_receipts":self.positive,"actual_own_paid_fee_minor":self.fees,
                "actual_own_fee_remainder":self.carry,"actual_cash_minor":self.cash,
                "actual_positions":positions,"actual_open_order_count":len(orders),
                "independent_own_receipts_sha256":paid["own_receipts_sha256"],
                "independent_terminal_fee_state_sha256":paid["independent_terminal_fee_state_sha256"],
                "actual_terminal_records_sha256":digest({"version":"canonical-account-orders-fee-cut-v1","account":account,"own_orders":orders,"terminal_fee_state":state}),
                "ranking_eligible":False,"score_eligible":False}

def verify_exact_orders(wire,reducer,entrant,tick,revision,own):
    verify_orders(wire,reducer,entrant,tick,revision,own.reserved_cash_minor)
    sells={}
    for order in wire:
        durable=reducer.orders["entrant:"+order["order_id"]]
        need=durable.remaining*(durable.price+(durable.price*5+9999)//10000) if durable.side=="buy" else 0
        check(type(order["reserved_cash_minor"]) is int and order["reserved_cash_minor"]==need,
              "individual-durable-own-order-reserve-amount")
        if durable.side=="sell":sells[durable.symbol]=sells.get(durable.symbol,0)+durable.remaining
    equal(sells,dict((s,q) for s,q in own.reserved_positions if q),"all-durable-sell-order-reserves")

def typed_public(row):
    from marketworld.scenarios.economic_world import PublicWindow,Disclosure,PublicNews
    fieldset(row,{"day","window","macro_demand_bps","disclosures","news","reference_ticks","index_levels"},"verified-public-row")
    value=PublicWindow(row["day"],row["window"],row["macro_demand_bps"],
        tuple(Disclosure(**x) for x in row["disclosures"]),tuple(PublicNews(**x) for x in row["news"]),
        tuple(tuple(x) for x in row["reference_ticks"]),tuple(tuple(x) for x in row["index_levels"]))
    equal(asdict(value),row,"verified-public-row-typed-roundtrip")
    return value

def actual_verify(args):
    root=args.operator_root.absolute();guard(root,directory=True);root=root.resolve(strict=True)
    args.operator_root=root;exterior(args,root)
    p,frozen=precommit(args)
    retained=inventory(args,p)
    from marketworld.scenarios.runtime_source_lock_v1 import (
        ExpectedRuntimeArtifactsV1,RuntimeArtifactsV1,verify_runtime_source_lock_v1)
    from marketworld.storage.fee_execution_init import PreparedFeeExecution
    from marketworld.evaluation.fee_settlement_trace_v2 import FeeSettlementTraceV2,_Reducer
    from marketworld.storage.hybrid_recovery import _HybridReadStore
    from marketworld.participants.service import RunManager
    from marketworld.runs.state_stream import stream_state_fingerprint

    core=parse(frozen["core_sha256"]); envelope=parse(frozen["base_admission_commitment"])
    check(core["stimulus_manifest_sha256"]==p["stimulus_sha256"]
          and core["actual_source_lock_sha256"]==p["source_lock_sha256"],"private-core-links")
    equal(core["source_artifacts"],p["source_artifacts"],"private-core-artifact-links")
    subset(envelope,{"core_sha256":p["core_sha256"],"source_lock_sha256":p["source_lock_sha256"],
            "manifest_sha256":p["manifest_sha256"],"fee_edition_sha256":p["edition_sha256"],
            "transport_commitment":p["transport_commitment"],"public_contract_core_sha256":p["base_public_contract_core_sha256"],
            "risk_execution_sha256":p["risk_execution_sha256"],"ranking_eligible":False,"score_eligible":False},
           "external-admission-links")
    runtime=verify_runtime_source_lock_v1(frozen["source_lock_sha256"],p["source_lock_sha256"],
        artifacts=RuntimeArtifactsV1(args.source_zip,args.host_wheel,args.wheelhouse,args.runtime_hash_lock),
        expected_artifacts=ExpectedRuntimeArtifactsV1(**p["source_artifacts"]))
    # Source-defined strict semantic decoding is additional to the independent
    # byte grammar above, and only after exact installed runtime attestation.
    from marketworld.scenarios.exam_stimulus import ExamStimulusPlan
    stimulus=ExamStimulusPlan.from_bytes(frozen["stimulus_sha256"],p["stimulus_sha256"])
    check(stimulus.commitment==p["stimulus_sha256"],"operator-stimulus-schema-commitment")
    fee=PreparedFeeExecution(manifest_bytes=frozen["manifest_sha256"],edition_bytes=frozen["edition_sha256"],
        expected_edition_sha256=p["edition_sha256"],expected_economic_plan_sha256=p["core_sha256"],
        expected_actual_source_sha256=p["source_lock_sha256"])
    from marketworld.scenarios.bound_policy_core import prepare_policy_genesis,fixed_policy_record,ENDOGENOUS_PROFILE
    from marketworld.scenarios.bound_admission_bridge import prepare_bound_admission
    from marketworld.scenarios.endogenous_local_participant import FrozenEndogenousLocalAdmission,prepare_endogenous_local_admission
    prepared=prepare_policy_genesis(core_bytes=frozen["core_sha256"],expected_core_sha256=p["core_sha256"],
       expected_source_lock_sha256=p["source_lock_sha256"],source_lock_bytes=frozen["source_lock_sha256"],
       source_artifacts=RuntimeArtifactsV1(args.source_zip,args.host_wheel,args.wheelhouse,args.runtime_hash_lock),
       expected_source_artifacts=ExpectedRuntimeArtifactsV1(**p["source_artifacts"]),stimulus_bytes=frozen["stimulus_sha256"],
       manifest_bytes=frozen["manifest_sha256"],expected_manifest_sha256=p["manifest_sha256"],
       edition_bytes=frozen["edition_sha256"],expected_edition_sha256=p["edition_sha256"])
    check(prepared.core.record()["profile"]==ENDOGENOUS_PROFILE and prepared.fee.config==fee.config,"exact-endogenous-source-profile")
    base=prepare_bound_admission(prepared,expected_transport_identity_bytes=frozen["transport_commitment"],
       expected_transport_commitment=p["transport_commitment"],expected_public_contract_core_bytes=frozen["base_public_contract_core_sha256"],
       expected_public_contract_core_sha256=p["base_public_contract_core_sha256"],expected_admission_envelope_bytes=frozen["base_admission_commitment"],
       expected_admission_commitment=p["base_admission_commitment"],expected_risk_execution_sha256=p["risk_execution_sha256"])
    local=prepare_endogenous_local_admission(base,FrozenEndogenousLocalAdmission(frozen["public_contract_core_sha256"],
                   p["public_contract_core_sha256"],frozen["admission_commitment"],p["admission_commitment"]))
    subset(parse(frozen["public_contract_core_sha256"]),{"version":LOCAL_CORE,"participant_profile":PROFILE,
       "qualification_only":False,"trusted_owner_local":True,"terminal_record_binding":"canonical-account-orders-fee-cut-v1","internal_base_contract_core_sha256":p["base_public_contract_core_sha256"],
       "internal_base_admission_commitment":p["base_admission_commitment"],"endogenous_actor_policy_sha256":digest(fixed_policy_record(profile=ENDOGENOUS_PROFILE))},"exact-local-contract-link")
    subset(parse(frozen["admission_commitment"]),{"version":LOCAL_ADMISSION,"participant_profile":PROFILE,
       "qualification_only":False,"trusted_owner_local":True,"terminal_record_binding":"canonical-account-orders-fee-cut-v1","internal_base_admission_commitment":p["base_admission_commitment"],
       "public_contract_core_sha256":p["public_contract_core_sha256"]},"exact-local-admission-link")
    operational=verify_local_operational_group(p,parse(frozen["public_contract_core_sha256"]),
                                               parse(frozen["admission_commitment"]))
    entrant="entrant"; run_id=fee.config.run_id
    ctx={"run_id":run_id,"entrant":entrant,"binding":fee.config.fee_execution_binding.record()}
    initial=next(x.cash_minor for x in fee.genesis().participants if x.participant_id==entrant)
    db=root/"full.sqlite3"; dbsha=file_sha(db)
    check(not any(db.with_name(db.name+x).exists() for x in ("-wal","-shm","-journal")),"unsealed-db-sidecar")
    evidence=record(root/"private-terminal-receipt-evidence.json")
    equal(evidence,record(root/"private-full-local-participant-evidence.json"),"final-private-evidence-disagreement")
    check(not (root/"private-operator-failure.json").exists(),"operator-failure-retained")
    subset(evidence,{"version":LOCAL_HOST_RESULT,"status":LOCAL_HOST_STATUS,"participant_profile":PROFILE,"qualification_only":False,
        "internal_base_admission_commitment":p["base_admission_commitment"],"internal_base_contract_core_sha256":p["base_public_contract_core_sha256"],
        "admission_commitment":p["admission_commitment"],
        "transport_commitment":p["transport_commitment"],"public_contract_core_sha256":p["public_contract_core_sha256"],
        "actual_market_windows":720,"actual_decisions":180,"actual_final_tick":841,
        "recovery_verified":True,"terminal_ack":True,"actual_db_sha256":dbsha,"actual_db_bytes":db.stat().st_size,
        "source_lock_sha256":p["source_lock_sha256"],"actual_verified_runtime":asdict(runtime),
        "risk_execution_sha256":p["risk_execution_sha256"],"full_logical_session_completed":True,
        "full_hour_completed":False,"ranking_eligible":False,"score_eligible":False},"operator-result-identity")
    verify_reported_operational_group(evidence,operational)
    head=evidence["actual_final_head"]
    check(head["logical_tick"]==841,"terminal-db-tick")
    trace_raw=rows(args.client_trace, N*65+25,operator=False)
    decisions,phase_logs,terminal,ack=read_trace(trace_raw)
    hist=verify_ready(trace_raw,p,root,frozen)
    check(trace_raw[2]["status"]==200,"actual-local-ready-http-status")
    from marketworld.scenarios.network_world import verify_nominal_physical_ledger
    bsha,world=verify_nominal_physical_ledger(prepared.economy.config,root/"private-nominal-baseline-ledger.jsonl",physical_shock=None)
    check(bsha==prepared.economy.expected_baseline_ledger_sha256,"actual nominal baseline ledger mismatch")
    equal(hist["reference_history"],[{"day":p.day,"reference_ticks":p.reference_ticks,"index_levels":p.index_levels}
                                     for p in world.history],"client-reference-history-from-independent-verified-world")
    previous_phase=-1
    legal_phases=["formal_windows","sealing","independent_engine_replay","independent_paid_risk_replay","terminal_ready","completed"]
    for log in phase_logs:
        st=unwrap(log["value"],p)
        ph=legal_phases.index(st["operator_phase"])
        check(ph>previous_phase and st["terminal_preparation_failed"] is False,"client-preterminal-phase")
        previous_phase=ph
    # /terminal is polled before /status. A successful actual terminal can
    # arrive without ever logging terminal_ready; its signed body and ACK
    # prove readiness, not a manufactured status transition.

    applications=rows(root/"private-actual-decision-applications.jsonl",N)
    proofs=record(root/"private-actual-transport-evidence.json")
    covers=record(root/"private-actual-fill-coverage-evidence.json")
    groups=rows(root/"private-actual-own-fee-pages.jsonl",N+1)
    frames=rows(root/"private-frozen-public-frames.jsonl",720)
    tape=rows(root/"public-market-tape.jsonl",720)
    check(len(applications)==len(proofs)==len(covers)==N and len(groups)==N+1
          and len(frames)==len(tape)==720,"operator-coverage")
    public_market_acc=PublicMarketDiagnostics([x.instrument_id for x in fee.config.instruments],frames)
    risk=record(root/"private-bound-risk-evidence.json")
    risk_rows=risk["rows"]
    check([r["tick"] for r in risk_rows]==list(range(120,841)),"risk-grid-coverage")
    decision_risk=risk_rows[::4]
    # Risk's predeclared grid includes history close and 180 decision close ticks.
    check(len(decision_risk)==181,"risk-decision-grid")
    coverage={"expected_market_points":721,"expected_decision_points":181,
              "supported_quote_points":sum(r["quote_supported"] is True for r in risk_rows),
              "supported_quote_decision_points":sum(r["quote_supported"] is True for r in decision_risk),
              "fully_executable_points":sum(r["fully_immediately_executable"] is True for r in risk_rows)}
    equal(risk["coverage"],coverage,"risk-coverage-recomputed")
    equal(evidence["risk_coverage"],coverage,"operator-risk-coverage")
    check(risk["rows_sha256"]==digest(risk_rows)==evidence["risk_rows_sha256"]
          and risk["ranking_eligible"] is False and risk["score_eligible"] is False,"risk-evidence-identity")
    check(risk["risk_execution_sha256"]==p["risk_execution_sha256"],"risk-execution-identity")
    if coverage["supported_quote_points"]!=721:
        check(risk["quote_market_curve"] is None and risk["quote_decision_curve"] is None,"unsupported-quote-curve")
    if coverage["fully_executable_points"]!=721:
        check(risk["counterfactual_full_execution_market_curve"] is None and risk["counterfactual_full_execution_decision_curve"] is None,"unsupported-exit-curve")
    raw_terminal=terminal["value"]
    t=unwrap(raw_terminal,p,terminal=True)
    wrapped={k:v for k,v in raw_terminal.items() if k!="terminal_receipt_sha256"}
    td=terminal_digest(wrapped,p)
    check(td==raw_terminal["terminal_receipt_sha256"]==terminal["calculated_digest"]==evidence["terminal_receipt_sha256"],
          "terminal-inner-digest")
    equal(wrapped,record(root/"private-actual-wrapped-terminal.json"),"server-client-terminal")
    subset(ack,{"status":200,"completed_rounds":180,"digest":td,
                "value":{"status":"acknowledged","terminal_receipt_sha256":td}},"client-terminal-ack")
    equal(evidence["actual_server_terminal_ack"],{"completed_rounds":180,"actual_terminal_acknowledged":True,
        "terminal_served_sha256":td,"actual_wrapped_terminal_sha256":digest(wrapped),
        "expected_terminal_receipt_sha256":td,"ack_scope":"authenticated-parent-successful-final-http-response-callback-v1"},
        "actual-server-terminal-ack")
    subset(t,{"status":"bound-local-preview-independently-replayed","participant_profile":PROFILE,"terminal_completion_profile":"trusted-owner-bound-preview-completion-v1","terminal_record_binding":"canonical-account-orders-fee-cut-v1","actual_final_tick":841,"completed_rounds":180,"market_windows":720,"transport_commitment":p["transport_commitment"],
              "ranking_eligible":False,"score_eligible":False,"recovery_verified":True,"full_hour_completed":False,
              "full_logical_session_completed":True,"latest_accepted_fill_snapshot":covers[-1]},
           "client-terminal-semantics")

    target_cuts={}
    def register_cut(c):
        seq=c["head_sequence"]
        if seq in target_cuts:
            equal(c,target_cuts[seq],"conflicting-durable-cuts")
        else:
            target_cuts[seq]=c
    prior=[]
    projection_audit=record(root/"private-bound-projection-audit.json")
    subset(projection_audit,{"frame_tape_sha256":file_sha(root/"private-frozen-public-frames.jsonl"),
                             "actual_public_windows":720,"independently_verified_depth":True},
           "operator-public-projection-evidence")
    equal(projection_audit,evidence["verified_bound_projection"],"operator-projection-evidence")
    for i,(f,q) in enumerate(zip(frames,tape,strict=True),1):
        pub=f["payload"]; cut=f["cut"]
        subset(pub,{"market_window":i,"logical_tick":120+i,"market_revision":cut["revision"]},"frame-coordinates")
        check(cut["logical_tick"]==120+i and f["public_sha256"]==digest(pub),"actual-frame-digest")
        equal(q,{k:pub[k] for k in ("market_window","logical_tick","market_revision","quotes")},"actual-public-tape")
        register_cut(cut)
    expected_actions={}; groups_by_head={}; snapshot_ids=set(); fact_count=0
    public_profiles=None
    for n,((d,continuations),app,proof,cover,group) in enumerate(zip(
            decisions,applications,proofs,covers,groups[:-1],strict=True),1):
        w=unwrap(d["window"],p); b=d["body"]; origin=app["origin"]; apply=app["apply"]
        f=frames[4*(n-1)]; pub=f["payload"]; revision=origin["revision"]; tick=121+4*(n-1)
        allowed={"protocol","round","tick","market_window","observation","world","previous_receipts","own_orders",
                 "public_company_profiles","max_actions","trading_rules","timing","plan_commitment","prior_traded_closes",
                 "execution_updates","execution_fee_state","transport_commitment"}
        if n==1: allowed.add("public_history")
        if n==37: allowed.add("private_physical_fact")
        fieldset(w,allowed,"client-window-scope")
        fieldset(w["observation"],{"run_id","run_status","current_tick","market_revision","instruments","account"},
                 "own-observation-scope")
        subset(w["observation"],{"run_id":run_id,"run_status":"running"},"own-observation-identity")
        equal(d["window"],app["request"],"client-vs-operator-frozen-request")
        equal(b,app["decision"],"client-vs-operator-decision")
        equal(proof,app["proof"],"operator-proof-duplication")
        equal(origin,f["cut"],"client-actual-origin-cut")
        check(apply["logical_tick"]==tick and origin["head_sequence"]<=apply["head_sequence"]<=head["head_sequence"],
              "decision-application-boundary")
        register_cut(apply)
        subset(w,{"protocol":PROTOCOL,"round":n,"tick":tick,"market_window":4*(n-1)+1,
                  "world":pub["world"],"prior_traded_closes":pub["prior_traded_close"],
                  "plan_commitment":p["core_sha256"],"transport_commitment":p["transport_commitment"],
                  "previous_receipts":prior},"client-origin-observation")
        subset(w["observation"],{"current_tick":tick,"market_revision":revision,
                                 "instruments":pub["quotes"]},"client-actual-quotes")
        check(type(w["max_actions"]) is int and w["max_actions"]==16,"exact-bound-max-actions")
        equal(w["trading_rules"],{"fee_bps":5,"fee_policy":"account-carry-fee-v1","lot_sizes":{s.instrument_id:s.lot_size for s in fee.config.instruments}},"exact-actual-trading-rules")
        equal(w["timing"],{"mode":"accelerated-no-real-window-wait","decision_budget_seconds":2,"nominal_market_period_seconds":5,"nominal_decision_period_seconds":20},"exact-actual-timing")
        equal(w["public_company_profiles"],[{"symbol":i.symbol,"industry":i.industry,"shares":i.shares} for i in world.firms],"actual-static-issuer-catalog")
        if public_profiles is None:
            public_profiles=w["public_company_profiles"]
        else:
            equal(w["public_company_profiles"],public_profiles,"public-diagnostic-profile-invariance")
        projection={**{k:pub[k] for k in ("market_window","logical_tick","market_revision","world","quotes")},
                    "issuers":w["public_company_profiles"]}
        check(f["bridge_public_projection_sha256"]==digest(projection),"actual-origin-public-projection")
        fieldset(b,{"protocol","round","observed_revision","actions"},"client-decision-fields")
        subset(b,{"protocol":PROTOCOL,"round":n,"observed_revision":revision},"client-decision-origin")
        check(type(b["actions"]) is list and len(b["actions"])<=w["max_actions"]
              and len(b["actions"])==len(app["receipts"]),"client-action-receipt-count")
        subset(proof,{"round":n,"origin_market_window":w["market_window"],"origin_tick":tick,"origin_revision":revision,
            "public_projection_sha256":digest(projection),"frozen_request_sha256":digest(d["window"]),
            "decision_sha256":digest(b),"apply_market_window":w["market_window"],"budget_ns":2000000000,
            "transport_ack_is_execution":False},"actual-transport-proof")
        check(proof["exchange_begin_ns"]<=proof["accepted_ns"]<=proof["exchange_return_ns"]
              and proof["accepted_ns"]<proof["exchange_begin_ns"]+2000000000,"actual-decision-deadline")
        if "private_physical_fact" in w:
            check(n==37,"private-fact-scope")
            check(digest(w["private_physical_fact"])==projection_audit["independently_verified_own_fact_sha256"],
                  "private-fact-replayed-commitment")
            fact_count+=1
        if n==1:
            equal(w["public_history"],{"route":"/history","history_sha256":hist["history_sha256"],"sessions":120},
                  "first-window-history")
        else:
            check("public_history" not in w,"extra-history-release")
        for j,(action,receipt) in enumerate(zip(b["actions"],app["receipts"],strict=True)):
            aid=f"paced-http-full:{n}:{j}"
            check(receipt["action_id"]==aid and receipt["participant_id"]==entrant,"actual-action-identity")
            expected_actions[aid]=(action,receipt,origin,apply)
        if not b["actions"]:
            equal(origin,apply,"empty-decision-changed-state")
        prior=[public_receipt(r,entrant) for r in app["receipts"]]
        subset(group,{"round":n},"operator-own-page-round")
        groups_by_head[origin["head_sequence"]]=(group["pages"],w,d,continuations,cover)
    check(fact_count==1,"private-fact-coverage")
    equal(t["final_receipts"],prior,"terminal-final-action-receipts")
    check(groups[-1].get("terminal") is True,"operator-final-page-group")
    register_cut(head)
    check(len(groups_by_head)==N and head["head_sequence"] not in groups_by_head,"own-page-cut-order")
    groups_by_head[head["head_sequence"]]=(groups[-1]["pages"],t,None,None,None)

    durable_counts={"entrant_actions":0,"entrant_accepted":0,"entrant_rejected":0,
                    "entrant_party_fills":0,"background_formal_actions":0}
    actual_action_coordinates=[]
    with closing(_HybridReadStore(db)) as store:
        check(store._connection.in_transaction and store._connection.execute("PRAGMA query_only").fetchone()[0]==1
              and store._connection.execute("PRAGMA user_version").fetchone()[0]==14
              and store.verify_hash_chain(run_id),"sealed-v14-chain")
        check(store.timeline_head_sequence(run_id)==head["head_sequence"],"sealed-head-identity")
        from marketworld.scenarios.nominal_physical_adapter import AcceptedPhysicalBoundary
        from marketworld.scenarios.bound_public_projection_audit import audit_bound_full_projection_tape
        from marketworld.scenarios.bound_fee_history_writer import verify_fee_bound_continuous_history
        branch_record=record(root/"private-nominal-physical-receipt.json")
        boundary=AcceptedPhysicalBoundary(**branch_record["boundary"])
        check(boundary.logical_tick==264 and boundary.market_tick==144 and boundary.decision_round==36,"actual D5 boundary shape")
        branch=prepared.economy.verify_branch(boundary,root/"private-nominal-physical-ledger.jsonl",branch_record["candidate_ledger_sha256"])
        independently={k:getattr(branch,k) for k in ("core_sha256","command_sha256","baseline_ledger_sha256","candidate_ledger_sha256","prefix_truth_sha256","prefix_public_sha256","pre_effective_truth_sha256","pre_effective_public_sha256")}|{"boundary":asdict(branch.boundary)}
        equal(independently,branch_record,"actual-independent-nominal-branch")
        history_report=record(root/"private-bound-history-report.json")
        if operational:equal(history_report["actor_history"]["group_traders"],16,"actual-independent-history-group16")
        actor_audit=record(root/"private-endogenous-actor-audit.json")
        industry={f.symbol:f.industry for f in world.firms};shares={f.symbol:f.shares for f in world.firms}
        history=verify_fee_bound_continuous_history(store,fee,entrant,world.history,prepared.roster,history_report,
                                                   industries=industry,listed_shares=shares,endogenous_profile=True)
        equal(history.prefix.bars,record(root/"history-bars.json"),"independent actual continuous history")
        check(history.prefix.state_fingerprint==evidence["verified_history_boundary"],"actual history boundary")
        projection=audit_bound_full_projection_tape(store,prepared,quote_path=root/"public-market-tape.jsonl",
             expected_quote_sha256=file_sha(root/"public-market-tape.jsonl"),frame_path=root/"private-frozen-public-frames.jsonl",
             expected_frame_sha256=file_sha(root/"private-frozen-public-frames.jsonl"),physical_ledger_path=root/"private-nominal-physical-ledger.jsonl",
             actual_branch=branch,expected_own_fact_sha256=projection_audit["independently_verified_own_fact_sha256"],
             expected_endogenous_report_digest=actor_audit["report_digest"])
        equal(asdict(projection),projection_audit,"actual-independent-full-public-projection")
        formal=tuple(typed_public(f["payload"]["world"]) for f in frames)
        actor_result=verify_participant_actor_timeline(store,fee,prepared.roster,world.history,formal,industry,shares,actor_audit,
            record(root/"private-local-role-sizing-audit.json"),host_history_audit=history_report["endogenous_actor_audit"],
            host_background_rows=rows(root/"private-local-background-windows.jsonl",720),frames=frames,applications=applications)
        check(actor_result["actual_terminal_sequence"]==head["head_sequence"] and actor_result["independent_actor_replay_state_fingerprint"]==risk["state_fingerprint"],"independent actual actor terminal state/head matches")
        equal(actor_audit,evidence["endogenous_actor_audit"],"host emitted actor audit mismatch")
        for row in store.iter_timeline(run_id,include_trades=True):
            seq=row["sequence"]
            if seq in target_cuts:
                c=target_cuts.pop(seq)
                check(row["event_hash"].hex()==c["head_sha256"],"actual-durable-cut-hash")
            # Additive aggregate from this existing durable scan. Only publish
            # after normalized fee-provider verification below also succeeds.
            public_market_acc.event(row)
            if row["event_type"] not in ("submit_order","cancel_order"):
                continue
            if row["tick"]>120:
                durable_counts["entrant_party_fills"]+=sum(entrant in (x["buyer_id"],x["seller_id"]) for x in row["trades"])
            if row["participant_id"]!=entrant:
                if row["tick"]>120:
                    durable_counts["background_formal_actions"]+=1
                continue
            aid=row["action_id"]
            check(aid in expected_actions,"extra-durable-entrant-action")
            action,receipt,origin,apply=expected_actions.pop(aid)
            check(origin["head_sequence"]<seq<=apply["head_sequence"] and row["tick"]==origin["logical_tick"],
                  "durable-action-outside-application")
            kind=action["kind"]
            check(kind in ("submit","cancel"),"unsupported-client-action")
            payload={"action_type":kind+"_order","order_id":"entrant:"+action["order_id"],"expected_revision":None}
            if kind=="submit":
                payload.update({k:action[k] for k in ("instrument_id","side","price_ticks","quantity")})
            equal(row["payload"],payload,"actual-durable-action-payload")
            check(row["event_type"]==payload["action_type"],"actual-durable-action-kind")
            equal(asdict(RunManager._receipt_from_record({**row,"run_id":run_id})),receipt,"actual-durable-action-receipt")
            durable_counts["entrant_actions"]+=1
            durable_counts["entrant_accepted" if row["accepted"] else "entrant_rejected"]+=1
            actual_action_coordinates.append(tuple(map(int,aid.split(":")[1:])))
        check(not target_cuts and not expected_actions,"missing-durable-cut-or-action")
        check(actual_action_coordinates==sorted(set(actual_action_coordinates)),"durable-action-order")
        equal(durable_counts,evidence["actual_action_counts"],"actual-durable-action-counts")
        recovered=RunManager(store).get_run(run_id)
        check(recovered.current_tick==841 and stream_state_fingerprint(recovered)==risk["state_fingerprint"],
              "independent-recovered-terminal")
        _,mark=recovered.value_portfolio(entrant)
        recovered_mark=asdict(mark)

    # One privileged normalized ordered scan: actual own paid legs and all risk
    # and observation cuts. No token use, no duplicate fee arithmetic, no
    # unrelated account data retained in result or trace files.
    risk_by_head={r["through_timeline_sequence"]:r for r in risk_rows}
    check(len(risk_by_head)==721,"duplicate-risk-cut")
    cursor=(1,0); pending=[]; originals=[]; final_cut=None; final_own=None; proof_count=0
    tracker=IndependentOwnArithmetic(initial)
    with FeeSettlementTraceV2(db,fee) as et:
        ident=et.identity
        check(ident.verified_head_sequence==head["head_sequence"] and ident.verified_head_sha256==head["head_sha256"]
              and ident.actual_source_sha256==p["source_lock_sha256"] and ident.economic_plan_sha256==p["core_sha256"]
              and ident.bound_config_fingerprint==envelope["bound_config_fingerprint"],"independent-fee-opening-head")
        reducer=_Reducer(fee.genesis(),fee.config)
        for seq,legs in et._scan(reducer,et.head_sequence):
            pending.extend(asdict(r) for pid,r in legs if pid==entrant)
            if seq not in risk_by_head and seq not in groups_by_head:
                continue
            cut=reducer.cut()
            if seq in risk_by_head:
                verify_risk_row(risk_by_head.pop(seq),cut,entrant)
            if seq in groups_by_head:
                pages,w,d,cont,cover=groups_by_head.pop(seq)
                account=w["observation"]["account"] if d is not None else t["actual_account"]
                state=w["execution_fee_state"]
                expected_rev=w["observation"]["market_revision"] if d is not None else head["revision"]
                check(state["market_revision"]==expected_rev,"own-cut-revision")
                projected,cursor=verify_fee_group(pages,state,account,cut,cursor,p,ctx,pending)
                own=next(a for a in cut.accounts if a.account_id==entrant)
                verify_exact_orders(w["own_orders"],reducer,entrant,cut.tick,expected_rev,own)
                tracker.apply(pending,cut,entrant)
                originals.extend(pending);pending=[];proof_count+=1
                if d is not None:
                    verify_window_pages(w,d,cont,projected,cover,p,snapshot_ids)
                else:
                    verify_terminal_pages(t,projected,cursor)
                    final_cut=cut;final_own=own
        et._check_snapshot()
        check(not risk_by_head and not groups_by_head and not pending and final_cut is not None
              and final_own is not None and proof_count==181,"independent-paid-cut-coverage")
        check(reducer.cut()==final_cut,"independent-final-fee-cut")
    paid={"verified_cut_count":181,"verified_own_receipts":len(originals),
          "positive_paid_receipts":sum(x["paid_fee_minor"]>0 for x in originals),
          "passive_own_receipts":sum(x["passive"] for x in originals),
          "active_own_receipts":sum(not x["passive"] for x in originals),
          "actual_entrant_paid_fee_minor":final_own.cumulative_paid_fee_minor,
          "actual_entrant_remainder":final_own.fee_remainder,
          "actual_system_fee_minor":final_cut.system_fee_revenue_minor,
          "independent_terminal_fee_state_sha256":final_cut.independent_fee_state_sha256,
          "own_receipts_sha256":digest(originals)}
    check(cursor==(head["head_sequence"]+1,0),"actual-terminal-paid-cursor")
    equal(paid,record(root/"private-actual-live-paid-audit.json"),"operator-independent-paid-audit")
    equal(paid,evidence["actual_paid"],"operator-paid-result")
    settlement=verify_terminal_financial(t,evidence,risk,final_own,initial,recovered_mark,final_cut)
    outcome=tracker.outcome(paid,t["actual_account"],t["own_orders"],t["execution_fee_state"],p,fee)
    equal(outcome,t["execution_outcome"],"independent-local-terminal-categorical-outcome")
    equal(outcome,evidence["execution_outcome"],"independent-local-host-categorical-outcome")
    previous=record(root/"private-replayed-before-terminal-ack.json")
    subset(previous,{"terminal_ack":False,"terminal_receipt_sha256":None,"execution_outcome":outcome,"recovery_verified":True},"actual-pre-ack-retained-replay")
    check(actor_result["actual_entrant_actions"]==durable_counts["entrant_actions"]
          and actor_result["actual_entrant_accepted"]==durable_counts["entrant_accepted"]
          and actor_result["actual_entrant_rejected"]==durable_counts["entrant_rejected"]
          and actor_result["independent_actor_replay_fee_state_sha256"]==final_cut.independent_fee_state_sha256,
          "actor-replay-actual-entrant-actions-or-fee-state")
    flow=actor_result["actual_paid_coverage"]["formal_role_paid_flow"]["entrant"]
    check(flow.get("taker_paid_trades",0)==tracker.active and flow.get("resting_paid_trades",0)==tracker.passive
          and flow.get("taker_paid_shares",0)==tracker.active_shares and flow.get("resting_paid_shares",0)==tracker.passive_shares
          and flow.get("taker_paid_turnover_minor",0)+flow.get("resting_paid_turnover_minor",0)==tracker.turnover,
          "independent-actor-market-wide-vs-actual-entrant-paid-flow")
    from marketworld.evaluation.intraday_bound_quote_risk_v2 import replay_fee_bound_quote_risk_v2
    independent_risk=replay_fee_bound_quote_risk_v2(db,fee,entrant,prepared.risk,
                                  expected_risk_policy_sha256=prepared.risk.commitment,expected_risk_execution_sha256=p["risk_execution_sha256"])
    equal(independent_risk,risk,"actual-sealed-risk-and-executable-liquidation-replay")
    check(file_sha(db)==dbsha and not any(db.with_name(db.name+x).exists() for x in ("-wal","-shm","-journal")),
          "verification-modified-db")
    public=record(root/"public-result.json")
    subset(public,{"version":LOCAL_HOST_RESULT,"status":LOCAL_HOST_STATUS,"participant_profile":PROFILE,"qualification_only":False,
                   "execution_category":outcome["category"],"admission_commitment":p["admission_commitment"],"actual_market_windows":720,"actual_decisions":180,
                   "actual_final_tick":841,"recovery_verified":True,"terminal_ack":True,"terminal_receipt_sha256":td,
                   "verified_own_receipts":paid["verified_own_receipts"],"positive_paid_receipts":paid["positive_paid_receipts"],
                   "ranking_eligible":False,"score_eligible":False,"full_hour_completed":False},"operator-public-result")
    verify_reported_operational_group(public,operational)
    verify_reported_operational_group(previous,operational)
    check_local_inventory(root,retained,evidence,previous,public)
    expected_risk_policy=parse(frozen["public_contract_core_sha256"])["risk_policy_sha256"]
    check(expected_risk_policy==envelope["risk_policy_sha256"]==evidence["risk_policy_sha256"],
          "diagnostic-externally-bound-risk-policy")
    risk_diag=safe_risk_diagnostics(risk,coverage,{x.instrument_id:x.lot_size for x in fee.config.instruments},
                                     expected_risk_policy)
    small_summary=safe_resource_and_paid_diagnostics(db,evidence,public,paid,final_cut.fee_denominator)
    check(public_profiles is not None,"public-diagnostic-profiles-missing")
    market_wide=public_market_acc.safe_summary(final_cut.trade_count,stimulus.physical_command,public_profiles)
    cov=actor_result["actual_paid_coverage"];pooled=market_wide["pooled_counts_and_paid_totals"]
    check(cov["formal_paid_trades"]==market_wide["formal_actual_paid_trade_count_all_parties"]==pooled["actual_trade_count"]
          and cov["formal_paid_shares"]==pooled["actual_volume_shares"] and cov["formal_paid_turnover_minor"]==pooled["actual_turnover_minor"],"actual actor vs all-party paid formal totals")
    equal(inventory(args,p),retained,"verification-modified-retained-private-inputs")
    return {"version":VERSION,"status":"independent-actual-endogenous-local-participant-verified-unranked",
            "participant_profile":PROFILE,"endogenous_actor_replay":actor_result,"external_endogenous_actor_intent_replay_verified":True,
            "independent_actual_projection_verified":True,
            "risk_support_diagnostics":risk_diag,"market_wide_diagnostics":market_wide,**small_summary,**operational,
            "admission_commitment":p["admission_commitment"],"core_sha256":p["core_sha256"],
            "transport_commitment":p["transport_commitment"],"precommit_sha256":args.precommit_sha256,"inventory_sha256":args.inventory_sha256,
            "public_contract_core_sha256":p["public_contract_core_sha256"],"base_sdk_sha256":p["base_sdk_sha256"],"policy_sha256":p["policy_sha256"],
            "source_lock_sha256":p["source_lock_sha256"],"sdk_sha256":p["sdk_sha256"],"verifier_sha256":p["verifier_sha256"],
            "client_trace_sha256":file_sha(args.client_trace),"sealed_database_sha256":dbsha,
            "actual_market_windows":720,"actual_decisions":180,"independently_verified_own_cuts":181,
            "verified_risk_paid_cuts":721,"actual_terminal_ack":True,"terminal_receipt_sha256":td,
            "actual_action_counts":durable_counts,"own_paid_receipts_sha256":paid["own_receipts_sha256"],
            "verified_own_receipts":paid["verified_own_receipts"],"positive_paid_receipts":paid["positive_paid_receipts"],
            "active_receipts":paid["active_own_receipts"],"passive_receipts":paid["passive_own_receipts"],
            "risk_coverage":coverage,"actual_financial_outcomes":settlement,"actual_execution_category":outcome["category"],
            "actual_execution_summary":{k:v for k,v in outcome.items() if k!="actual_positions"}|{"actual_nonzero_position_count":len(outcome["actual_positions"])},
            "client_exit_code":0,"host_exit_code":0,
            "full_hour_completed":False,"ranking_eligible":False,"score_eligible":False,
            "scope":"trusted-local endogenous logical participant session, exact actual HTTP/cuts/ACK, all-account settlement, independent background policy and actual entrant receipt replay, no independent entrant policy selection, blind rank or real-hour claim"}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for n in ("operator-root","client-trace","sdk-file","base-sdk-file","policy-file","callback-binding","precommit",
              "inventory","source-zip","host-wheel","wheelhouse","runtime-hash-lock","output"):
        ap.add_argument("--"+n,type=Path,required=True)
    for n in ("precommit-sha256","inventory-sha256"):ap.add_argument("--"+n,required=True)
    args=ap.parse_args()
    try:
        root=args.operator_root.absolute();guard(root,directory=True);root=root.resolve(strict=True)
        out=exterior(args,root)
        result=actual_verify(args)
        check(exterior(args,root)==out,"output-path-changed")
        with out.open("xb") as stream:stream.write(canonical(result)+b"\n")
        print("independent trusted-local participant verified, unranked",flush=True)
        return 0
    except Reject as e:
        # Stage names only; never print retained account, bearer, private fact or trace.
        print("external verification rejected:",str(e),file=sys.stderr,flush=True);return 1
    except Exception as e:
        tb=e.__traceback__;lines=[]
        while tb is not None:
            if tb.tb_frame.f_code.co_filename==__file__:lines.append(tb.tb_lineno)
            tb=tb.tb_next
        print("external verification failed:",type(e).__name__,"verifier-lines",lines,file=sys.stderr,flush=True);return 2

if __name__=="__main__":raise SystemExit(main())
