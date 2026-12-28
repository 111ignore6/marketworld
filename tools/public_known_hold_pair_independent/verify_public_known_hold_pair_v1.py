"""Independent external public-known H/H0 verifier — not host launch or ranking.

Verifies exact externally held precommit/raw inventory and installed runtime;
then independently reconstructs actual sealed ledgers, explicit holds, full
market/depth/fact projection and causal metrics. No market creation.
"""
from __future__ import annotations
import argparse
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import stat
from typing import Any
from public_known_hold_pair_metrics_v1 import (
    canonical, sha, require, derive_paid_windows, paired_report, check_truth_pair,
)

PRECOMMIT="marketworld-public-known-hold-pair-external-precommit-v1"
INVENTORY="marketworld-public-known-hold-pair-retained-inventory-v1"
VERSION="marketworld-public-known-hold-pair-independent-evidence-v1"
MAX_ROW=2*1024*1024
KNOWN=314159265
SOURCE="f1733a1bfb9fcb585a8c9145468eb2582d013d7d"
TREE="c123090bc43c367437ddc2bb6952364101430376"
COMMON_ARTIFACTS={
"public-market-tape.jsonl","private-frozen-public-frames.jsonl",
"private-known-background-windows.jsonl","private-known-prior-close-maps.jsonl",
"private-known-hold-decisions.jsonl","private-known-own-fee-pages.jsonl",
"private-known-frame-cuts.jsonl","public-known-pair.json","public-known-arm.json",
"known-stimulus.json","source-lock.json","market-manifest.json","fee-edition.json",
"private-nominal-baseline-ledger.jsonl","history-bars.json","private-bound-history-report.json",
"private-known-actor-schedule.json","private-known-role-sizing-audit.json","private-known-actual-paid-proof.json",
}
SHOCK_ARTIFACTS={"private-known-physical-branch.json","private-known-own-fact.json","private-nominal-physical-ledger.jsonl"}
NULL_ARTIFACTS={"private-known-null-boundary.json"}
EVIDENCE="private-known-arm-engine-evidence.json"
PAIR_EVIDENCE="private-known-pair-engine-evidence.json"
PAIR_ATTEMPT="public-known-pair-attempt.json"
DB="full.sqlite3"
def _hex(s,n=64):return type(s) is str and len(s)==n and all(c in "0123456789abcdef" for c in s)
def _unique(pairs):
    d={}
    for k,v in pairs:
        require(k not in d,"duplicate JSON key");d[k]=v
    return d
def _parse(raw):
    return json.loads(raw,object_pairs_hook=_unique,parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
def _read_record(path:Path,*,lf:bool):
    raw=path.read_bytes();require(0<len(raw)<=MAX_ROW,"record exceeds bound")
    r=_parse(raw);require(raw==canonical(r)+(b"\n" if lf else b""),"noncanonical record")
    return r
def _rows(path:Path,count:int):
    with path.open("rb") as f:
        for _ in range(count):
            raw=f.readline(MAX_ROW+1);require(0<len(raw)<=MAX_ROW,"incomplete/oversize actual row")
            r=_parse(raw);require(type(r) is dict and raw==canonical(r)+b"\n","noncanonical actual row")
            yield r
        require(not f.read(1),"extra actual row")
def _sha_file(path:Path):
    h=sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()
def _same(a,b,detail):require(canonical(a)==canonical(b),detail)
def _keys(v,n):require(type(v) is dict and set(v)==set(n),"unexpected record fields")
def _safe(path:Path,*,directory:bool=False):
    for p in (path,*path.parents):
        st=p.lstat();require(not stat.S_ISLNK(st.st_mode) and not getattr(st,"st_file_attributes",0)&0x400,"reparse/symlink forbidden")
    require(path.is_dir() if directory else path.is_file(),"unexpected artifact type")
def _external_paths(args):
    """Resolve existing guarded inputs and a nonexisting external output before replay."""
    root=args.pair_root.absolute()
    _safe(root,directory=True);root=root.resolve(strict=True)
    for attr in ("precommit","inventory","source_zip","host_wheel","wheelhouse","runtime_hash_lock"):
        path=getattr(args,attr).absolute()
        _safe(path,directory=attr=="wheelhouse")
        require(not path.resolve(strict=True).is_relative_to(root),"verifier input must be outside retained pair root")
    output=args.output.absolute()
    _safe(output.parent,directory=True)
    resolved=output.parent.resolve(strict=True)/output.name
    require(not resolved.is_relative_to(root),"verifier output must be outside retained pair root")
    try:output.lstat()
    except FileNotFoundError:pass
    else:raise ValueError("output must be new")
    return resolved
def _inventory(root:Path,p:dict,expected_path:Path,expected_sha:str):
    require(_sha_file(expected_path)==expected_sha,"externally retained inventory SHA differs")
    inv=_read_record(expected_path,lf=False);_keys(inv,{"version","pair_sha256","actual_host_exit_code","files"})
    require(inv["version"]==INVENTORY and inv["pair_sha256"]==p["pair_sha256"]
            and type(inv["actual_host_exit_code"]) is int and inv["actual_host_exit_code"]==0,
            "actual external host exit/inventory mismatch")
    expected={PAIR_EVIDENCE,PAIR_ATTEMPT}
    for k in ("H","H0"):
        expected|={k+"/"+x for x in COMMON_ARTIFACTS|({DB,EVIDENCE})|(SHOCK_ARTIFACTS if k=="H" else NULL_ARTIFACTS)}
    _safe(root,directory=True)
    paths=list(root.rglob("*"));actual=set()
    for path in paths:
        if path.is_dir():_safe(path,directory=True);continue
        _safe(path);actual.add(path.relative_to(root).as_posix())
    require(actual==expected==set(inv["files"]),"actual retained file coverage differs")
    for name,v in inv["files"].items():
        _keys(v,{"bytes","sha256"});q=root/name
        require(type(v["bytes"]) is int and 0<v["bytes"]==q.stat().st_size and _hex(v["sha256"])
                and _sha_file(q)==v["sha256"],"actual retained artifact differs")
    return inv
def _precommit(path,expected,metrics_path):
    require(_sha_file(path)==expected,"external precommit SHA differs")
    p=_read_record(path,lf=False)
    _keys(p,{"version","pair_sha256","stimulus_sha256","source_lock_sha256","source_artifacts","arms","verifier_sha256","metrics_sha256"})
    require(p["version"]==PRECOMMIT and _sha_file(Path(__file__))==p["verifier_sha256"]
            and _sha_file(metrics_path)==p["metrics_sha256"],"exact external verifier bytes differ")
    for k in ("pair_sha256","stimulus_sha256","source_lock_sha256","verifier_sha256","metrics_sha256"):require(_hex(p[k]),"invalid frozen SHA")
    a=p["source_artifacts"]
    _keys(a,{"source_commit","source_tree","source_zip_sha256","host_wheel_sha256","runtime_hash_lock_sha256"})
    require(a["source_commit"]==SOURCE and a["source_tree"]==TREE and all(_hex(a[k]) for k in ("source_zip_sha256","host_wheel_sha256","runtime_hash_lock_sha256")),"exact source qualification differs")
    _keys(p["arms"],{"H","H0"})
    for v in p["arms"].values():
        _keys(v,{"arm_commitment","manifest_sha256","fee_edition_sha256"});require(all(_hex(x) for x in v.values()),"invalid per-arm frozen SHA")
    require(p["arms"]["H"]["manifest_sha256"]==p["arms"]["H0"]["manifest_sha256"] and p["arms"]["H"]["fee_edition_sha256"]!=p["arms"]["H0"]["fee_edition_sha256"] and p["arms"]["H"]["arm_commitment"]!=p["arms"]["H0"]["arm_commitment"],"matched plan/distinct fee identity differs")
    return p

def _paired_frames(root:Path):
    for w,(p,c) in enumerate(zip(_rows(root/"private-frozen-public-frames.jsonl",720),_rows(root/"private-known-frame-cuts.jsonl",720),strict=True),1):
        _keys(c,{"market_window","cut","public_sha256"})
        require(c["market_window"]==w and c["public_sha256"]==sha(canonical(p)),"frame cut/payload differs")
        yield {"payload":p,"cut":c["cut"],"public_sha256":c["public_sha256"]}
def _branch_record(branch):
    return {k:getattr(branch,k) for k in ("core_sha256","command_sha256","baseline_ledger_sha256","candidate_ledger_sha256","prefix_truth_sha256","prefix_public_sha256","pre_effective_truth_sha256","pre_effective_public_sha256")}|{"boundary":asdict(branch.boundary)}
def _fee_page_verify(page,cut,expect_cursor,own,fee,seqtick):
    # Independent re-computation of the live own wire and exact withheld page.
    wire=dict(page);pid=wire.pop("participant_id")
    require(pid=="entrant" and page["receipts"]==[] and page["has_more"] is False
            and page["request_cursor"]==list(expect_cursor)
            and page["next_cursor"]==[cut.sequence+1,0],"hold fee receipt/cursor not genuinely empty")
    identity={k:v for k,v in wire.items() if k not in {"receipts","request_cursor","next_cursor","has_more","cut_identity_sha256","cut_sha256"}}
    require(wire["cut_identity_sha256"]==sha(canonical(identity)) and wire["cut_sha256"]==sha(canonical({k:v for k,v in wire.items() if k!="cut_sha256"})),"own fee page digest differs")
    expected={"run_id":fee.config.run_id,"fee_execution_binding":fee.config.fee_execution_binding.record(),
              "fee_policy":cut.fee_policy,"fee_bps":cut.fee_bps,"fee_denominator":cut.fee_denominator,
              "reserve_rule":"unit-share-ceil-v1","settlement_provenance":"authoritative-committed-journal-projection-v2",
              "current_tick":cut.tick,"market_revision":seqtick["revision"],"head_sequence":cut.sequence,
              "head_sha256":cut.event_hash_sha256,"own_cash_minor":own.cash_minor,"reserved_cash_minor":own.reserved_cash_minor,
              "available_cash_minor":own.cash_minor-own.reserved_cash_minor,"own_fee_remainder":own.fee_remainder,
              "own_cumulative_paid_fee_minor":own.cumulative_paid_fee_minor}
    _same(identity,expected,"independent actual paid own cut differs")
    return tuple(page["next_cursor"])

def verify_arm(root,prepared,p,arm_name):
    from marketworld.evaluation.fee_settlement_trace_v2 import FeeSettlementTraceV2
    from marketworld.market.models import Side
    from marketworld.participants.service import ParticipantPrincipal, RunManager
    from marketworld.runs.experiment import RunStatus
    from marketworld.runs.state_stream import stream_state_fingerprint
    from marketworld.scenarios.background_market_carry_actor_research import PriorTradedClose
    from marketworld.scenarios.bound_fee_history_writer import verify_fee_bound_continuous_history
    from marketworld.scenarios.bound_formal_engine import DurableCut
    from marketworld.scenarios.carry_actor_refresh_evidence import verify_carry_actor_refresh_order
    from marketworld.scenarios.intraday_audit import _audit_bound_market_tape_with_callbacks
    from marketworld.scenarios.network_world import verify_nominal_physical_ledger
    from marketworld.scenarios.nominal_physical_adapter import AcceptedPhysicalBoundary, NominalPhysicalAdapterV1
    from marketworld.scenarios.public_known_hold_formal import KnownNullControlBoundary
    from marketworld.scenarios.public_known_hold_pair import PreparedPublicKnownHoldGenesisV1, KNOWN_BASELINE_LEDGER_SHA256
    from marketworld.scenarios.stimulus_projection import StimulusOrigin
    from marketworld.storage.hybrid_recovery import _HybridReadStore
    require(type(prepared) is PreparedPublicKnownHoldGenesisV1 and prepared.arm.kind==arm_name,"exact prepared known arm required")
    fee=prepared.fee;run_id=fee.config.run_id;shocked=prepared.arm.has_physical;db=root/DB
    rec=_read_record(root/EVIDENCE,lf=True)
    require(rec["version"]=="marketworld-public-known-hold-pair-engine-runtime-v1" and rec["external_independent_causal_verification"]=="pending"
            and rec["pair_sha256"]==p["pair_sha256"] and rec["arm_kind"]==arm_name and rec["arm_commitment"]==prepared.arm.commitment
            and rec["source_lock_sha256"]==p["source_lock_sha256"] and rec["public_known_seed"]==KNOWN
            and rec["manifest_sha256"]==p["arms"][arm_name]["manifest_sha256"]
            and rec["fee_edition_sha256"]==p["arms"][arm_name]["fee_edition_sha256"]
            and rec["actual_market_windows"]==720 and rec["actual_explicit_hold_decisions"]==180
            and rec["actual_in_process_fee_cut_groups"]==181 and rec["actual_final_tick"]==841
            and rec["actual_engine_recovery_verified"] is True and rec["HTTP_session"] is False
            and rec["LLM_participant"] is False and rec["terminal_HTTP_ACK"] is None and rec["full_hour_completed"] is False
            and rec["ranking_eligible"] is False and rec["score_eligible"] is False
            and _sha_file(db)==rec["actual_db_sha256"] and db.stat().st_size==rec["actual_db_bytes"],"actual arm identity/coverage/scope differs")
    _same(rec["actual_verified_runtime"],asdict(prepared.verified_runtime),"host source admission differs")
    expected_map=COMMON_ARTIFACTS|(SHOCK_ARTIFACTS if shocked else NULL_ARTIFACTS)
    require(set(rec["artifact_sha256"])==expected_map and all(_sha_file(root/n)==v for n,v in rec["artifact_sha256"].items()),"actual arm artifact digest differs")
    _same(_read_record(root/"public-known-arm.json",lf=False),prepared.arm.record(),"actual arm record differs")
    baseline_sha, baseline=verify_nominal_physical_ledger(prepared.arm.pair.config,root/"private-nominal-baseline-ledger.jsonl",physical_shock=None)
    require(baseline_sha==KNOWN_BASELINE_LEDGER_SHA256,"actual nominal baseline differs")
    if shocked:
        require(type(prepared.economy) is NominalPhysicalAdapterV1 and _hex(rec["physical_ledger_sha256"])
                and _sha_file(root/"private-nominal-physical-ledger.jsonl")==rec["physical_ledger_sha256"],"actual H physical ledger absent")
    else:
        require(rec["physical_ledger_sha256"] is None and rec["actual_own_fact_sha256"] is None,
                "H0 must be actual no physical/fact")
    world=baseline;stimulus=prepared.stimulus();fact_sha=None;branch=None;null=False;anchor=None;wcount=0;acount=0
    ncut=rec["actual_final_head"];own_cash=baseline.config.initial_participant_cash_minor
    frame_it=iter(_paired_frames(root));anchor_it=iter(_rows(root/"private-known-prior-close-maps.jsonl",30));hold_it=iter(_rows(root/"private-known-hold-decisions.jsonl",180))
    fee_groups=iter(_rows(root/"private-known-own-fee-pages.jsonl",181));cut_rows=[];fee_pages=[]
    declared=next(x for x in fee.genesis().participants if x.participant_id=="entrant")
    replay_principal=ParticipantPrincipal(run_id,"entrant",frozenset(declared.scopes))
    def before(run,next_tick):
        nonlocal anchor,acount
        if not 121<=next_tick<=840 or (next_tick-121)%24:return
        require(run.current_tick==next_tick-1,"independent prior-close boundary")
        mapping={}
        for spec in run.config.instruments:
            q=run.snapshot(spec.instrument_id)
            mapping[spec.instrument_id]=asdict(PriorTradedClose(q.last_price_ticks if q.last_trade_tick is not None else None,q.last_trade_tick,run.current_tick))
        anchor={"market_window":next_tick-120,"boundary":run.current_tick,"mapping":mapping,"sha256":sha(canonical(mapping))}
        _same(next(anchor_it),anchor,"actual independent prior-close map differs");acount+=1
    def capture(run,w,head,head_hash):
        nonlocal wcount,branch,null,fact_sha,world
        require(w==wcount+1 and run.current_tick==120+w and anchor is not None,"actual public sequence differs");wcount=w
        public=asdict(stimulus.next_public(w,run.current_tick))
        q=[];depth=[]
        for spec in run.config.instruments:
            quote=run.snapshot(spec.instrument_id);q.append(asdict(quote))
            bid=run.top_price_depth(spec.instrument_id,Side.BUY);ask=run.top_price_depth(spec.instrument_id,Side.SELL)
            depth.append({"instrument_id":spec.instrument_id,"trading_halted":quote.trading_halted,
                          "bid":asdict(bid) if bid else None,"ask":asdict(ask) if ask else None})
        payload={"market_window":w,"logical_tick":run.current_tick,"market_revision":run.market_revision,
                 "quotes":q,"world":public,"aggregate_top_depth":depth,"prior_traded_close":anchor}
        c={"logical_tick":run.current_tick,"head_sequence":head,"head_sha256":head_hash.hex(),"revision":run.market_revision}
        _same(next(frame_it),{"payload":payload,"cut":c,"public_sha256":sha(canonical(payload))},"actual full public/depth/cut replay differs")
        if (w-1)%4==0:
            n=1+(w-1)//4;fact=stimulus.own_fact(replay_principal,StimulusOrigin(w,run.current_tick,n,run.market_revision))
            fsha=sha(fact) if fact is not None else None
            require((fact is not None)==(shocked and w==145),"independent actual fact release differs")
            if fact is not None:
                require(fact_sha is None and fact==(root/"private-known-own-fact.json").read_bytes(),"actual own fact bytes differ")
                fact_sha=fsha
            decision={"protocol":"marketworld-economic-window-v1","round":n,"observed_revision":run.market_revision,"actions":[]}
            _same(next(hold_it),{"round":n,"market_window":w,"origin_cut":c,"apply_cut":c,"actual_explicit_decision":decision,"decision_bytes_sha256":sha(canonical(decision)),"receipts":[],"own_fact_sha256":fsha,"handoff_kind":"trusted-in-process-explicit-hold"},"actual typed explicit hold/cut differs")
            page=next(fee_groups);_keys(page,{"decision_round","market_window","pages"});require(page["decision_round"]==n and page["market_window"]==w and len(page["pages"])==1,"actual one empty own cut group expected")
            fee_pages.append(page["pages"][0]);cut_rows.append(c)
        if w==144:
            state=stream_state_fingerprint(run)
            if shocked:
                b=AcceptedPhysicalBoundary(run.current_tick,w,36,head,head_hash.hex(),state,run.market_revision)
                branch=prepared.economy.verify_branch(b,root/"private-nominal-physical-ledger.jsonl",rec["physical_ledger_sha256"])
                _same(_read_record(root/"private-known-physical-branch.json",lf=True),_branch_record(branch),"actual verified D5 branch receipt differs")
                stimulus.bind_accepted_branch(branch);world=branch._projection
            else:
                boundary=KnownNullControlBoundary(DurableCut(**c),w,36,state)
                _same(_read_record(root/"private-known-null-boundary.json",lf=True),asdict(boundary),"actual H0 true null boundary differs")
                null=True
    with closing(_HybridReadStore(db)) as store:
        fee.verify_store_opening(store);require(store.verify_hash_chain(run_id),"sealed actual chain invalid")
        recovered=RunManager(store).get_run(run_id)
        head=store.timeline_head_sequence(run_id);last=store.timeline_record(run_id,head,include_trades=False)
        _same(ncut,{"logical_tick":841,"head_sequence":head,"head_sha256":last["event_hash"].hex(),"revision":recovered.market_revision},"actual final durable cut differs")
        require(recovered.current_tick==841 and recovered.status is RunStatus.COMPLETED and stream_state_fingerprint(recovered)==rec["actual_final_state_fingerprint"],"actual recovered terminal differs")
        history=verify_fee_bound_continuous_history(store,fee,"entrant",baseline.history,prepared.roster,_read_record(root/"private-bound-history-report.json",lf=True),
             industries={f.symbol:f.industry for f in baseline.firms},listed_shares={f.symbol:f.shares for f in baseline.firms})
        _same(history.prefix.bars,_read_record(root/"history-bars.json",lf=True),"actual independently replayed historical bars differ")
        require(history.prefix.state_fingerprint==rec["verified_history_state_fingerprint"],"actual history fingerprint differs")
        schedule=verify_carry_actor_refresh_order(store,run_id,prepared.roster,fee.config.seed,840,prefix_only=False)
        _same(schedule,_read_record(root/"private-known-actor-schedule.json",lf=True),"actual actor schedule differs")
        require(sha(canonical(schedule))==rec["actual_actor_schedule_sha256"],"actual actor schedule digest differs")
        tape=_audit_bound_market_tape_with_callbacks(store,fee,"entrant",path=root/"public-market-tape.jsonl",expected_digest=rec["artifact_sha256"]["public-market-tape.jsonl"],capture_extra=capture,before_advance_extra=before)
        require(wcount==720 and acount==30 and len(fee_pages)==180 and (branch is not None)==shocked and null!=shocked and fact_sha==rec["actual_own_fact_sha256"] and tape.terminal_state_fingerprint==rec["actual_final_state_fingerprint"],"full independent public/control replay incomplete")
        require(next(frame_it,None) is None and next(anchor_it,None) is None and next(hold_it,None) is None,"extra public/anchor/hold row")
        terminal_pages=next(fee_groups);_keys(terminal_pages,{"decision_round","market_window","actual_final_tick","pages"})
        require(terminal_pages["decision_round"] is None and terminal_pages["market_window"] is None and terminal_pages["actual_final_tick"]==841 and len(terminal_pages["pages"])==1 and next(fee_groups,None) is None,"terminal own cut group differs")
        fee_pages.append(terminal_pages["pages"][0]);cut_rows.append(ncut)
        # Pre-effect account cut ends exact D7 formal w192: no entrant actions.
        allcut=iter(_rows(root/"private-known-frame-cuts.jsonl",720));pre=None
        for i,fr in enumerate(allcut,1):
            if i==192:pre=fr["cut"]
        require(pre is not None,"pre-effect cut absent")
        with FeeSettlementTraceV2(db,fee) as trace:
            require(trace.identity.verified_head_sequence==head and trace.identity.verified_head_sha256==ncut["head_sha256"],"actual independent fee head differs")
            by_seq={c["head_sequence"]:(c,page) for c,page in zip(cut_rows,fee_pages,strict=True)}
            require(len(by_seq)==181,"actual own cuts reordered")
            cursor=(1,0);pc=None;terminal=None
            seqs=tuple(sorted(set(by_seq)|{pre["head_sequence"]}))
            for c in trace.iter_cuts(seqs):
                own=next(a for a in c.accounts if a.account_id=="entrant")
                require(own.cash_minor==own_cash and own.positions==() and own.reserved_positions==() and own.reserved_cash_minor==0 and own.fee_remainder==0 and own.cumulative_paid_fee_minor==0 and own.cumulative_turnover_minor==0,"actual independent hold account not cash-only")
                if c.sequence==pre["head_sequence"]:
                    require(c.tick==312 and c.event_hash_sha256==pre["head_sha256"],"independent pre-effect paid cut differs")
                    pc=sha(canonical({"accounts":[asdict(a) for a in c.accounts],"trade_count":c.trade_count,"journal_entries":c.journal_entries,"fee_revenue":c.system_fee_revenue_minor}))
                if c.sequence in by_seq:
                    z,page=by_seq[c.sequence];cursor=_fee_page_verify(page,c,cursor,own,fee,z)
                if c.sequence==head:terminal=c
            require(pc is not None and terminal is not None and cursor==(head+1,0),"actual independent cut coverage incomplete")
            paid={"verified_cut_count":181,"verified_own_receipts":0,"positive_paid_receipts":0,"passive_own_receipts":0,"active_own_receipts":0,"actual_entrant_paid_fee_minor":0,"actual_entrant_remainder":0,"actual_system_fee_minor":terminal.system_fee_revenue_minor,
                  "independent_terminal_fee_state_sha256":terminal.independent_fee_state_sha256,"own_receipts_sha256":sha(canonical([]))}
            _same(paid,_read_record(root/"private-known-actual-paid-proof.json",lf=True),"actual host paid proof differs")
            _same(paid,rec["actual_paid"],"actual terminal paid report differs")
            require(tape.terminal_replayed_fee_state_sha256==terminal.independent_fee_state_sha256,"independent actual fee states disagree")
            own_actual=recovered.account("entrant")
            actual_account={"cash_minor":own_actual.cash_minor,"reserved_cash_minor":own_actual.reserved_cash_minor,
                            "positions":dict(own_actual.positions),"reserved_positions":dict(own_actual.reserved_positions),
                            "fee_remainder":own_actual.fee_remainder}
            require(actual_account["cash_minor"]==own_cash and not actual_account["reserved_cash_minor"] and not any(actual_account["positions"].values()) and not any(actual_account["reserved_positions"].values()) and not actual_account["fee_remainder"],"actual recovered hold account differs")
            _same(rec["actual_final_account"],actual_account,"actual reported hold final account differs")
            metrics=derive_paid_windows(_paired_frames(root),store.iter_timeline(run_id,include_trades=True),tuple(sorted(f.symbol for f in baseline.firms)),shocked=shocked,expected_total_trade_count=terminal.trade_count)
        proof={"arm_kind":arm_name,"actual_completed_tick":841,"actual_market_windows":720,"actual_explicit_hold_applications":180,
               "actual_own_actions":0,"actual_own_fills":0,"verified_paid_cut_count":181,"actual_paid_fee_minor":0,"actual_cash_minor":own_cash,
               "actual_independent_system_fee_minor":terminal.system_fee_revenue_minor,"actual_all_history_formal_trades":terminal.trade_count,
               "actual_formal_trades":metrics.formal_trade_count,"actual_formal_volume":metrics.formal_volume,"actual_formal_turnover_minor":metrics.formal_turnover_minor,
               "independently_verified_history_bars_sha256":history.prefix.bars_sha256,"history_counts":history.prefix.counts,
               "semantic_pre_effect_paid_accounts_sha256":pc,"semantic_pre_effect_public_sha256":metrics.prefix_digest,"semantic_pre_effect_actor_sha256":metrics.semantic_actor_prefix_sha256,
               "full_projection_verified":True,"prior_day_maps":30,"H_accepted_physical_branch":shocked,"H0_verified_actual_null_boundary":null,
               "sealed_db_sha256":rec["actual_db_sha256"],"sealed_db_bytes":rec["actual_db_bytes"]}
    return proof,metrics,world.truth,baseline.firms

def actual_verify(args):
    from marketworld.scenarios.public_known_hold_pair import PublicKnownHoldPairV1, prepare_known_hold_pair_genesis
    from marketworld.scenarios.runtime_source_lock_v1 import ExpectedRuntimeArtifactsV1,RuntimeArtifactsV1
    root=args.pair_root.absolute();metrics_path=Path(__file__).with_name("public_known_hold_pair_metrics_v1.py");p=_precommit(args.precommit,args.expected_precommit_sha256,metrics_path)
    inv=_inventory(root,p,args.inventory,args.expected_inventory_sha256)
    pair_raw=(root/"H"/"public-known-pair.json").read_bytes();stim=(root/"H"/"known-stimulus.json").read_bytes();lock=(root/"H"/"source-lock.json").read_bytes()
    require(sha(pair_raw)==p["pair_sha256"] and sha(stim)==p["stimulus_sha256"] and sha(lock)==p["source_lock_sha256"] and all((root/"H0"/n).read_bytes()==x for n,x in (("public-known-pair.json",pair_raw),("known-stimulus.json",stim),("source-lock.json",lock))),"externally fixed pair/stimulus/source bytes differ")
    attempt=_read_record(root/PAIR_ATTEMPT,lf=True)
    _same(attempt,{"version":"marketworld-public-known-hold-pair-engine-runtime-v1","pair_sha256":p["pair_sha256"],"order":["H0","H"],"arm_commitments":{k:v["arm_commitment"] for k,v in p["arms"].items()},"no_reroll":True,"HTTP_session":False,"ranking_eligible":False},"actual pair attempt differs")
    host_pair=_read_record(root/PAIR_EVIDENCE,lf=True)
    require(host_pair["version"]==attempt["version"] and host_pair["pair_sha256"]==p["pair_sha256"] and host_pair["pre_effect_public_actor_summary_prefix_market_windows"]==192 and host_pair["external_independent_causal_verification"]=="pending" and host_pair["HTTP_session"] is False and host_pair["terminal_HTTP_ACK"] is None and host_pair["LLM_participant"] is False and host_pair["ranking_eligible"] is False and host_pair["score_eligible"] is False and host_pair["full_hour_completed"] is False,"actual pair engine evidence differs")
    _same(host_pair["actual_arm_engine_evidence"],{side:_read_record(root/side/EVIDENCE,lf=True) for side in ("H0","H")},"actual pair arm evidence differs")
    hashes={}
    for name in ("public-market-tape.jsonl","private-frozen-public-frames.jsonl","private-known-background-windows.jsonl"):
        h=sha256()
        with (root/"H0"/name).open("rb") as left,(root/"H"/name).open("rb") as right:
            for _ in range(192):
                a,b=left.readline(MAX_ROW+1),right.readline(MAX_ROW+1)
                require(0<len(a)<=MAX_ROW and a==b,"actual host pre-effect artifact prefix differs");h.update(a)
        hashes[name]=h.hexdigest()
    _same(host_pair["pre_effect_prefix_artifact_sha256"],hashes,"actual host pair prefix digest differs")
    pair=PublicKnownHoldPairV1(pair_raw,p["pair_sha256"],stim,p["source_lock_sha256"],ExpectedRuntimeArtifactsV1(**p["source_artifacts"]))
    artifacts=RuntimeArtifactsV1(args.source_zip,args.host_wheel,args.wheelhouse,args.runtime_hash_lock)
    prepared={}
    for side in ("H0","H"):
        a=p["arms"][side];r=root/side
        prepared[side]=prepare_known_hold_pair_genesis(pair,side,source_lock_bytes=lock,source_artifacts=artifacts,
            manifest_bytes=(r/"market-manifest.json").read_bytes(),manifest_sha256=a["manifest_sha256"],
            edition_bytes=(r/"fee-edition.json").read_bytes(),edition_sha256=a["fee_edition_sha256"])
        require(prepared[side].arm.commitment==a["arm_commitment"],"independently derived actual arm commitment differs")
    h0,m0,t0,f0=verify_arm(root/"H0",prepared["H0"],p,"H0");h,m,t,f=verify_arm(root/"H",prepared["H"],p,"H")
    for key in ("independently_verified_history_bars_sha256","history_counts","semantic_pre_effect_paid_accounts_sha256","semantic_pre_effect_public_sha256","semantic_pre_effect_actor_sha256"):
        _same(h[key],h0[key],"independent pre-effect pair evidence differs")
    require(f==f0,"actual issuer universe differs")
    cmd=pair.stimulus_plan().physical_command
    require(cmd is not None and cmd.target_kind=="industry" and cmd.target=="materials","exact public known target differs")
    target=tuple(sorted(firm.symbol for firm in f if firm.industry==cmd.target))
    require(len(target)==4 and len(set(target))==4 and set(target)<set(m.symbols),"exact distinct typed direct target basket required")
    market=paired_report(m,m0,target);physical=check_truth_pair(t,t0,m.symbols,target)
    require(_inventory(root,p,args.inventory,args.expected_inventory_sha256)==inv,"verification modified actual retained files")
    return {"version":VERSION,"status":"independent-actual-public-known-pair-verified-unranked","pair_sha256":p["pair_sha256"],"precommit_sha256":args.expected_precommit_sha256,"inventory_sha256":args.expected_inventory_sha256,
            "public_known_seed":KNOWN,"H":h,"H0":h0,"actual_market_causal_model_contrast":market,"actual_nominal_physical_flow_contrast":physical,
            "ranking_eligible":False,"score_eligible":False,"HTTP_session":False,"terminal_HTTP_ACK":None,"LLM_participant":False,"full_hour_completed":False,
            "scope":"one actual known-seed matched deterministic model engineering causal response; full projection means chain/action order/quote/tape/all-account settlement, not regeneration of every background policy choice; post-effect role summaries are hash-bound diagnostics; no blind or real-world generalization"}
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("pair-root","precommit","inventory","source-zip","host-wheel","wheelhouse","runtime-hash-lock","output"):ap.add_argument("--"+name,type=Path,required=True)
    for name in ("expected-precommit-sha256","expected-inventory-sha256"):ap.add_argument("--"+name,required=True)
    a=ap.parse_args()
    out=_external_paths(a)
    report=actual_verify(a)
    require(_external_paths(a)==out,"external output path changed during replay")
    with out.open("xb") as f:f.write(canonical(report)+b"\n")
if __name__=="__main__":main()
