"""Independent PR63 combined full-run replay; raw client/owner artifacts stay private."""
from __future__ import annotations

import hashlib
import json
import sys
import statistics
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from private_replay import audit_private_boundaries
from marketworld.evaluation.intraday_research_scoring import _match_action
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.continuous_history import audit_continuous_prefix
from marketworld.scenarios.economic_trial import RUN_ID, _specs
from marketworld.scenarios.background_market import build_roster
from marketworld.scenarios.paced_http_full_plan import Plan, ROLE_SIZING, MOMENTUM_ANCHOR
from marketworld.scenarios.paced_http_full_runtime import HISTORY, ROLE
from marketworld.scenarios.product_research import canonical, digest
from marketworld.scenarios.windows import ENTRANT, _public_receipt
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.v10_init import InitManifest

def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def same(a, b, msg):
    require(canonical(a) == canonical(b), msg)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def own_account(run):
    acct = run.account(ENTRANT)
    return {
        "cash_minor": acct.cash_minor,
        "reserved_cash_minor": acct.reserved_cash_minor,
        "available_cash_minor": acct.available_cash_minor,
        "positions": [
            {
                "instrument_id": i.instrument_id,
                "quantity": acct.positions.get(i.instrument_id, 0),
                "reserved_quantity": acct.reserved_positions.get(i.instrument_id, 0),
                "available_quantity": acct.available_position(i.instrument_id),
            }
            for i in run.config.instruments
        ],
    }


def own_orders(run, used):
    result = []
    for oid in sorted(used):
        r = run.own_order(ENTRANT, "entrant:" + oid)
        if r is not None:
            result.append(
                {
                    "order_id": oid,
                    "instrument_id": r.instrument_id,
                    "side": r.side,
                    "limit_price_ticks": r.limit_price_ticks,
                    "remaining_quantity": r.remaining_quantity,
                    "reserved_cash_minor": r.cash_reserved_minor,
                    "current_tick": run.current_tick,
                    "market_revision": run.market_revision,
                }
            )
    return result


def fill_page(durable_fills, head, sequence, index):
    # Read-only sealed store intentionally does not expose writer fill lookup;
    # replay all immutable actual timeline trade rows, then independently apply
    # the exact public cursor semantics and bounded sequence window.
    through = min(head, sequence + 2047)
    rows = [
        r
        for r in durable_fills
        if sequence <= r["sequence"] <= through
        and (r["sequence"] > sequence or r["trade_index"] >= index)
    ][:257]
    fills = []
    for r in rows[:256]:
        buy = r["buyer_id"] == ENTRANT
        fills.append(
            {
                "sequence": r["sequence"],
                "trade_index": r["trade_index"],
                "trade_id": r["trade_id"],
                "instrument_id": r["instrument_id"],
                "side": "buy" if buy else "sell",
                "order_id": r["buy_order_id" if buy else "sell_order_id"].removeprefix("entrant:"),
                "price_ticks": r["price_ticks"],
                "quantity": r["quantity"],
                "executed_at": r["executed_at"],
            }
        )
    if len(rows) > 256:
        next_seq, next_index = rows[256]["sequence"], rows[256]["trade_index"]
    else:
        next_seq, next_index = through + 1, 0
    return {
        "fills": fills,
        "has_more": next_seq <= head,
        "next_sequence": next_seq,
        "next_trade_index": next_index,
    }



def verify(root: Path, precommit: dict) -> dict:
    receipt = read(root / "operator-receipt.json")
    status = read(root / "safe-status.json")
    require(status["success"] and status["operator_receipt_sha256"] == sha(root/"operator-receipt.json"),
            "separate operator receipt digest differs")
    require(receipt["trace_sha256"] == sha(root / "client.jsonl"), "client trace changed")
    require(receipt["precommit_sha256"] == sha(root / "precommit.json"), "precommit changed")
    m = root / "market"
    e = read(m / "full-evidence.json")
    pub = read(m / "public-result.json")
    for filename, key in (("full-evidence.json", "evidence_sha256"),
                          ("public-result.json", "result_sha256")):
        require(sha(m / filename) == receipt[key], "operator evidence changed")
    require(e["source_attestation"]["commitment"] == precommit["source_attestation"]
            and e["plan_commitment"] == precommit["plan_commitment"]
            and e["transport_commitment"] == precommit["transport_commitment"]
            and e["terminal_ack"] is True and pub["terminal_ack"] is True
            and not e["ranking_eligible"] and not pub["ranking_eligible"]
            and e["actual_http_client"] and not pub["full_actual_hour"], "receipt scope")
    fixture = Path(__import__("marketworld").__file__).parent / "scenarios/fixtures/exam_stimulus_known_demo.json"
    plan = Plan("v2-scripted", fixture, role_sizing=ROLE_SIZING, momentum_anchor=MOMENTUM_ANCHOR)
    require(plan.commitment == precommit["plan_commitment"], "plan differs")
    rows = [json.loads(s) for s in (root / "client.jsonl").read_bytes().splitlines()]
    def one(kind):
        vals = [r for r in rows if r["kind"] == kind]
        require(len(vals)==1, "missing or duplicate client " + kind)
        return vals[0]
    contract = one("contract")["value"]
    require(contract["plan_commitment"] == plan.commitment
            and contract["transport_commitment"] == precommit["transport_commitment"]
            and digest(contract["transport_identity"]) == contract["transport_commitment"],
            "observed contract differs")
    h = one("history")["value"]
    require(h["history_sha256"] == digest({k:v for k,v in h.items() if k!="history_sha256"})
            and h["history_sessions"]==120 and len(h["traded_history"])==2400,
            "history scope")
    same(h["traded_history"], read(m/"history-bars.json"), "actual history differs")
    world = plan.world()
    same(h["reference_history"], [
        {"day":v.day,"reference_ticks":v.reference_ticks,"index_levels":v.index_levels}
        for v in world.history
    ], "public history reference differs")
    ds = [r for r in rows if r["kind"]=="decision"]
    require(len(ds)==len(e["decision_ingress"])==len(e["execution_receipts"])==180,
            "decision coverage")
    term = one("terminal")["value"]
    terminal_sha = term["terminal_receipt_sha256"]
    body = {k:v for k,v in term.items() if k!="terminal_receipt_sha256"}
    same(body,e["terminal"],"terminal response differs")
    require(terminal_sha==e["terminal_receipt_sha256"]==pub["terminal_receipt_sha256"]
            ==digest({"version":"terminal-receipt-v2","plan_commitment":plan.commitment,"terminal":body}),
            "terminal receipt digest")
    ack=one("ack")
    require(one("terminal")["calculated_digest"]==terminal_sha
            and ack["status"]==200 and ack["digest"]==terminal_sha
            and ack["value"]["terminal_receipt_sha256"]==terminal_sha,"client actual ACK differs")
    prior=[];facts=[];expected_actions={}
    for n,(r,d,x) in enumerate(zip(ds,e["decision_ingress"],e["execution_receipts"],strict=True),1):
        w=r["window"];decision=r["body"]
        require(r["status"]==202 and w["round"]==n==d["round"]==x["round"]
                and digest(w)==d["frozen_request_sha256"] and digest(decision)==d["decision_sha256"]
                and w["plan_commitment"]==plan.commitment,"actual window/decision hash")
        same(decision,x["decision"],"execution decision differs")
        same(w["previous_receipts"],prior,"previous receipts differ")
        prior=x["receipts"]
        if "private_physical_fact" in w:facts.append((n,digest(w["private_physical_fact"])))
        for i,a in enumerate(decision["actions"]):
            expected_actions[f"paced-http-full:{n}:{i}"]=[a,{"tick":w["tick"]}]
    require(facts==[(37,e["private_fact_sha256"])],"private fact cutoff")
    same(body["final_receipts"],prior,"final receipt differs")
    db=m/"full.sqlite3";db_sha=sha(db);require(db_sha==e["db_sha256"],"DB digest")
    manifest=InitManifest.model_validate(read(m/"market-manifest.json"))
    anchors=[json.loads(t) for t in (m/"private-momentum-anchors.jsonl").read_bytes().splitlines()]
    require(len(anchors)==30 and e["momentum_anchor_verified_boundaries"]==[120+24*i for i in range(30)],
            "anchor coverage")
    same(anchors,e["momentum_anchor_rows"],"private persisted anchors")
    depth_path=m/"public-market-depth.json";depth=read(depth_path)["windows"]
    require(len(depth)==720 and sha(depth_path)==e["aggregate_top_depth"]["raw_sha256"],"depth artifact")
    expected_boundary={120+24*i:a for i,a in enumerate(anchors)}
    latest={f.symbol:None for f in world.firms};checked=[]
    def check_anchor(boundary):
        a=expected_boundary[boundary]
        require(a["market_window"]==1+(boundary-120) and a["boundary"]==boundary
                and digest(a["mapping"])==a["sha256"],"anchor commitment")
        same(a["mapping"], {s:{"price_ticks":v[0] if v else None,
            "last_trade_tick":v[1] if v else None,"completed_through_tick":boundary}
            for s,v in latest.items()},"anchor actual trade provenance")
        checked.append(boundary)
    durable_fills=[];actual_by_round={};initiated=0;used=set();cursor=None;accounts=orders=pages=depth_count=0
    roles={};gross_buy=gross_sell=fees=0
    roster=build_roster(_specs(world,HISTORY),plan.config.background_traders,plan.config.seed,
        liquidity_profile="notional-v1",listed_shares={f.symbol:f.shares for f in world.firms},
        background_role_allocation_policy=ROLE)
    role_by_id={t.participant_id:t.role for t in roster}
    with closing(_HybridReadStore(db)) as store:
        require(store.verify_hash_chain(RUN_ID),"durable chain")
        for event in store.iter_timeline(RUN_ID,include_trades=True):
            tick=event["tick"]
            for boundary in expected_boundary:
                if boundary<tick and boundary not in checked:check_anchor(boundary)
            for i,tr in enumerate(event["trades"]):
                require(tr["executed_at"]==tick,"trade tick")
                latest[tr["instrument_id"]]=(tr["price_ticks"],tr["executed_at"])
                if ENTRANT in (tr["buyer_id"],tr["seller_id"]):
                    durable_fills.append({**tr,"sequence":event["sequence"],"trade_index":i})
                    n=tr["quantity"]*tr["price_ticks"]
                    if tr["buyer_id"]==ENTRANT:gross_buy+=n;fees+=n*manifest.fee_bps//10000
                    if tr["seller_id"]==ENTRANT:gross_sell+=n;fees+=n*manifest.fee_bps//10000
            if tick>120 and event["participant_id"] in role_by_id and event["event_type"]=="submit_order":
                role=role_by_id[event["participant_id"]];side=event["payload"]["side"]
                v=roles.setdefault(role,{"buy":0,"sell":0,"rejected":0})
                v[side]+=1;v["rejected"]+=not event["accepted"]
            if event["participant_id"]==ENTRANT and event["event_type"] in ("submit_order","cancel_order"):
                _match_action(event,expected_actions.pop(event["action_id"]))
                n=(tick-121)//4+1
                actual_by_round.setdefault(n,[]).append(_public_receipt(RunManager._receipt_from_record({**event,"run_id":RUN_ID})))
                initiated+=len(event["trades"])
        require(checked==list(expected_boundary) and not expected_actions
                and len(durable_fills)==e["durable_participant_party_fill_count"]
                and initiated==e["durable_initiated_fill_count"]==e["durable_actor_fills"],
                "independent anchor or durable party diagnostics")
        for role,audit in e["role_sizing_audit"].items():
            require(audit.get("original_intents",0)+audit.get("original_no_intent",0)==audit["windows"]
                    and audit.get("emitted_intents",0)+audit.get("sizing_skips",0)==audit.get("original_intents",0)
                    and audit.get("emitted_intents",0)==roles.get(role,{}).get("buy",0)+roles.get(role,{}).get("sell",0),
                    "role sizing counters disagree with actual submissions")
        for n,x in enumerate(e["execution_receipts"],1):
            same(x["receipts"],actual_by_round.get(n,[]),"actual receipt replay")
        prefix=audit_continuous_prefix(store,manifest,ENTRANT,replay=True)
        same(prefix.bars,h["traded_history"],"history replay")
        cursor=[prefix.head_sequence+1,0]
        coverage=e["private_fill_coverage_trace"]
        require(len(coverage)==180,"accepted coverage length")
        def capture(run,head):
            nonlocal cursor,accounts,orders,pages,depth_count
            drow=depth[run.current_tick-121]
            require(drow["market_revision"]==run.market_revision and drow["logical_tick"]==run.current_tick,
                    "depth revision")
            expected=[]
            for i in run.config.instruments:
                q=run.snapshot(i.instrument_id)
                bid=run.top_price_depth(i.instrument_id,Side.BUY)
                ask=run.top_price_depth(i.instrument_id,Side.SELL)
                expected.append({"instrument_id":i.instrument_id,"trading_halted":q.trading_halted,
                    "bid":asdict(bid) if bid else None,"ask":asdict(ask) if ask else None})
            same(drow["instruments"],expected,"independent actual depth")
            depth_count+=1
            if (run.current_tick-121)%4: return
            n=(run.current_tick-121)//4+1;r=ds[n-1];w=r["window"]
            same(w["observation"],{"run_id":RUN_ID,"run_status":run.status,"current_tick":run.current_tick,
                "market_revision":run.market_revision,
                "instruments":[asdict(run.snapshot(i.instrument_id)) for i in run.config.instruments],
                "account":own_account(run)},"actual private account/quotes")
            accounts+=1
            same(w["own_orders"],own_orders(run,used),"actual private order list")
            orders+=1
            same(w["prior_traded_closes"],anchors[(n-1)//6],"actual anchor delivered")
            first=w["execution_updates"];snap=first["snapshot"]
            received=[{k:v for k,v in first.items() if k!="snapshot"}]
            require(snap["committed_head"]==head and snap["observed_revision"]==run.market_revision
                    and snap["round"]==n,"actual frozen page snapshot head/revision")
            for j,p in enumerate(r.get("private_fill_pages",[]),2):
                require(p["page"]==j and all(p[k]==v for k,v in snap.items()),"continuation identity")
                received.append({k:p[k] for k in ("fills","has_more","next_sequence","next_trade_index")})
            require(snap["page_count"]==len(received) and digest(received)==snap["pages_sha256"],
                    "page chain digest")
            for j,actual in enumerate(received):
                want=fill_page(durable_fills,head,*cursor)
                same(actual,want,"independent actual page")
                require(want["has_more"]==(j<len(received)-1),"incomplete page chain")
                cursor=[want["next_sequence"],want["next_trade_index"]];pages+=1
            cover=coverage[n-1]
            same(cover,{**snap,"first_page_served":True,
                "continuation_pages_served":len(received)-1,"final_cursor":cursor},"accepted coverage")
            for a in r["body"]["actions"]:
                if a["kind"]=="submit":used.add(a["order_id"])
        audit_private_boundaries(store,manifest,ENTRANT,offset=120,path=m/"public-market-tape.jsonl",
                                 expected_digest=e["quote_tape_sha256"],market_windows=720,on_capture=capture)
        require(accounts==orders==180 and depth_count==720,"private/depth replay completeness")
        run=RunManager(store).get_run(RUN_ID)
        require(stream_state_fingerprint(run)==e["state_fingerprint"] and run.current_tick==841,
                "independent terminal replay")
        same(body["actual_account"],own_account(run),"terminal own account")
        _,valuation=run.value_portfolio(ENTRANT)
        same(body["actual_mark_valuation"],asdict(valuation),"terminal marked valuation")
        same(body["own_orders"],own_orders(run,used),"terminal open orders")
        head=store.timeline_head_sequence(RUN_ID);unseen=[]
        for _ in range(64):
            f=fill_page(durable_fills,head,*cursor);unseen.extend(f["fills"])
            cursor=[f["next_sequence"],f["next_trade_index"]]
            if not f["has_more"]:break
        else:raise ValueError("terminal cursor drain")
        same(body["final_unseen_fills"],unseen,"actual terminal fills")
        same(body["final_fill_cursor"],cursor,"actual terminal cursor")
        same(body["latest_accepted_fill_snapshot"],coverage[-1],"terminal last coverage")
        init_cash=next(x.cash_minor for x in manifest.participants if x.participant_id==ENTRANT)
        require(init_cash+gross_sell-gross_buy-fees==valuation.cash_minor,"per-fill actual cash/fees")
    require(sha(db)==db_sha,"read-only audit altered DB")
    # Actual entrant actions after the early physical packet, not inferred counterfactual benefit.
    actions=[a for r in ds for a in r["body"]["actions"]]
    after_fact=[a for r in ds[36:60] for a in r["body"]["actions"]]
    private_action=ds[36]["window"]["private_physical_fact"]["action"]
    target=private_action["target"]
    target_symbols={p["symbol"] for p in ds[36]["window"]["public_company_profiles"]
                    if p["industry"]==target}
    target_actions=[a for a in after_fact if a.get("instrument_id") in target_symbols]
    def position_at(r):
        return sum(p["quantity"] for p in r["window"]["observation"]["account"]["positions"]
                   if p["instrument_id"] in target_symbols)
    result={"scope":"one actual Windows known engineering combined research session, not score/rank/real hour",
        "platform":sys.platform,"precommit_sha256":receipt["precommit_sha256"],
        "external_trace_sha256":receipt["trace_sha256"],"source_attestation":e["source_attestation"]["commitment"],
        "plan_commitment":plan.commitment,"transport_commitment":e["transport_commitment"],
        "actual_market_windows":720,"actual_decisions":180,"independent_accounts":accounts,
        "independent_orders":orders,"independent_private_pages":pages,
        "actual_continuation_pages":pages-180,"actual_depth_boundaries_replayed":depth_count,
        "actual_anchor_boundaries_verified":len(checked),"actual_party_fills":len(durable_fills),
        "actual_initiated_fills":initiated,"actual_passive_party_fills":len(durable_fills)-initiated,
        "actual_fee_minor":fees,"actual_buy_minor":gross_buy,"actual_sell_minor":gross_sell,
        "actual_final_cash_minor":valuation.cash_minor,"actual_final_mark_equity_minor":valuation.equity_minor,
        "actual_final_open_orders":len(body["own_orders"]),"actual_terminal_unseen_fills":len(unseen),
        "terminal_digest_verified":True,"terminal_ack":True,"role_actual_submissions":roles,
        "actual_hold_count":sum(not r["body"]["actions"] for r in ds),
        "actual_submit_count":sum(a["kind"]=="submit" for a in actions),
        "actual_cancel_count":sum(a["kind"]=="cancel" for a in actions),
        "actual_private_fact_round":37,
        "actual_private_target_industry":target,
        "target_industry_shares_at_round37":position_at(ds[36]),
        "target_industry_shares_at_round61":position_at(ds[60]),
        "target_industry_submit_buys_round37_60":sum(a["kind"]=="submit" and a["side"]=="buy" for a in target_actions),
        "target_industry_submit_sells_round37_60":sum(a["kind"]=="submit" and a["side"]=="sell" for a in target_actions),
        "actual_role_sizing_audit_reconciled":True,
        "actual_page_continuation_coverage_gap":pages==180,
        "entrant_submitted_buys_round37_60":sum(a["kind"]=="submit" and a["side"]=="buy" for a in after_fact),
        "entrant_submitted_sells_round37_60":sum(a["kind"]=="submit" and a["side"]=="sell" for a in after_fact),
        "db_bytes":pub["db_bytes"],"actual_wall_seconds":pub["actual_wall_seconds"],
        "max_ingress_ms":max((d["accepted_ns"]-d["exchange_begin_ns"])/1e6 for d in e["decision_ingress"]),
        "full_actual_hour":False,"ranking_eligible":False}
    return result

if __name__=="__main__":
    root=Path(sys.argv[1]);pre=read(root/"precommit.json")
    out=verify(root,pre)
    (root/"safe-result.json").write_bytes(canonical(out)+b"\n")
    print(json.dumps(out,sort_keys=True),flush=True)
