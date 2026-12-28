"""Independent first-user participant scoped HTTP, no host imports or hidden plan."""
import hashlib
import json
import os
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = os.environ["MW_PRODUCT_URL"].rstrip("/")
TOKEN = os.environ["MW_PRODUCT_ENTRANT_TOKEN"]
VERSION = "marketworld-http-paced-accelerated-product-research-v1"
MAX_ROUNDS = 180


def canon(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(x):
    return hashlib.sha256(canon(x)).hexdigest()


def emit(x):
    print(canon(x).decode(), flush=True)


def call(path, *, data=None, post=False, private=True, ready=False):
    headers = {"Content-Type": "application/json"}
    if private:
        headers["Authorization"] = "Bearer " + TOKEN
    if ready:
        headers["X-MarketWorld-Terminal-Ack"] = "v1"
    req = Request(BASE + path, headers=headers,
                  data=canon(data) if data is not None else b"" if post else None,
                  method="POST" if post or data is not None else "GET")
    try:
        with urlopen(req, timeout=5) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
    except HTTPError as e:
        raw = e.read()
        return e.code, json.loads(raw) if raw else None


def check_history(h):
    # Public response field names documented by coordinator; count full actual
    # rows from the returned JSON, never read operator artifacts.
    refs = h.get("public_reference_history", h.get("reference_history", h.get("reference", [])))
    trades = h.get("public_traded_history", h.get("traded_history", h.get("traded", [])))
    if isinstance(refs, dict):
        refs = refs.get("rows", [])
    if isinstance(trades, dict):
        trades = trades.get("rows", [])
    assert isinstance(refs, list) and isinstance(trades, list)
    assert len(refs) == 120 and len(trades) == 2400, (list(h), len(refs), len(trades))
    assert h["history_sessions"] == 120
    assert h["history_sha256"] == digest({k:v for k,v in h.items() if k!="history_sha256"})
    assert h["basis"]["continuous_with_formal_exchange"] is True
    assert h["basis"]["missing_trades_are_null"] is True
    assert h["basis"]["reference_is_not_traded_price"] is True
    assert len({(r["symbol"],r["day"]) for r in trades}) == 2400
    assert all(r["close_ticks"] is None for r in trades if r["trade_count"]==0)
    return refs, trades


def order(sym, side, price, qty, oid):
    return {"kind": "submit", "order_id": oid, "instrument_id": sym,
            "side": side, "price_ticks": price, "quantity": qty}


def main():
    start = time.monotonic()
    code, c = call("/contract", private=False)
    emit({"type": "contract", "status": code, "body": c})
    assert code == 200 and c["version"] == VERSION and c["market_windows"] == 720
    assert c["decisions"] == 180 and c["actual_decision_budget_seconds"] == 2
    assert c["ranking_eligible"] is False
    # Actual public feed must reject a cursor beyond the released data.
    code, body = call("/market-feed?after=721", private=False)
    assert code == 409
    code, body = call("/market-feed?after=-1", private=False)
    assert code == 409
    emit({"type": "negative-cursors", "beyond": 409, "negative": 409})
    assert call("/window", private=False)[0] == 401
    assert call("/terminal", private=False)[0] == 401
    # Valid readiness capability before history/setup is complete must not
    # start an unavailable first decision; retry the read-only history route.
    assert call("/ready", post=True, ready=True)[0] == 409
    emit({"type": "early-ready", "status": 409})
    history = None
    for _ in range(1800):
        hc, h = call("/history", private=False)
        if hc == 200 and h:
            history = h
            break
        if hc not in (204, 409):
            raise RuntimeError(f"history returned {hc}")
        time.sleep(.05)
    assert history is not None
    refs, trades = check_history(history)
    emit({"type": "history", "body": history, "body_sha256": digest(history)})
    assert call("/ready", post=True)[0] == 400
    rc, ready = call("/ready", post=True, ready=True)
    emit({"type": "ready", "status": rc, "body": ready})
    assert rc == 200
    cursor = rounds = 0
    fact_rounds = []
    events = []
    profiles = {}
    trade_count_by_symbol = {}
    for row in trades:
        symbol = row.get("symbol", row.get("instrument_id"))
        if not isinstance(symbol, str):
            continue
        volume = row.get("volume", row.get("volume_quantity", row.get("traded_quantity")))
        if type(volume) is int and volume > 0:
            trade_count_by_symbol[symbol] = trade_count_by_symbol.get(symbol, 0) + 1

    def feed():
        nonlocal cursor
        code, f = call("/market-feed?" + urlencode({"after": cursor}), private=False)
        assert code == 200 and f["after"] == cursor
        assert 0 <= len(f["windows"]) <= 32
        for row in f["windows"]:
            assert row["market_window"] == cursor + 1 and row["logical_tick"] == 121 + cursor
            assert len(row["quotes"]) == len(row["issuers"]) == 20
            assert set(row) == {"market_window", "logical_tick", "market_revision", "world",
                                "issuers", "quotes", "projection_sha256", "published_elapsed_ns"}
            assert row["projection_sha256"] == digest(
                {k:v for k,v in row.items() if k not in ("projection_sha256","published_elapsed_ns")}
            )
            events.extend((row["market_window"], n["event_id"]) for n in row["world"]["news"])
            cursor += 1
            emit({"type": "feed", "row": row})
        return f["latest_market_window"]

    while time.monotonic() - start < 1100:
        feed()
        code, w = call("/window")
        if code == 204:
            time.sleep(.02)
            continue
        assert code == 200
        if w.get("terminal") == "completed":
            while cursor < 720:
                feed()
            assert rounds == MAX_ROUNDS and w["completed_rounds"] == MAX_ROUNDS
            tc, terminal = call("/terminal")
            ac, ack = call("/terminal-ack?completed_rounds=180", post=True)
            emit({"type": "terminal", "terminal_status": tc, "body": terminal, "ack_status": ac,
                  "ack": ack, "public_event_summary": events, "private_fact_rounds": fact_rounds,
                  "rounds": rounds, "cursor": cursor, "wall_seconds": time.monotonic()-start})
            assert tc == ac == 200 and terminal["actual_final_tick"] == 841
            assert terminal["full_hour_completed"] is False
            for key in ("actual_account", "own_orders", "final_receipts", "final_unseen_fills",
                        "final_fill_cursor"):
                assert key in terminal, f"terminal lacks {key}"
            assert len(terminal["final_receipts"]) >= 2
            assert "actual_mark_valuation" in terminal
            assert terminal["actual_liquidated"] is False
            # Inspect actual evidence independently; do not require a price
            # outcome or force passive fill/expiry. Report actual order status.
            break
        n = w["round"]
        if n == rounds:
            time.sleep(.01)
            continue
        assert n == rounds+1 and w["market_window"] == 1+4*rounds and w["tick"] == 121+4*rounds
        if n == 1:
            assert w["public_history"]["history_sha256"] == history["history_sha256"]
            assert w["public_history"]["sessions"] == 120
        obs = w["observation"]
        for p in w["public_company_profiles"]:
            profiles[p["symbol"]] = p["industry"]
        book = {q["instrument_id"]:q for q in obs["instruments"]}
        held = {p["instrument_id"]:p["available_quantity"] for p in obs["account"]["positions"]}
        usable = [q for q in book.values() if q.get("best_bid") and q.get("best_ask")
                  and not q.get("trading_halted") and q["best_bid"][1]>0 and q["best_ask"][1]>0]
        # Use actual historical liquidity when present, then current spread.
        usable.sort(key=lambda q: (-trade_count_by_symbol.get(q["instrument_id"],0),
                                  q["best_ask"][0]-q["best_bid"][0], q["instrument_id"]))
        actions = []
        reason = "deliberate hold"
        if n == 1:
            seen = set()
            for q in usable:
                sym=q["instrument_id"]; sector=profiles[sym]
                if sector in seen:
                    continue
                seen.add(sector)
                actions.append(order(sym,"buy",q["best_ask"][0],5,f"initial-{len(seen)}"))
            reason = "small diversified first order, historical liquidity then current executable spread"
        elif n == 18:
            q = next((x for x in usable if held.get(x["instrument_id"],0)>0), None)
            if q:
                actions.append(order(q["instrument_id"], "sell", q["best_bid"][0], 1, "trim-18"))
                reason = "partial position reduction, actual bid"
        fact = w.get("private_physical_fact")
        if fact is not None:
            fact_rounds.append(n)
            assert fact["recipient_id"] == "entrant"
            assert fact["content_sha256"] == digest({k:v for k,v in fact.items() if k!="content_sha256"})
            action=fact["action"]
            if action["capacity_bps"]<10000 or action["demand_bps"]<10000 or action["service_bps"]>10000:
                for q in usable:
                    sym=q["instrument_id"]
                    matches=(sym if action["target_kind"]=="firm" else profiles.get(sym))==action["target"]
                    if matches and held.get(sym,0)>0:
                        actions.append(order(sym,"sell",q["best_bid"][0],min(2,held[sym]),"risk-"+sym))
                reason = "scoped future committed adverse action; not guaranteed loss, reduce exposure"
        if n == 180:
            assert usable
            # Marketable 1-share order at actual displayed ask, plus passive
            # 1-share limit far below prevailing bid; no guarantee of a fill.
            q = usable[0]; sym=q["instrument_id"]
            actions.extend([order(sym,"buy",q["best_ask"][0],1,"final-immediate"),
                            order(sym,"buy",max(1,q["best_bid"][0]//2),1,"final-passive")])
            reason = "exercise actual final-round execution and residual own order without forcing fill"
        d={"protocol":w["protocol"],"round":n,"observed_revision":obs["market_revision"],
           "actions":actions}
        emit({"type":"decision","round":n,"window":w,"window_sha256":digest(w),
              "decision":d,"decision_sha256":digest(d),"reason":reason})
        dc, receipt=call("/decision",data=d)
        emit({"type":"receipt","round":n,"status":dc,"body":receipt})
        assert dc==202 and receipt["status"]=="received"
        if n==1:
            assert call("/decision",data=d)==(202,{"status":"already_received"})
        rounds=n
    else:
        raise RuntimeError("participant wall budget expired")


if __name__ == "__main__":
    main()
