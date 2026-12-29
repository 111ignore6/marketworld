"""Independent operator-only external trace verifier (stage11 research).

No SDK/policy/host-verifier imports, no network, no market start, no DB writes.
Uses the frozen independent paid-ledger reducer and ordinary durable recovery.
Raw evidence and all account states are privileged; only summary leaves here.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import asdict
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import sys

N = 180
WINDOWS = 720
OUTER = "marketworld-admission-payload-v1"
PROTOCOL = "marketworld-economic-window-v1"
OUTER_KEYS = {"admission_receipt_version", "admission_commitment",
              "public_contract_core_sha256", "admission_payload_sha256", "admission_receipt_sha256"}
PAGE = {"fills", "has_more", "next_sequence", "next_trade_index"}
SNAP = {"snapshot_id", "round", "observed_revision", "committed_head", "page_count",
        "pages_sha256", "fee_state_sha256", "committed_head_sha256"}
INPUT_VERSION = "marketworld-bound-external-verifier-input-v1"
COMMIT_KEYS = {"core_sha256", "source_lock_sha256", "stimulus_sha256", "manifest_sha256",
               "edition_sha256", "transport_commitment", "public_contract_core_sha256",
               "admission_commitment", "risk_execution_sha256", "sdk_sha256", "verifier_sha256"}
ARTIFACT_KEYS = {"source_commit", "source_tree", "source_zip_sha256", "host_wheel_sha256",
                 "runtime_hash_lock_sha256"}
FILE_COMMITS = {
    "private-policy-core.json": "core_sha256", "private-source-lock.json": "source_lock_sha256",
    "private-stimulus.json": "stimulus_sha256", "private-market-manifest.json": "manifest_sha256",
    "private-fee-edition.json": "edition_sha256", "private-transport-identity.json": "transport_commitment",
    "private-public-contract-core.json": "public_contract_core_sha256",
    "private-admission-envelope.json": "admission_commitment",
}
class Reject(ValueError):
    pass

def check(condition, stage):
    if not condition:
        raise Reject(stage)

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def digest(value):
    return sha(canonical(value))

def equal(a, b, stage):
    check(canonical(a) == canonical(b), stage)

def subset(actual, expected, stage):
    check(type(actual) is dict and expected.keys() <= actual.keys(), stage)
    equal({k: actual[k] for k in expected}, expected, stage)

def fieldset(actual, expected, stage):
    check(type(actual) is dict and set(actual) == set(expected), stage)

def hexhash(s, length=64):
    return type(s) is str and len(s)==length and all(c in "0123456789abcdef" for c in s)

def unique_pairs(pairs):
    out = {}
    for k,v in pairs:
        check(k not in out, "duplicate-json-key")
        out[k] = v
    return out

def parse(raw):
    def invalid(_):
        raise Reject("nonfinite-json")
    return json.loads(raw, object_pairs_hook=unique_pairs, parse_constant=invalid)

def file_bytes(path, limit=128*1024*1024):
    check(path.is_file() and not path.is_symlink() and path.stat().st_size <= limit,
          "missing-or-invalid-input-file")
    return path.read_bytes()

def file_sha(path):
    check(path.is_file() and not path.is_symlink(), "missing-or-invalid-hash-file")
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024), b""):
            h.update(block)
    return h.hexdigest()

def record(path):
    raw = file_bytes(path)
    v = parse(raw)
    check(raw in (canonical(v), canonical(v)+b"\n"), "noncanonical-operator-record")
    return v

def rows(path, max_rows, *, operator=True):
    raw=file_bytes(path)
    check(raw.endswith(b"\n"), "truncated-jsonl")
    lines=raw.splitlines()
    check(0<len(lines)<=max_rows, "unexpected-jsonl-row-count")
    result=[]
    for line in lines:
        v=parse(line)
        check(type(v) is dict, "invalid-jsonl-object")
        if operator:
            check(canonical(v)==line, "noncanonical-operator-jsonl")
        result.append(v)
    return result

def cut_cursor(v):
    check(type(v) in (list,tuple) and len(v)==2 and type(v[0]) is int
          and v[0]>=1 and type(v[1]) is int and v[1]>=0, "bad-cursor")
    return tuple(v)

def unwrap(v, p, *, terminal=False):
    check(type(v) is dict and OUTER_KEYS <= v.keys(), "missing-outer-receipt")
    excluded=OUTER_KEYS|({"terminal_receipt_sha256"} if terminal else set())
    inner={k:x for k,x in v.items() if k not in excluded}
    pd=digest(inner)
    receipt={"version":OUTER,"admission_commitment":p["admission_commitment"],
             "public_contract_core_sha256":p["public_contract_core_sha256"],"payload_sha256":pd}
    subset(v,{"admission_receipt_version":OUTER,
               "admission_commitment":p["admission_commitment"],
               "public_contract_core_sha256":p["public_contract_core_sha256"],
               "admission_payload_sha256":pd,"admission_receipt_sha256":digest(receipt)}, "outer-receipt")
    return inner

def terminal_digest(wrapped, p):
    return digest({"version":"terminal-receipt-v2","plan_commitment":p["core_sha256"],"terminal":wrapped})

def verify_frozen_file(key, raw, expected_sha256):
    """Exact declared producer format, never trim/normalize committed bytes."""
    check(key in FILE_COMMITS.values(),"unknown-operator-frozen-file")
    check(sha(raw)==expected_sha256,"operator-frozen-file-digest")
    # ExamStimulusPlan.canonical_bytes() explicitly includes ONE LF; the
    # other seven immutable producers encode raw canonical JSON with no LF.
    # The digest binds the ORIGINAL bytes (including the LF). Strict parse
    # also rejects duplicate keys; no whitespace normalization or fallback.
    expected=canonical(parse(raw))
    if key=="stimulus_sha256":
        expected+=b"\n"
    check(raw==expected,"operator-frozen-file-encoding")


def precommit(args):
    raw=file_bytes(args.precommit, 65536)
    check(hexhash(args.expected_precommit_sha256) and sha(raw)==args.expected_precommit_sha256,
          "external-precommit-digest")
    p=parse(raw)
    check(raw==canonical(p), "noncanonical-external-precommit")
    fieldset(p, COMMIT_KEYS|{"version","source_artifacts"}, "external-precommit-fields")
    check(p["version"]==INPUT_VERSION and all(hexhash(p[k]) for k in COMMIT_KEYS),
          "external-precommit-values")
    fieldset(p["source_artifacts"],ARTIFACT_KEYS,"external-artifact-fields")
    check(all(hexhash(v,40 if k in ("source_commit","source_tree") else 64)
              for k,v in p["source_artifacts"].items()), "external-artifact-values")
    check(args.client_exit_code==args.host_exit_code==0, "nonzero-process-exit")
    check(file_sha(Path(__file__))==p["verifier_sha256"] and file_sha(args.sdk_file)==p["sdk_sha256"],
          "external-executable-digest")
    for arg,key in ((args.source_zip,"source_zip_sha256"),(args.host_wheel,"host_wheel_sha256"),
                    (args.runtime_hash_lock,"runtime_hash_lock_sha256")):
        check(file_sha(arg)==p["source_artifacts"][key],"external-runtime-artifact-digest")
    frozen={}
    for path,key in FILE_COMMITS.items():
        b=file_bytes(args.operator_root/path)
        verify_frozen_file(key,b,p[key])
        frozen[key]=b
    return p,frozen

def read_trace(trace):
    check([r.get("kind") for r in trace[:3]]==["contract","history","ready"], "client-opening-order")
    pending=[]; decisions=[]; phases=[]; tail=trace[3:]
    pos=0
    for n in range(1,N+1):
        pending=[]
        while pos<len(tail) and tail[pos].get("kind")=="private_fill_page":
            check(tail[pos]["round"]==n,"client-continuation-order")
            pending.append(tail[pos]); pos+=1
        check(pos<len(tail) and tail[pos].get("kind")=="decision","client-missing-or-extra-decision")
        d=tail[pos]; pos+=1
        check(d["body"]["round"]==n,"client-round-order")
        equal(d["private_fill_pages"],[r["value"] for r in pending],"client-page-log-duplication")
        equal(d["private_fill_retries"],[r for page in pending for r in page["retries"]],
              "client-page-retry-log")
        decisions.append((d,pending))
    while pos<len(tail) and tail[pos].get("kind")=="terminal_preparation_status":
        phases.append(tail[pos]);pos+=1
    check([r.get("kind") for r in tail[pos:]]==["terminal","ack"],"client-terminal-order")
    return decisions,phases,tail[pos],tail[pos+1]

def verify_ready(trace, p, root, frozen):
    c=trace[0]["value"]
    subset(c,{"plan_commitment":p["core_sha256"],"admission_commitment":p["admission_commitment"],
              "transport_commitment":p["transport_commitment"],
              "public_contract_core_sha256":p["public_contract_core_sha256"],
              "transport_identity":parse(frozen["transport_commitment"]),
              "public_contract_core":parse(frozen["public_contract_core_sha256"]),
              "admission_envelope":parse(frozen["admission_commitment"]),
              "market_windows":720,"decisions":180,"ranking_eligible":False,
              "score_eligible":False,"research_only":True},"client-contract-identity")
    hist=unwrap(trace[1]["value"],p)
    fieldset(hist,{"reference_history","traded_history","history_sessions","basis","history_sha256"},
             "client-history-fields")
    check(hist["history_sessions"]==120
          and [r["day"] for r in hist["reference_history"]]==list(range(-120,0))
          and hist["history_sha256"]==digest({k:v for k,v in hist.items() if k!="history_sha256"}),
          "client-history-identity")
    equal(hist["traded_history"],record(root/"history-bars.json"),"client-actual-history")
    ready=trace[2]; server=record(root/"private-actual-readiness-evidence.json")
    headers={"X-MarketWorld-Bound-Fee":"v2","X-MarketWorld-Transport-Commitment":p["transport_commitment"],
             "X-MarketWorld-Terminal-Ack":"v1","X-MarketWorld-Admission":p["admission_commitment"],
             "X-MarketWorld-Contract-Core":p["public_contract_core_sha256"]}
    equal(ready["request_headers"],headers,"client-ready-headers")
    check(ready["status"] in (200,202),"client-ready-status")
    subset(unwrap(ready["value"],p),{"bound_fee":"v2","transport_commitment":p["transport_commitment"]},
           "client-ready-response")
    equal(server,{"actual_accepted_headers":headers,"actual_ready_response_sha256":digest(ready["value"]),
                  "actual_ready_response":ready["value"]},"server-client-ready")
    return hist

def public_receipt(r, entrant):
    check(r["participant_id"]==entrant,"receipt-scope")
    trades=[]
    for t in r["trades"]:
        for who,oid,side in (("buyer_id","buy_order_id","buy"),("seller_id","sell_order_id","sell")):
            if t[who]==entrant:
                check(t[oid].startswith("entrant:"),"receipt-order-scope")
                trades.append({**{k:t[k] for k in ("trade_id","instrument_id","price_ticks","quantity","executed_at")},
                               "side":side,"order_id":t[oid][8:]})
    cancel=r["cancelled_order_id"]
    if cancel is not None:
        check(cancel.startswith("entrant:"),"cancel-scope")
        cancel=cancel[8:]
    shared={k:r[k] for k in ("action_id","run_id","participant_id","action_type","accepted","accepted_tick",
                            "market_revision","remaining_quantity","released_cash_minor","error_code")}
    return {**shared,"trades":trades,"cancelled_order_id":cancel,
            "error_message":r["error_message"] if r["accepted"] else "Action was rejected"}

def verify_fee_group(group, state, account, cut, previous_cursor, p, context, own_receipts):
    check(1<=len(group)<=64,"fee-group-count")
    own=next(a for a in cut.accounts if a.account_id==context["entrant"])
    fieldset(account,{"cash_minor","reserved_cash_minor","available_cash_minor","positions"},"own-account-scope")
    for x in account["positions"]:
        fieldset(x,{"instrument_id","quantity","reserved_quantity","available_quantity"},"own-position-scope")
        check(x["available_quantity"]==x["quantity"]-x["reserved_quantity"],"own-position-availability")
    first=group[0]
    identity_skip={"receipts","request_cursor","next_cursor","has_more","cut_identity_sha256","cut_sha256"}
    identity={k:v for k,v in first.items() if k not in identity_skip}
    subset(identity,{"current_tick":cut.tick,"head_sequence":cut.sequence,"head_sha256":cut.event_hash_sha256,
                     "run_id":context["run_id"],"fee_execution_binding":context["binding"],
                     "fee_policy":cut.fee_policy,"fee_bps":cut.fee_bps,"fee_denominator":cut.fee_denominator,
                     "reserve_rule":"unit-share-ceil-v1",
                     "settlement_provenance":"authoritative-committed-journal-projection-v2",
                     "own_cash_minor":own.cash_minor,"reserved_cash_minor":own.reserved_cash_minor,
                     "available_cash_minor":own.cash_minor-own.reserved_cash_minor,
                     "own_fee_remainder":own.fee_remainder,
                     "own_cumulative_paid_fee_minor":own.cumulative_paid_fee_minor},"actual-independent-cut")
    subset(account,{"cash_minor":own.cash_minor,"reserved_cash_minor":own.reserved_cash_minor,
                    "available_cash_minor":own.cash_minor-own.reserved_cash_minor},"actual-own-account")
    equal({x["instrument_id"]:x["quantity"] for x in account["positions"] if x["quantity"]},
          dict((s,q) for s,q in own.positions if q),"actual-own-positions")
    equal({x["instrument_id"]:x["reserved_quantity"] for x in account["positions"] if x["reserved_quantity"]},
          dict((s,q) for s,q in own.reserved_positions if q),"actual-own-position-reserves")
    check(len({x["instrument_id"] for x in account["positions"]})==len(account["positions"]),
          "duplicate-own-position")
    all_paid=[]; pages=[]; hashes=[]; cursor=previous_cursor
    for i,page in enumerate(group):
        equal({k:v for k,v in page.items() if k not in identity_skip},identity,"fee-cut-changed")
        check(page["cut_identity_sha256"]==digest(identity)
              and page["cut_sha256"]==digest({k:v for k,v in page.items() if k!="cut_sha256"}),
              "private-cut-digest")
        nxt=cut_cursor(page["next_cursor"])
        check(cut_cursor(page["request_cursor"])==cursor and cursor<nxt<=(cut.sequence+1,0)
              and page["has_more"] is (i<len(group)-1) and len(page["receipts"])<=256,
              "fee-page-cursor")
        fills=[]
        for r in page["receipts"]:
            co=(r["sequence"],r["trade_index"])
            check(cursor<=co<nxt and co[0]<=cut.sequence and r["order_id"].startswith("entrant:"),
                  "fee-receipt-scope")
            all_paid.append(r); fills.append({**r,"order_id":r["order_id"][8:]})
        pages.append({"fills":fills,"has_more":page["has_more"],"next_sequence":nxt[0],"next_trade_index":nxt[1]})
        hashes.append(page["cut_sha256"]); cursor=nxt
    check(cursor==(cut.sequence+1,0),"fee-group-terminal-cursor")
    equal(all_paid,own_receipts,"external-pages-vs-independent-ledger")
    expected={"version":"own-actual-bound-fee-cut-v2","plan_commitment":p["core_sha256"],
              "transport_commitment":p["transport_commitment"],"fee_execution_binding":context["binding"],
              "fee_policy":cut.fee_policy,"fee_bps":cut.fee_bps,"fee_denominator":cut.fee_denominator,
              "reserve_rule":identity["reserve_rule"],"settlement_provenance":identity["settlement_provenance"],
              "current_tick":cut.tick,"market_revision":identity["market_revision"],"committed_head":cut.sequence,
              "committed_head_sha256":cut.event_hash_sha256,"request_cursor":list(previous_cursor),
              "next_cursor":list(cursor),"own_cash_minor":own.cash_minor,"reserved_cash_minor":own.reserved_cash_minor,
              "available_cash_minor":own.cash_minor-own.reserved_cash_minor,"own_fee_remainder":own.fee_remainder,
              "own_cumulative_paid_fee_minor":own.cumulative_paid_fee_minor,
              "source_cut_identity_sha256":digest(identity),"source_cut_sha256":hashes,"pages_sha256":digest(pages)}
    equal(state,{**expected,"fee_state_sha256":digest(expected)},"actual-client-fee-state")
    return pages,cursor

def verify_window_pages(w, decision, logged_pages, pages, coverage, p, snapshots):
    s=w["execution_fee_state"]; updates=w["execution_updates"]; sn=updates["snapshot"]
    fieldset(sn,SNAP,"client-snapshot-fields")
    check(type(sn["snapshot_id"]) is str and len(sn["snapshot_id"])>0 and sn["snapshot_id"] not in snapshots,
          "duplicate-snapshot")
    snapshots.add(sn["snapshot_id"])
    subset(sn,{"round":w["round"],"observed_revision":s["market_revision"],"committed_head":s["committed_head"],
               "pages_sha256":digest(pages),"fee_state_sha256":s["fee_state_sha256"],
               "committed_head_sha256":s["committed_head_sha256"],"page_count":len(pages)},"client-snapshot")
    equal(updates,{**pages[0],"snapshot":sn},"client-first-fee-page")
    check(len(logged_pages)==len(pages)-1,"client-continuation-count")
    for i,(log,page) in enumerate(zip(logged_pages,pages[1:],strict=True),2):
        prev=pages[i-2]
        check(log["status"]==200,"client-continuation-status")
        equal(log["cursor"],[prev["next_sequence"],prev["next_trade_index"]],"client-continuation-cursor")
        equal(unwrap(log["value"],p),{**sn,**page,"page":i},"client-continuation-payload")
    equal(coverage,{**sn,"first_page_served":True,"continuation_pages_served":len(pages)-1,
                    "final_cursor":s["next_cursor"]},"actual-server-page-coverage")
    check(decision["status"]==202 and decision["receipt"] in ({"status":"received"},{"status":"already_received"}),
          "client-decision-transport-ack")
    if decision["receipt"]["status"]=="already_received":
        check(bool(decision["decision_retries"]),"unexplained-idempotent-ack")

def verify_terminal_pages(t,pages,cursor):
    equal(t["final_unseen_fills"],[f for page in pages for f in page["fills"]],"terminal-own-fill-list")
    equal(t["final_fee_page_boundaries"],[
          {**{k:v for k,v in page.items() if k!="fills"},"fill_count":len(page["fills"])}
          for page in pages],"terminal-own-page-boundaries")
    equal(t["final_fill_cursor"],list(cursor),"terminal-own-cursor")

def verify_orders(wire, reducer, entrant, tick, revision, reserved_cash):
    expected={}
    for oid,o in reducer.orders.items():
        if o.participant==entrant:
            check(oid.startswith("entrant:"),"durable-own-order-scope")
            expected[oid[8:]]={"instrument_id":o.symbol,"side":o.side,
                               "limit_price_ticks":o.price,"remaining_quantity":o.remaining,
                               "current_tick":tick,"market_revision":revision}
    check([o["order_id"] for o in wire]==sorted(expected),"client-own-live-order-set")
    for o in wire:
        fieldset(o,set(expected[o["order_id"]])|{"order_id","reserved_cash_minor"},"own-order-fields")
        subset(o,expected[o["order_id"]],"actual-own-order")
        check(type(o["reserved_cash_minor"]) is int and o["reserved_cash_minor"]>=0,"order-reserve")
    check(sum(o["reserved_cash_minor"] for o in wire)==reserved_cash,"actual-order-reserve-total")

def verify_risk_row(r, cut, entrant):
    own=next(a for a in cut.accounts if a.account_id==entrant)
    subset(r,{"through_timeline_sequence":cut.sequence,"through_timeline_sha256":cut.event_hash_sha256,
              "tick":cut.tick,"independent_fee_cut_sha256":cut.state_sha256,
              "independent_fee_state_sha256":cut.independent_fee_state_sha256,
              "paid_journal_sha256":cut.journal_sha256,"last_paid_cursor":cut.last_settlement_cursor,
              "actual_fee_pool_minor":cut.system_fee_revenue_minor,"settled_cash_minor":own.cash_minor,
              "paid_fees_minor":own.cumulative_paid_fee_minor,"paid_turnover_minor":own.cumulative_turnover_minor,
              "actual_fee_remainder":own.fee_remainder,"hypothetical_initial_remainder":own.fee_remainder},
           "risk-row-independent-paid-cut")
    equal({x["instrument_id"]:x["held_quantity"] for x in r["positions_and_prints"] if x["held_quantity"]},
          dict(own.positions),"risk-row-actual-holdings")
    check(type(r["quote_supported"]) is bool and type(r["fully_immediately_executable"]) is bool
          and (r["quote_mark_equity_minor_x2"] is not None)==r["quote_supported"]
          and (r["counterfactual_full_equity_minor"] is not None)==r["fully_immediately_executable"],
          "risk-row-null-semantics")
    check(r["fully_immediately_executable"]==not_any_residual(r),"risk-row-depth-residual")

def not_any_residual(row):
    return not any(x["residual_unsold_quantity"] for x in row["positions_and_prints"])

def verify_terminal_financial(t, evidence, risk, own, initial, recovered_mark, cut):
    settled=t["actual_terminal_settlement"]; valuation=t["actual_terminal_valuation"]
    last=risk["rows"][-1]; cash=own.cash_minor; positions=dict(own.positions)
    holdings_flat=not positions; orders_flat=not t["own_orders"]; flat=holdings_flat and orders_flat
    expected={"initial_cash_minor":initial,"settled_cash_minor":cash,
              "settled_cash_change_minor_not_pnl":cash-initial,"positions":positions,
              "holdings_flat":holdings_flat,"orders_flat":orders_flat,"fully_flat":flat,
              "forced_liquidation_performed":False,"actual_cash_only_pnl_minor":cash-initial if flat else None,
              "actual_cash_only_return":(cash-initial)/initial if flat else None,
              "paid_fee_minor":own.cumulative_paid_fee_minor,"fee_remainder":own.fee_remainder}
    equal(settled,expected,"terminal-actual-settlement")
    equal(evidence["actual_terminal_settlement"],expected,"operator-terminal-settlement")
    equal(t["actual_mark_valuation"],recovered_mark,"terminal-recovered-mark")
    mark=recovered_mark["equity_minor"]
    check(last["old_last_trade_mark_equity_minor"]==mark and last["tick"]==840,"terminal-risk-mark")
    resid={x["instrument_id"]:x["residual_unsold_quantity"] for x in last["positions_and_prints"]
           if x["residual_unsold_quantity"]}
    expv={"last_trade_mark_equity_minor":mark,"last_trade_mark_pnl_minor":mark-initial,
          "last_trade_mark_return":(mark-initial)/initial,"quote_mark_equity_minor_x2":last["quote_mark_equity_minor_x2"],
          "quote_supported":last["quote_supported"],"counterfactual_full_equity_minor":last["counterfactual_full_equity_minor"],
          "counterfactual_partial_cash_minor_not_bound":last["counterfactual_partial_cash_minor_not_bound"],
          "fully_immediately_executable":last["fully_immediately_executable"],
          "counterfactual_exit_fee_minor":last["counterfactual_exit_fee_minor"],
          "residual_unsold_by_instrument":resid,"hypothetical_projection_not_actual":True}
    equal(valuation,expv,"terminal-mark-vs-hypothetical")
    equal(evidence["actual_terminal_valuation"],expv,"operator-terminal-valuation")
    subset(risk["actual_paid_settlement"],{"cash_minor":cash,"positions":positions,
            "paid_fees_minor":own.cumulative_paid_fee_minor,"paid_turnover_minor":own.cumulative_turnover_minor,
            "fee_remainder":own.fee_remainder,"fee_pool_minor":cut.system_fee_revenue_minor,
            "fee_state_sha256":cut.independent_fee_state_sha256},"risk-terminal-actual-paid")
    return {"actual_settled_cash_minor":cash,"actual_cash_only_pnl_minor":expected["actual_cash_only_pnl_minor"],
            "fully_flat":flat,"holdings_flat":holdings_flat,"orders_flat":orders_flat,
            "actual_last_trade_mark_equity_minor":mark,"actual_paid_fee_minor":own.cumulative_paid_fee_minor,
            "actual_paid_turnover_minor":own.cumulative_turnover_minor,
            "terminal_quote_supported":last["quote_supported"],
            "terminal_fully_immediately_executable":last["fully_immediately_executable"],
            "hypothetical_exit_equity_minor":last["counterfactual_full_equity_minor"]}

def distribution(values):
    """Descriptive snapshot distribution, not cumulative flow."""
    if not values:
        return {"count":0,"min":None,"median":None,"max":None}
    ordered=sorted(values)
    n=len(ordered)
    mid=ordered[n//2] if n%2 else (ordered[n//2-1]+ordered[n//2])/2
    return {"count":n,"min":ordered[0],"median":mid,"max":ordered[-1]}

def counter_increment(counter,key):
    counter[key]=counter.get(key,0)+1

def valid_book_top(top,max_age):
    if top is None:
        return
    fieldset(top,{"price_ticks","quantity","fresh_quantity","oldest_age_ticks","newest_age_ticks"},
             "risk-top-diagnostic-fields")
    check(all(type(top[k]) is int for k in top)
          and top["price_ticks"]>0 and top["quantity"]>0
          and 0<=top["fresh_quantity"]<=top["quantity"]
          and 0<=top["newest_age_ticks"]<=top["oldest_age_ticks"],"risk-top-diagnostic-domain")
    fresh,qty=top["fresh_quantity"],top["quantity"]
    if top["newest_age_ticks"]>max_age:
        check(fresh==0,"risk-top-freshness-none")
    elif top["oldest_age_ticks"]<=max_age:
        check(fresh==qty,"risk-top-freshness-all")
    else:
        check(0<fresh<qty,"risk-top-freshness-mixed")

def top_with_own(independent,own,buy):
    """Diagnostic counterfactual of *including own* top orders only. Never valuation."""
    if own is None:
        return independent
    if independent is None:
        return own
    a,b=independent["price_ticks"],own["price_ticks"]
    if a==b:
        return {"price_ticks":a,"quantity":independent["quantity"]+own["quantity"],
                "fresh_quantity":independent["fresh_quantity"]+own["fresh_quantity"],
                "oldest_age_ticks":max(independent["oldest_age_ticks"],own["oldest_age_ticks"]),
                "newest_age_ticks":min(independent["newest_age_ticks"],own["newest_age_ticks"])}
    return own if (b>a if buy else b<a) else independent

def mark_reasons(bid,ask,halted,needed):
    # A side's missing/total-thin/age-only failure is mutually exclusive;
    # reasons across sides, halt and spread can coexist.
    result=[]
    if halted:
        result.append("halted")
    if bid is not None and ask is not None and bid["price_ticks"]>=ask["price_ticks"]:
        result.append("independent_locked_or_crossed_two_sided_top")
    for name,top in (("bid",bid),("ask",ask)):
        if top is None:
            result.append(name+"_missing")
        elif top["quantity"]<needed:
            result.append(name+"_total_best_level_below_required")
        elif top["fresh_quantity"]<needed:
            result.append(name+"_age_only_best_level_below_required")
    return result

def verified_curve_mdd(rows,field,declared,eligible):
    """Only existing complete-grid curve, never bridge gaps or create rank."""
    if not eligible:
        check(declared is None,"unsupported-diagnostic-curve")
        return None
    values=[r[field] for r in rows]
    check(all(type(v) is int and v>=0 for v in values),"diagnostic-curve-values")
    if not values or values[0]<=0 or any(v==0 for v in values[:-1]):
        check(declared is None,"nonpositive-diagnostic-curve")
        return None
    check(type(declared) is dict and declared["observation_count"]==len(values)
          and declared["initial_equity_scaled_minor"]==values[0]
          and declared["final_equity_scaled_minor"]==values[-1],"diagnostic-curve-identity")
    peak=values[0];mdd=0.0
    for v in values:
        peak=max(peak,v)
        mdd=max(mdd,(peak-v)/peak)
    check(declared["maximum_drawdown"]==mdd,"diagnostic-curve-drawdown")
    return mdd

def risk_grid_diagnostics(rows,policy,lot_sizes):
    age=policy["maximum_quote_age_ticks"]; required_bps=policy["minimum_fresh_top_depth_bps_of_held_quantity"]
    check(type(age) is int and age>=0 and type(required_bps) is int and 1<=required_bps<=10000,
          "diagnostic-policy-domain")
    points=len(rows);held_points=held_quote_points=held_exit_points=0
    unsupported_cells=residual_cells=held_cells=0
    holding_count={};by_symbol={}
    reason_keys=["halted","independent_locked_or_crossed_two_sided_top"] + [
        name+"_"+suffix for name in ("bid","ask") for suffix in (
            "missing","total_best_level_below_required","age_only_best_level_below_required")]
    point_reasons=dict.fromkeys(reason_keys,0);cell_reasons=dict.fromkeys(reason_keys,0)
    own_rescued_cells=own_rescued_points=small_print_held_cells=0
    sides={}
    for name in ("bid","ask"):
        sides[name]={"top_present_held_cells":0,"fully_stale_top_held_cells":0,"partly_stale_top_held_cells":0,
                     "own_top_present_held_cells":0,"own_would_supply_missing_or_improve_top_held_cells":0,
                     "own_equal_top_held_cells":0,
                     "total_depth_bps_of_required":[],"fresh_depth_bps_of_required":[],
                     "oldest_age_ticks":[],"newest_age_ticks":[]}
    fees=[];gross=[];mark_minus_exit=[];quote_minus_exit_x2=[];residual_fraction_bps=[]
    for row in rows:
        held=[r for r in row["positions_and_prints"] if r["held_quantity"]>0]
        check(all(type(r["held_quantity"]) is int and r["held_quantity"]>=0
                  for r in row["positions_and_prints"]),"diagnostic-held-domain")
        check(len({r["instrument_id"] for r in row["positions_and_prints"]})==len(row["positions_and_prints"]),
              "duplicate-risk-diagnostic-symbol")
        held_points+=bool(held);held_cells+=len(held)
        counter_increment(holding_count,str(len(held)))
        all_reasons=set();would_pass_with_own=True;quote_x2=row["settled_cash_minor"]*2
        exit_gross=exit_fee=0;has_residual=False
        for pos in row["positions_and_prints"]:
            sold,residual=pos["immediate_sale_quantity"],pos["residual_unsold_quantity"]
            g,f=pos["counterfactual_gross_minor"],pos["counterfactual_fee_minor"]
            check(all(type(x) is int and x>=0 for x in (sold,residual,g,f))
                  and sold+residual==pos["held_quantity"],"diagnostic-hypothetical-quantity")
            exit_gross+=g;exit_fee+=f;has_residual |= bool(residual)
            if pos["held_quantity"]==0:
                check(g==f==sold==residual==0,"empty-holding-hypothetical-exit")
                continue
            sym=pos["instrument_id"];q=pos["held_quantity"];lot=lot_sizes[sym]
            check(type(lot) is int and lot>0 and q%lot==0,"risk-diagnostic-lot")
            needed=((q*required_bps+10000*lot-1)//(10000*lot))*lot
            check(needed==pos["needed_fresh_depth"] and type(pos["trading_halted"]) is bool,
                  "risk-diagnostic-depth-requirement")
            bid=pos["independent_bid"];ask=pos["independent_ask"]
            own_bid=pos["own_bid_excluded"];own_ask=pos["own_ask_excluded"]
            for top in (bid,ask,own_bid,own_ask):
                valid_book_top(top,age)
            for name,top,own,buy in (("bid",bid,own_bid,True),("ask",ask,own_ask,False)):
                st=sides[name]
                if top is not None:
                    st["top_present_held_cells"]+=1
                    st["fully_stale_top_held_cells"]+=top["fresh_quantity"]==0
                    st["partly_stale_top_held_cells"]+=0<top["fresh_quantity"]<top["quantity"]
                    st["total_depth_bps_of_required"].append(top["quantity"]*10000//needed)
                    st["fresh_depth_bps_of_required"].append(top["fresh_quantity"]*10000//needed)
                    st["oldest_age_ticks"].append(top["oldest_age_ticks"])
                    st["newest_age_ticks"].append(top["newest_age_ticks"])
                if own is not None:
                    st["own_top_present_held_cells"]+=1
                    st["own_equal_top_held_cells"]+=top is not None and own["price_ticks"]==top["price_ticks"]
                    st["own_would_supply_missing_or_improve_top_held_cells"]+=(
                        top is None or (own["price_ticks"]>top["price_ticks"] if buy
                                        else own["price_ticks"]<top["price_ticks"]))
            reasons=mark_reasons(bid,ask,pos["trading_halted"],needed)
            supported=not reasons
            check(pos["quote_supported"] is supported,"risk-diagnostic-symbol-support")
            midpoint=bid["price_ticks"]+ask["price_ticks"] if supported else None
            check(pos["quote_midpoint_ticks_x2"]==midpoint,"risk-diagnostic-symbol-mark")
            if supported:
                quote_x2+=q*midpoint
            else:
                unsupported_cells+=1
                all_reasons.update(reasons)
                for reason in reasons:
                    counter_increment(cell_reasons,reason)
            with_own=not mark_reasons(top_with_own(bid,own_bid,True),top_with_own(ask,own_ask,False),
                                      pos["trading_halted"],needed)
            would_pass_with_own &= with_own
            own_rescued_cells+=not supported and with_own
            small_print_held_cells+="small_entrant_involved_last_print" in pos["flags"]
            residual_cells+=bool(residual)
            residual_fraction_bps.append(residual*10000//q)
            info=by_symbol.setdefault(sym,{"held_points":0,"quote_unsupported_points":0,
                                           "exit_residual_points":0})
            info["held_points"]+=1;info["quote_unsupported_points"]+=not supported
            info["exit_residual_points"]+=bool(residual)
        for reason in all_reasons:
            counter_increment(point_reasons,reason)
        supported=not all_reasons
        full=not has_residual
        check(row["quote_supported"] is supported
              and row["quote_mark_equity_minor_x2"]==(quote_x2 if supported else None)
              and row["fully_immediately_executable"] is full
              and row["counterfactual_exit_fee_minor"]==exit_fee
              and row["counterfactual_partial_cash_minor_not_bound"]==row["settled_cash_minor"]+exit_gross-exit_fee
              and row["counterfactual_full_equity_minor"]==(
                  row["settled_cash_minor"]+exit_gross-exit_fee if full else None),
              "risk-diagnostic-portfolio-reconciliation")
        if held:
            held_quote_points+=supported;held_exit_points+=full
            own_rescued_points+=not supported and would_pass_with_own
            fees.append(exit_fee);gross.append(exit_gross)
            if full:
                mark_minus_exit.append(row["old_last_trade_mark_equity_minor"]-row["counterfactual_full_equity_minor"])
                if supported:
                    quote_minus_exit_x2.append(quote_x2-2*row["counterfactual_full_equity_minor"])
    for name,st in sides.items():
        for key in ("total_depth_bps_of_required","fresh_depth_bps_of_required","oldest_age_ticks","newest_age_ticks"):
            st[key]=distribution(st[key])
    cash_only=points-held_points
    return {"grid_points":points,"cash_only_points":cash_only,"held_points":held_points,
            "quote_supported_points_including_cash_only":cash_only+held_quote_points,
            "held_quote_supported_points":held_quote_points,"held_quote_unsupported_points":held_points-held_quote_points,
            "fully_immediately_executable_points_including_cash_only":cash_only+held_exit_points,
            "held_fully_immediately_executable_points":held_exit_points,
            "held_not_fully_immediately_executable_points":held_points-held_exit_points,
            "held_symbol_cells":held_cells,"quote_unsupported_held_symbol_cells":unsupported_cells,
            "residual_unsold_held_symbol_cells":residual_cells,"held_symbol_count_histogram":holding_count,
            "by_public_instrument_aggregate":by_symbol,
            "nonexclusive_unsupported_reason_held_symbol_cells":cell_reasons,
            "nonexclusive_unsupported_reason_points":point_reasons,"best_level_depth_and_age":sides,
            "unsupported_held_symbol_cells_that_would_pass_if_own_top_included_diagnostic_only":own_rescued_cells,
            "unsupported_points_that_would_pass_if_own_top_included_diagnostic_only":own_rescued_points,
            "small_entrant_involved_print_held_symbol_cells":small_print_held_cells,
            "residual_fraction_floored_bps_per_held_symbol_cell":distribution(residual_fraction_bps),
            "hypothetical_exit_fee_minor_per_held_point_not_actual_or_summed":distribution(fees),
            "hypothetical_exit_gross_minor_per_held_point_not_actual_or_summed":distribution(gross),
            "signed_last_trade_mark_less_full_hypothetical_exit_minor_per_held_full_point":distribution(mark_minus_exit),
            "independent_quote_mark_less_full_hypothetical_exit_twice_minor_per_held_joint_point":
               distribution(quote_minus_exit_x2)}

def safe_risk_diagnostics(risk,coverage,lot_sizes,expected_policy):
    """Aggregate only the existing host-replayed risk rows and verified paid cuts."""
    policy=risk["policy"]
    check(digest(policy)==expected_policy,"diagnostic-external-risk-policy")
    rows=risk["rows"];decision=rows[::policy["decision_stride"]]
    market_diag=risk_grid_diagnostics(rows,policy,lot_sizes)
    decision_diag=risk_grid_diagnostics(decision,policy,lot_sizes)
    check(market_diag["quote_supported_points_including_cash_only"]==coverage["supported_quote_points"]
          and decision_diag["quote_supported_points_including_cash_only"]==coverage["supported_quote_decision_points"]
          and market_diag["fully_immediately_executable_points_including_cash_only"]==
              coverage["fully_executable_points"],"diagnostic-coverage-identity")
    all_quote=coverage["supported_quote_points"]==coverage["expected_market_points"]
    all_exit=coverage["fully_executable_points"]==coverage["expected_market_points"]
    rq=verified_curve_mdd(rows,"quote_mark_equity_minor_x2",risk["quote_market_curve"],all_quote)
    rd=verified_curve_mdd(decision,"quote_mark_equity_minor_x2",risk["quote_decision_curve"],rq is not None)
    eq=verified_curve_mdd(rows,"counterfactual_full_equity_minor",risk["counterfactual_full_execution_market_curve"],all_exit)
    ed=verified_curve_mdd(decision,"counterfactual_full_equity_minor",risk["counterfactual_full_execution_decision_curve"],
                         eq is not None)
    return {"version":"marketworld-bound-risk-support-safe-diagnostic-v1","risk_rows_sha256":risk["rows_sha256"],
            "risk_policy_sha256":expected_policy,"minimum_fresh_depth_bps_of_holding":policy["minimum_fresh_top_depth_bps_of_held_quantity"],
            "maximum_quote_age_ticks":policy["maximum_quote_age_ticks"],
            "small_entrant_print_bps_of_holding":policy["small_print_bps_of_held_quantity"],
            "market_grid":market_diag,"decision_grid":decision_diag,
            "complete_grid_quote_mark_mdd":{"market":rq,"decision":rd},
            "complete_grid_hypothetical_full_exit_mdd_not_realized":{"market":eq,"decision":ed},
            "scope":"held exposure only; host-replayed book rows and independent paid cuts; nonexclusive reasons; own inclusion diagnostic is never a mark; all exit amounts hypothetical per-cut and not summed; no rank"}

def safe_resource_and_paid_diagnostics(db,operator,public,paid,fee_denominator):
    size=db.stat().st_size
    check(type(size) is int and size>0 and size==operator["actual_db_bytes"]==public["actual_db_bytes"],
          "diagnostic-actual-sealed-db-size")
    for key in ("pre_compaction_db_bytes","peak_sampled_rss_bytes","peak_sampled_workspace_bytes"):
        check(type(operator[key]) is int and operator[key]>=0,"diagnostic-host-resource-domain")
    elapsed=operator["wall_seconds"]
    check(type(elapsed) in (int,float) and math.isfinite(elapsed) and elapsed>=0,
          "diagnostic-host-elapsed-domain")
    check(type(fee_denominator) is int and fee_denominator>0
          and type(paid["actual_entrant_remainder"]) is int
          and 0<=paid["actual_entrant_remainder"]<fee_denominator
          and type(paid["actual_system_fee_minor"]) is int
          and paid["actual_system_fee_minor"]>=paid["actual_entrant_paid_fee_minor"]>=0,
          "diagnostic-paid-aggregate-domain")
    return {"resources":{"independently_verified_sealed_database_bytes":size,
                         "host_recorded_pre_compaction_database_bytes":operator["pre_compaction_db_bytes"],
                         "host_sampled_peak_operator_process_rss_bytes":operator["peak_sampled_rss_bytes"],
                         "host_sampled_peak_operator_root_workspace_bytes":operator["peak_sampled_workspace_bytes"],
                         "host_recorded_elapsed_wall_seconds":elapsed,
                         "scope":"host process/root samples and host elapsed record; not independent total-process or system peak, not a market-clock duration"},
            "actual_independent_paid_aggregate":{"entrant_paid_fee_minor":paid["actual_entrant_paid_fee_minor"],
                "entrant_fee_remainder_numerator":paid["actual_entrant_remainder"],"fee_denominator":fee_denominator,
                "all_accounts_system_paid_fee_total_minor":paid["actual_system_fee_minor"]}}

class PublicMarketDiagnostics:
    """All public symbols at actual frame cuts + paid trade totals in existing scan.

    No per-cut rows, order owners, transaction IDs, prices, or raw trades leave
    this operator-only accumulator. Public depth includes entrant orders and
    has no age, unlike the separate own-excluded portfolio risk diagnostic.
    """
    COUNT_FIELDS=("nonhalted_points","halted_points","two_sided_points","nonhalted_two_sided_points",
                  "nonhalted_ordered_two_sided_points","bid_missing_points","ask_missing_points",
                  "neither_side_points","locked_two_sided_points","crossed_two_sided_points")
    DEPTH_FIELDS=("bid_first_fifo_shares","ask_first_fifo_shares","bid_gross_top_shares","ask_gross_top_shares",
                  "bid_gross_top_notional_minor","ask_gross_top_notional_minor")
    def __init__(self,symbols,frames,*,offset=120,windows_per_day=24):
        self.symbols=set(symbols); self.offset=offset; self.windows=len(frames); self.per_day=windows_per_day
        check(self.symbols and len(symbols)==len(self.symbols) and self.windows>0,"public-diagnostic-universe")
        self.by_symbol={s:{**dict.fromkeys(self.COUNT_FIELDS,0),
                           **{k:[] for k in self.DEPTH_FIELDS}, "ordered_spread_centibps_floor":[],
                           "actual_trade_count":0,"actual_volume_shares":0,"actual_turnover_minor":0}
                        for s in sorted(self.symbols)}
        self.traded_windows={s:set() for s in self.symbols}
        self.cumulative={s:[0,0] for s in self.symbols}
        self.daily={}
        self.reference_close={}
        self.cuts={}
        self.full_count=self.history_count=self.formal_count=0
        for w,frame in enumerate(frames,1):
            self._frame(w,frame)

    def _frame(self,w,frame):
        pub=frame["payload"]; world=pub["world"]
        day=(w-1)//self.per_day; window=(w-1)%self.per_day
        subset(pub,{"market_window":w,"logical_tick":self.offset+w},"public-diagnostic-frame-coordinate")
        subset(world,{"day":day,"window":window},"public-diagnostic-day-coordinate")
        q=pub["quotes"]; depth=pub["aggregate_top_depth"]
        quotes={x["instrument_id"]:x for x in q}; levels={x["instrument_id"]:x for x in depth}
        refs=world["reference_ticks"]; reference=dict(refs)
        check(len(quotes)==len(q)==len(levels)==len(depth)==len(reference)==len(refs)==len(self.symbols)
              and set(quotes)==set(levels)==set(reference)==self.symbols
              and all(type(v) is int and v>0 for v in reference.values()),"public-diagnostic-symbol-coverage")
        seq=frame["cut"]["head_sequence"]
        check(type(seq) is int and seq>0 and seq not in self.cuts,"public-diagnostic-frame-cut")
        cumulative={}
        for sym in sorted(self.symbols):
            quote=quotes[sym]; level=levels[sym]; st=self.by_symbol[sym]
            fieldset(level,{"instrument_id","trading_halted","bid","ask"},"public-diagnostic-depth-fields")
            halted=quote["trading_halted"]
            check(type(halted) is bool and level["trading_halted"] is halted,"public-diagnostic-halt")
            volume=quote["cumulative_volume"]; turnover=quote["cumulative_turnover_minor"]
            check(type(volume) is int and volume>=0 and type(turnover) is int and turnover>=0,
                  "public-diagnostic-cumulative-domain")
            cumulative[sym]=(volume,turnover)
            prices={}
            for name in ("bid","ask"):
                side=level[name]; best=quote["best_"+name]
                if side is None:
                    check(best is None,"public-missing-depth-vs-quote")
                    prices[name]=None
                    continue
                fieldset(side,{"price_ticks","first_fifo_quantity","aggregate_quantity"},"public-depth-shape")
                px,first,total=(side[k] for k in ("price_ticks","first_fifo_quantity","aggregate_quantity"))
                check(all(type(x) is int for x in (px,first,total)) and px>0 and 0<first<=total,
                      "public-gross-top-depth-domain")
                equal(best,[px,first],"public-gross-depth-vs-best-fifo")
                prices[name]=px
                if not halted:
                    st[name+"_first_fifo_shares"].append(first)
                    st[name+"_gross_top_shares"].append(total)
                    st[name+"_gross_top_notional_minor"].append(px*total)
            bid,ask=prices["bid"],prices["ask"]
            both=bid is not None and ask is not None
            st["nonhalted_points"]+=not halted
            st["halted_points"]+=halted
            st["two_sided_points"]+=both
            st["nonhalted_two_sided_points"]+=not halted and both
            st["bid_missing_points"]+=bid is None
            st["ask_missing_points"]+=ask is None
            st["neither_side_points"]+=bid is None and ask is None
            st["locked_two_sided_points"]+=both and bid==ask
            st["crossed_two_sided_points"]+=both and bid>ask
            ordered=not halted and both and bid<ask
            st["nonhalted_ordered_two_sided_points"]+=ordered
            if ordered:
                # Relative spread to midpoint, in 0.01bps (floor), not price ticks.
                st["ordered_spread_centibps_floor"].append((2_000_000*(ask-bid))//(ask+bid))
            if window==self.per_day-1 and day in (3,4,5,10,11,12):
                self.reference_close[(sym,day)]=reference[sym]
        self.cuts[seq]=cumulative

    def event(self,row):
        """Consume actual projected normalized trades ONCE per timeline event."""
        for trade in row["trades"]:
            sym=trade["instrument_id"]; tick=trade["executed_at"]; qty=trade["quantity"]; px=trade["price_ticks"]
            check(sym in self.symbols and all(type(x) is int for x in (tick,qty,px))
                  and 0<=tick<=self.offset+self.windows and tick==row["tick"] and qty>0 and px>0,
                  "public-diagnostic-trade-coordinate")
            notional=qty*px
            self.full_count+=1
            self.cumulative[sym][0]+=qty
            self.cumulative[sym][1]+=notional
            if tick<=self.offset:
                self.history_count+=1
                continue
            self.formal_count+=1; w=tick-self.offset
            st=self.by_symbol[sym]
            st["actual_trade_count"]+=1; st["actual_volume_shares"]+=qty; st["actual_turnover_minor"]+=notional
            self.traded_windows[sym].add(w)
            day=(w-1)//self.per_day
            if day in (3,4,5,10,11,12):
                daily=self.daily.setdefault((sym,day),[0,0])
                daily[0]+=qty;daily[1]+=notional
        seq=row["sequence"]
        if seq in self.cuts:
            # Snapshot is after background at its exact durable head, before
            # this decision's entrant actions; the trade scan includes history.
            expected=self.cuts.pop(seq)
            check(all(tuple(self.cumulative[s])==expected[s] for s in self.symbols),
                  "actual-public-cumulative-trade-reconciliation")

    def _target_response(self,command,profiles):
        if command is None:
            return {"status":"no_physical_command_control","causal_inference":False}
        if (command.accepted_after_day,command.effective_day,command.release_day,command.release_window)!=(5,8,10,0):
            return {"status":"fixed_descriptive_windows_not_defined_for_this_command","causal_inference":False}
        # Public company profiles were externally reconciled by the actual
        # bridge and host independent projection tape. No seed/physical
        # magnitude/participant scope is disclosed in the summary.
        names=[p["symbol"] for p in profiles]
        check(len(names)==len(set(names))==len(self.symbols) and set(names)==self.symbols,
              "target-public-profile-universe")
        check(command.target_kind in ("firm","industry"),"target-public-command-kind")
        targets=sorted(p["symbol"] for p in profiles if command.target==(
            p["symbol"] if command.target_kind=="firm" else p["industry"]))
        check(bool(targets),"target-public-basket-empty")
        period_days={"pre":(3,4,5),"post":(10,11,12)}
        per_symbol={};returns=[];reference_returns=[]
        for sym in targets:
            stats={};vwap_means={};ref_means={}
            for name,days in period_days.items():
                daily=[self.daily.get((sym,d),(0,0)) for d in days]
                covered=sum(qty>0 for qty,_ in daily)
                vwap=(sum((Fraction(turn,qty) for qty,turn in daily),Fraction(0))/len(days)
                      if covered==len(days) else None)
                refs=[self.reference_close[(sym,d)] for d in days]
                ref=Fraction(sum(refs),len(days))
                vwap_means[name]=vwap;ref_means[name]=ref
                stats[name]={"expected_symbol_days":len(days),"actually_traded_symbol_days":covered,
                             "actual_paid_volume_shares":sum(qty for qty,_ in daily),
                             "actual_paid_turnover_minor":sum(turn for _,turn in daily),
                             "equal_day_mean_actual_daily_vwap_minor":float(vwap) if vwap is not None else None,
                             "equal_day_mean_published_day_close_reference_minor":float(ref)}
            vr=(10000*(vwap_means["post"]-vwap_means["pre"])/vwap_means["pre"]
                if vwap_means["pre"] is not None and vwap_means["post"] is not None else None)
            rr=10000*(ref_means["post"]-ref_means["pre"])/ref_means["pre"]
            stats["actual_daily_vwap_pre_post_change_bps"]=float(vr) if vr is not None else None
            stats["published_reference_pre_post_change_bps"]=float(rr)
            per_symbol[sym]=stats
            if vr is not None:
                returns.append(vr)
            reference_returns.append(rr)
        return {"status":"descriptive_single_shocked_arm_not_causal","causal_inference":False,
                "pre_public_days":[3,4,5],"post_public_days":[10,11,12],
                "public_target_symbols":targets,"per_public_target_symbol":per_symbol,
                "complete_actual_vwap_target_symbols":len(returns),
                "equal_symbol_mean_actual_vwap_change_bps":float(sum(returns,Fraction(0))/len(targets))
                    if len(returns)==len(targets) else None,
                "equal_symbol_mean_published_reference_change_bps":float(sum(reference_returns,Fraction(0))/len(targets)),
                "scope":"all paid trade parties per day; equal-day daily VWAP then equal-symbol relative change; missing day null; last published reference not traded price; no H0 comparison"}

    def safe_summary(self,independently_verified_total_trade_count,command,profiles):
        check(not self.cuts and self.full_count==independently_verified_total_trade_count
              and self.history_count+self.formal_count==self.full_count
              and sum(st["actual_trade_count"] for st in self.by_symbol.values())==self.formal_count,
              "public-diagnostic-verified-trade-coverage")
        report={};cross={k:[] for k in (*self.COUNT_FIELDS,"distinct_traded_windows",
                                        "actual_trade_count","actual_volume_shares","actual_turnover_minor")}
        distributions=("ordered_spread_centibps_floor",*self.DEPTH_FIELDS)
        pooled={k:[] for k in distributions}
        for sym,st in self.by_symbol.items():
            st["distinct_traded_windows"]=len(self.traded_windows[sym])
            row={k:st[k] for k in cross}
            row["public_frame_points"]=self.windows
            for k in cross:
                cross[k].append(st[k])
            for k in distributions:
                row[k]=distribution(st[k])
                pooled[k].extend(st[k])
            report[sym]=row
        total={"public_symbol_window_points":len(self.symbols)*self.windows,
               **{k:sum(v) for k,v in cross.items() if k!="distinct_traded_windows"},
               "traded_symbol_window_cells":sum(cross["distinct_traded_windows"]),
               "distinct_market_windows_with_any_trade":len(set().union(*self.traded_windows.values()))}
        return {"version":"marketworld-bound-public-market-diagnostic-v1","public_symbols":len(self.symbols),
                "public_market_windows":self.windows,"public_depth_cut_scope":"post-background/pre-entrant",
                "per_public_symbol_aggregate":report,"pooled_counts_and_paid_totals":total,
                "cross_sectional_distribution_of_each_symbol_counts_and_totals":{k:distribution(v) for k,v in cross.items()},
                "cross_sectional_distribution_of_each_symbol_conditional_median":{
                    k:distribution([x[k]["median"] for x in report.values() if x[k]["median"] is not None])
                    for k in distributions},
                "pooled_nonhalted_symbol_window_quote_depth_distributions":{k:distribution(v) for k,v in pooled.items()},
                "formal_actual_paid_trade_count_all_parties":self.formal_count,
                "full_history_plus_formal_trade_count_matches_independent_trace":True,
                "public_cut_cumulative_volume_turnover_reconciled":True,
                "descriptive_public_physical_target_response":self._target_response(command,profiles),
                "scope":"actual formal paid trades counted once all parties, distinct traded windows per symbol; public resting depth is gross including own orders, no freshness/executable claim; spread centibps floor conditional on nonhalted ordered two-sided quotes; no raw rows or causal/realism/rank claim"}


def actual_verify(args):
    root=args.operator_root
    check(root.is_dir() and not root.is_symlink(),"operator-root-invalid")
    p,frozen=precommit(args)
    from marketworld.scenarios.runtime_source_lock_v1 import (
        ExpectedRuntimeArtifactsV1,RuntimeArtifactsV1,verify_runtime_source_lock_v1)
    from marketworld.storage.fee_execution_init import PreparedFeeExecution
    from marketworld.evaluation.fee_settlement_trace_v2 import FeeSettlementTraceV2,_Reducer
    from marketworld.storage.hybrid_recovery import _HybridReadStore
    from marketworld.participants.service import RunManager
    from marketworld.runs.state_stream import stream_state_fingerprint

    core=parse(frozen["core_sha256"]); envelope=parse(frozen["admission_commitment"])
    check(core["stimulus_manifest_sha256"]==p["stimulus_sha256"]
          and core["actual_source_lock_sha256"]==p["source_lock_sha256"],"private-core-links")
    equal(core["source_artifacts"],p["source_artifacts"],"private-core-artifact-links")
    subset(envelope,{"core_sha256":p["core_sha256"],"source_lock_sha256":p["source_lock_sha256"],
            "manifest_sha256":p["manifest_sha256"],"fee_edition_sha256":p["edition_sha256"],
            "transport_commitment":p["transport_commitment"],"public_contract_core_sha256":p["public_contract_core_sha256"],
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
    entrant="entrant"; run_id=fee.config.run_id
    ctx={"run_id":run_id,"entrant":entrant,"binding":fee.config.fee_execution_binding.record()}
    initial=next(x.cash_minor for x in fee.genesis().participants if x.participant_id==entrant)
    db=root/"full.sqlite3"; dbsha=file_sha(db)
    check(not any(db.with_name(db.name+x).exists() for x in ("-wal","-shm","-journal")),"unsealed-db-sidecar")
    evidence=record(root/"private-terminal-receipt-evidence.json")
    equal(evidence,record(root/"private-full-qualified-research-evidence.json"),"final-private-evidence-disagreement")
    check(not (root/"private-operator-failure.json").exists(),"operator-failure-retained")
    subset(evidence,{"admission_commitment":p["admission_commitment"],
        "transport_commitment":p["transport_commitment"],"public_contract_core_sha256":p["public_contract_core_sha256"],
        "actual_market_windows":720,"actual_decisions":180,"actual_final_tick":841,
        "recovery_verified":True,"terminal_ack":True,"actual_db_sha256":dbsha,"actual_db_bytes":db.stat().st_size,
        "source_lock_sha256":p["source_lock_sha256"],"actual_verified_runtime":asdict(runtime),
        "risk_execution_sha256":p["risk_execution_sha256"],"full_logical_session_completed":True,
        "full_hour_completed":False,"ranking_eligible":False,"score_eligible":False},"operator-result-identity")
    head=evidence["actual_final_head"]
    check(head["logical_tick"]==841,"terminal-db-tick")
    trace_raw=rows(args.client_trace, N*65+25,operator=False)
    decisions,phase_logs,terminal,ack=read_trace(trace_raw)
    hist=verify_ready(trace_raw,p,root,frozen)
    # Compare history reference only through the actual frozen public scope.
    # This verifier is not a second independent economic generator or policy.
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
    subset(t,{"actual_final_tick":841,"completed_rounds":180,"market_windows":720,"transport_commitment":p["transport_commitment"],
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
                verify_orders(w["own_orders"],reducer,entrant,cut.tick,expected_rev,own.reserved_cash_minor)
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
    check(paid["positive_paid_receipts"]>0 and cursor==(head["head_sequence"]+1,0),"no-positive-paid-settlement")
    equal(paid,record(root/"private-actual-live-paid-audit.json"),"operator-independent-paid-audit")
    equal(paid,evidence["actual_paid"],"operator-paid-result")
    settlement=verify_terminal_financial(t,evidence,risk,final_own,initial,recovered_mark,final_cut)
    check(file_sha(db)==dbsha and not any(db.with_name(db.name+x).exists() for x in ("-wal","-shm","-journal")),
          "verification-modified-db")
    public=record(root/"public-result.json")
    subset(public,{"admission_commitment":p["admission_commitment"],"actual_market_windows":720,"actual_decisions":180,
                   "actual_final_tick":841,"recovery_verified":True,"terminal_ack":True,"terminal_receipt_sha256":td,
                   "verified_own_receipts":paid["verified_own_receipts"],"positive_paid_receipts":paid["positive_paid_receipts"],
                   "ranking_eligible":False,"score_eligible":False,"full_hour_completed":False},"operator-public-result")
    expected_risk_policy=parse(frozen["public_contract_core_sha256"])["risk_policy_sha256"]
    check(expected_risk_policy==envelope["risk_policy_sha256"]==evidence["risk_policy_sha256"],
          "diagnostic-externally-bound-risk-policy")
    risk_diag=safe_risk_diagnostics(risk,coverage,{x.instrument_id:x.lot_size for x in fee.config.instruments},
                                     expected_risk_policy)
    small_summary=safe_resource_and_paid_diagnostics(db,evidence,public,paid,final_cut.fee_denominator)
    check(public_profiles is not None,"public-diagnostic-profiles-missing")
    market_wide=public_market_acc.safe_summary(final_cut.trade_count,stimulus.physical_command,public_profiles)
    return {"version":"marketworld-bound-external-trace-evidence-v3","status":"independent-external-trace-verified-unranked",
            "risk_support_diagnostics":risk_diag,"market_wide_diagnostics":market_wide,**small_summary,
            "admission_commitment":p["admission_commitment"],"core_sha256":p["core_sha256"],
            "transport_commitment":p["transport_commitment"],"precommit_sha256":args.expected_precommit_sha256,
            "source_lock_sha256":p["source_lock_sha256"],"sdk_sha256":p["sdk_sha256"],"verifier_sha256":p["verifier_sha256"],
            "client_trace_sha256":file_sha(args.client_trace),"sealed_database_sha256":dbsha,
            "actual_market_windows":720,"actual_decisions":180,"independently_verified_own_cuts":181,
            "verified_risk_paid_cuts":721,"actual_terminal_ack":True,"terminal_receipt_sha256":td,
            "actual_action_counts":durable_counts,"own_paid_receipts_sha256":paid["own_receipts_sha256"],
            "verified_own_receipts":paid["verified_own_receipts"],"positive_paid_receipts":paid["positive_paid_receipts"],
            "active_receipts":paid["active_own_receipts"],"passive_receipts":paid["passive_own_receipts"],
            "risk_coverage":coverage,"actual_financial_outcomes":settlement,"client_exit_code":0,"host_exit_code":0,
            "full_hour_completed":False,"ranking_eligible":False,"score_eligible":False,
            "scope":"known-engineering logical session; canonical trace/actual paid ledger; not blind rank or wall-clock market"}

def main():
    parser=argparse.ArgumentParser()
    for n in ("operator-root","client-trace","sdk-file","precommit","source-zip","host-wheel","wheelhouse",
              "runtime-hash-lock","output"):
        parser.add_argument("--"+n,type=Path,required=True)
    parser.add_argument("--expected-precommit-sha256",required=True)
    parser.add_argument("--client-exit-code",type=int,required=True)
    parser.add_argument("--host-exit-code",type=int,required=True)
    args=parser.parse_args()
    try:
        check(not args.output.exists(),"output-already-exists")
        result=actual_verify(args)
        with args.output.open("xb") as f:
            f.write(canonical(result)+b"\n")
        print("independent external trace verified (unranked)",flush=True)
        return 0
    except Reject as e:
        # Reject labels are verifier constants, never raw evidence or secrets.
        print("external verification rejected:",str(e),file=sys.stderr,flush=True)
        return 1
    except Exception as e:
        # Unknown dependency/format failure; do not print untrusted payloads.
        tb=e.__traceback__
        lines=[]
        while tb is not None:
            if tb.tb_frame.f_code.co_filename==__file__:
                lines.append(tb.tb_lineno)
            tb=tb.tb_next
        print("external verification failed:",type(e).__name__,"verifier-lines",lines,file=sys.stderr,flush=True)
        return 2

if __name__=="__main__":
    raise SystemExit(main())
