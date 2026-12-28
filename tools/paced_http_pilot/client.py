"""Independent stdlib HTTP baseline client, actual public feed and own trade/hold."""

import hashlib
import json
import os
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = os.environ["MW_PRODUCT_URL"]
TOKEN = os.environ["MW_PRODUCT_ENTRANT_TOKEN"]


def canon(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(x):
    return hashlib.sha256(canon(x)).hexdigest()


def emit(x):
    print(canon(x).decode(), flush=True)


def call(path, body=None, post=False, ready=False, public=False):
    h = {"Content-Type": "application/json"}
    if not public:
        h["Authorization"] = "Bearer " + TOKEN
    if ready:
        h["X-MarketWorld-Terminal-Ack"] = "v1"
    req = Request(
        BASE + path, data=canon(body) if body is not None else b"" if post else None, headers=h
    )
    try:
        with urlopen(req, timeout=3) as r:
            return r.status, None if r.status == 204 else json.load(r)
    except HTTPError as r:
        return r.code, None


def main():
    code, c = call("/contract", public=True)
    assert code == 200 and c["version"] == "marketworld-http-paced-baseline-pilot-v1"
    assert (
        c["market_windows"] == 12
        and c["decision_budget_seconds"] == 2
        and c["ranking_eligible"] is False
    )
    assert call("/window", public=True)[0] == 401 and call("/ready", post=True)[0] == 400
    assert call("/ready", post=True, ready=True)[0] == 200
    cursor = round_ = 0
    selected = None
    end = time.monotonic() + 220

    def fetch():
        nonlocal cursor
        code, f = call("/market-feed?after=" + str(cursor), public=True)
        assert code == 200
        for row in f["windows"]:
            assert row["market_window"] == cursor + 1 and row["logical_tick"] == 120 + cursor + 1
            assert set(row) == {
                "market_window",
                "logical_tick",
                "market_revision",
                "world",
                "issuers",
                "quotes",
                "projection_sha256",
                "published_elapsed_ns",
            }
            assert (
                len(row["quotes"]) == 20
                and digest(
                    {
                        k: v
                        for k, v in row.items()
                        if k not in ("projection_sha256", "published_elapsed_ns")
                    }
                )
                == row["projection_sha256"]
            )
            cursor += 1
            emit({"type": "feed", "row": row})

    while time.monotonic() < end:
        fetch()
        code, w = call("/window")
        if code == 204:
            time.sleep(0.035)
            continue
        assert code == 200
        if w.get("terminal") == "completed":
            fetch()
            assert cursor == 12 and round_ == 3 and w["completed_rounds"] == 3
            code, t = call("/terminal")
            assert (
                code == 200
                and t["status"] == "short-pilot-independently-replayed"
                and t["full_hour_completed"] is False
            )
            assert call("/terminal-ack?completed_rounds=3", post=True)[0] == 200
            emit({"type": "terminal", "terminal": t, "ack": True})
            return
        if w["round"] == round_:
            time.sleep(0.035)
            continue
        assert (
            w["round"] == round_ + 1
            and w["market_window"] == 1 + 4 * round_
            and w["tick"] == 121 + 4 * round_
        )
        round_ += 1
        obs = w["observation"]
        quotes = {q["instrument_id"]: q for q in obs["instruments"]}
        acts = []
        if round_ == 1:
            q = min(
                (
                    q
                    for q in quotes.values()
                    if q["best_bid"] and q["best_ask"] and not q["trading_halted"]
                ),
                key=lambda q: (q["best_ask"][0] - q["best_bid"][0], q["instrument_id"]),
            )
            selected = q["instrument_id"]
            acts = [
                {
                    "kind": "submit",
                    "order_id": "first-buy",
                    "instrument_id": selected,
                    "side": "buy",
                    "price_ticks": q["best_ask"][0],
                    "quantity": 1,
                }
            ]
        elif round_ == 2:
            held = next(p for p in obs["account"]["positions"] if p["instrument_id"] == selected)
            q = quotes[selected]
            assert held["available_quantity"] >= 1 and q["best_bid"]
            acts = [
                {
                    "kind": "submit",
                    "order_id": "second-sell",
                    "instrument_id": selected,
                    "side": "sell",
                    "price_ticks": q["best_bid"][0],
                    "quantity": 1,
                }
            ]
        d = {
            "protocol": w["protocol"],
            "round": round_,
            "observed_revision": obs["market_revision"],
            "actions": acts,
        }
        if round_ == 1:
            assert (
                call("/decision", {**d, "observed_revision": d["observed_revision"] + 1})[0] == 409
            )
        code, receipt = call("/decision", d)
        assert code == 202 and receipt["status"] == "received"
        if round_ == 1:
            assert call("/decision", d) == (202, {"status": "already_received"})
        emit(
            {
                "type": "decision",
                "round": round_,
                "window_sha256": digest(w),
                "decision_sha256": digest(d),
                "status": code,
            }
        )
    raise RuntimeError("client wall timeout")


if __name__ == "__main__":
    main()
