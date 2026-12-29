"""Independent source-only selector parity: regenerate frozen policy actions
against already independently verified actual HTTP observations. No market.
Never call the participant adapter, network, SDK, or any host logic.
"""
from __future__ import annotations
import argparse
from dataclasses import asdict
from hashlib import sha256
import sys
from pathlib import Path
import types

# Verify the retained independent v3 wire parser *before* import.
HELPER_SHA="e6436e9c477b9e5aa83ee80107d122f3161f60c123e24b650a36f7fa3bc6722c"
helper=Path(__file__).resolve().parent.parent/"external-verifier"/"verify_bound_external_v3.py"
if not helper.is_file():
    # Source-only checkout keeps the exact helper adjacent to this script.
    helper=Path(__file__).resolve().with_name("verify_bound_external_v3.py")
if helper.is_symlink() or getattr(helper.lstat(),"st_file_attributes",0)&0x400:
    raise RuntimeError("independent wire parser path")
helper_raw=helper.read_bytes()
if sha256(helper_raw).hexdigest()!=HELPER_SHA:
    raise RuntimeError("independent wire parser identity")
m=types.ModuleType("verify_bound_external_v3");m.__file__=str(helper);sys.modules[m.__name__]=m
exec(compile(helper_raw,str(helper),"exec"),m.__dict__)
from verify_bound_external_v3 import Reject, check, canonical, digest, sha, parse, equal, subset, fieldset, file_sha, file_bytes, rows, read_trace, unwrap, hexhash

VERSION="marketworld-endogenous-local-selector-parity-v1"
TRACE="marketworld-endogenous-local-policy-trace-v1"
LIMITATION="No wire field supplies explicit, valid, issuer-level directional fact; no directional fact mapped."
SCOPE="independent-as-of-observation-normalization-and-exact-frozen-policy-regeneration;actual-admitted-actions-not-model-cognition-or-economic-quality"
DOMAIN=b"marketworld-random-control-v1\0seed-commitment\0"

def exact(path,expected,lf=False):
    raw=file_bytes(path)
    out=parse(raw)
    check(hexhash(expected) and sha(raw)==expected and raw==canonical(out)+(b"\n" if lf else b""),"selector-exact-committed-json")
    return out

def natural(v):
    return type(v) is int and v>=0

def identity(row_list,key):
    out={}
    for item in row_list:
        check(type(item) is dict and type(item.get(key)) is str and item[key] and item[key] not in out, "selector-unique-record")
        out[item[key]]=item
    return out

class AsOf:
    """Independently reconstruct chronological *paid* closes. A stale print
    is not a current completed-day close. No reference or future mark."""
    def __init__(self,contract,history):
        check(contract["decisions"]==180 and contract["market_windows"]==720
              and history["history_sessions"]==120,"selector-clock")
        subset(contract["fee_execution"],{"fee_bps":5,"fee_denominator":10000,"reserve_rule":"unit-share-ceil-v1"},"selector-fee")
        bars={}
        for x in history["traded_history"]:
            s=x["symbol"];d=x["day"];v=x["volume"];c=x["trade_count"];p=x["close_ticks"]
            check(type(s) is str and type(d) is int and -120<=d<0 and (s,d) not in bars
                  and natural(v) and natural(c)
                  and ((v>0 and c>0 and type(p) is int and p>0) or (v==c==0 and p is None)),
                  "selector-actual-historical-paid-close")
            bars[s,d]=p
        self.symbols=sorted({s for s,d in bars})
        check(len(self.symbols)==20 and len(bars)==2400,"selector-history-cell-coverage")
        self.hist={s:[bars[s,d] for d in range(-120,0)] for s in self.symbols}
        self.history_hash=history["history_sha256"]
        self.last_round=0;self.last_day=-1;self.last_map=None;self.roster=None;self.last_rev=-1

    def normalized(self,w):
        n=w["round"];tick=121+4*(n-1);day=(n-1)//6
        check(type(n) is int and n==self.last_round+1 and n<=180
              and w["market_window"]==1+4*(n-1) and w["tick"]==tick and w["max_actions"]==16,
              "selector-actual-decision-coordinates")
        subset(w["trading_rules"],{"fee_bps":5,"fee_policy":"account-carry-fee-v1","lot_sizes":dict.fromkeys(self.symbols,1)},"selector-lot-rules")
        if n==1:
            subset(w["public_history"],{"route":"/history","history_sha256":self.history_hash,"sessions":120},"selector-history-anchor")
        previous=w["prior_traded_closes"];boundary=120+24*day
        fieldset(previous,{"market_window","boundary","mapping","sha256"},"selector-prior-close-fields")
        mapping=previous["mapping"]
        check(previous["market_window"]==day*24+1 and previous["boundary"]==boundary
              and set(mapping)==set(self.symbols) and digest(mapping)==previous["sha256"],"selector-prior-close-cut")
        if day==self.last_day:
            equal(previous,self.last_map,"selector-prior-close-unchanged-within-day")
        else:
            check(day==self.last_day+1,"selector-no-skipped-day")
            for s in self.symbols:
                x=mapping[s];fieldset(x,{"price_ticks","last_trade_tick","completed_through_tick"},"selector-prior-close-cell")
                t=x["last_trade_tick"];p=x["price_ticks"]
                check(x["completed_through_tick"]==boundary and
                      ((t is None and p is None) or (natural(t) and t<=boundary and type(p) is int and p>0)),"selector-actual-close-cell")
                if not day:
                    check(self.hist[s][-1]==(p if t==boundary else None),"selector-history-prior-close-agreement")
                else:
                    self.hist[s].append(p if t is not None and boundary-23<=t<=boundary else None)
            self.last_day=day;self.last_map=previous
        profiles=identity(w["public_company_profiles"],"symbol")
        check(set(profiles)==set(self.symbols),"selector-public-issuer-coverage")
        roster={s:profiles[s]["industry"] for s in self.symbols}
        check(all(x is None or (type(x) is str and x) for x in roster.values()),"selector-sector")
        if self.roster is not None:equal(roster,self.roster,"selector-static-public-roster")
        self.roster=roster
        o=w["observation"];revision=o["market_revision"];fee=w["execution_fee_state"]
        check(natural(revision) and revision>=self.last_rev and revision==fee["market_revision"] and o["current_tick"]==tick,
              "selector-current-observed-revision")
        account=o["account"];cash=account["cash_minor"];avail=account["available_cash_minor"];reserve=account["reserved_cash_minor"]
        check(all(map(natural,(cash,avail,reserve))) and cash==avail+reserve,"selector-actual-cash-available")
        pos=identity(account["positions"],"instrument_id");orders=identity(w["own_orders"],"order_id")
        quotes=identity(o["instruments"],"instrument_id")
        check(set(quotes)==set(self.symbols) and set(pos)<=set(quotes),"selector-actual-quote-holding-coverage")
        apos=[];rpos=[];live=[];asides=[];rsides=[]
        for s in sorted(pos):
            v=pos[s];q,rv,av=v["quantity"],v["reserved_quantity"],v["available_quantity"]
            check(all(map(natural,(q,rv,av))) and q==rv+av,"selector-position-reserve")
            apos.append(dict(instrument_id=s,quantity=q,available_quantity=av))
            rpos.append(dict(instrument_id=s,quantity=q,reserved_quantity=rv))
        for oid in sorted(orders):
            v=orders[oid]
            check(v["instrument_id"] in quotes and type(v["remaining_quantity"]) is int and v["remaining_quantity"]>0
                  and v["current_tick"]==tick and v["market_revision"]==revision,"selector-own-active-order")
            live.append(dict(instrument_id=v["instrument_id"],order_id=oid))
        for s in self.symbols:
            v=quotes[s];b=v["best_bid"];a=v["best_ask"];halt=v["trading_halted"]
            check(type(halt) is bool and all(q is None or (type(q) is list and len(q)==2 and
                  all(type(x) is int and 0<x<=2**31-1 for x in q)) for q in (b,a)),"selector-actual-first-fifo")
            rsides.append(dict(instrument_id=s,best_bid=b,best_ask=a,trading_halted=halt))
            bp,bq=b if b is not None and not halt else (None,0)
            ap,aq=a if a is not None and not halt else (None,0)
            asides.append(dict(instrument_id=s,bid_ticks=bp,bid_fifo_quantity=bq,ask_ticks=ap,
                               ask_fifo_quantity=aq,traded_closes_ticks=list(self.hist[s]),sector=roster[s]))
        self.last_round=n;self.last_rev=revision
        view=dict(round=n,total_rounds=180,max_actions=16,fee_bps=5,fee_denominator=10000,
                  cash_minor=cash,available_cash_minor=avail,instruments=asides,positions=apos,
                  active_orders=live,active_directional_facts=[])
        feasible=dict(round=n,max_actions=16,observation=dict(market_revision=revision,
                      account=dict(cash_minor=cash,available_cash_minor=avail,positions=rpos),instruments=rsides),
                      public_company_profiles=[dict(symbol=s,industry=roster[s]) for s in self.symbols],own_orders=live)
        return view,feasible

def b_input(policy,view):
    # Independent typed adapter: first FIFO only, no future, no inferred news.
    quotes=tuple(policy.Quote(v["instrument_id"],v["bid_ticks"],v["ask_ticks"],
                              v["bid_fifo_quantity"] or None,v["ask_fifo_quantity"] or None) for v in view["instruments"])
    pos=tuple(policy.Position(v["instrument_id"],v["quantity"],v["quantity"]-v["available_quantity"]) for v in view["positions"])
    orders=tuple(policy.OwnOrder(v["order_id"],v["instrument_id"]) for v in view["active_orders"])
    return policy.Frame(view["round"],180,16,5,view["cash_minor"],view["available_cash_minor"],quotes,pos,orders,())

def module_from_exact(path,expected):
    raw=file_bytes(path)
    check(hexhash(expected) and sha(raw)==expected,"selector-frozen-policy-hash")
    name="_independent_local_selector_frozen_policy"
    check(name not in sys.modules,"selector-policy-must-be-fresh")
    m=types.ModuleType(name);m.__file__=str(path);sys.modules[name]=m
    exec(compile(raw,str(path),"exec"),m.__dict__)
    return m

def wrap_window(d,p):
    w=unwrap(d["window"],p)
    fills=list(w["execution_updates"]["fills"])
    for cont in d["private_fill_pages"]:
        fills.extend(unwrap(cont,p)["fills"])
    return dict(window=w,execution_fee_state=w["execution_fee_state"],actual_fee_receipts=fills)

def wrap_terminal(t,a,p):
    inner=unwrap(t["value"],p,terminal=True)
    return dict(terminal=t["value"],execution_fee_state=inner["execution_fee_state"],
                actual_fee_receipts=inner["final_unseen_fills"],ack=a["value"])

def verify_trace(sdk,selector,p,entrant,policy,key,key_commit):
    check(len(selector)==362 and selector[0]["kind"]=="start","selector-complete-row-coverage")
    start=selector[0]
    equal(start,dict(kind="start",version=TRACE,entrant=entrant,policy_sha256=p["policy_sha256"],
                     sdk_adapter_sha256=p["sdk_sha256"],base_sdk_sha256=p["base_sdk_sha256"],
                     control_key_commitment=key_commit,directional_fact_limitation=LIMITATION),"selector-frozen-start")
    decisions,phases,terminal,ack=read_trace(sdk)
    contract=sdk[0]["value"];history=unwrap(sdk[1]["value"],p)
    normalizer=AsOf(contract,history)
    instance=(policy.Policy() if entrant=="B" else policy.RandomControl(key,key_commit) if entrant=="RANDOM"
              else policy.HoldControl() if entrant=="HOLD" else None)
    actual_count=0;holds=0
    for n,(decision,_pages) in enumerate(decisions,1):
        raw=wrap_window(decision,p)
        equal(selector[2*n-1],{"kind":"verified_window","round":n,"value":raw},"selector-window-vs-actual-verified-sdk-trace")
        v,feasibility=normalizer.normalized(raw["window"])
        rationale=None
        if entrant=="A":
            normalized=v;actions=policy.choose_actions(v)
        elif entrant=="B":
            frame=b_input(policy,v);normalized=asdict(frame);actions=instance.choose(frame)
        elif entrant=="HOLD":
            normalized={"round":n,"observed_revision":feasibility["observation"]["market_revision"]}
            actions,rationale=instance.choose(normalized)
            check(actions==[] and rationale=={"reason":"predeclared-hold"},"selector-hold-explicit-no-orders")
        else:
            normalized=feasibility;actions,rationale=instance.choose(normalized)
        row=selector[2*n]
        fieldset(row,{"kind","round","normalized","actions","rationale","admission","normalize_and_select_elapsed_ns"},"selector-selection-fields")
        check(natural(row["normalize_and_select_elapsed_ns"]) and type(actions) is list and len(actions)<=16
              and all(type(x) is dict for x in actions),"selector-action-domain")
        subset(row,dict(kind="selection",round=n,normalized=normalized,actions=actions,rationale=rationale,
                        admission=decision["receipt"]),"selector-independent-normalization-policy-regeneration")
        subset(decision,{"status":202,"reason":entrant+"-frozen-policy"},"selector-actual-labelled-admission")
        equal(actions,decision["body"]["actions"],"selector-regenerated-actions-vs-actual-admission")
        check(decision["body"]["observed_revision"]==raw["execution_fee_state"]["market_revision"],"selector-actual-admission-revision")
        actual_count+=len(actions);holds+=not actions
    equal(selector[-1],{"kind":"verified_terminal","value":wrap_terminal(terminal,ack,p)},"selector-verified-terminal-ack")
    check(ack["status"]==200 and ack["value"]["status"]=="acknowledged","selector-actual-terminal-ack")
    return actual_count,holds

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ("precommit","primary-result","client-trace","selector-trace","policy-file","output"):ap.add_argument("--"+k,required=True,type=Path)
    for k in ("precommit-sha256","primary-result-sha256","selector-trace-sha256","verifier-sha256"):ap.add_argument("--"+k,required=True)
    ap.add_argument("--entrant",required=True,choices=("A","B","HOLD","RANDOM"))
    ap.add_argument("--control-key",type=Path);ap.add_argument("--control-key-commitment")
    a=ap.parse_args()
    try:
        check(hexhash(a.verifier_sha256) and file_sha(Path(__file__))==a.verifier_sha256,"selector-verifier-frozen-source")
        p=exact(a.precommit,a.precommit_sha256)
        primary=exact(a.primary_result,a.primary_result_sha256,lf=True)
        subset(primary,{"version":"marketworld-endogenous-local-independent-external-v1",
                        "status":"independent-actual-endogenous-local-participant-verified-unranked",
                        "precommit_sha256":a.precommit_sha256,"policy_sha256":p["policy_sha256"],
                        "sdk_sha256":p["sdk_sha256"],"base_sdk_sha256":p["base_sdk_sha256"],
                        "actual_decisions":180,"actual_terminal_ack":True,"independently_verified_own_cuts":181,
                        "external_endogenous_actor_intent_replay_verified":True,"independent_actual_projection_verified":True,
                        "ranking_eligible":False,"score_eligible":False},"selector-independently-verified-primary-result")
        check(file_sha(a.client_trace)==primary["client_trace_sha256"] and file_sha(a.selector_trace)==a.selector_trace_sha256,
              "selector-exact-protected-trace")
        # Trusted externally committed R key is never emitted, and no new key/seed derived here.
        key=None
        if a.entrant=="RANDOM":
            check(a.control_key is not None and hexhash(a.control_key_commitment),"selector-r-key-required")
            key=file_bytes(a.control_key,32)
            check(len(key)==32 and sha(DOMAIN+key)==a.control_key_commitment,"selector-r-committed-key")
        else:check(a.control_key is None and a.control_key_commitment is None,"selector-unexpected-r-key")
        sdk=rows(a.client_trace,14000);selector=rows(a.selector_trace,362)
        policy=module_from_exact(a.policy_file,p["policy_sha256"])
        count,holds=verify_trace(sdk,selector,p,a.entrant,policy,key,a.control_key_commitment)
        check(type(count) is int and count==primary["actual_action_counts"]["entrant_actions"] and 0<=holds<=180,
              "selector-actual-durable-entrant-action-count")
        # Recheck immutable trace and source after policy replay.
        check(file_sha(a.client_trace)==primary["client_trace_sha256"] and file_sha(a.selector_trace)==a.selector_trace_sha256
              and file_sha(a.policy_file)==p["policy_sha256"],"selector-input-modified")
        result=dict(version=VERSION,status="independent-normalized-policy-actions-match-actual-admissions-unranked",
                    entrant=a.entrant,precommit_sha256=a.precommit_sha256,primary_result_sha256=a.primary_result_sha256,
                    client_trace_sha256=primary["client_trace_sha256"],selector_trace_sha256=a.selector_trace_sha256,
                    policy_sha256=p["policy_sha256"],selector_verifier_sha256=a.verifier_sha256,actual_decisions=180,
                    matched_normalized_inputs=180,matched_regenerated_action_lists=180,actual_action_count=count,
                    actual_explicit_hold_count=holds,actual_terminal_ack=True,ranking_eligible=False,score_eligible=False,scope=SCOPE)
        with a.output.open("xb") as f:f.write(canonical(result)+b"\n")
        return 0
    except Reject as e:
        print("selector parity rejected:",str(e),file=sys.stderr);return 1
    except Exception as e:
        print("selector parity failed:",type(e).__name__,file=sys.stderr);return 2

if __name__=="__main__":raise SystemExit(main())
