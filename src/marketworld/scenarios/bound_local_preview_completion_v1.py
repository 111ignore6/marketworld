"""Opt-in local-preview terminal outcome; no market or default profile changes.

This pure helper does NOT verify a DB. Call only after independent actual
sealed trace/page/risk replay and use that replay's own receipts and account.
Classification is a stricter cross-check, not a replacement for that replay.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, is_dataclass
from hashlib import sha256
import json
import re
from typing import Any, Iterable, Mapping, Sequence

PROFILE = "trusted-owner-bound-preview-completion-v1"
CONTRACT = "marketworld-bound-local-preview-http-v1"
OUTCOME_VERSION = "marketworld-bound-local-preview-actual-outcome-v1"
RESULT_VERSION = "marketworld-bound-local-preview-result-v1"
CORE_VERSION = "marketworld-bound-local-preview-public-contract-core-v1"
ADMISSION_VERSION = "marketworld-bound-local-preview-admission-envelope-v1"
POLICY = {
    "version": PROFILE,
    "qualification_only": False,
    "trusted_owner_local": True,
    "ranking_eligible": False,
    "score_eligible": False,
    "requires_complete_independent_replay": True,
    "requires_actual_terminal_ack": True,
    "positive_paid_receipt_required": False,
    "outcomes": ["no-own-fills", "own-fills-zero-paid-fee", "own-fills-positive-fee"],
    "scope": "known-engineering-local-preview-not-hostile-sandbox-or-official-benchmark",
}
FIELDS = {
    "sequence", "trade_index", "trade_id", "instrument_id", "order_id",
    "side", "price_ticks", "quantity", "executed_at", "notional_minor",
    "paid_fee_minor", "remainder_before", "remainder_after", "passive",
}
OUTER = {"admission_receipt_version", "admission_commitment", "public_contract_core_sha256",
         "admission_payload_sha256", "admission_receipt_sha256"}
FEE_STATE_FIELDS={"version","plan_commitment","transport_commitment","fee_execution_binding","fee_policy","fee_bps","fee_denominator","reserve_rule","settlement_provenance","current_tick","market_revision","committed_head","committed_head_sha256","request_cursor","next_cursor","own_cash_minor","reserved_cash_minor","available_cash_minor","own_fee_remainder","own_cumulative_paid_fee_minor","source_cut_identity_sha256","source_cut_sha256","pages_sha256","fee_state_sha256"}
ORDER_FIELDS = {"order_id","instrument_id","side","limit_price_ticks","remaining_quantity","reserved_cash_minor","current_tick","market_revision"}
DEN = 10_000
FEE_BPS = 5
INITIAL = 100_000_000
TICK = 841


class CompletionRejected(ValueError):
    """Safe constant-labelled completion rejection."""


def need(ok: object, label: str) -> None:
    if not ok:
        raise CompletionRejected(label)


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("utf-8")


def digest(value: object) -> str:
    return sha256(canonical(value)).hexdigest()


def raw_sha(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def hash_ok(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def integer(value: object, lo: int = 0) -> bool:
    return type(value) is int and value >= lo


def entrant_order_id(value: object, *, durable: bool) -> bool:
    if type(value) is not str:
        return False
    if durable:
        if not value.startswith("entrant:"):
            return False
        value=value.removeprefix("entrant:")
    return bool(1<=len(value)<=96 and re.fullmatch(r"\S+",value))


def instrument_id(value: object) -> bool:
    return type(value) is str and 1<=len(value)<=128


def fee_binding_ok(value: object) -> bool:
    return (type(value) is dict and set(value)=={"schema_version","manifest_sha256","edition_sha256"}
            and type(value["schema_version"]) is int and value["schema_version"]==2
            and hash_ok(value["manifest_sha256"]) and hash_ok(value["edition_sha256"]))


def strict_record(raw: bytes, expected: str) -> dict[str, Any]:
    need(type(raw) is bytes and hash_ok(expected) and raw_sha(raw) == expected,
         "externally committed local record digest differs")
    try:
        obj = json.loads(raw)
        need(type(obj) is dict and canonical(obj) == raw, "local record not canonical")
        return obj
    except (UnicodeError, ValueError, TypeError) as exc:
        if isinstance(exc, CompletionRejected):
            raise
        raise CompletionRejected("invalid local record") from None


def receipt_records(receipts: Iterable[object]) -> list[dict[str, Any]]:
    rows = []
    for item in receipts:
        row = asdict(item) if is_dataclass(item) and not isinstance(item, type) else item
        need(type(row) is dict and set(row) == FIELDS, "actual own receipt schema differs")
        rows.append(dict(row))
    return rows


def derive_execution_outcome(*, receipts: Iterable[object], paid_audit: Mapping[str, Any],
                             account: Mapping[str, Any], own_orders: Sequence[object],
                             terminal_fee_state: Mapping[str, Any],
                             expected_plan_commitment: str, expected_transport_commitment: str,
                             expected_fee_execution_binding: dict[str,Any]) -> dict[str, Any]:
    """Cross-check independently reconstructed actual receipt stream.

    Cash-only genesis and fixed 5bps, 1-share lot, no deposits/shorting in exact
    bound profile. Background paid fees cannot substitute for entrant fees.
    Nonflat no-fill orders are allowed if actual reserves and orders match.
    """
    rows = receipt_records(receipts)
    need(type(paid_audit) is dict and type(account) is dict and type(terminal_fee_state) is dict,
         "independent terminal records required")
    need(integer(paid_audit.get("verified_cut_count")) and paid_audit["verified_cut_count"] == 181
         and integer(paid_audit.get("verified_own_receipts")) and paid_audit["verified_own_receipts"] == len(rows)
         and paid_audit.get("own_receipts_sha256") == digest(rows)
         and hash_ok(paid_audit.get("independent_terminal_fee_state_sha256")),
         "independent own receipt coverage differs")
    need(set(terminal_fee_state)==FEE_STATE_FIELDS
         and hash_ok(expected_plan_commitment) and hash_ok(expected_transport_commitment)
         and fee_binding_ok(expected_fee_execution_binding)
         and terminal_fee_state.get("plan_commitment")==expected_plan_commitment
         and terminal_fee_state.get("transport_commitment")==expected_transport_commitment
         and terminal_fee_state.get("fee_execution_binding")==expected_fee_execution_binding
         and terminal_fee_state.get("version") == "own-actual-bound-fee-cut-v2"
         and all(integer(terminal_fee_state.get(k)) and terminal_fee_state[k]==v for k,v in {"current_tick":TICK,"fee_bps":FEE_BPS,"fee_denominator":DEN}.items())
         and terminal_fee_state.get("fee_policy") == "account-carry-fee-v1"
         and terminal_fee_state.get("reserve_rule") == "unit-share-ceil-v1"
         and terminal_fee_state.get("settlement_provenance") == "authoritative-committed-journal-projection-v2",
         "terminal actual fee policy or tick differs")
    head = terminal_fee_state.get("committed_head")
    revision=terminal_fee_state.get("market_revision")
    request=terminal_fee_state.get("request_cursor")
    cuts=terminal_fee_state.get("source_cut_sha256")
    need(integer(revision) and integer(head,1) and hash_ok(terminal_fee_state.get("committed_head_sha256"))
         and type(request) is list and len(request)==2 and integer(request[0],1) and integer(request[1])
         and request<[head+1,0] and terminal_fee_state.get("next_cursor") == [head+1,0]
         and hash_ok(terminal_fee_state.get("source_cut_identity_sha256")) and hash_ok(terminal_fee_state.get("pages_sha256"))
         and type(cuts) is list and 1<=len(cuts)<=64 and all(hash_ok(v) for v in cuts)
         and terminal_fee_state.get("fee_state_sha256") == digest(
             {k:v for k,v in terminal_fee_state.items() if k!="fee_state_sha256"}),
         "terminal actual fee cutoff differs")
    previous = (0,0)
    previous_tick=120
    ids: set[str] = set()
    holdings: dict[str,int] = defaultdict(int)
    cash, carry, paid, turnover, positives, passive = INITIAL,0,0,0,0,0
    for row in rows:
        seq, ix = row["sequence"], row["trade_index"]
        need(integer(seq,1) and integer(ix) and previous < (seq,ix) and seq <= head,
             "actual own receipt order/cutoff differs")
        previous = (seq,ix)
        tid,symbol,oid = row["trade_id"],row["instrument_id"],row["order_id"]
        need(type(tid) is str and bool(tid) and instrument_id(symbol) and entrant_order_id(oid,durable=True) and tid not in ids,
             "duplicate or malformed actual trade identity")
        ids.add(tid)
        price,qty,notional = row["price_ticks"],row["quantity"],row["notional_minor"]
        need(integer(price,1) and integer(qty,1) and integer(notional,1) and notional==price*qty
             and price<=2**31-1 and qty<=2**31-1
             and integer(row["executed_at"],121) and previous_tick<=row["executed_at"]<=840
             and type(row["passive"]) is bool and row["side"] in ("buy","sell"),
             "invalid actual own receipt notional or side")
        previous_tick=row["executed_at"]
        fee,next_carry = divmod(carry+notional*FEE_BPS,DEN)
        need(all(integer(row[k]) for k in ("paid_fee_minor","remainder_before","remainder_after"))
             and row["paid_fee_minor"]==fee and row["remainder_before"]==carry
             and row["remainder_after"]==next_carry, "actual own fee/carry continuity differs")
        if row["side"]=="buy":
            cash -= notional+fee
            holdings[symbol] += qty
        else:
            cash += notional-fee
            holdings[symbol] -= qty
        need(cash>=0 and holdings[symbol]>=0, "actual receipt cash or inventory below zero")
        carry=next_carry;paid+=fee;turnover+=notional
        positives+=int(fee>0);passive+=int(row["passive"])
    need(all(integer(paid_audit.get(k)) and paid_audit[k]==v for k,v in {
        "positive_paid_receipts":positives,"passive_own_receipts":passive,
        "active_own_receipts":len(rows)-passive,"actual_entrant_paid_fee_minor":paid,
        "actual_entrant_remainder":carry}.items()), "independent own aggregate differs")
    need(integer(paid_audit.get("actual_system_fee_minor")) and paid_audit["actual_system_fee_minor"]>=paid,
         "independent system fee below own actual fee")
    need(all(integer(terminal_fee_state.get(k)) and terminal_fee_state[k]==v for k,v in {
        "own_cash_minor":cash,"own_cumulative_paid_fee_minor":paid,"own_fee_remainder":carry}.items()),
        "actual terminal fee state differs from receipt replay")
    need(integer(account.get("cash_minor")) and account["cash_minor"]==cash
         and all(integer(account.get(k)) for k in ("reserved_cash_minor","available_cash_minor"))
         and account["reserved_cash_minor"]+account["available_cash_minor"]==cash
         and terminal_fee_state.get("reserved_cash_minor")==account["reserved_cash_minor"]
         and terminal_fee_state.get("available_cash_minor")==account["available_cash_minor"],
         "actual cash/reservations differ from receipt replay")
    positions = account.get("positions")
    need(type(positions) is list and type(own_orders) is list, "own holdings/order records missing")
    actual: dict[str,int] = {}
    reserved_by_symbol: dict[str,int]={}
    for pos in positions:
        need(type(pos) is dict and set(pos)=={"instrument_id","quantity","reserved_quantity","available_quantity"}
             and instrument_id(pos.get("instrument_id")) and pos["instrument_id"] not in actual
             and integer(pos.get("quantity")) and integer(pos.get("reserved_quantity"))
             and pos["reserved_quantity"]<=pos["quantity"] and integer(pos.get("available_quantity"))
             and pos["available_quantity"]==pos["quantity"]-pos["reserved_quantity"],
             "own position identity or reservation differs")
        actual[pos["instrument_id"]]=pos["quantity"]
        if pos["reserved_quantity"]:reserved_by_symbol[pos["instrument_id"]]=pos["reserved_quantity"]
    need({k:v for k,v in actual.items() if v}=={k:v for k,v in holdings.items() if v},
         "actual positions differ from independent receipts")
    # Exact OwnOrderObservation wire has owner prefix stripped, quantity remains,
    # and per-share round-up cash reservation. Independent full verifier also
    # checks every order against its actual scoped durable order identity.
    order_ids:set[str]=set();order_cash=0;order_reserved:dict[str,int]=defaultdict(int)
    for order in own_orders:
        need(type(order) is dict and set(order)==ORDER_FIELDS
             and entrant_order_id(order["order_id"],durable=False)
             and order["order_id"] not in order_ids and instrument_id(order["instrument_id"])
             and order["side"] in ("buy","sell")
             and integer(order["limit_price_ticks"],1) and order["limit_price_ticks"]<=2**31-1
             and integer(order["remaining_quantity"],1) and order["remaining_quantity"]<=2**31-1
             and integer(order["reserved_cash_minor"]) and integer(order["current_tick"]) and order["current_tick"]==TICK
             and integer(order["market_revision"]) and order["market_revision"]==revision,
             "actual scoped own order shape or cutoff differs")
        order_ids.add(order["order_id"])
        price,qty=order["limit_price_ticks"],order["remaining_quantity"]
        reserve=qty*(price+(price*FEE_BPS+DEN-1)//DEN) if order["side"]=="buy" else 0
        need(order["reserved_cash_minor"]==reserve,"actual own order reserve differs")
        order_cash+=reserve
        if order["side"]=="sell":order_reserved[order["instrument_id"]]+=qty
    need(order_cash==account["reserved_cash_minor"] and dict(order_reserved)==reserved_by_symbol,
         "actual own order and account reservations differ")
    if not rows:
        need(turnover==paid==carry==0 and cash==INITIAL and not any(actual.values()),
             "no-own-fills cash/inventory/fee contradiction")
        kind="no-own-fills"
    elif paid==0:
        need(turnover>0 and positives==0 and 0<carry<DEN, "zero-paid fill carry contradiction")
        kind="own-fills-zero-paid-fee"
    else:
        need(positives>0 and turnover>0 and 0<=carry<DEN, "positive-fee fill contradiction")
        kind="own-fills-positive-fee"
    return {
        "version":OUTCOME_VERSION,"terminal_completion_profile":PROFILE,"category":kind,
        "plan_commitment":expected_plan_commitment,"transport_commitment":expected_transport_commitment,
        "fee_execution_binding_sha256":digest(expected_fee_execution_binding),
        "actual_own_receipt_count":len(rows),"actual_own_turnover_minor":turnover,
        "actual_positive_paid_receipts":positives,"actual_own_paid_fee_minor":paid,
        "actual_own_fee_remainder":carry,"actual_cash_minor":cash,
        "actual_positions":{k:v for k,v in sorted(actual.items()) if v},
        "actual_open_order_count":len(own_orders),
        "independent_own_receipts_sha256":digest(rows),
        "independent_terminal_fee_state_sha256":paid_audit["independent_terminal_fee_state_sha256"],
        "ranking_eligible":False,"score_eligible":False,
    }


def terminal_payload_sha(wrapped: Mapping[str, Any], plan: str) -> str:
    need(type(wrapped) is dict and hash_ok(plan), "terminal plan or payload absent")
    return digest({"version":"terminal-receipt-v2","plan_commitment":plan,"terminal":wrapped})


def assert_local_terminal(wrapped: dict[str,Any], *, local_admission: str, local_core: str,
                          plan: str, outcome: dict[str,Any]) -> str:
    need(all(hash_ok(v) for v in (local_admission,local_core,plan)) and OUTER<=set(wrapped)
         and "terminal_receipt_sha256" not in wrapped,"local terminal outer scope differs")
    body = {k:v for k,v in wrapped.items() if k not in OUTER}
    need(body.get("terminal_completion_profile")==PROFILE and body.get("execution_outcome")==outcome
         and body.get("status")=="bound-local-preview-independently-replayed"
         and outcome.get("plan_commitment")==plan
         and body.get("transport_commitment")==outcome.get("transport_commitment")
         and body.get("execution_fee_state",{}).get("plan_commitment")==plan
         and body.get("execution_fee_state",{}).get("transport_commitment")==outcome.get("transport_commitment")
         and digest(body.get("execution_fee_state",{}).get("fee_execution_binding"))==outcome.get("fee_execution_binding_sha256")
         and all(integer(body.get(k)) and body[k]==v for k,v in {"completed_rounds":180,"market_windows":720,"actual_final_tick":TICK}.items()) and body.get("recovery_verified") is True
         and body.get("full_logical_session_completed") is True and body.get("full_hour_completed") is False
         and body.get("ranking_eligible") is False and body.get("score_eligible") is False,
         "local terminal actual outcome or coverage differs")
    flat_holdings=not outcome["actual_positions"];flat_orders=outcome["actual_open_order_count"]==0
    flat=flat_holdings and flat_orders
    change=outcome["actual_cash_minor"]-INITIAL
    settlement={
        "initial_cash_minor":INITIAL,"settled_cash_minor":outcome["actual_cash_minor"],
        "settled_cash_change_minor_not_pnl":change,"positions":outcome["actual_positions"],
        "holdings_flat":flat_holdings,"orders_flat":flat_orders,"fully_flat":flat,
        "forced_liquidation_performed":False,"actual_cash_only_pnl_minor":change if flat else None,
        "actual_cash_only_return":change/INITIAL if flat else None,
        "paid_fee_minor":outcome["actual_own_paid_fee_minor"],"fee_remainder":outcome["actual_own_fee_remainder"],
    }
    need(canonical(body.get("actual_terminal_settlement"))==canonical(settlement),
         "terminal actual settlement differs from receipt-derived outcome")
    p=digest(body)
    need(wrapped["admission_receipt_version"]=="marketworld-admission-payload-v1"
         and wrapped["admission_commitment"]==local_admission
         and wrapped["public_contract_core_sha256"]==local_core
         and wrapped["admission_payload_sha256"]==p
         and wrapped["admission_receipt_sha256"]==digest({
             "version":"marketworld-admission-payload-v1","admission_commitment":local_admission,
             "public_contract_core_sha256":local_core,"payload_sha256":p}),
         "local terminal outer digest differs")
    return terminal_payload_sha(wrapped,plan)


def verify_actual_server_ack(*, wrapped: dict[str,Any], terminal_sha: str,
                             server_ack: Mapping[str,Any]) -> None:
    need(hash_ok(terminal_sha) and type(server_ack) is dict and canonical(server_ack)==canonical({
        "completed_rounds":180,"actual_terminal_acknowledged":True,
        "terminal_served_sha256":terminal_sha,"actual_wrapped_terminal_sha256":digest(wrapped),
        "expected_terminal_receipt_sha256":terminal_sha,
        "ack_scope":"authenticated-parent-successful-final-http-response-callback-v1",
    }), "actual server ACK evidence absent or differs")


def derive_local_admission_records(*, base_contract_bytes: bytes, base_contract_sha256: str,
                                   base_admission_bytes: bytes, base_admission_sha256: str,
                                   base_transport_bytes: bytes, base_transport_sha256: str
                                   ) -> tuple[bytes,bytes]:
    """Deterministic secondary commitment; caller MUST first verify base genesis.

    Does not authorize launch from computed bytes. Existing fee transport stays
    byte-identical and is bound by NEW local core and admission SHA values.
    """
    co=strict_record(base_contract_bytes,base_contract_sha256)
    a=strict_record(base_admission_bytes,base_admission_sha256)
    transport=strict_record(base_transport_bytes,base_transport_sha256)
    need(co.get("version")=="marketworld-bound-admission-public-contract-core-v1"
         and co.get("fee_wire_version")=="marketworld-bound-carry-paced-http-research-v2"
         and a.get("version")=="marketworld-bound-admission-envelope-v1"
         and a.get("qualification_only") is True
         and all(x.get("ranking_eligible") is False and x.get("score_eligible") is False for x in (co,a))
         and co.get("plan_commitment")==a.get("core_sha256")==transport.get("plan_commitment")
         and hash_ok(co.get("plan_commitment"))
         and a.get("public_contract_core_sha256")==base_contract_sha256
         and co.get("transport_commitment")==a.get("transport_commitment")==base_transport_sha256
         and hash_ok(a.get("source_lock_sha256"))
         and hash_ok(co.get("risk_policy_sha256"))
         and co.get("risk_policy_sha256")==a.get("risk_policy_sha256"), 
         "base economic/admission scope differs")
    private=co.get("private_core_commitment")
    binding=co.get("fee_execution_binding")
    need(type(private) is dict and private.get("version")=="marketworld-integrated-admission-v1"
         and private.get("profile")=="nominal-physical-actor-carry-quote-risk-research-v1"
         and private.get("core_sha256")==co["plan_commitment"] and hash_ok(private.get("seed_commitment"))
         and private.get("ranking_eligible") is False and private.get("score_eligible") is False
         and fee_binding_ok(binding) and transport.get("fee_execution_binding")==binding
         and a.get("manifest_sha256")==binding["manifest_sha256"] and a.get("fee_edition_sha256")==binding["edition_sha256"]
         and transport.get("version")=="marketworld-bound-carry-paced-transport-v2"
         and transport.get("fee_policy")=="account-carry-fee-v1" and transport.get("reserve_rule")=="unit-share-ceil-v1"
         and transport.get("settlement_provenance")=="authoritative-committed-journal-projection-v2"
         and type(transport.get("fee_bps")) is int and transport["fee_bps"]==FEE_BPS
         and type(transport.get("fee_denominator")) is int and transport["fee_denominator"]==DEN,
         "base internal core or fee binding differs")
    policy=json.loads(canonical(POLICY))
    local_core=canonical({
        **co,"version":CORE_VERSION,"terminal_completion_profile":policy,
        "internal_base_contract_core_sha256":base_contract_sha256,
        "internal_base_admission_commitment":base_admission_sha256,
    })
    local_admission=canonical({
        **a,"version":ADMISSION_VERSION,"qualification_only":False,"trusted_owner_local":True,
        "terminal_completion_profile_sha256":digest(policy),
        "public_contract_core_sha256":raw_sha(local_core),
        "internal_base_admission_commitment":base_admission_sha256,
        "ranking_eligible":False,"score_eligible":False,
    })
    return local_core,local_admission
