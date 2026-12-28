"""Manual loopback director client. Credentials are read from environment, not arguments."""

import argparse
import json
import os
from urllib.parse import urlsplit

from pilot import request


def summarize(state: dict) -> dict:
    """Client-only join of released issuer identity, visible news and current book."""
    issuers = state.get("issuers", [])
    observation = state.get("observation") or {}
    instruments = observation.get("instruments", state.get("instruments") or [])
    marks = dict((state.get("public_window") or {}).get("reference_ticks", []))
    firms = {row["symbol"]: row for row in issuers}
    result = {
        "tick": state["tick"],
        "revision": state["revision"],
        "quote_semantics": state.get("quote_semantics"),
        "session_status": state.get("session_status"),
        "remaining_ms": state.get("remaining_ms"),
        "window_seconds": state.get("window_seconds"),
        "last_window": state.get("last_window"),
        "total_windows": state.get("total_windows"),
        "issuers": [
            {
                **f,
                "bid": q.get("best_bid"),
                "ask": q.get("best_ask"),
                "last_price_ticks": q.get("last_price_ticks"),
                "last_trade_tick": q.get("last_trade_tick"),
                "reference_ticks": marks.get(f["symbol"]),
            }
            for f in issuers
            for q in [next((x for x in instruments if x["instrument_id"] == f["symbol"]), {})]
        ],
        "news": [
            {
                **n,
                "affected_issuers": [
                    symbol for symbol, f in firms.items() if f["industry"] == n["industry"]
                ],
            }
            for n in state.get("news", [])
        ],
    }
    if "observation" in state:
        account = observation.get("account") or {}
        result.update(
            {
                "accepting": state.get("accepting"),
                "explicit_hold": state.get("explicit_hold"),
                "fee_bps": state.get("fee_bps"),
                "lot_size": state.get("lot_size"),
                "cash_minor": account.get("cash_minor"),
                "available_cash_minor": account.get("available_cash_minor"),
                "reserved_cash_minor": account.get("reserved_cash_minor"),
                "positions": [p for p in account.get("positions", []) if p["quantity"]],
                "own_orders": state.get("own_orders", []),
                "recent_receipts": state.get("recent_receipts", []),
                "own_fill_feed": state.get("own_fill_feed"),
            }
        )
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("url")
    p.add_argument(
        "action", choices=("state", "public", "entrant", "event", "participant-state", "action")
    )
    p.add_argument("--event-json")
    p.add_argument("--action-json")
    p.add_argument("--summary", action="store_true", help="concise current issuer/news/quote join")
    a = p.parse_args()
    u = urlsplit(a.url)
    if (u.scheme, u.hostname, u.path, u.query, u.fragment, u.username, u.password) != (
        "http",
        "127.0.0.1",
        "",
        "",
        "",
        None,
        None,
    ) or not u.port:
        p.error("loopback HTTP only")
    token = os.environ.get(
        "MW_DIRECTOR_ENTRANT_TOKEN"
        if a.action in ("entrant", "participant-state", "action")
        else "MW_DIRECTOR_OPERATOR_TOKEN",
        "",
    )
    path = {
        "state": "/operator/state",
        "public": "/public",
        "entrant": "/entrant",
        "event": "/operator/events",
        "participant-state": "/participant/state",
        "action": "/participant/actions",
    }[a.action]
    status, response = request(
        a.url,
        path,
        token=token,
        body=json.loads(a.event_json or a.action_json) if (a.event_json or a.action_json) else None,
    )
    if a.summary and status == 200 and a.action in ("participant-state", "public"):
        response = summarize(response)
    print(json.dumps({"status": status, "response": response}))
    if status not in (200, 201):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
