"""Separate public-known H/H0 scientific metrics; no market creation or ranking.

Consumes actual, independently admitted timeline/frame/world data. Does not
itself authorize an arm or replace independent full state/projection replay.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from fractions import Fraction
from hashlib import sha256
import json
from typing import Iterable, Any, Mapping

OFFSET=120
WINDOWS=720
PRE_EFFECT_WINDOWS=192
PRE_EFFECT_TICK=OFFSET+PRE_EFFECT_WINDOWS
PERIODS={"pre":(3,4,5),"effective_before_public":(8,9),
         "after_public":(10,11,12),"whole_effective":tuple(range(8,18)),
         "recovery":(18,19,20)}
VERSION="public-known-hold-pair-causal-metrics-v1"
ENTRANT="entrant"

def require(ok:object, detail:str)->None:
    if not ok:raise ValueError(detail)
def canonical(v:Any)->bytes:
    return json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
def sha(raw:bytes)->str:return sha256(raw).hexdigest()
def _exact_int(x:object, minimum:int=0)->bool:return type(x) is int and x>=minimum
def _hex64(x:object)->bool:return type(x) is str and len(x)==64 and all(c in "0123456789abcdef" for c in x)
def _ratio(x:Fraction|None)->dict[str,int]|None:
    return None if x is None else {"numerator":x.numerator,"denominator":x.denominator}

@dataclass(frozen=True)
class PaidWindows:
    symbols:tuple[str,...]
    shocked:bool
    daily:Mapping[tuple[str,int],tuple[int,int,int]]
    references:Mapping[tuple[str,int],int]
    total_trade_count:int
    formal_trade_count:int
    formal_volume:int
    formal_turnover_minor:int
    prefix_digest:str
    semantic_actor_prefix_sha256:str
    prefix_trades:int
    prefix_actions:int

def derive_paid_windows(frames:Iterable[dict], timeline:Iterable[dict],
                        symbols:tuple[str,...], *, shocked:bool,
                        expected_total_trade_count:int)->PaidWindows:
    """Stream exact actual normalized timeline, reconcile all public cumulative cuts.

    Inputs must come from independently verified sealed ledger/full replay. Each
    trade counted once, including passive counterparties; no origin-only action
    receipts or reference substitution. This reducer independently checks exact
    cut hash/revision coordinates, aggregate cumulative actual paid stock trades.
    """
    require(type(symbols) is tuple and len(symbols)==20 and len(set(symbols))==20
            and all(type(s) is str and s for s in symbols) and type(shocked) is bool
            and _exact_int(expected_total_trade_count,1),"exact fixture universe/count required")
    cs={s:[0,0] for s in symbols};daily:dict[tuple[str,int],list[int]]={}
    refs={};seen=set();total=formal=volume=turnover=0
    prefix_trades=prefix_actions=0;prefix=sha256();actors=sha256()
    window=0;last_seq=0;last_tick=0;prior_cut=0;closed_formal_tick=OFFSET;terminal_events=0;previous_event=None
    frame_iter=iter(frames)
    def next_frame()->dict|None:
        nonlocal window,prior_cut
        row=next(frame_iter,None)
        if row is None:
            require(window==WINDOWS,"missing public market window")
            return None
        window+=1
        require(window<=WINDOWS,"extra public market window")
        tick=OFFSET+window;day,sub=divmod(window-1,24)
        p=row["payload"];c=row["cut"];world=p["world"]
        require(p["market_window"]==window and p["logical_tick"]==tick
                and c["logical_tick"]==tick and p["market_revision"]==c["revision"]
                and _exact_int(c["revision"],1) and _exact_int(c["head_sequence"],1)
                and c["head_sequence"]>prior_cut and _hex64(c["head_sha256"])
                and world["day"]==day and world["window"]==sub
                and row["public_sha256"]==sha(canonical(p)),"invalid public frame coordinate/hash")
        prior_cut=c["head_sequence"]
        quote=p["quotes"]; q={x["instrument_id"]:x for x in quote}
        rr=world["reference_ticks"];ref=dict(rr)
        require(len(q)==len(quote)==len(ref)==len(rr)==20 and set(q)==set(ref)==set(symbols)
                and all(_exact_int(x,1) for x in ref.values()),"invalid public universe/reference")
        require(all(_exact_int(q[s]["cumulative_volume"]) and _exact_int(q[s]["cumulative_turnover_minor"])
                    for s in symbols),"invalid cumulative quote")
        if sub==0:
            for s in symbols:refs[s,day]=ref[s]
        else:
            require(all(ref[s]==refs[s,day] for s in symbols),"intraday reference changed within fixed nominal day")
        announced=any(n["event_id"].startswith("physical-director-") for n in world["news"])
        require(announced==(shocked and window==241),"incorrect physical announcement timing/absence")
        if window<=PRE_EFFECT_WINDOWS:prefix.update(canonical(p)+b"\n")
        return row
    row=next_frame()
    for event in timeline:
        seq,tick=event["sequence"],event["tick"]
        require(_exact_int(seq,1) and seq==last_seq+1 and _exact_int(tick)
                and last_tick<=tick<=841,"actual timeline not contiguous or time reversed")
        last_seq,last_tick=seq,tick
        et=event["event_type"]
        # The published formal cut follows all background actions. An explicit
        # empty hold has identical origin/apply cuts and writes NO durable event.
        if tick>OFFSET:
            require(tick>closed_formal_tick,"durable event after the same-tick formal cut")
            require(et in ("advance","submit_order","cancel_order","checkpoint_created"),"unexpected formal durable event")
            if et=="advance":
                require(event["accepted"] is None and event["participant_id"] is None and event["action_id"] is None
                        and not event["trades"] and set(event["payload"])=={"until_tick","max_events"}
                        and event["payload"]["until_tick"]==tick and event["payload"]["max_events"] is None
                        and event["response"]["current_tick"]==tick
                        and event["response"]["status"]==("completed" if tick==841 else "running"),
                        "invalid formal lifecycle advance")
                if tick==841:
                    terminal_events+=1
                    require(terminal_events==1,"multiple actual terminal advances")
            elif et=="checkpoint_created":
                cp=event["payload"];before=previous_event
                # Exact durable marker shape from SQLiteStore.record_checkpoint.
                # Recovery and the full independent replay verify checkpoint content.
                require(before is not None and before["event_type"]=="advance" and before["tick"]==tick
                        and event["accepted"] is None and event["participant_id"] is None and event["action_id"] is None
                        and not event["trades"] and set(cp) in ({"base_sequence","base_hash","tick","run_status","compression","state_hash","state_size_bytes"},
                            {"base_sequence","base_hash","tick","run_status","compression","state_hash","state_size_bytes","equity_history"})
                        and cp["base_sequence"]==seq-1
                        and type(before["event_hash"]) is bytes and cp["base_hash"]==before["event_hash"].hex()
                        and cp["tick"]==tick and cp["run_status"]==("completed" if tick==841 else "running")
                        and type(cp["compression"]) is str and bool(cp["compression"])
                        and _hex64(cp["state_hash"]) and _exact_int(cp["state_size_bytes"],1)
                        and event["response"]=={"checkpoint_sequence":seq,"state_hash":cp["state_hash"]},
                        "invalid or misplaced durable checkpoint marker")
            if tick==841:
                require(et in ("advance","checkpoint_created") and terminal_events==1,
                        "market action at terminal rather than lifecycle advance/checkpoint")
        require(not event["trades"] or (et=="submit_order" and event["accepted"] is True),
                "trade not attached to an accepted submit")
        if et in ("submit_order","cancel_order"):
            require(event["participant_id"]!=ENTRANT,"hold control durable entrant action")
        if tick<=PRE_EFFECT_TICK and et in ("advance","submit_order","cancel_order") and tick>=1:
            actors.update(canonical({k:event[k] for k in ("tick","event_type","participant_id","action_id","payload","accepted","response","trades")})+b"\n")
            prefix_actions+=int(et!="advance")
            prefix_trades+=len(event["trades"])
        for t in event["trades"]:
            s=t["instrument_id"];q=t["quantity"];p=t["price_ticks"]
            identity=t["trade_id"]
            require(s in cs and type(t["trade_id"]) is str and t["trade_id"] and identity not in seen
                    and t["buyer_id"]!=ENTRANT and t["seller_id"]!=ENTRANT
                    and t["buyer_id"]!=t["seller_id"] and t["executed_at"]==tick
                    and _exact_int(q,1) and _exact_int(p,1) and tick<=840,"invalid actual trade/own fill/duplicate")
            seen.add(identity);total+=1;cs[s][0]+=q;cs[s][1]+=p*q
            if tick>OFFSET:
                day=(tick-OFFSET-1)//24
                x=daily.setdefault((s,day),[0,0,0]);x[0]+=q;x[1]+=p*q;x[2]+=1
                formal+=1;volume+=q;turnover+=p*q
        previous_event=event
        if row is not None:
            c=row["cut"];p=row["payload"]
            require(seq<=c["head_sequence"],"public cut missing in timeline")
            if seq==c["head_sequence"]:
                h=event["event_hash"]
                require(type(h) is bytes and len(h)==32 and h.hex()==c["head_sha256"]
                        and tick==c["logical_tick"],"public frame cut not bound to actual timeline event")
                q={x["instrument_id"]:x for x in p["quotes"]}
                require(all(cs[s]==[q[s]["cumulative_volume"],q[s]["cumulative_turnover_minor"]] for s in symbols),
                        "actual paid timeline/public cumulative quote differs")
                closed_formal_tick=tick
                row=next_frame()
    require(row is None and window==WINDOWS and last_tick==841 and terminal_events==1 and len(refs)==600
            and total==expected_total_trade_count,"market/terminal/independent trade count incomplete")
    return PaidWindows(symbols,shocked,{k:tuple(v) for k,v in daily.items()},refs,total,formal,
                       volume,turnover,prefix.hexdigest(),actors.hexdigest(),prefix_trades,prefix_actions)

def _window(s:PaidWindows,sym:str,days:tuple[int,...])->dict:
    d=[s.daily.get((sym,i),(0,0,0)) for i in days]
    covered=sum(q>0 for q,t,n in d)
    v=sum((Fraction(t,q) for q,t,n in d if q>0),Fraction(0))/len(days) if covered==len(days) else None
    r=Fraction(sum(s.references[sym,i] for i in days),len(days))
    return {"days":days,"covered":covered,"volume":sum(q for q,t,n in d),"turnover":sum(t for q,t,n in d),
            "trades":sum(n for q,t,n in d),"vwap":v,"reference":r}

def paired_report(h:PaidWindows,h0:PaidWindows,target_symbols:tuple[str,...])->dict:
    """Precommitted pair-specific net return differences; missing day remains null."""
    require(h.shocked and not h0.shocked and h.symbols==h0.symbols
            and h.prefix_digest==h0.prefix_digest and h.semantic_actor_prefix_sha256==h0.semantic_actor_prefix_sha256
            and (h.prefix_trades,h.prefix_actions)==(h0.prefix_trades,h0.prefix_actions),"semantic pre-effective prefix differs")
    require(type(target_symbols) is tuple and len(target_symbols)==4 and len(set(target_symbols))==4
            and set(target_symbols)<set(h.symbols),"exact target universe required")
    other=tuple(s for s in h.symbols if s not in target_symbols)
    base={s:(_window(h,s,PERIODS["pre"]),_window(h0,s,PERIODS["pre"])) for s in h.symbols}
    require(all(a==b for a,b in base.values()),"matched pre-period paid/reference differs")
    def reduce(group:tuple[str,...],entries:dict)->dict:
        vals=[entries[s]["paired_return_delta_bps"] for s in group]
        rr=[entries[s]["reference_paired_return_delta_bps"] for s in group]
        n=sum(v is not None for v in vals)
        return {"expected_symbols":len(group),"covered_symbols":n,
                "paired_return_delta_bps":_ratio(sum((Fraction(v["numerator"],v["denominator"]) for v in vals if v is not None),Fraction(0))/len(group)) if n==len(group) else None,
                "reference_paired_return_delta_bps":_ratio(sum((Fraction(v["numerator"],v["denominator"]) for v in rr),Fraction(0))/len(group))}
    out={}
    for label,days in PERIODS.items():
        if label=="pre":continue
        rows={}
        for sym in h.symbols:
            pre,_=base[sym];a,b=_window(h,sym,days),_window(h0,sym,days)
            # Since matched pre period is exactly equal, difference of arm returns = H-H0 divided by same pre mean.
            rd=10000*(a["vwap"]-b["vwap"])/pre["vwap"] if a["vwap"] is not None and b["vwap"] is not None and pre["vwap"] is not None else None
            ref=10000*(a["reference"]-b["reference"])/pre["reference"]
            rows[sym]={"pre_equal":{**pre,"vwap":_ratio(pre["vwap"]),"reference":_ratio(pre["reference"])},
                       "H":{**a,"vwap":_ratio(a["vwap"]),"reference":_ratio(a["reference"])},
                       "H0":{**b,"vwap":_ratio(b["vwap"]),"reference":_ratio(b["reference"])},
                       "paired_return_delta_bps":_ratio(rd),"reference_paired_return_delta_bps":_ratio(ref)}
        out[label]={"days":days,"target":reduce(target_symbols,rows),"non_target":reduce(other,rows),"per_symbol":rows}
    return {"version":VERSION,"semantic_pre_effect_equal":True,"pre_effect_market_windows":PRE_EFFECT_WINDOWS,
            "pre_effect_tick":PRE_EFFECT_TICK,"target_symbols":target_symbols,"non_target_symbols":other,"non_target_interpretation":"descriptive network spillover, not untreated control basket",
            "periods":out,"scope":"one known public deterministic model pair, no formal rank or real-world causal generalization"}

FLOW_FIELDS=("output_produced_units","internal_sold_units","final_sold_units",
             "internal_receipts_minor","final_receipts_minor","purchase_payments_minor",
             "conversion_payments_minor","operating_payments_minor","cogs_minor")
def check_truth_pair(h_truth:tuple,h0_truth:tuple,symbols:tuple[str,...],target:tuple[str,...])->dict:
    """From separately regenerated and byte-reconciled nominal ledgers; compare paid physical flows."""
    require(len(h_truth)==len(h0_truth)==150 and len(symbols)==20 and len(set(symbols))==20
            and type(target) is tuple and len(target)==4 and len(set(target))==4 and set(target)<set(symbols),"exact physical ledger universe/horizon")
    require(h_truth[:128]==h0_truth[:128],"actual nominal truth before D8 differs")
    other=tuple(s for s in symbols if s not in target)
    fields=("capacity_limit",*FLOW_FIELDS,"net_income_minor")
    out={}
    for label,days in PERIODS.items():
        totals={}
        for key,truth in (("H",h_truth),("H0",h0_truth)):
            groups={"target":dict.fromkeys(fields,0),"non_target":dict.fromkeys(fields,0)}
            system_service=system_final=system_internal=0
            for d in days:
                day=truth[120+d];flows={f.symbol:f for f in day.flows};cap=dict(day.capacity_limits)
                require(day.day==120+d and set(flows)==set(cap)==set(symbols)
                        and len(day.flows)==len(day.capacity_limits)==20,"nominal actual ledger daily coverage")
                for s in symbols:
                    f=flows[s];g=groups["target" if s in target else "non_target"]
                    require(_exact_int(cap[s]),"negative nominal capacity")
                    g["capacity_limit"]+=cap[s]
                    for n in FLOW_FIELDS:
                        x=getattr(f,n);require(_exact_int(x),"negative actual physical payment/flow");g[n]+=x
                    g["net_income_minor"]+=f.internal_receipts_minor+f.final_receipts_minor-f.cogs_minor-f.operating_payments_minor
                system_service+=day.total_external_service_receipts_minor
                system_final+=day.total_final_payment_minor
                system_internal+=day.total_intercompany_payment_minor
            totals[key]={**groups,"system":{"paid_external_service_receipts_minor":system_service,
                                         "paid_final_payment_minor":system_final,
                                         "paid_intercompany_payment_minor":system_internal}}
        delta={g:{k:totals["H"][g][k]-totals["H0"][g][k] for k in totals["H"][g]} for g in totals["H"]}
        out[label]={"days":days,**totals,"H_minus_H0":delta}
    return {"pre_effect_truth_equal":True,"true_effective_days":list(range(8,18)),
            "non_target_interpretation":"descriptive network spillover, not untreated control basket","periods":out,"scope":"actual nominal model ledger paid physical flows; no equity price assignment"}
