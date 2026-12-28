"""Independent full actual H-only maker-center diagnostic verifier.

Exact prior public-known H/H0 safe observations are immutable archive anchors.
Replays ONLY the newly retained sealed actual H-mask database to independently
validate tape, typed hold, fees, public projection and maker changed seam.
No market creation; no old raw DB reconstruction/claim.
"""
from __future__ import annotations
import argparse
from contextlib import closing
from dataclasses import asdict
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from typing import Any
import public_known_hold_pair_verifier_v1 as base
from public_known_hold_pair_metrics_v1 import canonical,sha,require,derive_paid_windows,check_truth_pair,PERIODS,_ratio
import public_known_maker_center_metrics_v1 as compare
from public_known_maker_center_metrics_v1 import TARGET,OTHER,SYMBOLS

PRECOMMIT="marketworld-public-known-maker-center-ablation-external-precommit-v1"
INVENTORY="marketworld-public-known-maker-center-ablation-retained-inventory-v1"
VERSION="marketworld-public-known-maker-center-ablation-independent-evidence-v1"
HOST_SOURCE="f807da5a6dd4ced4bc87ba3072a43de9f44025eb"
HOST_TREE="be9041189658aaed17ef486aa34cc4adf4676b17"
MAKER_VERSION="marketworld-public-known-maker-center-runtime-v1"
BASE_METRICS_SHA="72b23955ef336167e39181b87328d5b7dad46dde28adc215e92e9f88c702a770"
BASE_VERIFIER_SHA="2ba88b5efaea90ab69f8aede64e6e13e8a821ce2986e01cdde8fed935481712a"
STIMULUS="2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
PREREG="e14a341710bf877e3ee0f7511cee369b967a3204"
KNOWN=base.KNOWN
COMMON_ARTIFACTS=base.COMMON_ARTIFACTS
SHOCK_ARTIFACTS=base.SHOCK_ARTIFACTS
NULL_ARTIFACTS=base.NULL_ARTIFACTS
MASK_ARTIFACTS={"private-known-maker-center-plan.json","private-known-maker-center-windows.jsonl"}
DB=base.DB;EVIDENCE=base.EVIDENCE
_read_record=base._read_record;_rows=base._rows;_same=base._same;_keys=base._keys
_sha_file=base._sha_file;_safe=base._safe;_hex=base._hex
_paired_frames=base._paired_frames;_branch_record=base._branch_record;_fee_page_verify=base._fee_page_verify
ATTEMPT="public-known-maker-center-attempt.json";HOST_EVIDENCE="private-known-maker-center-engine-evidence.json"

def _external_paths(args):
    output=base._external_paths(args);root=args.pair_root.resolve(strict=True)
    for p in (args.archived_safe_result,args.maker_center_plan):
        _safe(p.absolute());require(not p.resolve(strict=True).is_relative_to(root),"external anchor/plan must be outside immutable pair root")
    return output

def _precommit(args):
    require(_sha_file(args.precommit)==args.expected_precommit_sha256,"external precommit SHA differs")
    p=_read_record(args.precommit,lf=False)
    _keys(p,{"version","pair_sha256","stimulus_sha256","source_lock_sha256","source_artifacts","arm","maker_center_plan_sha256","archived_safe_result_sha256","verifier_sha256","metrics_sha256","base_verifier_sha256","base_metrics_sha256"})
    require(p["version"]==PRECOMMIT and p["stimulus_sha256"]==STIMULUS and p["archived_safe_result_sha256"]==compare.ANCHOR_SHA
            and p["verifier_sha256"]==_sha_file(Path(__file__)) and p["metrics_sha256"]==_sha_file(Path(compare.__file__))
            and p["base_verifier_sha256"]==_sha_file(Path(base.__file__))==BASE_VERIFIER_SHA
            and p["base_metrics_sha256"]==_sha_file(Path(base.__file__).with_name("public_known_hold_pair_metrics_v1.py"))==BASE_METRICS_SHA,
            "exact external source/anchor/precommit differs")
    for k in ("pair_sha256","source_lock_sha256","maker_center_plan_sha256","verifier_sha256","metrics_sha256"):require(_hex(p[k]),"invalid frozen SHA")
    a=p["source_artifacts"];_keys(a,{"source_commit","source_tree","source_zip_sha256","host_wheel_sha256","runtime_hash_lock_sha256"})
    require(a["source_commit"]==HOST_SOURCE and a["source_tree"]==HOST_TREE
            and all(_hex(a[k]) for k in ("source_zip_sha256","host_wheel_sha256","runtime_hash_lock_sha256")),"exact actual H-mask installed source differs")
    _keys(p["arm"],{"arm_commitment","manifest_sha256","fee_edition_sha256"})
    require(all(_hex(x) for x in p["arm"].values()),"invalid exact H arm commitments")
    return p

def _inventory(root,p,path,expected):
    require(_sha_file(path)==expected,"external retained H-mask inventory SHA differs")
    inv=_read_record(path,lf=False);_keys(inv,{"version","pair_sha256","actual_host_exit_code","files"})
    require(inv["version"]==INVENTORY and inv["pair_sha256"]==p["pair_sha256"] and type(inv["actual_host_exit_code"]) is int and inv["actual_host_exit_code"]==0,"actual external H-mask host exit/inventory differs")
    expected_names={ATTEMPT,HOST_EVIDENCE}|{"H/"+x for x in COMMON_ARTIFACTS|SHOCK_ARTIFACTS|MASK_ARTIFACTS|{DB,EVIDENCE}}
    _safe(root,directory=True);actual=set()
    for path in root.rglob("*"):
        if path.is_dir():_safe(path,directory=True);continue
        _safe(path);actual.add(path.relative_to(root).as_posix())
    require(actual==expected_names==set(inv["files"]),"actual one H-only retained file coverage differs")
    for n,v in inv["files"].items():
        _keys(v,{"bytes","sha256"});f=root/n
        require(type(v["bytes"]) is int and 0<v["bytes"]==f.stat().st_size and _hex(v["sha256"]) and _sha_file(f)==v["sha256"],"actual retained H-mask artifact differs")
    return inv

def _plan(raw,p):
    require(sha(raw)==p["maker_center_plan_sha256"],"exact external maker-center plan changed")
    plan=base._parse(raw);require(raw==canonical(plan),"noncanonical maker-center plan")
    _keys(plan,{"version","prereg_commit","original_safe_sha256","original_pair_sha256","known_seed","stimulus_sha256",
         "H0_nominal_ledger_sha256","H_nominal_ledger_sha256","H0_reference_sha256","H_reference_sha256","H0_rows","H_rows",
         "active_market_windows","scope","no_H0_actual_rerun","ranking_eligible"})
    require(plan["version"]=="marketworld-public-known-maker-center-plan-v1" and plan["prereg_commit"]==PREREG
            and plan["original_safe_sha256"]==compare.ANCHOR_SHA and plan["original_pair_sha256"]==compare.ANCHOR_PAIR
            and plan["known_seed"]==314159265 and plan["stimulus_sha256"]==STIMULUS
            and plan["H0_nominal_ledger_sha256"]=="724450b8fdd4e2a32dea1196a6a2f71ffa2055a28e536a4cd5c55605028fd5f8"
            and plan["H_nominal_ledger_sha256"]=="674a5e8d4adc20c12149cb1bceafcbea08504f33cb140b72dd210e53a5fc67bb"
            and plan["active_market_windows"]==[193,720] and plan["scope"]=="maker-midpoint-reference-coefficient-only"
            and plan["no_H0_actual_rerun"] is True and plan["ranking_eligible"] is False,"maker-center prereg/nominal/old evidence identity differs")
    for k in ("H0","H"):
        rows=plan[k+"_rows"];require(type(rows) is list and len(rows)==720 and sha(canonical(rows))==plan[k+"_reference_sha256"],"invalid frozen vector hash/count")
        for w,r in enumerate(rows,1):
            _keys(r,{"market_window","logical_tick","reference_ticks"})
            pairs=r["reference_ticks"]
            require(r["market_window"]==w and r["logical_tick"]==120+w and type(pairs) is list and len(pairs)==20 and all(type(x) is list and len(x)==2 for x in pairs) and tuple(x[0] for x in pairs)==SYMBOLS
                    and all(type(x[1]) is int and x[1]>0 for x in pairs),"bad typed current nominal reference vector")
            if w%24!=1:require(pairs==rows[w-2]["reference_ticks"],"intraday nominal reference changed")
    require(plan["H0_rows"][:192]==plan["H_rows"][:192],"pre-effect shadow/true nominal reference changed")
    return plan

def _validate_nominal_rows(rows,actual,label):
    require(len(rows)==len(actual)==720,"independently regenerated nominal reference horizon differs")
    for w,(r,p) in enumerate(zip(rows,actual,strict=True),1):
        require((p.day,p.window)==divmod(w-1,24),"actual nominal chronology differs")
        _same(r,{"market_window":w,"logical_tick":120+w,"reference_ticks":sorted(p.reference_ticks)},label+" exact nominal reference vector differs")

def _independent_maker_candidate(trader,spec,snapshot,account,true_mark,center_mark,sentiment,fee_bps):
    """Independent arithmetic of frozen maker-only seam and existing passive guard.

    No call into candidate background_intents or inventory helper. Uses actual
    replayed inputs, finite unit-lot reserves and orig unchanged maker rules.
    """
    require(spec.lot_size==1 and trader.role=="maker" and trader.participant_id==account.account_id
            and trader.symbol==spec.instrument_id==snapshot.instrument_id and 0<=fee_bps<=10000,
            "actual maker inputs inconsistent")
    bound=lambda p:min(spec.max_price_ticks,max(spec.min_price_ticks,p))
    ref=bound(true_mark);center_ref=bound(center_mark)
    last=ref if snapshot.last_trade_tick is None else (snapshot.last_price_ticks or ref)
    spread=max(1,ref//1000);shading=ref*sentiment//80000
    midpoint=(3*center_ref+last)//4+shading
    # If halted, no maker intent may reach the exchange.
    terms={"reference":ref,"center_reference":center_ref,"maker_last":last,
           "spread":spread,"shading":shading,"midpoint":midpoint}
    if snapshot.trading_halted:return None,[]
    position=account.positions.get(trader.symbol,0)
    available=account.available_position(trader.symbol);cash=account.available_cash_minor
    require(trader.initial_quantity>0 and 0<=available<=position and cash>=0,"invalid actual maker finances")
    imbalance=min(10000,max(-10000,(position-trader.initial_quantity)*10000//trader.initial_quantity))
    center=midpoint-imbalance*2*spread//10000
    bid=bound(center-spread);ask=bound(center+spread)
    if snapshot.best_ask is not None:bid=min(bid,snapshot.best_ask[0]-1)
    if snapshot.best_bid is not None:ask=max(ask,snapshot.best_bid[0]+1)
    candidates=[]
    if bid<ask:
        if spec.min_price_ticks<=bid<=spec.max_price_ticks:
            amount=min(max(1,trader.lots*(30000-imbalance)//20000),cash//(bid+(bid*fee_bps+9999)//10000))
            if amount>0:candidates.append({"slot":"bid","side":"buy","price_ticks":bid,"quantity":amount})
        if spec.min_price_ticks<=ask<=spec.max_price_ticks:
            amount=min(max(1,trader.lots*(30000+imbalance)//20000),available)
            if amount>0:candidates.append({"slot":"ask","side":"sell","price_ticks":ask,"quantity":amount})
    return terms,candidates

def _fresh_independent(candidate,account,fee_bps):
    if candidate["side"]=="sell":return dict(candidate)
    p=candidate["price_ticks"];q=min(candidate["quantity"],account.available_cash_minor//(p+(p*fee_bps+9999)//10000))
    return {**candidate,"quantity":q} if q>0 else None

class QuoteDiagnostics:
    """Actual post-background replay observations; gross depth, not exit support."""
    def __init__(self):
        self.rows={}
    def observe(self,w,quotes,depth):
        require(len(quotes)==len(depth)==20,"actual quote universe incomplete")
        for q,d in zip(quotes,depth,strict=True):
            s=q["instrument_id"];require(s==d["instrument_id"] and s in SYMBOLS,"quote/depth symbol alignment")
            bid=q["best_bid"];ask=q["best_ask"];bd=d["bid"];ad=d["ask"]
            require(d["trading_halted"]==q["trading_halted"],"actual quote halt mismatch")
            for b,x in ((bid,bd),(ask,ad)):
                require((b is None)==(x is None),"actual depth presence differs")
                if x is not None:
                    require(b[0]==x["price_ticks"] and b[1]==x["first_fifo_quantity"] and 0<b[1]<=x["aggregate_quantity"],"actual gross depth differs from FIFO quote")
            spread=None
            if bid is not None and ask is not None and not q["trading_halted"]:
                require(0<bid[0]<ask[0],"invalid actual executable two-sided price")
                spread=Fraction(20000*(ask[0]-bid[0]),ask[0]+bid[0])
            require((w,s) not in self.rows,"duplicate actual quote coordinate")
            self.rows[w,s]=(spread,bd["aggregate_quantity"] if bd else None,ad["aggregate_quantity"] if ad else None,
                            bool(q["trading_halted"]),q["last_trade_tick"]==120+w)
    def result(self):
        require(len(self.rows)==720*20,"incomplete actual H-mask quote diagnostics")
        def median(values):
            v=sorted(Fraction(x) for x in values if x is not None)
            if not v:return None
            n=len(v);return _ratio(v[n//2] if n%2 else (v[n//2-1]+v[n//2])/2)
        periods={**PERIODS,"whole_formal":tuple(range(30))}
        out={}
        for side,days in periods.items():
            out[side]={}
            for group,syms in (("target",TARGET),("non_target",OTHER)):
                a=[v for (w,s),v in self.rows.items() if s in syms and (w-1)//24 in days]
                out[side][group]={"symbol_windows":len(a),"two_sided_unhalted":sum(x[0] is not None for x in a),
                   "halted":sum(x[3] for x in a),"traded_symbol_windows":sum(x[4] for x in a),
                   "no_trade_symbol_windows":sum(not x[4] for x in a),"median_spread_bps":median(x[0] for x in a),
                   "median_gross_top_bid_quantity":median(x[1] for x in a),"median_gross_top_ask_quantity":median(x[2] for x in a)}
        return {"actual_H_mask":out,"archived_H_H0_baseline_quote_depth":None,
                "scope":"actual independently reconstructed post-background quotes and gross resting top depth; not private identity or assured position exit"}

class MakerReplayAudit:
    """Independent maker term/candidate/submission check at actual replay states.

    Durable previous cancellations complete before makers. Makers are taken in
    the frozen seeded order. No-op actors are checked at the same replay state
    before the next actual submit, or before takers begin. A prior actor's
    actual fills may affect subsequent the next maker's state.
    """
    def __init__(self,root,prepared,mask_plan,baseline,sentiment):
        self.rows=iter(_rows(root/"private-known-maker-center-windows.jsonl",720))
        self.plan=mask_plan;self.sentiment=sentiment
        self.roster=tuple(prepared.roster);self.maker_roster=tuple(x for x in self.roster if x.role=="maker")
        self.ids={x.participant_id:x for x in self.maker_roster}
        require(len(self.ids)==len(self.maker_roster)>0,"actual exact maker roster invalid")
        self.industries={f.symbol:f.industry for f in baseline.firms}
        self.baseline=baseline;self.tick=0;self.window=0;self.actor_idx=0
        self.current=None;self.candidates=[];self.submissions=[];self.candidate_idx=0;self.submit_idx=0
        self.counts={"actual_masked_windows":0,"actual_maker_generations_verified":0,
             "actual_maker_candidates_verified":0,"actual_maker_submissions_verified":0,
             "actual_maker_accepted_submissions":0,"actual_maker_rejected_submissions":0,
             "actual_maker_no_candidate":0,"actual_maker_fresh_skip":0,
             "maker_center_reference_diff_generations":0,"maker_midpoint_diff_generations":0}
        self.quote=QuoteDiagnostics()
    def begin(self,run,w,public):
        from marketworld.scenarios.randomness import SeededRandomStreams
        require(w==self.window+1 and run.current_tick==119+w,"maker replay formal chronology")
        self.window=w;self.tick=120+w;self.row=next(self.rows)
        self.true=dict(public.reference_ticks)
        self.shadow=dict(self.plan["H0_rows"][w-1]["reference_ticks"])
        require(set(self.true)==set(self.shadow)==set(SYMBOLS)
                and self.true==dict(self.plan["H_rows"][w-1]["reference_ticks"]),"exact new actual true public reference vector differs")
        self.signals=dict(self.sentiment.update(public))
        self.actor_idx=0;self.current=None;self.candidates=[];self.submissions=[]
        self.makers_closed=False
        expected={"market_window":w,"logical_tick":self.tick,
                  "shadow_reference_ticks":None,"shadow_reference_sha256":None,"makers":[]}
        if w<193:
            require(self.shadow==self.true,"pre-effect nominal shadow differs")
            _same(self.row,expected,"unexpected actual pre-effect maker mask")
            self.actors=[]
        else:
            ordered=sorted(self.maker_roster,key=lambda x:x.participant_id)
            SeededRandomStreams(run.config.seed).stream(f"background-refresh:seeded-phase-permutation-v1:maker:{self.tick}").shuffle(ordered)
            self.actors=ordered
            refs=self.plan["H0_rows"][w-1]["reference_ticks"]
            _keys(self.row,{"market_window","logical_tick","shadow_reference_ticks","shadow_reference_sha256","makers"})
            require(self.row["market_window"]==w and self.row["logical_tick"]==self.tick
                    and self.row["shadow_reference_ticks"]==refs and self.row["shadow_reference_sha256"]==sha(canonical(refs))
                    and len(self.row["makers"])==len(ordered),"actual maker scope/reference/phase roster differs")
            self.counts["actual_masked_windows"]+=1
    def _start(self,run):
        require(self.current is None and self.actor_idx<len(self.actors),"maker trace exhausted before actual submit")
        actor=self.actors[self.actor_idx];row=self.row["makers"][self.actor_idx]
        spec=next(x for x in run.config.instruments if x.instrument_id==actor.symbol)
        q=run.snapshot(actor.symbol);account=run.account(actor.participant_id)
        sig=self.signals[self.industries[actor.symbol]];fee=run.config.fee_bps
        terms,candidates=_independent_maker_candidate(actor,spec,q,account,self.true[actor.symbol],self.shadow[actor.symbol],sig,fee)
        expected={"participant_id":actor.participant_id,"symbol":actor.symbol,"logical_tick":self.tick,
                  "true_reference_input":self.true[actor.symbol],"shadow_reference_input":self.shadow[actor.symbol],
                  "sentiment_bps":sig,"fee_bps":fee,"snapshot":asdict(q),"account":asdict(account),
                  "trader":asdict(actor),"terms":terms,"intents":candidates}
        _keys(row,set(expected)|{"submissions"})
        _same({k:v for k,v in row.items() if k!="submissions"},expected,"actual pre-maker snapshot/account/input/arithmetic/candidate differs")
        require(type(row["submissions"]) is list,"actual maker submissions malformed")
        self.current=actor;self.candidates=candidates;self.submissions=row["submissions"];self.candidate_idx=0;self.submit_idx=0
        self.counts["actual_maker_generations_verified"]+=1;self.counts["actual_maker_candidates_verified"]+=len(candidates)
        self.counts["actual_maker_no_candidate"]+=int(not candidates)
        if terms is not None:
            self.counts["maker_center_reference_diff_generations"]+=int(terms["reference"]!=terms["center_reference"])
            original=(3*terms["reference"]+terms["maker_last"])//4+terms["shading"]
            self.counts["maker_midpoint_diff_generations"]+=int(original!=terms["midpoint"])
    def _next_submission(self,run):
        """Find the exact next nonempty candidate, with current replay own cash."""
        while self.actor_idx<len(self.actors):
            if self.current is None:self._start(run)
            while self.candidate_idx<len(self.candidates):
                c=self.candidates[self.candidate_idx];self.candidate_idx+=1
                final=_fresh_independent(c,run.account(self.current.participant_id),run.config.fee_bps)
                if final is None:
                    self.counts["actual_maker_fresh_skip"]+=1;continue
                return final
            require(self.submit_idx==len(self.submissions),"extra claimed maker submission absent from actual tape")
            self.actor_idx+=1;self.current=None
        return None
    def _end_makers(self,run):
        require(self._next_submission(run) is None,"expected actual maker submission missing before taker/end")
        self.makers_closed=True
    def before_action(self,run,event):
        if not 313<=run.current_tick<=840:return
        require(self.tick==run.current_tick,"maker actual action outside active mask window")
        et=event["event_type"];pid=event["participant_id"]
        if et=="cancel_order":
            require(self.actor_idx==0 and self.current is None and not self.makers_closed,"cancel after actual maker phase began")
            return
        require(et=="submit_order","unexpected actual action at maker mask")
        if pid not in self.ids:
            if not self.makers_closed:self._end_makers(run)
            return
        require(not self.makers_closed,"actual maker submit after phase closed")
        final=self._next_submission(run)
        require(final is not None and self.current.participant_id==pid,"actual maker actor permutation/intent coverage differs")
        order=f"world:{pid}:{self.tick}:{final['slot']}"
        payload={"action_type":"submit_order","order_id":order,"instrument_id":self.current.symbol,
                 "side":final["side"],"price_ticks":final["price_ticks"],"quantity":final["quantity"],"expected_revision":None}
        _same(event["payload"],payload,"actual durable maker order differs from independently derived limit/quantity")
        require(event["action_id"]==order and type(event["accepted"]) is bool and self.submit_idx<len(self.submissions),"actual maker receipt/trace differs")
        _same(self.submissions[self.submit_idx],{"order_id":order,"intent":final,"accepted":event["accepted"]},
              "actual maker final submission record differs")
        self.submit_idx+=1;self.counts["actual_maker_submissions_verified"]+=1
        self.counts["actual_maker_accepted_submissions"]+=int(event["accepted"])
        self.counts["actual_maker_rejected_submissions"]+=int(not event["accepted"])
    def close(self,run,w):
        require(w==self.window and run.current_tick==self.tick,"actual close window differs")
        if w>=193 and not self.makers_closed:self._end_makers(run)
    def result(self):
        require(next(self.rows,None) is None and self.window==720 and self.counts["actual_masked_windows"]==528
                and self.counts["actual_maker_generations_verified"]==528*len(self.ids)
                and self.counts["actual_maker_submissions_verified"]==self.counts["actual_maker_accepted_submissions"]+self.counts["actual_maker_rejected_submissions"],
                "complete post-effect maker trace and actual durable action coverage missing")
        return {**self.counts,"maker_roster_count":len(self.ids),"new_actual_quote_diagnostics":self.quote.result(),
                "scope":"actual pre-maker replay snapshots/account, independently calculated maker coefficient, inventory, passive price and fresh reserve limit, matched every observed post-effect maker submit against durable replay; nonmaker policies not fully independently regenerated"}

def verify_mask_arm(root,prepared,p,arm_name,mask_plan,anchor):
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
    require(type(prepared) is PreparedPublicKnownHoldGenesisV1 and prepared.arm.kind==arm_name=="H","exact prepared known arm required")
    fee=prepared.fee;run_id=fee.config.run_id;shocked=prepared.arm.has_physical;db=root/DB
    rec=_read_record(root/EVIDENCE,lf=True)
    require(rec["version"]=="marketworld-public-known-hold-pair-engine-runtime-v1" and rec["external_independent_causal_verification"]=="pending"
            and rec["maker_center_plan_sha256"]==p["maker_center_plan_sha256"]
            and rec["pair_sha256"]==p["pair_sha256"] and rec["arm_kind"]==arm_name and rec["arm_commitment"]==prepared.arm.commitment
            and rec["source_lock_sha256"]==p["source_lock_sha256"] and rec["public_known_seed"]==KNOWN
            and rec["manifest_sha256"]==p["arm"]["manifest_sha256"]
            and rec["fee_edition_sha256"]==p["arms"][arm_name]["fee_edition_sha256"]
            and rec["actual_market_windows"]==720 and rec["actual_explicit_hold_decisions"]==180
            and rec["actual_in_process_fee_cut_groups"]==181 and rec["actual_final_tick"]==841
            and rec["actual_engine_recovery_verified"] is True and rec["HTTP_session"] is False
            and rec["LLM_participant"] is False and rec["terminal_HTTP_ACK"] is None and rec["full_hour_completed"] is False
            and rec["ranking_eligible"] is False and rec["score_eligible"] is False
            and _sha_file(db)==rec["actual_db_sha256"] and db.stat().st_size==rec["actual_db_bytes"],"actual arm identity/coverage/scope differs")
    _same(rec["actual_verified_runtime"],asdict(prepared.verified_runtime),"host source admission differs")
    expected_map=COMMON_ARTIFACTS|SHOCK_ARTIFACTS|MASK_ARTIFACTS
    require(set(rec["artifact_sha256"])==expected_map and all(_sha_file(root/n)==v for n,v in rec["artifact_sha256"].items()),"actual arm artifact digest differs")
    _same(_read_record(root/"public-known-arm.json",lf=False),prepared.arm.record(),"actual arm record differs")
    baseline_sha, baseline=verify_nominal_physical_ledger(prepared.arm.pair.config,root/"private-nominal-baseline-ledger.jsonl",physical_shock=None)
    require(baseline_sha==KNOWN_BASELINE_LEDGER_SHA256,"actual nominal baseline differs")
    _validate_nominal_rows(mask_plan["H0_rows"],baseline.trading,"archived H0 nominal shadow")
    if shocked:
        require(type(prepared.economy) is NominalPhysicalAdapterV1 and _hex(rec["physical_ledger_sha256"])
                and rec["physical_ledger_sha256"]==mask_plan["H_nominal_ledger_sha256"]
                and _sha_file(root/"private-nominal-physical-ledger.jsonl")==rec["physical_ledger_sha256"],"actual H physical ledger absent")
    else:
        require(rec["physical_ledger_sha256"] is None and rec["actual_own_fact_sha256"] is None,
                "H0 must be actual no physical/fact")
    world=baseline;stimulus=prepared.stimulus();fact_sha=None;branch=None;null=False;prior_anchor=None;wcount=0;acount=0
    # Exact historical public stimulus used to reconstruct true maker sentiment.
    from marketworld.scenarios.economic_world import PublicSentiment
    sentiment=PublicSentiment(24)
    for old_public in baseline.history:sentiment.update(old_public)
    replay_audit=MakerReplayAudit(root,prepared,mask_plan,baseline,sentiment)
    current_public=None
    ncut=rec["actual_final_head"];own_cash=baseline.config.initial_participant_cash_minor
    frame_it=iter(_paired_frames(root));anchor_it=iter(_rows(root/"private-known-prior-close-maps.jsonl",30));hold_it=iter(_rows(root/"private-known-hold-decisions.jsonl",180))
    fee_groups=iter(_rows(root/"private-known-own-fee-pages.jsonl",181));cut_rows=[];fee_pages=[]
    declared=next(x for x in fee.genesis().participants if x.participant_id=="entrant")
    replay_principal=ParticipantPrincipal(run_id,"entrant",frozenset(declared.scopes))
    def before(run,next_tick):
        nonlocal prior_anchor,acount,current_public
        if not 121<=next_tick<=840:return
        w=next_tick-120
        current_public=stimulus.next_public(w,next_tick)
        replay_audit.begin(run,w,current_public)
        if (next_tick-121)%24:return
        require(run.current_tick==next_tick-1,"independent prior-close boundary")
        mapping={}
        for spec in run.config.instruments:
            q=run.snapshot(spec.instrument_id)
            mapping[spec.instrument_id]=asdict(PriorTradedClose(q.last_price_ticks if q.last_trade_tick is not None else None,q.last_trade_tick,run.current_tick))
        prior_anchor={"market_window":next_tick-120,"boundary":run.current_tick,"mapping":mapping,"sha256":sha(canonical(mapping))}
        _same(next(anchor_it),prior_anchor,"actual independent prior-close map differs");acount+=1
    def capture(run,w,head,head_hash):
        nonlocal wcount,branch,null,fact_sha,world
        require(w==wcount+1 and run.current_tick==120+w and prior_anchor is not None and current_public is not None,"actual public sequence differs");wcount=w
        replay_audit.close(run,w)
        public=asdict(current_public)
        q=[];depth=[]
        for spec in run.config.instruments:
            quote=run.snapshot(spec.instrument_id);q.append(asdict(quote))
            bid=run.top_price_depth(spec.instrument_id,Side.BUY);ask=run.top_price_depth(spec.instrument_id,Side.SELL)
            depth.append({"instrument_id":spec.instrument_id,"trading_halted":quote.trading_halted,
                          "bid":asdict(bid) if bid else None,"ask":asdict(ask) if ask else None})
        replay_audit.quote.observe(w,q,depth)
        payload={"market_window":w,"logical_tick":run.current_tick,"market_revision":run.market_revision,
                 "quotes":q,"world":public,"aggregate_top_depth":depth,"prior_traded_close":prior_anchor}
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
                _validate_nominal_rows(mask_plan["H_rows"],world.trading,"actual H true nominal")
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
        tape=_audit_bound_market_tape_with_callbacks(store,fee,"entrant",path=root/"public-market-tape.jsonl",expected_digest=rec["artifact_sha256"]["public-market-tape.jsonl"],capture_extra=capture,before_advance_extra=before,before_action_extra=replay_audit.before_action)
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
    return proof,metrics,world.truth,baseline.truth,baseline.firms,replay_audit.result()

def actual_verify(args):
    from marketworld.scenarios.public_known_hold_pair import PublicKnownHoldPairV1,prepare_known_hold_pair_genesis
    from marketworld.scenarios.runtime_source_lock_v1 import ExpectedRuntimeArtifactsV1,RuntimeArtifactsV1
    root=args.pair_root.absolute();p=_precommit(args);inv=_inventory(root,p,args.inventory,args.expected_inventory_sha256)
    anchor_raw=args.archived_safe_result.read_bytes();anchor=compare.load_anchor(anchor_raw,p["archived_safe_result_sha256"])
    r=root/"H";pair_raw=(r/"public-known-pair.json").read_bytes();stim=(r/"known-stimulus.json").read_bytes();lock=(r/"source-lock.json").read_bytes()
    plan_raw=args.maker_center_plan.read_bytes();mask_plan=_plan(plan_raw,p)
    require(sha(pair_raw)==p["pair_sha256"] and sha(stim)==p["stimulus_sha256"] and sha(lock)==p["source_lock_sha256"]
            and (r/"private-known-maker-center-plan.json").read_bytes()==plan_raw,"exact retained H-mask pair/stimulus/source/plan differs")
    attempt=_read_record(root/ATTEMPT,lf=True)
    _same(attempt,{"version":MAKER_VERSION,"pair_sha256":p["pair_sha256"],"arm_kind":"H","arm_commitment":p["arm"]["arm_commitment"],
         "maker_center_plan_sha256":p["maker_center_plan_sha256"],"no_H0_actual_rerun":True,"no_reroll":True,
         "HTTP_session":False,"ranking_eligible":False},"actual one-H maker experiment attempt differs")
    host=_read_record(root/HOST_EVIDENCE,lf=True)
    _same(host,{"version":MAKER_VERSION,"attempt":attempt,"actual_arm_engine_evidence":_read_record(r/EVIDENCE,lf=True),
         "external_independent_causal_verification":"pending","HTTP_session":False,"terminal_HTTP_ACK":None,
         "LLM_participant":False,"ranking_eligible":False,"score_eligible":False,"full_hour_completed":False},"actual one-H host evidence differs")
    pair=PublicKnownHoldPairV1(pair_raw,p["pair_sha256"],stim,p["source_lock_sha256"],
                             ExpectedRuntimeArtifactsV1(**p["source_artifacts"]),maker_center_plan_sha256=p["maker_center_plan_sha256"])
    a=RuntimeArtifactsV1(args.source_zip,args.host_wheel,args.wheelhouse,args.runtime_hash_lock)
    prepared=prepare_known_hold_pair_genesis(pair,"H",source_lock_bytes=lock,source_artifacts=a,
          manifest_bytes=(r/"market-manifest.json").read_bytes(),manifest_sha256=p["arm"]["manifest_sha256"],
          edition_bytes=(r/"fee-edition.json").read_bytes(),edition_sha256=p["arm"]["fee_edition_sha256"])
    require(prepared.arm.commitment==p["arm"]["arm_commitment"],"independently prepared actual new H arm differs")
    h,m,t,t0,f,mechanism=verify_mask_arm(r,prepared,p,"H",mask_plan,anchor)
    target=tuple(sorted(x.symbol for x in f if x.industry=="materials"))
    require(target==TARGET and tuple(sorted(x.symbol for x in f))==SYMBOLS,"exact original typed basket differs")
    nominal=check_truth_pair(t,t0,m.symbols,target)
    result=compare.compare_mask(m,h,nominal,anchor_raw,expected_anchor_sha256=p["archived_safe_result_sha256"])
    require(_inventory(root,p,args.inventory,args.expected_inventory_sha256)==inv,"verification mutated actual retained H-mask evidence")
    return {"version":VERSION,"status":"independent-actual-public-known-H-mask-verified-unranked","pair_sha256":p["pair_sha256"],
            "precommit_sha256":args.expected_precommit_sha256,"inventory_sha256":args.expected_inventory_sha256,
            "maker_center_plan_sha256":p["maker_center_plan_sha256"],"shadow_reference_sha256":mask_plan["H0_reference_sha256"],
            "true_H_reference_sha256":mask_plan["H_reference_sha256"],"actual_H_mask":h,
            "actual_maker_intervention_evidence":mechanism,"anchored_paid_market_contrast":result,
            "actual_true_nominal_physical_contrast":nominal,"public_known_seed":314159265,
            "old_raw_H_H0_replayed":False,"ranking_eligible":False,"score_eligible":False,"HTTP_session":False,
            "terminal_HTTP_ACK":None,"LLM_participant":False,"full_hour_completed":False,
            "scope":"new actual H-mask sealed ledger and full actual changed maker coefficient/candidate/order replay, vs exact anchored prior H/H0 safe aggregates; nonmaker choice not independently regenerated; one known engineering cell/no rank/no real-world generalization"}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("pair-root","precommit","inventory","source-zip","host-wheel","wheelhouse","runtime-hash-lock","archived-safe-result","maker-center-plan","output"):
        ap.add_argument("--"+name,type=Path,required=True)
    for name in ("expected-precommit-sha256","expected-inventory-sha256"):ap.add_argument("--"+name,required=True)
    args=ap.parse_args()
    out=_external_paths(args)
    report=actual_verify(args)
    require(_external_paths(args)==out,"external H-mask output path changed")
    with out.open("xb") as f:f.write(canonical(report)+b"\n")
if __name__=="__main__":main()
