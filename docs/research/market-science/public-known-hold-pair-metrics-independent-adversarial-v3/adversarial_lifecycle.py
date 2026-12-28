"""Independent synthetic logical inputs only, not actual normalized markets."""
import json
from dataclasses import dataclass,replace
import public_known_hold_pair_metrics_v1 as m

SYMS=tuple(f"S{i:02}" for i in range(20));TARGET=SYMS[:4]
def fixture(*,shocked=False,case="valid"):
    events=[];frames=[];cumulative={s:[0,0] for s in SYMS}
    def event(tick,etype,trades=(),accepted=True,pid=None):
        seq=len(events)+1
        h=m.sha(("event-"+str(seq)).encode())
        ev=dict(sequence=seq,tick=tick,event_type=etype,participant_id=pid,action_id=None if pid is None else "a"+str(seq),payload={},accepted=accepted,response={},trades=list(trades),event_hash=bytes.fromhex(h))
        if etype=="advance":
            ev.update(accepted=None,payload={"until_tick":tick,"max_events":None},response={"current_tick":tick,"status":"completed" if tick==841 else "running"})
        events.append(ev)
        for t in trades:
            s=t["instrument_id"];q=t["quantity"];p=t["price_ticks"];cumulative[s][0]+=q;cumulative[s][1]+=p*q
        return ev
    def trade(s,w,price,tid=None):return dict(instrument_id=s,trade_id=tid or s+"-"+str(w),buyer_id="bg-a",seller_id="bg-b",quantity=1,price_ticks=price,executed_at=120+w)
    for w in range(1,721):
        tick=120+w;day,sub=divmod(w-1,24)
        advance=event(tick,"advance")
        if case in ("valid_checkpoint","bad_checkpoint") and w==1:
            marker=event(tick,"checkpoint_created",accepted=None)
            st=m.sha(b"synthetic-checkpoint")
            marker.update(payload={"base_sequence":advance["sequence"],"base_hash":advance["event_hash"].hex(),"tick":tick,"run_status":"running","compression":"zlib","state_hash":st,"state_size_bytes":1},response={"checkpoint_sequence":marker["sequence"],"state_hash":st})
            if case=="bad_checkpoint":marker["payload"]["base_hash"]="0"*64
        ts=[]
        for s in SYMS:
            price=1000+(10 if shocked and day>=8 and s in TARGET else 0)
            # One synthetic normalized record per symbol attached to a
            # successful submit here; no actual order book.
            ts.append(trade(s,w,price,tid="cross-symbol-alias" if case=="cross_symbol_duplicate" and w==193 and s in TARGET[:2] else None))
        # Use one event per symbol so no cross-instrument fill action in valid shape.
        for t in ts:
            e=event(tick,"cancel_order" if case=="cancel_trade" and w==193 and t["instrument_id"]==TARGET[0] else "submit_order",(t,),accepted=not (case=="rejected_trade" and w==193 and t["instrument_id"]==TARGET[0]),pid="bg-b")
        refs=[[s,1000+(10 if shocked and day>=8 and s in TARGET else 0)] for s in SYMS]
        if case=="intraday_ref" and w==193:refs[0][1]=9999
        news=[{"event_id":"physical-director-test"}] if shocked and w==241 else []
        p={"market_window":w,"logical_tick":tick,"market_revision":e["sequence"],"world":{"day":day,"window":sub,"reference_ticks":refs,"news":news},"quotes":[{"instrument_id":s,"cumulative_volume":cumulative[s][0],"cumulative_turnover_minor":cumulative[s][1]} for s in SYMS],"aggregate_top_depth":[],"prior_traded_close":{}}
        frames.append({"payload":p,"cut":{"head_sequence":e["sequence"],"logical_tick":tick,"revision":e["sequence"],"head_sha256":e["event_hash"].hex()},"public_sha256":m.sha(m.canonical(p))})
        # Contradict post-background no-action hold semantics with same-tick
        # paid background submit *after* declared public cut.
        if case=="after_cut_trade" and w==193:event(tick,"submit_order",(trade(TARGET[0],w,9000,"late193"),),pid="bg-b")
        if case=="after_last_cut_trade" and w==720:event(tick,"submit_order",(trade(TARGET[0],w,9000,"late720"),),pid="bg-b")
    terminal=event(841,"advance")
    if case=="valid_checkpoint":
        marker=event(841,"checkpoint_created",accepted=None)
        st=m.sha(b"synthetic-terminal-checkpoint")
        marker.update(payload={"base_sequence":terminal["sequence"],"base_hash":terminal["event_hash"].hex(),"tick":841,"run_status":"completed","compression":"zlib","state_hash":st,"state_size_bytes":1},response={"checkpoint_sequence":marker["sequence"],"state_hash":st})
    count=sum(len(x["trades"]) for x in events)
    return frames,events,count
def run(case):
    f,e,n=fixture(shocked=True,case=case)
    try:
        out=m.derive_paid_windows(f,e,SYMS,shocked=True,expected_total_trade_count=n)
        b,t,k=fixture(shocked=False,case="valid_checkpoint" if case=="valid_checkpoint" else "valid")
        h0=m.derive_paid_windows(b,t,SYMS,shocked=False,expected_total_trade_count=k)
        p=m.paired_report(out,h0,TARGET)
        return dict(case=case,accepted_shape_only=True,formal_trade_count=out.formal_trade_count,paid_target_effect=p["periods"]["effective_before_public"]["target"]["paired_return_delta_bps"],reference_effect=p["periods"]["effective_before_public"]["target"]["reference_paired_return_delta_bps"])
    except ValueError as exc:return dict(case=case,accepted_shape_only=False,reason=str(exc))
@dataclass(frozen=True)
class Flow:
    symbol:str
    output_produced_units:int=100
    internal_sold_units:int=30
    final_sold_units:int=20
    internal_receipts_minor:int=300
    final_receipts_minor:int=200
    purchase_payments_minor:int=50
    conversion_payments_minor:int=100
    operating_payments_minor:int=5
    cogs_minor:int=100
@dataclass(frozen=True)
class Day:
    day:int
    flows:tuple
    capacity_limits:tuple
    total_external_service_receipts_minor:int=10
    total_final_payment_minor:int=20
    total_intercompany_payment_minor:int=30

def truth_alias():
    h0=tuple(Day(i,tuple(Flow(s) for s in SYMS),tuple((s,100) for s in SYMS)) for i in range(150))
    h=list(h0)
    for d in range(128,138):
        h[d]=replace(h[d],flows=tuple(replace(f,output_produced_units=50) if f.symbol in TARGET else f for f in h[d].flows))
    try:
        out=m.check_truth_pair(tuple(h),h0,SYMS,(TARGET[0],)*4)
        return dict(case="nominal_duplicate_target_alias",accepted_shape_only=True,reported_target_output_delta=out["periods"]["whole_effective"]["H_minus_H0"]["target"]["output_produced_units"])
    except ValueError as exc:return dict(case="nominal_duplicate_target_alias",accepted_shape_only=False,reason=str(exc))
if __name__=="__main__":
    print(json.dumps({"scope":"synthetic pure metric contradiction audit; not independently admitted actual data","cases":[run(s) for s in ("valid","valid_checkpoint","bad_checkpoint","rejected_trade","cancel_trade","after_cut_trade","after_last_cut_trade","cross_symbol_duplicate","intraday_ref")]+[truth_alias()]},sort_keys=True,indent=2))
