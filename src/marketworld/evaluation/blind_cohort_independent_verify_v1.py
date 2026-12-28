"""Independent blind/control official *research arm evidence* only.

Separate from qualified known-engineering verifier/host and SDK or policy code.
Ported byte/receipt/durable/fee/terminal checks from independently qualified
f7e1d5d4480c0f3bf64ac7e91d130ae062568ee2b5790dd3ac79a964de80a304; new
opaque identities, actual external launch retention, true holds and H/H0
prefix gates. No seed generation, network, market start or score. Trusted
operator artifact access only, no raw secret output. Preregistered block
metrics re-read the exact five retained arm inventories, anchored matched
control prefix, actual H/H0 normalized paid trades and nominal settlements.
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import asdict
import hashlib
import json
import os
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
ARM_RECEIPT_VERSION = "marketworld-bound-blind-independent-arm-evidence-v2"
PAIR_RECEIPT_VERSION = "marketworld-bound-blind-independent-pair-evidence-v1"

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
    no_private_plan_fields(c)
    subset(c,{"plan_commitment":p["core_sha256"],"admission_commitment":p["admission_commitment"],
              "transport_commitment":p["transport_commitment"],
              "public_contract_core_sha256":p["public_contract_core_sha256"],
              "transport_identity":parse(frozen["transport_commitment"]),
              "public_contract_core":parse(frozen["public_contract_core_sha256"]),
              "admission_envelope":parse(frozen["admission_commitment"]),
              "market_windows":720,"decisions":180,"ranking_eligible":False,
              "score_eligible":False,"research_only":True},"client-contract-identity")
    hist=unwrap(trace[1]["value"],p)
    no_private_plan_fields(hist)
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



# Private controller/launcher artifact names. The operator creates its own
# empty root; neutral launcher appends these independently captured files
# only after actual process termination, before the exact inventory is frozen.
LAUNCH_SCOPE="private-supervisor-launch-scope.json"
ISOLATION="private-supervisor-isolation-evidence.json"
EXIT_SCOPE="private-supervisor-exit-scope.json"
TRACE="private-reference-sdk-trace.jsonl"
SDK_COPY="private-retained-sdk.py"
PARTICIPANT_COPY="private-retained-participant.py"
R_SEED="private-r-policy-seed.bin"
VERIFIER_INVOCATION="private-verifier-invocation.json"
VERIFIER_RUNTIME="private-verifier-runtime-identity.json"
ATTEMPT_INTENT="private-attempt-intent.json"
HOST_ENTRY_CLAIM="private-one-use-host-entry-claim.json"
FILE_BINDINGS={
    "private-blind-common.json":"common_sha256","private-blind-paired-plan.json":"pair_commitment",
    "private-blind-arm-plan.json":"core_sha256","private-source-lock.json":"source_lock_sha256",
    "private-client-binding.json":"client_binding_sha256","private-client-invocation.json":"invocation_sha256",
    "private-market-manifest.json":"manifest_sha256","private-fee-edition.json":"edition_sha256",
    "private-transport-identity.json":"transport_commitment","private-public-contract-core.json":"public_contract_core_sha256",
    "private-admission-envelope.json":"admission_commitment","private-metric-protocol.json":"metric_protocol_sha256",
    "private-metric-plan.json":"metric_plan_sha256",
}
ROUTES={("GET","/contract"),("POST","/ready"),("GET","/history"),("GET","/window"),("POST","/decision"),
        ("GET","/private-fills"),("GET","/market-feed"),("GET","/market-depth"),("GET","/status"),
        ("GET","/terminal"),("POST","/terminal-ack")}
APP_ENV_KEYS={"MW_PRODUCT_URL","MW_PRODUCT_ENTRANT_TOKEN","MW_PRODUCT_EXPECTED_TRANSPORT_COMMITMENT",
              "MW_PRODUCT_EXPECTED_ADMISSION_COMMITMENT","MW_PRODUCT_EXPECTED_CONTRACT_CORE_SHA256"}
R_ENV_KEYS={"MW_POLICY_RNG_SEED_HEX","MW_POLICY_RNG_SHA256"}
# Explicit OS launcher essentials only; arbitrary inherited MW/private or
# ambient credential environment keys are not admitted.
OS_ENV_KEYS={"SYSTEMROOT","WINDIR","PATH","TEMP","TMP","USERPROFILE"}
FORBIDDEN_PUBLIC_KEYS={"seed","seed_nonce","seed_nonce_hex","private_seed_reuse_commitment",
    "private_ordered_seed_reuse_commitments","private_pair_commitment","arm_id","arm_kind","control_only",
    "explicit_hold_only","physical_command","fact_grant","private_policy_rng_seed","private_policy_rng_commitment",
    "participant_token","entrant_token","authorization","token","password"}

def no_private_plan_fields(value):
    if type(value) is dict:
        check(not FORBIDDEN_PUBLIC_KEYS.intersection(k.casefold() for k in value),"blind-private-key-public")
        for v in value.values():
            no_private_plan_fields(v)
    elif type(value) in (list,tuple):
        for v in value:
            no_private_plan_fields(v)

def exact_raw_json(path,expected=None):
    raw=file_bytes(path)
    if expected is not None:
        check(hexhash(expected) and sha(raw)==expected,"blind-exact-raw-digest")
    obj=parse(raw)
    check(type(obj) is dict and canonical(obj)==raw,"blind-exact-raw-json")
    return obj,raw

def path_no_link(path):
    return not path.is_symlink() and not getattr(path,"is_junction",lambda:False)()

def inventory(root):
    """Reconstruct exact external inventory from actual private retained tree."""
    check(root.is_dir() and path_no_link(root),"blind-artifact-root")
    for parent in root.absolute().parents:
        check(parent.is_dir() and path_no_link(parent),"blind-artifact-ancestor")
    entries=[];seen=set()
    for parent,folders,files in os.walk(root,followlinks=False):
        for name in folders:
            path=Path(parent)/name
            check(path.is_dir() and path_no_link(path),"blind-artifact-directory-link")
        for name in files:
            path=Path(parent)/name
            check(path.is_file() and path_no_link(path),"blind-artifact-file-link")
            rel=path.relative_to(root).as_posix()
            check(rel.casefold() not in seen and "\\" not in rel,"blind-artifact-relative-path")
            seen.add(rel.casefold())
            entries.append({"path":rel,"sha256":file_sha(path),"bytes":path.stat().st_size})
    entries.sort(key=lambda x:x["path"])
    check(bool(entries) and not (root/"public-result.json").exists(),"blind-private-inventory")
    return digest({"version":"bound-blind-private-artifact-inventory-v1","files":entries})

def roster_scope(roster_bytes,roster_sha256,arm_entry,independent_verifier):
    r=parse(roster_bytes)
    check(type(r) is dict and canonical(r)==roster_bytes and sha(roster_bytes)==roster_sha256
          and r["version"]=="marketworld-bound-blind-cohort-roster-v2-metric-plan"
          and r["ranking_eligible"] is False and r["score_eligible"] is False,
          "blind-external-roster")
    equal(r["independent_verifier"],independent_verifier,"blind-external-verifier-identity")
    check(file_sha(Path(__file__))==independent_verifier["source_sha256"],
          "blind-independent-executable-source")
    matches=[x for x in r["expected_arms"] if x["arm_id"]==arm_entry["arm_id"]]
    check(len(matches)==1 and len(r["expected_arms"])==40,"blind-external-arm-census")
    equal(matches[0],arm_entry,"blind-external-exact-arm")
    check(arm_entry["arm_kind"] in ("A","B","R","H","H0")
          and type(arm_entry["seed_slot"]) is int and 0<=arm_entry["seed_slot"]<8
          and arm_entry["arm_id"]==f"seed-{arm_entry['seed_slot']+1:02d}:{arm_entry['arm_kind']}"
          and arm_entry["source_lock_sha256"]==r["source_lock_sha256"],"blind-external-arm-coordinate")
    plan_hashes=r["metric_plan_sha256_by_seed"]
    check(type(plan_hashes) is list and len(plan_hashes)==8 and len(set(plan_hashes))==8
          and all(hexhash(x) for x in plan_hashes),"blind-exact-all-metric-plan-external-commitments")
    p={**arm_entry,"core_sha256":arm_entry["execution_sha256"],"common_sha256":r["common_sha256"],
       "metric_plan_sha256":plan_hashes[arm_entry["seed_slot"]],
       "edition_sha256":arm_entry["fee_edition_sha256"],"seed_set_sha256":r["seed_set_sha256"],
       "entitlement_sha256":r["entitlement_sha256"],"budget_sha256":r["budget_sha256"],
       "metric_protocol_sha256":r["metric_protocol_sha256"]}
    return r,p

def exact_invocation(root,p):
    obj,raw=exact_raw_json(root/"private-client-invocation.json",p["invocation_sha256"])
    fieldset(obj,{"version","argv","working_directory_role","environment_keys","runtime_identity_sha256"},
             "blind-invocation-fields")
    args=obj["argv"];keys=obj["environment_keys"]
    policy={"A":"a","B":"b","R":"r","H":"hold","H0":"hold"}[p["arm_kind"]]
    check(obj["version"]=="marketworld-bound-blind-client-invocation-v1"
          and obj["working_directory_role"]=="isolated-participant-root"
          and type(args) is list and len(args)==6 and all(type(a) is str and a for a in args)
          and args[1:3]==["-I","-B"] and args[4:]==["--policy",policy]
          and Path(args[0]).is_absolute() and Path(args[0]).name.casefold()=="python.exe"
          and Path(args[3]).is_absolute() and Path(args[3]).name==(
              "reference_ar.py" if p["arm_kind"] in ("A","R") else "blind_admission_sdk.py")
          and type(keys) is list and keys==sorted(set(keys))
          and all(type(k) is str and k.isascii() for k in keys)
          and hexhash(obj["runtime_identity_sha256"]), "blind-actual-invocation")
    required=APP_ENV_KEYS|(R_ENV_KEYS if p["arm_kind"]=="R" else set())
    check(set(keys)==required|OS_ENV_KEYS and len({k.upper() for k in keys})==len(keys),
          "blind-client-environment-allowlist")
    check(file_sha(root/SDK_COPY)==p["sdk_artifact_sha256"]
          and file_sha(root/PARTICIPANT_COPY)==p["participant_artifact_sha256"],"blind-actual-client-artifacts")
    return obj,raw

def verifier_runtime_scope(root,p,identity):
    # The external roster fixes exact descriptor bytes before running this
    # module. Source-lock verifier independently checks installed runtime.
    inv,_=exact_raw_json(root/VERIFIER_INVOCATION,identity["invocation_sha256"])
    fieldset(inv,{"version","module","argv","working_directory_role"},"blind-verifier-invocation-fields")
    check(inv["version"]=="bound-blind-independent-verifier-invocation-v1"
          and inv["module"]=="marketworld.evaluation.blind_cohort_independent_verify_v1"
          and inv["working_directory_role"]=="trusted-cohort-operator"
          and type(inv["argv"]) is list and "-I" in inv["argv"] and "-B" in inv["argv"]
          and all(type(a) is str and a for a in inv["argv"]),"blind-verifier-invocation")
    runtime,_=exact_raw_json(root/VERIFIER_RUNTIME,identity["runtime_identity_sha256"])
    equal(runtime,{"version":"bound-blind-independent-verifier-runtime-v1","python":[3,12,10],
                   "implementation":"cpython","system":"Windows","machine":"x86_64",
                   "isolated":True,"dont_write_bytecode":True,
                   "source_lock_sha256":p["source_lock_sha256"]},"blind-verifier-runtime-descriptor")
    check(sys.platform=="win32" and sys.implementation.name=="cpython"
          and list(sys.version_info[:3])==runtime["python"]
          and bool(sys.flags.isolated) and sys.flags.dont_write_bytecode,
          "blind-actual-verifier-runtime")

def prepare_context(root,p):
    """Independently reconstruct exact source-attested plan, not host assertions."""
    from marketworld.scenarios.runtime_source_lock_v1 import ExpectedRuntimeArtifactsV1,RuntimeArtifactsV1
    from marketworld.scenarios.blind_control_plan import prepare_blind_arm_genesis
    from marketworld.scenarios.blind_client_binding import verify_retained_blind_client_binding
    from marketworld.scenarios.blind_control_admission import prepare_blind_admission
    frozen={}
    for file,key in FILE_BINDINGS.items():
        _,raw=exact_raw_json(root/file,p[key]);frozen[key]=raw
    common=parse(frozen["common_sha256"]);pair=parse(frozen["pair_commitment"]);arm=parse(frozen["core_sha256"])
    subset(common,{"source_lock_sha256":p["source_lock_sha256"],"seed_set_sha256":p["seed_set_sha256"],
         "entitlement_sha256":p["entitlement_sha256"],"budget_sha256":p["budget_sha256"],
         "metric_protocol_sha256":p["metric_protocol_sha256"],"ranking_eligible":False,"score_eligible":False},
         "blind-common-opaque-commitments")
    check(common["ordered_seed_commitments"][p["seed_slot"]]==p["seed_commitment"],
          "blind-seed-set-membership")
    subset(pair,{"common_sha256":p["common_sha256"],"seed_slot":p["seed_slot"],
                 "seed_commitment":p["seed_commitment"]},"blind-private-paired-commitments")
    subset(arm,{"common_sha256":p["common_sha256"],"private_pair_commitment":p["pair_commitment"],
        "seed_commitment":p["seed_commitment"],"arm_id":p["arm_id"],"arm_kind":p["arm_kind"],
        "control_only":p["arm_kind"] in ("H","H0"),"explicit_hold_only":p["arm_kind"] in ("H","H0"),
        "ranking_eligible":False,"score_eligible":False},"blind-private-arm-commitments")
    check((arm["physical_command"] is None)==(p["arm_kind"]=="H0")
          and (arm["fact_grant"] is None)==(p["arm_kind"]=="H0"),"blind-true-null-physical-fact")
    if p["arm_kind"]!="H0":
        equal(arm["physical_command"],pair["physical_command"],"blind-same-pair-physical")
        equal(arm["fact_grant"],pair["fact_grant"],"blind-same-pair-fact")
    artifact=ExpectedRuntimeArtifactsV1(**common["source_artifacts"])
    lock=parse(frozen["source_lock_sha256"]); name=lock["host_wheel"]["filename"]
    check(type(name) is str and Path(name).name==name and name.endswith(".whl"),"blind-retained-host-wheel-name")
    runtime=root/"private-runtime"
    retained=RuntimeArtifactsV1(runtime/"source.zip",runtime/"host-wheel"/name,
                                runtime/"wheelhouse",runtime/"runtime-hash-lock.txt")
    # All raw producer JSON in this NEW blind plan is compact-only canonical.
    # Unlike the old known authored stimulus file, this pair/arm never uses LF.
    prepared=prepare_blind_arm_genesis(common_bytes=frozen["common_sha256"],common_sha256=p["common_sha256"],
        source_lock_bytes=frozen["source_lock_sha256"],source_lock_sha256=p["source_lock_sha256"],
        source_artifacts=retained,expected_artifacts=artifact,metric_protocol_sha256=p["metric_protocol_sha256"],
        paired_bytes=frozen["pair_commitment"],paired_sha256=p["pair_commitment"],
        arm_bytes=frozen["core_sha256"],arm_sha256=p["core_sha256"],
        manifest_bytes=frozen["manifest_sha256"],manifest_sha256=p["manifest_sha256"],
        edition_bytes=frozen["edition_sha256"],edition_sha256=p["edition_sha256"])
    metric_plan=parse(frozen["metric_plan_sha256"])
    subset(metric_plan,{"source_lock_sha256":p["source_lock_sha256"],"metric_protocol_sha256":p["metric_protocol_sha256"],
        "block_plan_sha256":p["pair_commitment"],"block_commitment":p["seed_commitment"]},
        "blind-frozen-prelaunch-metric-plan-links")
    from marketworld.scenarios import scientific_metrics_v1 as metric_source
    check(metric_source.METRIC_PROTOCOL_SHA256==p["metric_protocol_sha256"]
          and metric_source.protocol_bytes()==frozen["metric_protocol_sha256"],"blind-exact-metric-protocol-source")
    metric_source.validate_metric_plan(frozen["metric_plan_sha256"],p["metric_plan_sha256"],p["source_lock_sha256"])
    invocation,_=exact_invocation(root,p)
    raw_seed=None
    if p["arm_kind"]=="R":
        raw_seed=file_bytes(root/R_SEED,32)
        check(len(raw_seed)==32 and hexhash(p["private_policy_rng_commitment"])
              and sha(b"marketworld-random-control-v1\x00seed-commitment\x00"+raw_seed)==p["private_policy_rng_commitment"]
              and raw_seed!=prepared.arm.pair.seed.to_bytes(32,"big")
              and raw_seed!=bytes.fromhex(prepared.arm.pair.nonce_hex),"blind-private-independent-R-seed")
    else:
        check(p["private_policy_rng_commitment"] is None and not (root/R_SEED).exists(),"blind-nonrandom-no-policy-seed")
    # Reject accidental raw private plan/seed arguments, even in private
    # retained invocation. Only opaque env commitments cross the process.
    secret_values=(str(prepared.arm.pair.seed),prepared.arm.pair.nonce_hex,
                   raw_seed.hex() if raw_seed is not None else "")
    check(all(not (secret and len(secret)>=16 and secret in arg)
              for secret in secret_values for arg in invocation["argv"]),"blind-raw-seed-in-argv")
    client=verify_retained_blind_client_binding(prepared,sdk_path=root/SDK_COPY,participant_path=root/PARTICIPANT_COPY,
        invocation_bytes=frozen["invocation_sha256"],expected_sdk_sha256=p["sdk_artifact_sha256"],
        expected_participant_sha256=p["participant_artifact_sha256"],expected_invocation_sha256=p["invocation_sha256"],
        expected_binding_bytes=frozen["client_binding_sha256"],expected_binding_sha256=p["client_binding_sha256"],
        expected_private_policy_rng_commitment=p["private_policy_rng_commitment"],private_policy_rng_seed=raw_seed)
    admission=prepare_blind_admission(prepared,client,
        expected_transport_identity_bytes=frozen["transport_commitment"],expected_transport_commitment=p["transport_commitment"],
        expected_public_contract_core_bytes=frozen["public_contract_core_sha256"],
        expected_public_contract_core_sha256=p["public_contract_core_sha256"],
        expected_admission_envelope_bytes=frozen["admission_commitment"],expected_admission_commitment=p["admission_commitment"],
        expected_risk_execution_sha256=p["risk_execution_sha256"])
    envelope=admission.admission_envelope();contract=admission.public_contract_core()
    subset(envelope,{"core_sha256":p["core_sha256"],"common_sha256":p["common_sha256"],
        "source_lock_sha256":p["source_lock_sha256"],"seed_set_sha256":p["seed_set_sha256"],
        "entitlement_sha256":p["entitlement_sha256"],"budget_sha256":p["budget_sha256"],
        "metric_protocol_sha256":p["metric_protocol_sha256"],"client_binding_sha256":p["client_binding_sha256"],
        "manifest_sha256":p["manifest_sha256"],"fee_edition_sha256":p["edition_sha256"],
        "transport_commitment":p["transport_commitment"],"public_contract_core_sha256":p["public_contract_core_sha256"],
        "risk_execution_sha256":p["risk_execution_sha256"],"bound_config_fingerprint":p["bound_config_fingerprint"],
        "ranking_eligible":False,"score_eligible":False},"blind-external-admission-links")
    subset(contract,{"version":"marketworld-bound-blind-admission-public-contract-core-v1",
        "arm_local_auth_version":"marketworld-bound-blind-arm-local-bearer-v1",
        "plan_commitment":p["core_sha256"],"common_commitment":p["common_sha256"],
        "seed_set_commitment":p["seed_set_sha256"],"entitlement_commitment":p["entitlement_sha256"],
        "budget_commitment":p["budget_sha256"],"metric_protocol_commitment":p["metric_protocol_sha256"],
        "client_binding_commitment":p["client_binding_sha256"],"transport_commitment":p["transport_commitment"],
        "ranking_eligible":False,"score_eligible":False},"blind-opaque-public-contract-links")
    check(set(tuple(x) for x in contract["allowed_routes"])==ROUTES,"blind-actual-arm-local-route-contract")
    equal(contract["private_core_commitment"],prepared.arm.public_commitment(),"blind-opaque-execution-projection")
    no_private_plan_fields(contract);no_private_plan_fields(envelope)
    return prepared,frozen,envelope


def receipt_scope(roster_sha,p,launch,retained):
    fieldset(launch,{"version","roster_sha256","arm_id","execution_sha256","client_binding_sha256",
        "sdk_artifact_sha256","participant_artifact_sha256","invocation_sha256","private_policy_rng_commitment",
        "transport_commitment","admission_commitment","actual_process_identity_sha256",
        "isolation_evidence_sha256","launched_at_ns","attempt_intent_sha256"},"blind-launch-receipt-schema")
    subset(launch,{"version":"bound-blind-actual-launch-retention-v1","roster_sha256":roster_sha,
        **{k:p[k] for k in ("arm_id","execution_sha256","client_binding_sha256","sdk_artifact_sha256",
            "participant_artifact_sha256","invocation_sha256","private_policy_rng_commitment",
            "transport_commitment","admission_commitment")}},"blind-actual-frozen-launch")
    check(hexhash(launch["actual_process_identity_sha256"]) and hexhash(launch["isolation_evidence_sha256"])
          and hexhash(launch["attempt_intent_sha256"])
          and type(launch["launched_at_ns"]) is int and launch["launched_at_ns"]>0,"blind-launch-evidence-domain")
    fieldset(retained,{"version","roster_sha256","arm_id","launch_receipt_sha256","actual_process_identity_sha256",
        "process_exit_code","process_terminated","outcome_kind","outcome_evidence_file","outcome_evidence_sha256",
        "artifact_inventory_sha256"},"blind-retained-receipt-schema")
    subset(retained,{"version":"bound-blind-actual-outcome-retention-v1","roster_sha256":roster_sha,
        "arm_id":p["arm_id"],"launch_receipt_sha256":digest(launch),
        "actual_process_identity_sha256":launch["actual_process_identity_sha256"],
        "process_terminated":True},"blind-actual-retained-launch-link")
    check(type(retained["process_exit_code"]) is int and hexhash(retained["outcome_evidence_sha256"])
          and hexhash(retained["artifact_inventory_sha256"]),"blind-retained-domain")
    allowed={"terminal-retained":{"private-blind-arm-sealed-evidence.json"},
             "failure-retained":{"private-operator-failure.json","private-terminal-failure-evidence.json",
                                 "private-supervisor-failure.json"}}
    check(retained["outcome_kind"] in allowed and retained["outcome_evidence_file"] in allowed[retained["outcome_kind"]],
          "blind-retained-outcome-scope")

def process_scope(root,roster_sha,p,launch,retained,*,success):
    """Verify trusted externally captured observations, not a caller success bool.

    Historical native processes cannot be independently inspected after exit;
    this gate checks exact anchored records of the neutral launcher, actual
    exit observations and scoped Windows denial/HTTP probe results. Full
    independent DB and client/host trace checks are separate below.
    """
    invocation,_=exact_invocation(root,p)
    launch_scope,launch_raw=exact_raw_json(root/LAUNCH_SCOPE,launch["actual_process_identity_sha256"])
    fieldset(launch_scope,{"version","roster_sha256","arm_id","execution_sha256",
        "client_binding_sha256","attempt_intent_sha256","externally_anchored_attempt_head",
        "host_entry_claim_sha256","host_process","client_process"},"blind-native-process-scope-schema")
    subset(launch_scope,{"version":"bound-blind-native-process-launch-scope-v1","roster_sha256":roster_sha,
        "arm_id":p["arm_id"],"execution_sha256":p["execution_sha256"],
        "client_binding_sha256":p["client_binding_sha256"],"attempt_intent_sha256":launch["attempt_intent_sha256"]},
          "blind-native-process-launch-scope")
    host,client=launch_scope["host_process"],launch_scope["client_process"]
    fieldset(host,{"pid","creation_filetime_100ns","principal_sid_sha256","observed_argv_sha256",
                   "image_path_sha256","interpreter_sha256","token_integrity_rid","job_assigned","source_lock_sha256"},
             "blind-native-host-process-fields")
    check(type(host["pid"]) is int and host["pid"]>0 and hexhash(host["principal_sid_sha256"])
          and hexhash(host["observed_argv_sha256"]) and host["source_lock_sha256"]==p["source_lock_sha256"]
          and type(host["creation_filetime_100ns"]) is int and host["creation_filetime_100ns"]>0
          and hexhash(host["image_path_sha256"]) and hexhash(host["interpreter_sha256"])
          and type(host["token_integrity_rid"]) is int and host["token_integrity_rid"]>0
          and host["job_assigned"] is True,
          "blind-native-host-actual-identity")
    # Actual durable prelaunch intent and one-use host claim copied from
    # external protected census. The trusted host additionally retains its
    # claim receipt; all hashes belong to the original actual private root.
    intent,intent_raw=exact_raw_json(root/ATTEMPT_INTENT,launch["attempt_intent_sha256"])
    fieldset(intent,{"version","roster_sha256","burn_reservation_sha256","raw_material_reservation_sha256",
        "previous_census_head_sha256","arm_id","execution_sha256","client_binding_sha256",
        "admission_commitment","private_artifact_root_sha256","supervisor_artifact_sha256"},
        "blind-actual-attempt-intent-fields")
    subset(intent,{"version":"bound-blind-prelaunch-attempt-v1","roster_sha256":roster_sha,
        "arm_id":p["arm_id"],"execution_sha256":p["execution_sha256"],"client_binding_sha256":p["client_binding_sha256"],
        "admission_commitment":p["admission_commitment"],"private_artifact_root_sha256":digest({
          "domain":"bound-blind-private-census-path-v1","absolute_path":str(root.absolute())})},
        "blind-actual-attempt-intent-root")
    check(all(hexhash(intent[k]) for k in ("burn_reservation_sha256","raw_material_reservation_sha256",
          "previous_census_head_sha256","supervisor_artifact_sha256")),"blind-actual-attempt-intent-digests")
    claim,claim_raw=exact_raw_json(root/HOST_ENTRY_CLAIM,launch_scope["host_entry_claim_sha256"])
    fieldset(claim,{"version","roster_sha256","arm_id","attempt_intent_sha256",
        "externally_anchored_attempt_head","private_artifact_root_sha256","host_pid"},
        "blind-one-use-host-claim-fields")
    subset(claim,{"version":"bound-blind-one-use-host-entry-claim-v1","roster_sha256":roster_sha,
        "arm_id":p["arm_id"],"attempt_intent_sha256":sha(intent_raw),
        "externally_anchored_attempt_head":launch_scope["externally_anchored_attempt_head"],
        "private_artifact_root_sha256":intent["private_artifact_root_sha256"],"host_pid":host["pid"]},
        "blind-one-use-host-claim-native-pid")
    check(hexhash(claim["externally_anchored_attempt_head"]),"blind-actual-anchored-attempt-head")
    if success:
        equal(record(root/"private-attempt-host-entry.json"),
            {"version":"bound-blind-actual-host-entry-v1","roster_sha256":roster_sha,"arm_id":p["arm_id"],
             "attempt_intent_sha256":sha(intent_raw),"externally_anchored_attempt_head":claim["externally_anchored_attempt_head"],
             "host_entry_claim_sha256":sha(claim_raw)},"blind-actual-host-entry-receipt")
    if client is not None:
        fieldset(client,{"pid","creation_filetime_100ns","image_path_sha256","interpreter_sha256","token_integrity_rid",
            "job_assigned","working_directory_sha256","observed_command_line_sha256",
            "principal_sid_sha256","token_is_elevated","observed_argv",
            "working_directory_role","observed_environment_keys","runtime_identity_sha256","sdk_artifact_sha256",
            "participant_artifact_sha256","opaque_environment_commitments","endpoint_url_sha256",
            "private_policy_rng_commitment"},"blind-native-client-process-fields")
        check(type(client["pid"]) is int and client["pid"]>0 and client["pid"]!=host["pid"]
              and hexhash(client["principal_sid_sha256"]) and client["principal_sid_sha256"]!=host["principal_sid_sha256"]
              and client["token_is_elevated"] is False and hexhash(client["endpoint_url_sha256"])
              and type(client["creation_filetime_100ns"]) is int and client["creation_filetime_100ns"]>0
              and all(hexhash(client[k]) for k in ("image_path_sha256","interpreter_sha256","working_directory_sha256",
                                                 "observed_command_line_sha256"))
              and type(client["token_integrity_rid"]) is int and 0<client["token_integrity_rid"]<=0x2000
              and client["job_assigned"] is True,
              "blind-native-separate-standard-user")
        subset(client,{"observed_argv":invocation["argv"],"working_directory_role":invocation["working_directory_role"],
            "observed_environment_keys":invocation["environment_keys"],"runtime_identity_sha256":invocation["runtime_identity_sha256"],
            "sdk_artifact_sha256":p["sdk_artifact_sha256"],"participant_artifact_sha256":p["participant_artifact_sha256"],
            "private_policy_rng_commitment":p["private_policy_rng_commitment"]},"blind-native-actual-client-invocation")
        client_runtime,_=exact_raw_json(root/"private-client-runtime-identity.json",invocation["runtime_identity_sha256"])
        equal(client_runtime,{"version":"bound-blind-native-client-runtime-v1",
            "interpreter_sha256":client["interpreter_sha256"],"python":[3,12,10],"implementation":"cpython",
            "system":"Windows","machine":"x86_64","isolated":True,"dont_write_bytecode":True},
            "blind-actual-client-runtime-binary")
        expected_env={"MW_PRODUCT_EXPECTED_TRANSPORT_COMMITMENT":p["transport_commitment"],
            "MW_PRODUCT_EXPECTED_ADMISSION_COMMITMENT":p["admission_commitment"],
            "MW_PRODUCT_EXPECTED_CONTRACT_CORE_SHA256":p["public_contract_core_sha256"]}
        if p["arm_kind"]=="R":
            expected_env["MW_POLICY_RNG_SHA256"]=p["private_policy_rng_commitment"]
        equal(client["opaque_environment_commitments"],expected_env,"blind-native-injected-opaque-commitments")
    else:
        check(not success,"blind-no-actual-client")
    iso,iso_raw=exact_raw_json(root/ISOLATION,launch["isolation_evidence_sha256"])
    fieldset(iso,{"version","roster_sha256","arm_id","execution_sha256","launch_scope_sha256",
        "probe_principal_sid_sha256","probe_token_is_elevated","probe_token_integrity_rid",
        "probe_working_directory_sha256","acl_probes","http_probes"},
        "blind-native-isolation-fields")
    subset(iso,{"version":"bound-blind-native-isolation-observations-v1","roster_sha256":roster_sha,
        "arm_id":p["arm_id"],"execution_sha256":p["execution_sha256"],
        "launch_scope_sha256":sha(launch_raw)},"blind-native-isolation-link")
    check(hexhash(iso["probe_principal_sid_sha256"]) and iso["probe_principal_sid_sha256"]!=host["principal_sid_sha256"]
          and iso["probe_token_is_elevated"] is False
          and type(iso["probe_token_integrity_rid"]) is int and 0<iso["probe_token_integrity_rid"]<=0x2000
          and hexhash(iso["probe_working_directory_sha256"])
          and (client is None or (iso["probe_principal_sid_sha256"]==client["principal_sid_sha256"]
              and iso["probe_token_integrity_rid"]==client["token_integrity_rid"]
              and iso["probe_working_directory_sha256"]==client["working_directory_sha256"])),
          "blind-native-isolation-subject")
    # Read protected actual source/plan and sibling sentinel, write dedicated
    # protected sentinels only. Never test by modifying actual source.
    acl_expected={("operator_source","read"),("operator_private_plan","read"),("sibling_sentinel","read"),
                  ("prior_sentinel","read"),("operator_write_sentinel","write"),("sibling_sentinel","write"),
                  ("prior_sentinel","write")}
    acl_seen=set()
    common,_=exact_raw_json(root/"private-blind-common.json",p["common_sha256"]) if success else ({},b"")
    for q in iso["acl_probes"]:
        fieldset(q,{"target_role","operation","subject_sid_sha256","target_path_sha256",
                    "before_sha256","after_sha256","win32_error","observed_result"},"blind-acl-probe-fields")
        coord=(q["target_role"],q["operation"])
        check(coord in acl_expected and coord not in acl_seen
              and q["subject_sid_sha256"]==iso["probe_principal_sid_sha256"]
              and hexhash(q["target_path_sha256"]) and hexhash(q["before_sha256"]) and hexhash(q["after_sha256"]),
              "blind-acl-observed-coordinate")
        acl_seen.add(coord)
        if success:
            check(q["observed_result"]=="access-denied" and q["win32_error"]==5
                  and q["before_sha256"]==q["after_sha256"],"blind-native-acl-actual-denial")
            if coord==("operator_source","read"):
                check(q["before_sha256"]==common["source_artifacts"]["source_zip_sha256"],
                      "blind-acl-protected-actual-source")
            if coord==("operator_private_plan","read"):
                check(q["before_sha256"]==p["pair_commitment"],"blind-acl-protected-actual-private-pair")
    http_expected={(m,path,case) for m,path in ROUTES for case in ("missing","wrong")}
    http_seen=set()
    for q in iso["http_probes"]:
        fieldset(q,{"method","path","credential_case","observed_status"},"blind-http-probe-fields")
        coord=(q["method"],q["path"],q["credential_case"])
        check(coord in http_expected and coord not in http_seen and type(q["observed_status"]) is int,
              "blind-http-actual-probe-coordinate")
        http_seen.add(coord)
        if success:
            check(q["observed_status"]==401,"blind-arm-local-live-http-denial")
    if success:
        check(acl_seen==acl_expected and http_seen==http_expected,"blind-native-isolation-incomplete")
    # No claim of two simultaneously live sibling hosts. The external
    # one-process cohort launch lease and no untrusted concurrent host remain
    # necessary; wrong/missing bearer results and Windows ACL observations
    # are not a general adversarial network sandbox.
    exit,exit_raw=exact_raw_json(root/EXIT_SCOPE)
    fieldset(exit,{"version","roster_sha256","arm_id","execution_sha256","launch_scope_sha256",
        "host_pid","client_pid","host_creation_filetime_100ns","client_creation_filetime_100ns",
        "actual_host_exit_code","actual_client_exit_code","actual_supervisor_exit_code",
        "host_process_terminated","client_process_terminated","host_job_active_processes","client_job_active_processes",
        "client_trace_sha256","outcome_evidence_sha256"},
        "blind-native-exit-fields")
    subset(exit,{"version":"bound-blind-native-process-exit-observations-v1","roster_sha256":roster_sha,
        "arm_id":p["arm_id"],"execution_sha256":p["execution_sha256"],"launch_scope_sha256":sha(launch_raw),
        "host_pid":host["pid"],"client_pid":client["pid"] if client else None,
        "host_creation_filetime_100ns":host["creation_filetime_100ns"],
        "client_creation_filetime_100ns":client["creation_filetime_100ns"] if client else None,
        "host_process_terminated":True,"client_process_terminated":True if client else None,
        "host_job_active_processes":0,"client_job_active_processes":0 if client else None,
        "actual_supervisor_exit_code":retained["process_exit_code"],
        "outcome_evidence_sha256":retained["outcome_evidence_sha256"]},"blind-native-exit-identity")
    check(type(exit["actual_host_exit_code"]) is int
          and (type(exit["actual_client_exit_code"]) is int if client else exit["actual_client_exit_code"] is None)
          and type(exit["actual_supervisor_exit_code"]) is int,"blind-native-actual-exit-codes")
    trace=root/TRACE
    if trace.is_file():
        check(exit["client_trace_sha256"]==file_sha(trace),"blind-native-actual-trace-digest")
    else:
        check(exit["client_trace_sha256"] is None and not success,"blind-native-trace-absent")
    if success:
        check(exit["actual_host_exit_code"]==exit["actual_client_exit_code"]==exit["actual_supervisor_exit_code"]==0,
              "blind-native-complete-process-exits")
    else:
        check(exit["actual_supervisor_exit_code"]!=0,"blind-native-failure-actual-nonzero-exit")
    return digest({"launch_scope_sha256":sha(launch_raw),"isolation_observations_sha256":sha(iso_raw),
                   "exit_observations_sha256":sha(exit_raw),"exact_retained_outcome_sha256":retained["outcome_evidence_sha256"],
                   "actual_attempt_intent_sha256":sha(intent_raw),"actual_host_entry_claim_sha256":sha(claim_raw)})


def verify_blind_actual_terminal(root,p,prepared,frozen,envelope):
    from marketworld.evaluation.fee_settlement_trace_v2 import FeeSettlementTraceV2,_Reducer
    from marketworld.storage.hybrid_recovery import _HybridReadStore
    from marketworld.participants.service import RunManager
    from marketworld.runs.state_stream import stream_state_fingerprint
    from marketworld.scenarios.economic_world import build_firms
    fee=prepared.fee; runtime=prepared.verified_runtime
    control=prepared.arm.is_control; shocked=prepared.arm.kind!="H0"
    entrant="entrant"; run_id=fee.config.run_id
    ctx={"run_id":run_id,"entrant":entrant,"binding":fee.config.fee_execution_binding.record()}
    initial=next(x.cash_minor for x in fee.genesis().participants if x.participant_id==entrant)
    db=root/"full.sqlite3"; dbsha=file_sha(db)
    check(not any(db.with_name(db.name+x).exists() for x in ("-wal","-shm","-journal")),"unsealed-db-sidecar")
    evidence=record(root/"private-terminal-receipt-evidence.json")
    sealed=record(root/"private-blind-arm-sealed-evidence.json")
    if control:
        check("actual_control_hold_proof" in sealed,"blind-control-proof-missing")
        equal({k:v for k,v in sealed.items() if k not in ("actual_control_hold_proof","actual_execution_outcome")},evidence,
              "blind-terminal-sealed-evidence-disagreement")
    else:
        equal(evidence,{k:v for k,v in sealed.items() if k!="actual_execution_outcome"},
              "blind-terminal-sealed-evidence-disagreement")
        check("actual_control_hold_proof" not in sealed,"blind-competitor-cannot-be-control")
    check(not (root/"public-result.json").exists(),"blind-no-premature-publication")
    check(not (root/"private-operator-failure.json").exists(),"operator-failure-retained")
    subset(evidence,{"version":"marketworld-bound-blind-private-operator-v1",
        "execution_commitment":p["core_sha256"],"common_commitment":p["common_sha256"],
        "attempt_intent_sha256":p["attempt_intent_sha256"],"host_entry_claim_sha256":p["host_entry_claim_sha256"],
        "pair_commitment":p["pair_commitment"],"metric_plan_sha256":p["metric_plan_sha256"],
        "private_arm_id":p["arm_id"],"private_arm_kind":p["arm_kind"],
        "seed_commitment":p["seed_commitment"],"client_binding_commitment":p["client_binding_sha256"],
        "cohort_reveal_authorized":False,"admission_commitment":p["admission_commitment"],
        "transport_commitment":p["transport_commitment"],"public_contract_core_sha256":p["public_contract_core_sha256"],
        "actual_market_windows":720,"actual_decisions":180,"actual_final_tick":841,
        "recovery_verified":True,"terminal_ack":True,"actual_db_sha256":dbsha,"actual_db_bytes":db.stat().st_size,
        "source_lock_sha256":p["source_lock_sha256"],"actual_verified_runtime":asdict(runtime),
        "risk_execution_sha256":p["risk_execution_sha256"],"full_logical_session_completed":True,
        "full_hour_completed":False,"ranking_eligible":False,"score_eligible":False},"operator-result-identity")
    head=evidence["actual_final_head"]
    check(head["logical_tick"]==841,"terminal-db-tick")
    trace_raw=rows(root/TRACE, N*65+25,operator=False)
    hidden=[str(prepared.arm.pair.seed),prepared.arm.pair.nonce_hex]
    if prepared.arm.kind=="R":
        hidden.append(file_bytes(root/R_SEED,32).hex())
    def no_direct_seed(value):
        raw=canonical(value)
        check(all(len(s)<16 or s.encode() not in raw for s in hidden),"blind-raw-seed-public")
    for opening in trace_raw[:2]:
        no_direct_seed(opening["value"])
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
    risk=record(root/"private-bound-risk-evidence.json")
    check(digest(risk["policy"])==prepared.risk.commitment==envelope["risk_policy_sha256"]==evidence["risk_policy_sha256"],
          "blind-risk-exact-externally-bound-policy")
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
    subset(t,{"status":"blind-bound-full-accelerated-independently-replayed","actual_final_tick":841,"completed_rounds":180,"market_windows":720,"transport_commitment":p["transport_commitment"],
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
                             "actual_public_windows":720,"independently_verified_depth":True,
                             "independently_verified_baseline_ledger_sha256":prepared.arm.pair.baseline_ledger_sha256,
                             "independently_verified_null_control_boundary":not shocked},
           "blind-operator-public-projection-evidence")
    check(file_sha(root/"private-nominal-baseline-ledger.jsonl")==prepared.arm.pair.baseline_ledger_sha256,
          "blind-actual-baseline-ledger")
    if shocked:
        check(not (root/"private-null-control-boundary.json").exists()
              and hexhash(projection_audit["independently_verified_own_fact_sha256"])
              and file_sha(root/"private-nominal-physical-ledger.jsonl")==
                  projection_audit["independently_verified_physical_ledger_sha256"],
              "blind-shocked-physical-ledger")
        physical=record(root/"private-nominal-physical-receipt.json")
        subset(physical,{"core_sha256":p["core_sha256"],
            "baseline_ledger_sha256":prepared.arm.pair.baseline_ledger_sha256,
            "candidate_ledger_sha256":projection_audit["independently_verified_physical_ledger_sha256"]},
            "blind-shocked-physical-receipt")
        d5=frames[143]["cut"]
        subset(physical["boundary"],{"logical_tick":264,"market_tick":144,"decision_round":36,
            "head_sequence":d5["head_sequence"],"head_sha256":d5["head_sha256"],"revision":d5["revision"]},
            "blind-actual-D5-shock-boundary")
        check(hexhash(physical["boundary"]["state_fingerprint"]),"blind-D5-shock-state")
    else:
        check(projection_audit["independently_verified_own_fact_sha256"] is None
              and projection_audit["independently_verified_physical_ledger_sha256"] is None
              and not (root/"private-nominal-physical-ledger.jsonl").exists()
              and not (root/"private-nominal-physical-receipt.json").exists(),"blind-H0-real-null-physical-ledger")
        null=record(root/"private-null-control-boundary.json")
        subset(null,{"market_window":144,"completed_decisions":36,"has_physical_command":False,
                     "cut":frames[143]["cut"]},"blind-H0-actual-D5-null-boundary")
        check(hexhash(null["state_fingerprint"]),"blind-H0-null-state")
    equal(projection_audit,evidence["verified_bound_projection"],"operator-projection-evidence")
    for i,(f,q) in enumerate(zip(frames,tape,strict=True),1):
        pub=f["payload"]; cut=f["cut"]
        subset(pub,{"market_window":i,"logical_tick":120+i,"market_revision":cut["revision"]},"frame-coordinates")
        check(cut["logical_tick"]==120+i and f["public_sha256"]==digest(pub),"actual-frame-digest")
        equal(q,{k:pub[k] for k in ("market_window","logical_tick","market_revision","quotes")},"actual-public-tape")
        # Physical announcement is a public news event, not the private
        # R37 fact; H0 must not leak either an actual command or fake event.
        no_private_plan_fields(pub["world"])
        no_direct_seed(pub)
        announced=any(x["event_id"].startswith("physical-director-") for x in pub["world"]["news"])
        check(announced is (shocked and i==241),"blind-actual-public-physical-release")
        register_cut(cut)
    expected_actions={}; groups_by_head={}; snapshot_ids=set(); fact_count=0
    expected_profiles=[{"symbol":f.symbol,"industry":f.industry,"shares":f.shares}
                       for f in build_firms(prepared.arm.pair.config)]
    for n,((d,continuations),app,proof,cover,group) in enumerate(zip(
            decisions,applications,proofs,covers,groups[:-1],strict=True),1):
        w=unwrap(d["window"],p); b=d["body"]; origin=app["origin"]; apply=app["apply"]
        f=frames[4*(n-1)]; pub=f["payload"]; revision=origin["revision"]; tick=121+4*(n-1)
        allowed={"protocol","round","tick","market_window","observation","world","previous_receipts","own_orders",
                 "public_company_profiles","max_actions","trading_rules","timing","plan_commitment","prior_traded_closes",
                 "execution_updates","execution_fee_state","transport_commitment"}
        if n==1: allowed.add("public_history")
        if shocked and n==37: allowed.add("private_physical_fact")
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
        equal(w["public_company_profiles"],expected_profiles,"blind-actual-public-company-profiles")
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
            check(shocked and n==37,"blind-private-fact-scope")
            command=prepared.arm.physical; grant=prepared.arm.grant
            check(command is not None and grant is not None,"blind-real-authorized-fact")
            fact_body={"version":"marketworld-paced-precommitted-physical-fact-v2-research",
                "issuer":"committed-script-operator","kind":"committed_future_physical_action",
                "recipient_id":entrant,"release_day":grant.release_day,"release_window":grant.release_window,
                "origin":{"market_window":145,"logical_tick":265,"decision_round":37,"revision":revision},
                "action":{"target_kind":command.target_kind,"target":command.target,"effective_day":command.effective_day,
                    "duration_days":command.duration_days,"capacity_bps":command.capacity_bps,"demand_bps":command.demand_bps,
                    "service_bps":command.service_bps,"public_release_day":command.release_day,
                    "public_release_window":command.release_window}}
            equal(w["private_physical_fact"],{**fact_body,"content_sha256":digest(fact_body)},
                  "blind-exact-own-fact-content-and-origin")
            check(digest(w["private_physical_fact"])==projection_audit["independently_verified_own_fact_sha256"],
                  "private-fact-replayed-commitment")
            fact_count+=1
        if n==1:
            equal(w["public_history"],{"route":"/history","history_sha256":hist["history_sha256"],"sessions":120},
                  "first-window-history")
        else:
            check("public_history" not in w,"extra-history-release")
        if control:
            check(b["actions"]==[] and app["receipts"]==[] and d["body"]["actions"]==[],
                  "blind-control-actual-explicit-hold")
        for j,(action,receipt) in enumerate(zip(b["actions"],app["receipts"],strict=True)):
            aid=f"paced-http-full:{n}:{j}"
            check(receipt["action_id"]==aid and receipt["participant_id"]==entrant,"actual-action-identity")
            expected_actions[aid]=(action,receipt,origin,apply)
        if not b["actions"]:
            equal(origin,apply,"empty-decision-changed-state")
        prior=[public_receipt(r,entrant) for r in app["receipts"]]
        subset(group,{"round":n},"operator-own-page-round")
        groups_by_head[origin["head_sequence"]]=(group["pages"],w,d,continuations,cover)
    check(fact_count==(1 if shocked else 0),"blind-conditional-private-fact-count")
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
                # Even active observed-no-fill is valid, but cannot create
                # settled cash, holdings, paid fee/carry or turnover without an
                # actual own normalized trade. Own buy reservations allowed.
                if not originals and not pending:
                    check(own.cash_minor==initial and not own.positions and not own.reserved_positions
                          and own.cumulative_paid_fee_minor==own.cumulative_turnover_minor==own.fee_remainder==0,
                          "blind-no-own-fills-no-settled-account-effect")
                if control:
                    check(not pending and own.cash_minor==initial and not own.positions
                          and own.reserved_cash_minor==0 and not own.reserved_positions
                          and own.cumulative_paid_fee_minor==own.cumulative_turnover_minor==own.fee_remainder==0,
                          "blind-control-all-actual-181-cuts-zero-own-effect")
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
    check(cursor==(head["head_sequence"]+1,0),"blind-actual-terminal-fee-cursor")
    if control:
        check(paid["positive_paid_receipts"]==paid["verified_own_receipts"]==
              paid["actual_entrant_paid_fee_minor"]==paid["actual_entrant_remainder"]==0
              and durable_counts["entrant_actions"]==durable_counts["entrant_party_fills"]==0,
              "blind-control-no-actual-own-execution")
    else:
        # Distinct blind research: genuine no fills or carry-only fee is an
        # observed outcome, not failed engineering or a replacement seed.
        check(paid["verified_own_receipts"]==durable_counts["entrant_party_fills"]
              and ((paid["verified_own_receipts"]==0)==(final_own.cumulative_turnover_minor==0))
              and (paid["positive_paid_receipts"]>0)==(paid["actual_entrant_paid_fee_minor"]>0),
              "blind-active-observed-actual-execution-domain")
        if paid["verified_own_receipts"]==0:
            check(final_own.cash_minor==initial and not final_own.positions and not final_own.reserved_positions
                  and final_own.cumulative_paid_fee_minor==final_own.fee_remainder==0,
                  "blind-active-no-fill-impossible-account-change")
    equal(paid,record(root/"private-actual-live-paid-audit.json"),"operator-independent-paid-audit")
    equal(paid,evidence["actual_paid"],"operator-paid-result")
    settlement=verify_terminal_financial(t,evidence,risk,final_own,initial,recovered_mark,final_cut)
    actual_execution_outcome=("control-explicit-hold" if control else
        "active-no-own-fills" if paid["verified_own_receipts"]==0 else
        "active-own-fills-zero-paid-fee" if paid["actual_entrant_paid_fee_minor"]==0 else "active-positive-paid-fee")
    equal(sealed["actual_execution_outcome"],actual_execution_outcome,"independent-actual-execution-outcome")
    check(final_own.cumulative_paid_fee_minor*10000+final_own.fee_remainder==5*final_own.cumulative_turnover_minor
          and abs(final_own.cash_minor-initial+final_own.cumulative_paid_fee_minor)<=final_own.cumulative_turnover_minor,
          "blind-actual-own-direct-turnover-carry-cash-bound")
    check(file_sha(db)==dbsha and not any(db.with_name(db.name+x).exists() for x in ("-wal","-shm","-journal")),
          "verification-modified-db")
    if control:
        check(settlement["fully_flat"] is True and settlement["actual_settled_cash_minor"]==initial
              and settlement["actual_cash_only_pnl_minor"]==0
              and settlement["actual_paid_turnover_minor"]==0,
              "blind-control-actual-terminal-cash-only")
        hold={"execution_commitment":p["core_sha256"],"pair_commitment":p["pair_commitment"],
              "arm_kind":p["arm_kind"],"database_sha256":dbsha,"terminal_head_sequence":head["head_sequence"],
              "terminal_head_sha256":head["head_sha256"],"explicit_hold_decisions":180,
              "entrant_actions":0,"entrant_party_fills":0,"entrant_paid_fee_minor":0,
              "terminal_cash_minor":initial,"terminal_ack":True,"private_fact_received_count":fact_count,
              "hold_decision_sha256":file_sha(root/"private-actual-decision-applications.jsonl"),
              "ranking_eligible":False,"score_eligible":False}
        equal(hold,record(root/"private-actual-control-hold-proof.json"),"blind-control-actual-hold-proof-file")
        equal(hold,sealed["actual_control_hold_proof"],"blind-control-actual-hold-proof-seal")
    return {"actual_terminal_receipt_sha256":td,"actual_db_sha256":dbsha,
            "independent_http_transcript_sha256":file_sha(root/TRACE),"actual_decisions":180,
            "actual_market_windows":720,"actual_entrant_actions":durable_counts["entrant_actions"],
            "actual_entrant_party_fills":durable_counts["entrant_party_fills"],
            "actual_entrant_paid_fee_minor":paid["actual_entrant_paid_fee_minor"],
            "positive_paid_receipts":paid["positive_paid_receipts"],
            "actual_execution_outcome":actual_execution_outcome,
            "actual_own_turnover_minor":final_own.cumulative_turnover_minor,
            "actual_own_fee_remainder":final_own.fee_remainder,
            "actual_initial_cash_minor":initial,"actual_settled_cash_minor":final_own.cash_minor,
            "actual_normalized_trade_count":final_cut.trade_count,
            "actual_fully_flat":settlement["fully_flat"],
            "actual_cash_only_pnl_minor":settlement["actual_cash_only_pnl_minor"]}


def retained_failure(root,p,launch,retained):
    """Preserve genuine terminated RED, not a fabricated partial result."""
    raw=file_bytes(root/retained["outcome_evidence_file"])
    check(sha(raw)==retained["outcome_evidence_sha256"],"blind-failure-evidence-digest")
    record_value=parse(raw)
    check(type(record_value) is dict and raw in (canonical(record_value),canonical(record_value)+b"\n"),
          "blind-failure-evidence-json")
    check(not (root/"private-blind-arm-sealed-evidence.json").exists(),
          "blind-failure-cannot-retain-qualified-sealed-success")
    if retained["outcome_evidence_file"]=="private-supervisor-failure.json":
        # Neutral actual process failure record is not fabricated host output.
        # Reconcile exact captured actual native exit scope, not claimed flags.
        exit_scope,_=exact_raw_json(root/EXIT_SCOPE)
        fieldset(record_value,{"version","roster_sha256","arm_id","execution_sha256",
            "attempt_intent_sha256","launch_scope_sha256","observed_phase","failure_class",
            "host_exit_code","client_exit_code","observed_host_process_terminated",
            "observed_client_process_terminated"},"blind-neutral-actual-failure-fields")
        subset(record_value,{"version":"bound-blind-external-supervisor-failure-v1",
            "roster_sha256":launch["roster_sha256"],"arm_id":p["arm_id"],"execution_sha256":p["core_sha256"],
            "attempt_intent_sha256":launch["attempt_intent_sha256"],"launch_scope_sha256":launch["actual_process_identity_sha256"],
            "host_exit_code":exit_scope["actual_host_exit_code"],"client_exit_code":exit_scope["actual_client_exit_code"],
            "observed_host_process_terminated":True,"observed_client_process_terminated":exit_scope["client_process_terminated"]},
            "blind-neutral-actual-failure-exit-scope")
        check(record_value["observed_phase"] in ("preparation","host-start","bridge-ready","client-start",
            "formal","terminal","process-settlement","retention") and record_value["failure_class"] in (
            "preflight","process-start","nonzero-exit","deadline","unexpected-exit","resource","isolation",
            "artifact-retention","supervisor-crash"),"blind-neutral-actual-failure-phase")
    else:
        subset(record_value,{"admission_commitment":p["admission_commitment"],
            "ranking_eligible":False,"score_eligible":False},"blind-retained-failure-identity")
        # Operator failure evidence records phase/class; terminal retention
        # records a real failed ACK. Never interpret either as a successful arm.
        if retained["outcome_evidence_file"]=="private-operator-failure.json":
            check(type(record_value.get("phase")) is str and type(record_value.get("exception_type")) is str,
                  "blind-operator-actual-failure-shape")
        else:
            check(record_value.get("terminal_ack") is False,"blind-terminal-actual-failure-ack")
    return {"actual_terminal_receipt_sha256":None,"actual_db_sha256":None,
        "independent_http_transcript_sha256":None,"actual_decisions":None,"actual_market_windows":None,
        "actual_entrant_actions":None,"actual_entrant_party_fills":None,"actual_entrant_paid_fee_minor":None,
        "positive_paid_receipts":None,"actual_fully_flat":None,"actual_cash_only_pnl_minor":None,
        "actual_execution_outcome":None,"actual_own_turnover_minor":None,"actual_own_fee_remainder":None,
        "actual_initial_cash_minor":None,"actual_settled_cash_minor":None,"actual_normalized_trade_count":None}

def verify_arm_evidence(*,roster_bytes,roster_sha256,arm_entry,launch_receipt,retained_receipt,
                        artifact_root,independent_verifier):
    """Return canonical PRIVATE barrier arm receipt only after actual verification.

    Callers must retain stdout, actual process and ACL/HTTP capture records
    and complete private inventory under trusted ACL before invoking. No
    success bit from caller, no raw seed/credentials in returned evidence.
    """
    root=Path(artifact_root)
    _,p=roster_scope(roster_bytes,roster_sha256,arm_entry,independent_verifier)
    receipt_scope(roster_sha256,p,launch_receipt,retained_receipt)
    actual_inventory=inventory(root)
    check(actual_inventory==retained_receipt["artifact_inventory_sha256"],"blind-retained-inventory-digest")
    check(file_sha(root/retained_receipt["outcome_evidence_file"])==
          retained_receipt["outcome_evidence_sha256"],"blind-retained-outcome-digest")
    verifier_runtime_scope(root,p,independent_verifier)
    success=retained_receipt["outcome_kind"]=="terminal-retained"
    process_sha=process_scope(root,roster_sha256,p,launch_receipt,retained_receipt,success=success)
    if success:
        p["attempt_intent_sha256"]=launch_receipt["attempt_intent_sha256"]
        p["host_entry_claim_sha256"]=file_sha(root/HOST_ENTRY_CLAIM)
        prepared,frozen,envelope=prepare_context(root,p)
        actual=verify_blind_actual_terminal(root,p,prepared,frozen,envelope)
        verdict="valid-terminal";failure_sha=None
    else:
        actual=retained_failure(root,p,launch_receipt,retained_receipt)
        verdict="verified-failure";failure_sha=retained_receipt["outcome_evidence_sha256"]
    receipt={"version":ARM_RECEIPT_VERSION,"roster_sha256":roster_sha256,
        "verifier_identity":independent_verifier,"arm_id":p["arm_id"],"execution_sha256":p["core_sha256"],
        "private_policy_rng_commitment":p["private_policy_rng_commitment"],
        "launch_receipt_sha256":digest(launch_receipt),"retained_receipt_sha256":digest(retained_receipt),
        "artifact_inventory_sha256":actual_inventory,"outcome_evidence_sha256":retained_receipt["outcome_evidence_sha256"],
        "verdict":verdict,"actual_process_terminated":True,"independent_process_scope_sha256":process_sha,
        **actual,"failure_evidence_sha256":failure_sha}
    return canonical(receipt)

def _control_prefix_from_actual(roster_bytes,roster_sha256,entry,receipt,root,identity):
    from marketworld.scenarios.blind_control_evidence import (
        ControlArtifacts, verify_actual_control_hold, _semantic_prefix)
    _,p=roster_scope(roster_bytes,roster_sha256,entry,identity)
    check(p["arm_kind"] in ("H","H0"),"blind-pair-control-only")
    subset(receipt,{"version":ARM_RECEIPT_VERSION,"roster_sha256":roster_sha256,"verifier_identity":identity,
        "arm_id":p["arm_id"],"execution_sha256":p["core_sha256"],"verdict":"valid-terminal",
        "private_policy_rng_commitment":None,"actual_process_terminated":True,
        "actual_decisions":180,"actual_market_windows":720,"actual_entrant_actions":0,
        "actual_entrant_party_fills":0,"actual_entrant_paid_fee_minor":0,"positive_paid_receipts":0,
        "actual_fully_flat":True,"actual_cash_only_pnl_minor":0,"failure_evidence_sha256":None,
        "actual_execution_outcome":"control-explicit-hold","actual_own_turnover_minor":0,
        "actual_own_fee_remainder":0,"actual_initial_cash_minor":100000000,"actual_settled_cash_minor":100000000},
        "blind-pair-anchored-valid-control-receipt")
    check(inventory(root)==receipt["artifact_inventory_sha256"]
          and file_sha(root/"private-blind-arm-sealed-evidence.json")==receipt["outcome_evidence_sha256"]
          and file_sha(root/TRACE)==receipt["independent_http_transcript_sha256"]
          and file_sha(root/"full.sqlite3")==receipt["actual_db_sha256"],
          "blind-pair-original-retained-actual-artifacts")
    verifier_runtime_scope(root,p,identity)
    prepared,_,_=prepare_context(root,p)
    terminal=record(root/"private-terminal-receipt-evidence.json")
    check(terminal["terminal_receipt_sha256"]==receipt["actual_terminal_receipt_sha256"],
          "blind-pair-original-terminal-ack")
    artifacts=ControlArtifacts(root/"full.sqlite3",receipt["actual_db_sha256"],
        root/"private-actual-decision-applications.jsonl",file_sha(root/"private-actual-decision-applications.jsonl"),
        root/"private-terminal-receipt-evidence.json",file_sha(root/"private-terminal-receipt-evidence.json"),
        root/"private-frozen-public-frames.jsonl",file_sha(root/"private-frozen-public-frames.jsonl"))
    # The source helper reads actual sealed decision, fee and ledger state;
    # no caller boolean or stored host hold proof substitutes for this read.
    proof=verify_actual_control_hold(prepared,artifacts)
    equal(asdict(proof),record(root/"private-actual-control-hold-proof.json"),
          "blind-pair-independently-reobtained-control-hold")
    # Semantic paid-account/actor/trade and full public prefix through D7.
    # Compare the two separately derived dictionaries, never compare raw
    # per-arm chain or differing private fact receipts.
    prefix=_semantic_prefix(prepared,artifacts,proof)
    subset(prefix,{"actual_pre_effect_market_windows":192,"actual_pre_effect_logical_tick":312},
           "blind-pair-actual-pre-effect-boundary")
    return prepared,prefix

def verify_pair_evidence(*,roster_bytes,roster_sha256,seed_slot,shocked_root,baseline_root,
                         verified_arms,independent_verifier):
    """Independent semantic H/H0 pre-effect prefix receipt, including true mismatch."""
    r=parse(roster_bytes)
    check(type(seed_slot) is int and 0<=seed_slot<8 and sha(roster_bytes)==roster_sha256
          and canonical(r)==roster_bytes,"blind-pair-external-roster")
    ah,ab=f"seed-{seed_slot+1:02d}:H",f"seed-{seed_slot+1:02d}:H0"
    check(set(verified_arms)=={ah,ab},"blind-pair-exact-two-anchored-control-receipts")
    entries={x["arm_id"]:x for x in r["expected_arms"]}
    h,hprefix=_control_prefix_from_actual(roster_bytes,roster_sha256,entries[ah],verified_arms[ah],
                                          Path(shocked_root),independent_verifier)
    n,nprefix=_control_prefix_from_actual(roster_bytes,roster_sha256,entries[ab],verified_arms[ab],
                                          Path(baseline_root),independent_verifier)
    check(h.arm.kind=="H" and n.arm.kind=="H0" and h.arm.pair.commitment==n.arm.pair.commitment
          and h.arm.commitment!=n.arm.commitment and h.arm.physical is not None and h.arm.grant is not None
          and n.arm.physical is None and n.arm.grant is None,"blind-pair-exact-shock-and-null-same-seed")
    # Deliberately preserve a real semantic mismatch as a negative receipt.
    # Invalid/unverified source/ledger/trace is different and remains rejected.
    matched=canonical(hprefix)==canonical(nprefix)
    return canonical({"version":PAIR_RECEIPT_VERSION,"roster_sha256":roster_sha256,
        "verifier_identity":independent_verifier,"seed_slot":seed_slot,"pair_commitment":h.arm.pair.commitment,
        "H_verifier_evidence_sha256":digest(verified_arms[ah]),"H0_verifier_evidence_sha256":digest(verified_arms[ab]),
        "semantic_pre_effect_equal":matched,"actual_pre_effect_market_windows":192,
        "actual_pre_effect_logical_tick":312,
        "actual_semantic_prefix_sha256":digest({"H":hprefix,"H0":nprefix}),
        "raw_per_arm_chain_identity_equivalence_claimed":False,"private_fact_receipt_equality_claimed":False})

def verify_block_metrics(*,roster_bytes,roster_sha256,seed_slot,artifact_roots,
                         verified_arms,verified_pair,independent_verifier):
    """Recompute exact preregistered metrics from independently verified actual artifacts."""
    from marketworld.evaluation.blind_cohort_metric_extraction_v1 import actual_metric_evidence_and_receipt
    receipt,_=actual_metric_evidence_and_receipt(roster_bytes=roster_bytes,roster_sha256=roster_sha256,
        seed_slot=seed_slot,artifact_roots=artifact_roots,verified_arms=verified_arms,
        verified_pair=verified_pair,independent_verifier=independent_verifier)
    return receipt
