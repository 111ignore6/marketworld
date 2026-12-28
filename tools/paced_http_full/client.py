"""Independent stdlib HTTP full accelerated client, actual public/scoped decisions."""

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
    assert code == 200 and c["version"] == "marketworld-http-paced-accelerated-research-v1"
    assert (
        c["market_windows"] == 720
        and c["actual_decision_budget_seconds"] == 2
        and c["ranking_eligible"] is False
    )
    assert call("/window", public=True)[0] == 401 and call("/ready", post=True)[0] == 400
    assert call("/ready", post=True, ready=True)[0] == 200
    cursor = round_ = 0
    selected = []
    plan_commitment = c["plan_commitment"]
    model = c["model"]
    end = time.monotonic() + 1100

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
            while cursor < 720:
                fetch()
            assert cursor == 720 and round_ == 180 and w["completed_rounds"] == 180
            code, t = call("/terminal")
            assert (
                code == 200
                and t["status"] == "full-accelerated-independently-replayed"
                and t["full_hour_completed"] is False
            )
            assert call("/terminal-ack?completed_rounds=180", post=True)[0] == 200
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
        assert w["plan_commitment"] == plan_commitment
        acts = []
        fact = w.get("private_physical_fact")
        fact_sha = None
        profiles = {p["symbol"]: p["industry"] for p in w["public_company_profiles"]}
        held = {p["instrument_id"]: p["available_quantity"] for p in obs["account"]["positions"]}

        def order(symbol, side, name, quotes=quotes):
            q = quotes[symbol]
            price = q["best_ask" if side == "buy" else "best_bid"][0]
            return {
                "kind": "submit",
                "order_id": name,
                "instrument_id": symbol,
                "side": side,
                "price_ticks": price,
                "quantity": 1,
            }

        if round_ == 1:
            for sector in sorted(set(profiles.values())):
                eligible = [
                    q
                    for q in quotes.values()
                    if profiles[q["instrument_id"]] == sector
                    and q["best_bid"]
                    and q["best_ask"]
                    and not q["trading_halted"]
                ]
                if eligible:
                    q = min(
                        eligible,
                        key=lambda q: (q["best_ask"][0] - q["best_bid"][0], q["instrument_id"]),
                    )
                    selected.append(q["instrument_id"])
                    acts.append(order(q["instrument_id"], "buy", f"buy-{len(selected)}"))
            assert selected
        elif round_ == 2:
            symbol = next(
                (s for s in selected if held.get(s, 0) > 0 and quotes[s]["best_bid"]), None
            )
            if symbol:
                acts.append(order(symbol, "sell", "reduce-first"))
        # Unverified rumor/correction is observed but no forced trade. A future
        # committed actual adverse physical action may reduce affected inventory.
        if fact is not None:
            assert (
                model == "economic-network-accounting-v2"
                and round_ == 37
                and fact["recipient_id"] == "entrant"
            )
            assert fact["content_sha256"] == digest(
                {k: v for k, v in fact.items() if k != "content_sha256"}
            )
            fact_sha = digest(fact)
            action = fact["action"]
            assert fact["version"] == "marketworld-paced-precommitted-physical-fact-v1"
            if (
                action["capacity_bps"] < 10000
                or action["demand_bps"] < 10000
                or action["service_bps"] > 10000
            ):
                for symbol in sorted(held):
                    if (
                        held[symbol] > 0
                        and quotes[symbol]["best_bid"]
                        and (symbol if action["target_kind"] == "firm" else profiles[symbol])
                        == action["target"]
                    ):
                        acts.append(order(symbol, "sell", f"fact-de-risk-{symbol}"))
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
                "private_fact_sha256": fact_sha,
                "news_event_ids": [n["event_id"] for n in w["world"]["news"]],
                "status": code,
            }
        )
    raise RuntimeError("client wall timeout")


if __name__ == "__main__":
    main()
