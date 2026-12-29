"""Actual participant-aware extension of exact independent actor replay.

No live launcher/market. The parent external verifier first verifies the complete
typed public projection, source/admission, actual SDK/decs/receipt evidence and
all-account durable settlement. This second replay independently reconstructs
every background candidate at the actual state including prior participant fills,
then exactly applies each retained actual entrant command at the designated cut.
"""
from dataclasses import asdict
from hashlib import sha256
from endogenous_actor_replay_v1 import ActorReplay,PaidCoverage,check,canonical,equal,extend

class ParticipantPaidCoverage(PaidCoverage):
    def __init__(self,symbols,roster):
        super().__init__(symbols,roster)
        self.role["entrant"]="entrant"

    def result(self,*,require_quotes=False):
        report=super().result(require_quotes=require_quotes)
        report["formal_role_paid_flow"]["entrant"]=dict(self.flow["entrant"])
        return report

class ParticipantActorReplay(ActorReplay):
    def __init__(self,roster,shares,industries,seed,fee):
        super().__init__(roster,shares,industries,seed,fee)
        self.paid=ParticipantPaidCoverage(self.input.symbols,self.roster)
        self.entrant_digest="0"*64;self.entrant_actions=0;self.entrant_accepted=0;self.entrant_rejected=0

    def entrant_receipt(self,tick,request,receipt):
        self.entrant_actions+=1
        check(type(receipt.accepted) is bool and (receipt.accepted or not receipt.trades),
              "rejected entrant command has trades")
        self.entrant_accepted+=int(receipt.accepted);self.entrant_rejected+=int(not receipt.accepted)
        r=asdict(receipt);r.pop("run_id",None)
        self.entrant_digest=extend(self.entrant_digest,{"tick":tick,"payload":request,"receipt":r})
        if request["action_type"]=="cancel_order":
            check(not receipt.trades,"entrant cancel emitted trade")
        else:
            for trade in receipt.trades:
                self.paid.trade(trade,"entrant",request["order_id"],tick,request["side"])

def exact_entrant_action(application,index,event):
    decision=application["decision"];n=decision["round"]
    a=decision["actions"][index];receipt=application["receipts"][index]
    action_id=f"paced-http-full:{n}:{index}"
    check(type(n) is int and 1<=n<=180 and type(a) is dict and a.get("kind") in ("submit","cancel"),"unsupported actual entrant command")
    keys={"kind","order_id","instrument_id","side","price_ticks","quantity"} if a["kind"]=="submit" else {"kind","order_id"}
    check(set(a)==keys and type(a["order_id"]) is str and a["order_id"] and not any(c.isspace() for c in a["order_id"]),
          "invalid actual entrant action wire")
    payload={"action_type":a["kind"]+"_order","order_id":"entrant:"+a["order_id"],"expected_revision":None}
    if a["kind"]=="submit":
        payload.update({k:a[k] for k in ("instrument_id","side","price_ticks","quantity")})
        check(a["side"] in ("buy","sell") and all(type(a[k]) is int and 0<a[k]<=2**31-1 for k in ("price_ticks","quantity")),
              "invalid typed actual entrant submit")
    check(event["participant_id"]=="entrant" and event["action_id"]==action_id and event["event_type"]==payload["action_type"],
          "unexpected actual entrant action order/identity")
    equal(event["payload"],payload,"actual entrant request differs from admitted typed decision")
    return action_id,payload,receipt

def cut_record(run,sequence,event_hash):
    check(type(sequence) is int and sequence>=1 and type(event_hash) is bytes and len(event_hash)==32,"actual durable cut identity")
    return dict(logical_tick=run.current_tick,head_sequence=sequence,head_sha256=event_hash.hex(),revision=run.market_revision)

def verify_participant_actor_timeline(store,context,roster,history,formal,industries,listed_shares,
                                     host_audit,host_sizing,*,host_history_audit,host_background_rows,frames,applications):
    from marketworld.runs.experiment import ExperimentRun,RunStatus
    from marketworld.participants.service import RunManager,ParticipantPrincipal
    from marketworld.runs.state_stream import stream_state_fingerprint
    from marketworld.scenarios.fee_replay_context import replayed_fee_state_sha256
    check(len(history)==120 and len(formal)==720 and len(frames)==720 and len(applications)==180,
          "exact actual participant/actor complete input coverage")
    roster=tuple(roster);manifest=context.genesis();config=context.config;rid=config.run_id
    context.verify_store_opening(store);check(store.verify_hash_chain(rid),"actual participant actor retained hash chain")
    check(manifest.duration_ticks==841 and config.fee_bps==5 and config.seed>0,"unexpected actual participant execution shape")
    participants={p.participant_id:p for p in manifest.participants}
    check(tuple(participants)==(*(a.participant_id for a in roster),"entrant"),"entrant and exact ordered background genesis")
    for a in roster:
        p=participants[a.participant_id]
        check(p.cash_minor==a.initial_cash_minor and p.positions=={a.symbol:a.initial_quantity},"actual background asset allocation")
    check(participants["entrant"].cash_minor==100000000 and not participants["entrant"].positions,"actual entrant cash-only genesis")
    run=ExperimentRun(config);executor=RunManager();actor=ParticipantActorReplay(roster,listed_shares,industries,config.seed,config.fee_bps)
    views=iter((*history,*formal));background=iter(host_background_rows)
    decision_by_tick={}
    for n,app in enumerate(applications,1):
        tick=121+4*(n-1)
        d=app["decision"]
        check(d["round"]==n and app["origin"]["logical_tick"]==app["apply"]["logical_tick"]==tick
              and d["protocol"]=="marketworld-economic-window-v1" and d["observed_revision"]==app["origin"]["revision"]
              and type(d["actions"]) is list and len(d["actions"])==len(app["receipts"])<=16,
              "typed participant origin/application coverage")
        decision_by_tick[tick]=app
    expected=None;applied_idx=0;closed_bg=False;registered=set();seq=0;last_hash=b"";last_tick=0;started=False
    checked_origins=checked_applications=checked_frames=0
    def close_background():
        nonlocal expected,closed_bg,checked_frames,checked_origins
        if closed_bg or expected is None:return
        check(next(expected,None) is None,"expected background action missing before entrant/next window");expected=None;closed_bg=True
        tick=actor.ticks
        if tick==120:equal(actor.audit_record(),host_history_audit,"independent actual historical actor audit differs")
        if tick in (312,360):
            actor.semantic_checkpoints[str(tick)]={"actor_information_sha256":actor.input.information_digest,
                "actor_audit":actor.audit_record(),"actual_semantic_action_tape_sha256":actor.actual_action_digest}
        if tick>120:
            frame=frames[tick-121];actual_cut=cut_record(run,seq,last_hash)
            equal(frame["cut"],actual_cut,"actual background completion pre-entrant frame cut differs")
            equal(frame["payload"]["quotes"],[asdict(run.snapshot(i.instrument_id)) for i in config.instruments],
                  "actual background pre-entrant quote reconstruction differs")
            equal(next(background),dict(market_window=tick-120,logical_tick=tick,actual_background=actor.window_counts),
                  "actual independent per-window background summary differs")
            actor.paid.capture_quotes(run,tick);checked_frames+=1
            if tick in decision_by_tick:
                equal(decision_by_tick[tick]["origin"],actual_cut,"actual entrant origin not completed background cut")
                checked_origins+=1
    def finish_tick():
        nonlocal checked_applications
        close_background()
        tick=run.current_tick
        if tick in decision_by_tick:
            app=decision_by_tick[tick]
            check(applied_idx==len(app["decision"]["actions"]),"admitted entrant commands missing before next tick")
            equal(app["apply"],cut_record(run,seq,last_hash),"actual post-entrant application cut differs")
            checked_applications+=1
        else:check(applied_idx==0,"unexpected entrant action outside decision tick")
    for event in store.iter_timeline(rid,include_trades=True):
        kind=event["event_type"];payload=event["payload"]
        check(type(event["sequence"]) is int and event["sequence"]==seq+1 and type(event["tick"]) is int
              and last_tick<=event["tick"]<=841 and type(event["event_hash"]) is bytes and len(event["event_hash"])==32,
              "actual participant actor durable event sequence")
        if kind=="run_created":
            check(seq==0 and RunManager._matches_config_payload(config,payload),"actual replay genesis")
        elif kind=="participant_registered":
            pid=payload["participant_id"];p=participants.get(pid)
            check(seq>0 and p is not None and pid not in registered and run.status is RunStatus.CREATED
                  and payload["initial_cash_minor"]==p.cash_minor and payload["initial_positions"]==p.positions
                  and sorted(payload["scopes"])==sorted(p.scopes),"replay participant allocation")
            run.register_participant(pid,p.cash_minor,p.positions);registered.add(pid)
        elif kind=="start":
            check(not started and registered==set(participants),"actual registration coverage")
            run.start();started=True;equal(event["response"],{"status":run.status.value},"replay start")
        elif kind=="advance":
            finish_tick();applied_idx=0;closed_bg=False
            nxt=run.current_tick+1
            equal(payload,{"until_tick":nxt,"max_events":None},"actual replay sequential advance")
            actor.capture_prior(run,nxt);a=run.advance(nxt)
            equal(RunManager._advance_response(a),event["response"],"actual replay advance")
            if nxt<=840:expected=actor.actions(run,next(views))
            else:check(nxt==841 and next(views,None) is None,"terminal exact public rows")
        elif kind in ("submit_order","cancel_order"):
            pid=event["participant_id"];check(pid in participants,"unknown actual participant action")
            if pid=="entrant":
                close_background();app=decision_by_tick.get(run.current_tick)
                check(app is not None and closed_bg and applied_idx<len(app["decision"]["actions"]),
                      "unexpected entrant action outside admitted cut")
                aid,request,record=exact_entrant_action(app,applied_idx,event)
            else:
                check(expected is not None and not closed_bg and pid in actor.ids,"extra or post-origin background action")
                next_action=next(expected,None);check(next_action is not None,"missing expected background action")
                tr,aid,request,final=next_action
                check(pid==tr.participant_id and event["action_id"]==aid and event["event_type"]==request["action_type"],
                      "actual background phase/order ID differs")
                equal(payload,request,"independent actual background price/quantity/cancel differs")
            check(RunManager._request_fingerprint(payload)==event["request_hash"],"actual durable request hash differs")
            principal=ParticipantPrincipal(rid,pid,frozenset(participants[pid].scopes))
            receipt=executor._execute_action(run,principal,aid,payload)
            check(receipt==RunManager._receipt_from_record({**event,"run_id":rid}),"actual replayed normalized receipt differs")
            if pid=="entrant":
                equal(asdict(receipt),record,"actual replay entrant receipt differs from applied HTTP decision")
                actor.entrant_receipt(run.current_tick,request,receipt);applied_idx+=1
            else:actor.observe(run.current_tick,tr,request,final,receipt)
        elif kind=="checkpoint_created":
            # Exact checkpoint state verified by independent authoritative recovery.
            pass
        else:raise ValueError("unexpected durable event kind")
        check(event["tick"]==run.current_tick and (kind in ("submit_order","cancel_order") or not event["trades"]),
              "actual durable event/tick/trades differ")
        seq=event["sequence"];last_hash=event["event_hash"];last_tick=event["tick"]
    finish_tick()
    check(started and run.current_tick==841 and run.status is RunStatus.COMPLETED
          and checked_frames==720 and checked_origins==checked_applications==180 and next(background,None) is None,
          "incomplete actual participant/actor/projection replay")
    result=actor.result(host_audit,host_sizing)
    result.update(independent_actor_replay_state_fingerprint=stream_state_fingerprint(run),
                  independent_actor_replay_fee_state_sha256=replayed_fee_state_sha256(run,participants),
                  actual_terminal_sequence=seq,actual_participant_origin_cuts_checked=checked_origins,
                  actual_participant_application_cuts_checked=checked_applications,actual_entrant_actions=actor.entrant_actions,
                  actual_entrant_accepted=actor.entrant_accepted,actual_entrant_rejected=actor.entrant_rejected,
                  actual_entrant_action_tape_sha256=actor.entrant_digest,
                  scope="full independent background report/anchor/RNG/candidate/sizing/cancel/submit and actual pre-entrant origin/application/receipt replay; entrant policy choices not independently regenerated; attested exchange engine shared, independent all-account fee/settlement and public projection required")
    return result
