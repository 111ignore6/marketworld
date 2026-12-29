"""External read-only exact native public study slot verifier, source-only.

Uses previously qualified base custody/paid metrics and replay primitives, new
four-slot immutable typed admission, and an independently implemented actor
policy reconstruction. Neither this module nor its CLI selects a research seed
or launches a submitted market. Requires separately committed actual artifacts.
"""
from __future__ import annotations
import argparse
from contextlib import closing
from dataclasses import asdict
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path

from verify_public_known_hold_pair_v1 import (
    _hex,_keys,_read_record,_rows,_same,_sha_file,_safe,_paired_frames,
    _branch_record,_fee_page_verify,MAX_ROW,
)
from public_known_hold_pair_metrics_v1 import canonical,sha,require,derive_paid_windows,paired_report,check_truth_pair
from endogenous_actor_replay_v1 import verify_actor_timeline

PROFILE="endogenous-public-value-v1"
HOST_VERSION="endogenous-public-study-hold-slot-runtime-v2"
VERSION="endogenous-public-study-independent-evidence-v2"
INVENTORY_VERSION="endogenous-public-study-native-slot-inventory-v2"
TARGET=("F01","F06","F11","F16")
DB="full.sqlite3"
PAIR_ATTEMPT="public-study-slot-attempt.json"
PAIR_EVIDENCE="private-endogenous-slot-engine-evidence.json"
EVIDENCE="private-endogenous-arm-engine-evidence.json"
SAFE_HOST="safe-endogenous-slot-engine-status.json"
COMMON_ARTIFACTS={"public-market-tape.jsonl","private-frozen-public-frames.jsonl","private-known-background-windows.jsonl",
"private-known-prior-close-maps.jsonl","private-known-hold-decisions.jsonl","private-known-own-fee-pages.jsonl",
"private-known-frame-cuts.jsonl","public-study-cohort.json","public-study-design.json","public-study-template.json",
"public-study-arm.json","study-stimulus.json","source-lock.json","market-manifest.json","fee-edition.json",
"private-nominal-baseline-ledger.jsonl","history-bars.json","private-bound-history-report.json",
"private-known-actor-schedule.json","private-known-role-sizing-audit.json","private-known-actual-paid-proof.json",
"private-endogenous-actor-audit.json"}
SHOCK_ARTIFACTS={"private-known-physical-branch.json","private-known-own-fact.json","private-nominal-physical-ledger.jsonl"}
NULL_ARTIFACTS={"private-known-null-boundary.json"}
BUNDLE=("verify_endogenous_public_study_v2.py","endogenous_actor_replay_v1.py","verify_public_known_hold_pair_v1.py")
METRIC="public_known_hold_pair_metrics_v1.py"

def verifier_bundle(root:Path):
    paths={n:root/n for n in BUNDLE}
    for p in paths.values():_safe(p)
    return sha(canonical({n:_sha_file(p) for n,p in paths.items()}))

def _outside(args,root):
    for name in ("design","cohort","inventory","template","source_lock","source_zip","host_wheel","wheelhouse","runtime_hash_lock"):
        path=getattr(args,name).absolute();_safe(path,directory=name=="wheelhouse")
        require(not path.resolve(strict=True).is_relative_to(root),"external pinned input inside retained slot")
    output=args.output.absolute();_safe(output.parent,directory=True)
    path=output.parent.resolve(strict=True)/output.name
    require(not path.is_relative_to(root),"output inside retained slot")
    try:output.lstat()
    except FileNotFoundError:pass
    else:raise ValueError("output must be new")
    return path

def _inventory(root,cohort,slot,path,expected):
    require(_hex(expected) and _sha_file(path)==expected,"external slot inventory SHA differs")
    inv=_read_record(path,lf=False);_keys(inv,{"version","cohort_sha256","slot","actual_host_exit_code","files"})
    require(inv["version"]==INVENTORY_VERSION and inv["cohort_sha256"]==cohort and type(inv["slot"]) is int
            and inv["slot"]==slot and type(inv["actual_host_exit_code"]) is int and inv["actual_host_exit_code"]==0,
            "actual external host exit/inventory identity mismatch")
    expected_files={PAIR_EVIDENCE,PAIR_ATTEMPT,SAFE_HOST}
    for k in ("H0","H"):
        expected_files|={k+"/"+x for x in COMMON_ARTIFACTS|{DB,EVIDENCE}|(SHOCK_ARTIFACTS if k=="H" else NULL_ARTIFACTS)}
    _safe(root,directory=True)
    actual=set()
    dirs=set()
    for entry in root.rglob("*"):
        if entry.is_dir():
            _safe(entry,directory=True);dirs.add(entry.relative_to(root).as_posix());continue
        _safe(entry);actual.add(entry.relative_to(root).as_posix())
    require(dirs=={"H0","H"} and actual==expected_files==set(inv["files"]),"actual retained slot inventory coverage differs")
    for name,v in inv["files"].items():
        _keys(v,{"bytes","sha256"});q=root/name
        require(type(v["bytes"]) is int and 0<v["bytes"]==q.stat().st_size and _hex(v["sha256"])
                and _sha_file(q)==v["sha256"],"actual retained slot artifact differs")
    return inv

def nominal_binding(market,physical,contrast,h_truth,h0_truth):
    """Freeze seller component rows, including offset-cancelling changes, and nominal sign."""
    r=market["periods"]["after_public"]["target"]["reference_paired_return_delta_bps"]
    ref=Fraction(r["numerator"],r["denominator"])
    seller={};rows=[]
    for role,truth in (("H0",h0_truth),("H",h_truth)):
        for symbol in TARGET:
            for day in range(8,18):
                ledger=truth[120+day];require(ledger.day==120+day,"actual nominal seller day differs")
                f=next(x for x in ledger.flows if x.symbol==symbol)
                row={"role":role,"symbol":symbol,"day":day,"produced_units":f.output_produced_units,
                     "paid_final_units":f.final_sold_units,"paid_intercompany_units":f.internal_sold_units,
                     "paid_final_minor":f.final_receipts_minor,"paid_intercompany_minor":f.internal_receipts_minor}
                require(all(type(v) is int and v>=0 for k,v in row.items() if k not in ("role","symbol","day"))
                        and all((row[q]==0)==(row[p]==0) and row[p]>=row[q] for q,p in (
                            ("paid_final_units","paid_final_minor"),("paid_intercompany_units","paid_intercompany_minor"))),
                        "actual supplier paid quantity/payment contradiction")
                seller[role,symbol,day]=row;rows.append(row)
    delta=physical["periods"]["whole_effective"]["H_minus_H0"]["target"]
    qty=delta["internal_sold_units"]+delta["final_sold_units"]
    payments=delta["internal_receipts_minor"]+delta["final_receipts_minor"]
    qkeys=("paid_final_units","paid_intercompany_units");pkeys=("paid_final_minor","paid_intercompany_minor")
    qd=pd=False;rq=rp=0
    for symbol in TARGET:
        for day in range(8,18):
            h,h0=seller["H",symbol,day],seller["H0",symbol,day]
            qd|=any(h[k]!=h0[k] for k in qkeys);pd|=any(h[k]!=h0[k] for k in pkeys)
            rq+=sum(h[k]-h0[k] for k in qkeys);rp+=sum(h[k]-h0[k] for k in pkeys)
    frozen=Fraction(contrast.reference_numerator,contrast.reference_denominator)
    require(ref==frozen and qty==rq==contrast.paid_quantity_delta and payments==rp==contrast.paid_payment_minor_delta
            and qd==contrast.quantity_diverged and pd==contrast.payment_diverged
            and sha(canonical(rows))==contrast.seller_rows_sha256,
            "actual verified nominal reference/seller paid flows differ from external frozen contrast")
    bound=abs(ref)>=10 and qd and pd
    value=market["periods"]["after_public"]["target"]["paired_return_delta_bps"]
    paid=None if value is None else Fraction(value["numerator"],value["denominator"])
    direction=(1 if ref>0 else -1) if bound else None
    signed=None if direction is None or paid is None else direction*paid
    return {"binding":bound,"frozen_reference_delta_bps":{"numerator":ref.numerator,"denominator":ref.denominator},
            "nominal_paid_quantity_delta":qty,"nominal_paid_payment_minor_delta":payments,
            "actual_quantity_component_divergence":qd,"actual_payment_component_divergence":pd,
            "actual_seller_rows_sha256":sha(canonical(rows)),
            "frozen_direction":direction,"actual_signed_paid_delta_bps":None if signed is None else {"numerator":signed.numerator,"denominator":signed.denominator},
            "actual_complete_paired_target_paid_support":paid is not None,
            "primary_success":bool(bound and signed is not None and signed>=10)}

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
    from marketworld.scenarios.endogenous_public_study_formal_v2 import StudyNullControlBoundary
    from marketworld.scenarios.public_study_cohort_v2 import PreparedPublicStudyGenesisV2
    from marketworld.scenarios.stimulus_projection import StimulusOrigin
    from marketworld.storage.hybrid_recovery import _HybridReadStore
    require(type(prepared) is PreparedPublicStudyGenesisV2 and prepared.arm.kind==arm_name,"exact prepared public study arm required")
    fee=prepared.fee;run_id=fee.config.run_id;shocked=prepared.arm.has_physical;db=root/DB
    rec=_read_record(root/EVIDENCE,lf=True)
    require(rec["version"]==HOST_VERSION and rec["external_independent_causal_verification"]=="pending"
            and rec["cohort_sha256"]==p["cohort_sha256"] and rec["slot"]==p["slot"] and rec["arm_kind"]==arm_name and rec["arm_commitment"]==prepared.arm.commitment
            and rec["source_lock_sha256"]==p["source_lock_sha256"] and rec["public_study_seed"]==prepared.arm.nominal.material.seed
            and rec["manifest_sha256"]==p["arms"][arm_name]["manifest_sha256"]
            and rec["fee_edition_sha256"]==p["arms"][arm_name]["fee_edition_sha256"]
            and rec["actor_profile"]==PROFILE and rec["external_endogenous_actor_intent_replay"]=="pending"
            and rec["common_stimulus_is_private_commitment_material_not_H0_action"] is True
            and rec["actual_market_windows"]==720 and rec["actual_explicit_hold_decisions"]==180
            and rec["actual_in_process_fee_cut_groups"]==181 and rec["actual_final_tick"]==841
            and rec["actual_engine_recovery_verified"] is True and rec["HTTP_session"] is False
            and rec["LLM_participant"] is False and rec["terminal_HTTP_ACK"] is None and rec["full_hour_completed"] is False
            and rec["ranking_eligible"] is False and rec["score_eligible"] is False
            and _sha_file(db)==rec["actual_db_sha256"] and db.stat().st_size==rec["actual_db_bytes"],"actual arm identity/coverage/scope differs")
    _same(rec["actual_verified_runtime"],asdict(prepared.verified_runtime),"host source admission differs")
    require(all(type(rec[k]) is int and 0<rec[k]<=2**30 for k in ("actual_db_bytes","peak_sampled_process_rss_bytes","peak_sampled_arm_workspace_bytes")),"actual sampled arm resource ceiling")
    expected_map=COMMON_ARTIFACTS|(SHOCK_ARTIFACTS if shocked else NULL_ARTIFACTS)
    require(set(rec["artifact_sha256"])==expected_map and all(_sha_file(root/n)==v for n,v in rec["artifact_sha256"].items()),"actual arm artifact digest differs")
    _same(_read_record(root/"public-study-arm.json",lf=False),prepared.arm.record(),"actual arm record differs")
    baseline_sha, baseline=verify_nominal_physical_ledger(prepared.arm.config,root/"private-nominal-baseline-ledger.jsonl",physical_shock=None)
    require(baseline_sha==prepared.arm.nominal.baseline_ledger_sha256,"actual nominal baseline differs")
    if shocked:
        require(type(prepared.economy) is NominalPhysicalAdapterV1 and _hex(rec["physical_ledger_sha256"])
                and _sha_file(root/"private-nominal-physical-ledger.jsonl")==rec["physical_ledger_sha256"]==prepared.arm.nominal.shocked_ledger_sha256,"actual H physical ledger absent")
    else:
        require(rec["physical_ledger_sha256"] is None and rec["actual_own_fact_sha256"] is None,
                "H0 must be actual no physical/fact")
    world=baseline;stimulus=prepared.stimulus();fact_sha=None;branch=None;null=False;anchor=None;wcount=0;acount=0
    ncut=rec["actual_final_head"];own_cash=baseline.config.initial_participant_cash_minor
    frame_it=iter(_paired_frames(root));anchor_it=iter(_rows(root/"private-known-prior-close-maps.jsonl",30));hold_it=iter(_rows(root/"private-known-hold-decisions.jsonl",180))
    fee_groups=iter(_rows(root/"private-known-own-fee-pages.jsonl",181));cut_rows=[];fee_pages=[];formal_rows=[]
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
        view=stimulus.next_public(w,run.current_tick);formal_rows.append(view);public=asdict(view)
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
                require(branch.candidate_ledger_sha256==prepared.arm.nominal.shocked_ledger_sha256,"actual physical branch differs from frozen slot")
                _same(_read_record(root/"private-known-physical-branch.json",lf=True),_branch_record(branch),"actual verified D5 branch receipt differs")
                stimulus.bind_accepted_branch(branch);world=branch._projection
            else:
                boundary=StudyNullControlBoundary(DurableCut(**c),w,36,state)
                _same(_read_record(root/"private-known-null-boundary.json",lf=True),asdict(boundary),"actual H0 true null boundary differs")
                null=True
    with closing(_HybridReadStore(db)) as store:
        fee.verify_store_opening(store);require(store.verify_hash_chain(run_id),"sealed actual chain invalid")
        recovered=RunManager(store).get_run(run_id)
        head=store.timeline_head_sequence(run_id);last=store.timeline_record(run_id,head,include_trades=False)
        _same(ncut,{"logical_tick":841,"head_sequence":head,"head_sha256":last["event_hash"].hex(),"revision":recovered.market_revision},"actual final durable cut differs")
        require(recovered.current_tick==841 and recovered.status is RunStatus.COMPLETED and stream_state_fingerprint(recovered)==rec["actual_final_state_fingerprint"],"actual recovered terminal differs")
        history_report=_read_record(root/"private-bound-history-report.json",lf=True)
        history=verify_fee_bound_continuous_history(store,fee,"entrant",baseline.history,prepared.roster,history_report,
             industries={f.symbol:f.industry for f in baseline.firms},listed_shares={f.symbol:f.shares for f in baseline.firms},endogenous_profile=True)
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
        allcut=iter(_rows(root/"private-known-frame-cuts.jsonl",720));pre=None;prepublic=None
        for i,fr in enumerate(allcut,1):
            if i==192:pre=fr["cut"]
            if i==240:prepublic=fr["cut"]
        require(pre is not None and prepublic is not None,"pre-effect/prepublic paid cut absent")
        with FeeSettlementTraceV2(db,fee) as trace:
            require(trace.identity.verified_head_sequence==head and trace.identity.verified_head_sha256==ncut["head_sha256"],"actual independent fee head differs")
            by_seq={c["head_sequence"]:(c,page) for c,page in zip(cut_rows,fee_pages,strict=True)}
            require(len(by_seq)==181,"actual own cuts reordered")
            cursor=(1,0);pc=None;public_pc=None;terminal=None
            seqs=tuple(sorted(set(by_seq)|{pre["head_sequence"],prepublic["head_sequence"]}))
            for c in trace.iter_cuts(seqs):
                own=next(a for a in c.accounts if a.account_id=="entrant")
                require(own.cash_minor==own_cash and own.positions==() and own.reserved_positions==() and own.reserved_cash_minor==0 and own.fee_remainder==0 and own.cumulative_paid_fee_minor==0 and own.cumulative_turnover_minor==0,"actual independent hold account not cash-only")
                if c.sequence==pre["head_sequence"]:
                    require(c.tick==312 and c.event_hash_sha256==pre["head_sha256"],"independent pre-effect paid cut differs")
                    pc=sha(canonical({"accounts":[asdict(a) for a in c.accounts],"trade_count":c.trade_count,"journal_entries":c.journal_entries,"fee_revenue":c.system_fee_revenue_minor}))
                if c.sequence==prepublic["head_sequence"]:
                    require(c.tick==360 and c.event_hash_sha256==prepublic["head_sha256"],"independent prepublic paid cut differs")
                    public_pc=sha(canonical({"accounts":[asdict(a) for a in c.accounts],"trade_count":c.trade_count,"journal_entries":c.journal_entries,"fee_revenue":c.system_fee_revenue_minor}))
                if c.sequence in by_seq:
                    z,page=by_seq[c.sequence];cursor=_fee_page_verify(page,c,cursor,own,fee,z)
                if c.sequence==head:terminal=c
            require(pc is not None and public_pc is not None and terminal is not None and cursor==(head+1,0),"actual independent cut coverage incomplete")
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
        actor_audit=_read_record(root/"private-endogenous-actor-audit.json",lf=True)
        require(rec["endogenous_actor_audit_sha256"]==_sha_file(root/"private-endogenous-actor-audit.json"),"actual actor audit digest differs")
        actor_result=verify_actor_timeline(store,fee,prepared.roster,baseline.history,tuple(formal_rows),
            {f.symbol:f.industry for f in baseline.firms},{f.symbol:f.shares for f in baseline.firms},actor_audit,
            _read_record(root/"private-known-role-sizing-audit.json",lf=False),host_history_audit=history_report["endogenous_actor_audit"],
            host_background_rows=_rows(root/"private-known-background-windows.jsonl",720))
        cov=actor_result["actual_paid_coverage"]
        require(actor_result["independent_actor_replay_state_fingerprint"]==tape.terminal_state_fingerprint
                and actor_result["independent_actor_replay_fee_state_sha256"]==terminal.independent_fee_state_sha256
                and actor_result["actual_terminal_sequence"]==head
                and cov["formal_paid_trades"]==metrics.formal_trade_count
                and cov["formal_paid_shares"]==metrics.formal_volume
                and cov["formal_paid_turnover_minor"]==metrics.formal_turnover_minor,"actor replay and independent paid/terminal proofs disagree")
        proof={"arm_kind":arm_name,"actual_completed_tick":841,"actual_market_windows":720,"actual_explicit_hold_applications":180,
               "actual_own_actions":0,"actual_own_fills":0,"verified_paid_cut_count":181,"actual_paid_fee_minor":0,"actual_cash_minor":own_cash,
               "actual_independent_system_fee_minor":terminal.system_fee_revenue_minor,"actual_all_history_formal_trades":terminal.trade_count,
               "actual_formal_trades":metrics.formal_trade_count,"actual_formal_volume":metrics.formal_volume,"actual_formal_turnover_minor":metrics.formal_turnover_minor,
               "independently_verified_history_bars_sha256":history.prefix.bars_sha256,"history_counts":history.prefix.counts,
               "semantic_pre_effect_paid_accounts_sha256":pc,"semantic_pre_effect_public_sha256":metrics.prefix_digest,"semantic_pre_effect_actor_sha256":metrics.semantic_actor_prefix_sha256,
               "semantic_pre_public_paid_accounts_sha256":public_pc,
               "semantic_pre_public_full_projection_sha256":sha(canonical([asdict(x) for x in formal_rows[:240]])),
               "full_projection_verified":True,"external_endogenous_actor_intent_replay_verified":True,"actual_actor_replay":actor_result,
               "peak_sampled_process_rss_bytes":rec["peak_sampled_process_rss_bytes"],"peak_sampled_arm_workspace_bytes":rec["peak_sampled_arm_workspace_bytes"],
               "prior_day_maps":30,"H_accepted_physical_branch":shocked,"H0_verified_actual_null_boundary":null,
               "sealed_db_sha256":rec["actual_db_sha256"],"sealed_db_bytes":rec["actual_db_bytes"]}
    return proof,metrics,world.truth,baseline.firms


def pre_public_semantics(h,h0):
    a=h["actual_actor_replay"]["semantic_actual_checkpoints"];a0=h0["actual_actor_replay"]["semantic_actual_checkpoints"]
    _same(a["312"],a0["312"],"independent exact pre-effect actor/public-input/action digest differs")
    prepub={"through_market_window":240,"through_logical_tick":360,
            "full_public_projection_equal":h["semantic_pre_public_full_projection_sha256"]==h0["semantic_pre_public_full_projection_sha256"],
            "actor_visible_information_equal":a["360"]["actor_information_sha256"]==a0["360"]["actor_information_sha256"],
            "actor_candidate_and_submission_audit_equal":a["360"]["actor_audit"]==a0["360"]["actor_audit"],
            "actual_semantic_action_tape_equal":a["360"]["actual_semantic_action_tape_sha256"]==a0["360"]["actual_semantic_action_tape_sha256"],
            "actual_paid_account_cut_equal":h["semantic_pre_public_paid_accounts_sha256"]==h0["semantic_pre_public_paid_accounts_sha256"]}
    if prepub["actor_visible_information_equal"]:
        require(prepub["actor_candidate_and_submission_audit_equal"] and prepub["actual_semantic_action_tape_equal"]
                and prepub["actual_paid_account_cut_equal"],"same observable information and RNG but pre-public actor/paid semantic divergence")
    return prepub

def actual_verify(args):
    from marketworld.scenarios.public_study_cohort_v2 import PublicStudyDesignV2,PublicStudyCohortV2,prepare_study_genesis
    from marketworld.scenarios.runtime_source_lock_v1 import RuntimeArtifactsV1
    require(type(args.slot) is int and args.slot in (1,2,3,4) and _hex(args.design_sha256) and _hex(args.cohort_sha256),
            "strict external cohort/slot identity")
    root=args.slot_root.absolute();_safe(root,directory=True);root=root.resolve(strict=True)
    require(root.name==f"slot-{args.slot:02d}" and root.parent.name==f"cohort-{args.cohort_sha256}",
            "noncanonical retained slot root")
    _outside(args,root)
    design=PublicStudyDesignV2(args.design.read_bytes(),args.design_sha256)
    design_rec=design.record()
    bundle=Path(__file__).resolve(strict=True).parent
    require(verifier_bundle(bundle)==design_rec["independent_verifier_sha256"]
            and _sha_file(bundle/METRIC)==design_rec["metric_sha256"],"exact external verifier/metric bundle differs")
    cohort=PublicStudyCohortV2.from_bytes(args.cohort.read_bytes(),args.cohort_sha256,design=design,template=args.template.read_bytes())
    lock=args.source_lock.read_bytes();require(sha(lock)==cohort.source_lock_sha256,"actual external source lock differs")
    inv=_inventory(root,args.cohort_sha256,args.slot,args.inventory,args.inventory_sha256)
    slot=cohort.slots[args.slot-1]
    p={"cohort_sha256":args.cohort_sha256,"slot":args.slot,"source_lock_sha256":cohort.source_lock_sha256,
       "arms":{k:{"arm_commitment":cohort.arm(args.slot,k).commitment,"manifest_sha256":slot.common_manifest_sha256,
                   "fee_edition_sha256":slot.edition_sha256(k)} for k in ("H0","H")}}
    require(p["arms"]["H0"]["fee_edition_sha256"]!=p["arms"]["H"]["fee_edition_sha256"]
            and p["arms"]["H0"]["arm_commitment"]!=p["arms"]["H"]["arm_commitment"],"matched/distinct arm fee identity differs")
    expected_attempt={"version":HOST_VERSION,"cohort_sha256":args.cohort_sha256,"slot":args.slot,"order":["H0","H"],
                      "arm_commitments":{k:v["arm_commitment"] for k,v in p["arms"].items()},"no_reroll":True,
                      "HTTP_session":False,"ranking_eligible":False}
    _same(_read_record(root/PAIR_ATTEMPT,lf=True),expected_attempt,"actual exact attempted slot identity differs")
    actual_arms={k:_read_record(root/k/EVIDENCE,lf=True) for k in ("H0","H")}
    host_pair=_read_record(root/PAIR_EVIDENCE,lf=True)
    hashes={}
    for name in ("public-market-tape.jsonl","private-frozen-public-frames.jsonl","private-known-background-windows.jsonl"):
        h=sha256()
        with (root/"H0"/name).open("rb") as left,(root/"H"/name).open("rb") as right:
            for _ in range(192):
                a,b=left.readline(MAX_ROW+1),right.readline(MAX_ROW+1)
                require(0<len(a)<=MAX_ROW and a==b,"actual host prefix differs");h.update(a)
        hashes[name]=h.hexdigest()
    _same(host_pair,{"version":HOST_VERSION,"cohort_sha256":args.cohort_sha256,"slot":args.slot,
         "arm_commitments":expected_attempt["arm_commitments"],"actual_arm_engine_evidence":actual_arms,
         "pre_effect_public_actor_summary_prefix_market_windows":192,"pre_effect_prefix_artifact_sha256":hashes,
         "matched_history_actor_audit_verified":True,"external_independent_causal_verification":"pending",
         "external_endogenous_actor_intent_replay":"pending","HTTP_session":False,"terminal_HTTP_ACK":None,
         "LLM_participant":False,"ranking_eligible":False,"score_eligible":False,"full_hour_completed":False},
         "actual slot host evidence differs")
    _same(_read_record(root/SAFE_HOST,lf=True),{"version":HOST_VERSION,"cohort_sha256":args.cohort_sha256,"slot":args.slot,
          "host_status":"completed-engineering-only","actual_completed_arms":["H0","H"],
          **{field:{k:v[field] for k,v in actual_arms.items()} for field in ("actual_market_windows","actual_explicit_hold_decisions",
             "actual_db_bytes","peak_sampled_process_rss_bytes","peak_sampled_arm_workspace_bytes")},
          "external_independent_causal_verification":"pending","external_endogenous_actor_intent_replay":"pending",
          "ranking_eligible":False,"score_eligible":False,"full_hour_completed":False},"safe host engineering status differs")
    artifacts=RuntimeArtifactsV1(args.source_zip,args.host_wheel,args.wheelhouse,args.runtime_hash_lock)
    prepared={}
    for side in ("H0","H"):
        arm=cohort.arm(args.slot,side);r=root/side
        for name,raw in (("public-study-cohort.json",cohort.raw),("public-study-design.json",design.raw),
             ("public-study-template.json",cohort.template),("source-lock.json",lock),
             ("study-stimulus.json",arm.stimulus_plan().canonical_bytes())):
            require((r/name).read_bytes()==raw,"actual exact external slot/arm input bytes differ")
        prepared[side]=prepare_study_genesis(cohort,args.slot,side,source_lock_bytes=lock,source_artifacts=artifacts,
             manifest_bytes=(r/"market-manifest.json").read_bytes(),edition_bytes=(r/"fee-edition.json").read_bytes())
        require(prepared[side].arm.commitment==p["arms"][side]["arm_commitment"],"regenerated exact arm commitment differs")
    require(prepared["H0"].roster==prepared["H"].roster and prepared["H0"].fee.manifest_bytes==prepared["H"].fee.manifest_bytes
            and prepared["H0"].fee.edition_bytes!=prepared["H"].fee.edition_bytes,"matched regenerated genesis differs")
    h0,m0,t0,f0=verify_arm(root/"H0",prepared["H0"],p,"H0");h,m,t,f=verify_arm(root/"H",prepared["H"],p,"H")
    for key in ("independently_verified_history_bars_sha256","history_counts","semantic_pre_effect_paid_accounts_sha256",
                "semantic_pre_effect_public_sha256","semantic_pre_effect_actor_sha256"):
        _same(h[key],h0[key],"independent preeffect actual pair evidence differs")
    _same(_read_record(root/"H0"/"private-bound-history-report.json",lf=True)["endogenous_actor_audit"],
          _read_record(root/"H"/"private-bound-history-report.json",lf=True)["endogenous_actor_audit"],
          "independently verified historical actor audit differs")
    require(f==f0,"actual issuer universe differs")
    cmd=prepared["H"].arm.stimulus_plan().physical_command
    require(cmd is not None and cmd.target_kind=="industry" and cmd.target=="materials","exact typed physical target differs")
    target=tuple(sorted(firm.symbol for firm in f if firm.industry==cmd.target))
    require(target==TARGET,"exact frozen four target issuers differ")
    market=paired_report(m,m0,target);physical=check_truth_pair(t,t0,m.symbols,target)
    market["pre_public_semantics"]=pre_public_semantics(h,h0)
    binding=nominal_binding(market,physical,slot.nominal.contrast,t,t0)
    liq={}
    for side,proof in (("H0",h0),("H",h)):
        per=proof["actual_actor_replay"]["actual_paid_coverage"]["periods"]
        liq[side]={name:{"target_all_days_paid":per[name]["target_all_days_paid"],
                        "target_all_75_percent_blocks":per[name]["target_all_75_percent_blocks"]}
                   for name in ("after_public","recovery")}
    liq["separate_all_arm_all_phase_screen"]=all(all(x.values()) for side in ("H0","H") for x in liq[side].values())
    liq["does_not_select_or_replace_slots"]=True
    require(_inventory(root,args.cohort_sha256,args.slot,args.inventory,args.inventory_sha256)==inv,
            "independent replay modified actual sealed slot")
    return {"version":VERSION,"status":"independent-actual-public-study-slot-verified-unranked",
            "cohort_sha256":args.cohort_sha256,"design_sha256":args.design_sha256,"inventory_sha256":args.inventory_sha256,
            "slot":args.slot,"public_study_seed":slot.nominal.material.seed,"H":h,"H0":h0,
            "actual_market_causal_model_contrast":market,"actual_nominal_physical_flow_contrast":physical,
            "actual_nominal_binding":binding,"primary_success":binding["primary_success"],"liquidity_diagnostic":liq,
            "ranking_eligible":False,"score_eligible":False,"HTTP_session":False,"terminal_HTTP_ACK":None,
            "LLM_participant":False,"full_hour_completed":False,
            "scope":"one fixed prospective public-seed 20/100 matched deterministic model pair, independently reprocessed actual 840 ticks/all roles, physical/public/cut/fee/paid and order replay; absent support and contrary effect retained, not judged technical failure; no formal rank, blind skill, real-time hour or real-world generalization"}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for n in ("slot-root","design","cohort","inventory","template","source-lock","source-zip","host-wheel","wheelhouse","runtime-hash-lock","output"):
        ap.add_argument("--"+n,type=Path,required=True)
    for n in ("design-sha256","cohort-sha256","inventory-sha256"):ap.add_argument("--"+n,required=True)
    ap.add_argument("--slot",type=int,required=True)
    args=ap.parse_args()
    root=args.slot_root.absolute();_safe(root,directory=True);root=root.resolve(strict=True)
    out=_outside(args,root)
    report=actual_verify(args)
    require(_outside(args,root)==out,"external output path changed during replay")
    with out.open("xb") as f:f.write(canonical(report)+b"\n")

if __name__=="__main__":main()
