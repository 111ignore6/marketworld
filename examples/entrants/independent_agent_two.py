"""Independent MarketWorld contestant: risk-controlled public relative-value rotation.

Standard-library only, loopback HTTP only. No external data or filesystem access
other than reading the explicitly supplied participant session descriptor.
"""
from __future__ import annotations
import argparse
from collections import defaultdict, deque
from http.client import IncompleteRead, RemoteDisconnected
import json
import math
from pathlib import Path
import statistics
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

PROTOCOL = "marketworld-economic-window-v1"
PHASE = "startup"
BPS = 10_000

class RejectRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

OPENER = build_opener(ProxyHandler({}), RejectRedirect())
TRANSIENT = (URLError, ConnectionError, TimeoutError, RemoteDisconnected, IncompleteRead)

def require_int(x, low=0):
    if type(x) is not int or x < low:
        raise ValueError("invalid integer")
    return x

def clip(x, lo, hi):
    return min(hi, max(lo, x))

def quote(x):
    if not isinstance(x, (tuple, list)) or len(x) != 2 or any(type(v) is not int or v <= 0 for v in x):
        return None
    return tuple(x)

def cash_cost(price, qty, fee):
    # Ceiling is conservative even under a floor-rounded fee contract.
    return price * qty + (price * qty * fee + BPS - 1) // BPS

def affordable(cash, price, quantity, lot, fee):
    lo, hi = 0, quantity // lot
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if cash_cost(price, mid * lot, fee) <= cash:
            lo = mid
        else:
            hi = mid - 1
    return lo * lot

class Strategy:
    def __init__(self):
        self.round = 0
        self.tick = None
        self.revision = None
        self.history = defaultdict(lambda: deque(maxlen=25))
        self.last_marks = {}
        self.reports = {}
        self.shares = {}
        self.pending = []
        self.target = {}
        self.peak = 0
        self.risk = 0.58

    def decide(self, msg):
        if msg["protocol"] != PROTOCOL:
            raise ValueError("unknown economic protocol")
        n = require_int(msg["round"], 1)
        if n != self.round + 1:
            raise ValueError("nonsequential round")
        self.round = n
        obs = msg["observation"]
        revision = require_int(obs["market_revision"])
        # Echo revision as specified. Tick is not part of the v1 reply envelope.
        tick = msg.get("tick", obs.get("tick"))
        if tick is not None:
            tick = require_int(tick)
            if self.tick is not None and tick < self.tick:
                raise ValueError("time moved backwards")
            if "tick" in obs and obs["tick"] != tick:
                raise ValueError("tick disagreement")
            self.tick = tick
        if self.revision is not None and revision < self.revision:
            raise ValueError("revision moved backwards")
        self.revision = revision
        cap = min(16, require_int(msg["max_actions"]))
        def reply(actions):
            return {"protocol": PROTOCOL, "round": n, "observed_revision": revision, "actions": actions}

        instruments = {item["instrument_id"]: item for item in obs["instruments"]}
        symbols = sorted(instruments)
        if not symbols or len(symbols) != len(obs["instruments"]):
            raise ValueError("invalid instruments")
        acct = obs["account"]
        settled, cash, reserved = [require_int(acct[key]) for key in
                                    ("cash_minor", "available_cash_minor", "reserved_cash_minor")]
        if settled != cash + reserved:
            raise ValueError("inconsistent own cash")
        held, available = dict.fromkeys(symbols, 0), dict.fromkeys(symbols, 0)
        for p in acct["positions"]:
            s = p["instrument_id"]
            held[s], available[s] = require_int(p["quantity"]), require_int(p["available_quantity"])
            if available[s] > held[s]:
                raise ValueError("inconsistent own position")
        rules = msg.get("trading_rules") or {}
        fee = require_int(rules.get("fee_bps", 5))
        if fee > BPS:
            raise ValueError("invalid trading fee")
        lots = {s: require_int(rules.get("lot_sizes", {}).get(s, 1), 1) for s in symbols}
        world = msg["world"]
        day = require_int(world["day"])
        refs = {}
        for s, v in world.get("reference_ticks", []):
            if s in instruments and type(v) is int and v > 0:
                refs[s] = v
        for item in msg.get("public_company_profiles", []):
            if type(item.get("shares")) is int and item["shares"] > 0:
                self.shares[item["symbol"]] = item["shares"]
        for report in world.get("disclosures", []):
            if type(report["published_day"]) is not int or report["published_day"] > day:
                raise ValueError("future report")
            s = report["symbol"]
            old = self.reports.get(s)
            if old is None or old["published_day"] <= report["published_day"]:
                self.reports[s] = report

        # Update only valid public two-sided quotes. Mark unavailable positions
        # with a disclosed reference/last observed mark, not a fictitious zero.
        valid, marks, signals, trends = {}, {}, {}, []
        for s in symbols:
            item = instruments[s]
            bid, ask = quote(item.get("best_bid")), quote(item.get("best_ask"))
            if item.get("trading_halted") is not False or not bid or not ask or bid[0] > ask[0]:
                if s in refs:
                    marks[s] = refs[s]
                elif s in self.last_marks:
                    marks[s] = self.last_marks[s]
                continue
            mid = (bid[0] + ask[0]) / 2
            marks[s] = mid
            self.last_marks[s] = mid
            spread = (ask[0] - bid[0]) / mid
            valid[s] = (bid, ask, spread)
            h = self.history[s]
            recent = [(i, m, r) for i, m, r in h if n - i <= 24]
            momentum = 0.0
            ref_trend = 0.0
            vol = 0.0
            if len(recent) >= 4:
                short = recent[-min(6, len(recent)): ]
                momentum = mid / statistics.median(x[1] for x in short) - 1
                trends.append(momentum)
                r0 = recent[0][2]
                if r0 and s in refs:
                    ref_trend = refs[s] / r0 - 1
                changes = [b[1] / a[1] - 1 for a, b in zip(recent, recent[1:])]
                vol = statistics.pstdev(changes) if changes else 0
            h.append((n, mid, refs.get(s)))
            discount = refs[s] / ask[0] - 1 if s in refs else 0.0
            earnings = 0.0
            report = self.reports.get(s)
            shares = self.shares.get(s)
            if report and shares and type(report.get("income_minor")) is int:
                earnings = report["income_minor"] / (shares * mid)
            # Rely on observable valuation divergence, persistent reference
            # revisions and short market trend. Penalize price friction and noise.
            signal = (0.55 * clip(discount, -.25, .25)
                      + 0.30 * clip(ref_trend, -.20, .20)
                      + 0.15 * clip(momentum, -.15, .15)
                      + 0.08 * clip(earnings * 20, -.15, .15)
                      - 0.65 * spread - 0.30 * clip(vol, 0, .10))
            signals[s] = signal

        if any(held[s] and s not in marks for s in symbols):
            return reply([])
        equity = settled + sum(held[s] * marks.get(s, 0) for s in symbols)
        self.peak = max(self.peak, equity)
        drawdown = clip(1 - equity / self.peak, 0, 1) if self.peak else 0
        # Maintain cash; cut exposure as drawdown rises and broad public price
        # trend weakens. Rebalance gradually, avoiding noisy round-to-round flips.
        breadth = sum(v >= -.002 for v in trends) / len(trends) if trends else .5
        risk = clip(.46 + .34 * breadth - 3.0 * drawdown, .18, .78)
        self.risk = 0.7 * self.risk + .3 * risk
        if not cap:
            return reply([])
        if reserved or any(available[s] < held[s] for s in symbols):
            # Only known own orders can be canceled; never count hypothetical
            # cancellation proceeds as available in the current batch.
            return reply([{"kind": "cancel", "order_id": oid} for oid in self.pending[:cap]])
        self.pending = []

        if n == 1 or (n - 1) % 4 == 0 or drawdown > .10:
            # Prefer relatively attractive liquid securities over absolute
            # signal signs. This permits actual exposure from the first window,
            # while avoiding the worst relative valuations and wide spreads.
            tradable = [s for s in valid if valid[s][2] <= .08]
            count = min(len(tradable), max(1, math.ceil(len(symbols) * .5)))
            chosen = sorted(tradable, key=lambda s: (-signals[s], s))[:count]
            # Cap any single position at 20% and use mild score ranking weights.
            # Halted/unavailable positions are left intact, not automatically sold.
            locked = sum(held[s] * marks.get(s, 0) for s in symbols if s not in valid)
            invest = max(0, equity * self.risk - locked)
            weights = {s: 1.0 + 0.5 * (count - i - 1) / max(1, count - 1) for i, s in enumerate(chosen)}
            total = sum(weights.values())
            self.target = {}
            for s in valid:
                frac = weights.get(s, 0) / total if total else 0
                desired = min(equity * .20, invest * frac)
                self.target[s] = int(desired / marks[s] / lots[s]) * lots[s]

        actions = []
        for side in ("sell", "buy"):
            candidates = []
            for s, target in self.target.items():
                if s not in valid:
                    continue
                bid, ask, spread = valid[s]
                px, depth = (bid if side == "sell" else ask)
                delta = held[s] - target if side == "sell" else target - held[s]
                # Half-percent equity no-trade band to reduce small churn,
                # unless completely leaving an unselected position.
                if delta <= 0 or (target > 0 and delta * px < equity * .005):
                    continue
                candidates.append((delta * px, s, px, depth, delta))
            for _, s, px, depth, delta in sorted(candidates, reverse=True):
                if len(actions) >= cap:
                    break
                limit = min(delta, depth)
                lot = lots[s]
                if side == "sell":
                    qty = min(limit, available[s]) // lot * lot
                else:
                    # Budget only observed available cash, no assumed sales.
                    qty = affordable(cash, px, limit, lot, fee)
                if qty <= 0:
                    continue
                if side == "buy":
                    cash -= cash_cost(px, qty, fee)
                oid = f"rotation-two-{n}-{len(actions)}"
                actions.append({"kind": "submit", "order_id": oid,
                                "instrument_id": s, "side": side,
                                "price_ticks": px, "quantity": qty})
                self.pending.append(oid)
        return reply(actions)

def exchange(base, suffix, headers, deadline, *, method="GET", payload=None):
    req = Request(base + suffix, headers=headers, method=method, data=payload)
    while time.monotonic() < deadline:
        try:
            with OPENER.open(req, timeout=max(.01, min(3., deadline-time.monotonic()))) as resp:
                raw = resp.read(8_000_001)
                if len(raw) > 8_000_000:
                    raise ValueError("oversized reply")
                return resp.status, json.loads(raw) if raw else None
        except HTTPError:
            raise
        except TRANSIENT:
            time.sleep(.025)
    raise TimeoutError("operation deadline exceeded")

def main():
    global PHASE
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--session", required=True, type=Path)
    p.add_argument("--idle-timeout", type=float, default=120.)
    args = p.parse_args()
    if not math.isfinite(args.idle_timeout) or args.idle_timeout <= 0:
        raise ValueError("invalid timeout")
    session = json.loads(args.session.read_text(encoding="utf-8"))
    base = session["url"].rstrip("/")
    u = urlsplit(base)
    if (u.scheme != "http" or u.hostname != "127.0.0.1" or not u.port
        or u.username is not None or u.password is not None or u.query or u.fragment):
        raise ValueError("loopback only")
    if not isinstance(session.get("protocol"), str) or not session["protocol"]:
        raise ValueError("missing session protocol")
    headers = {"Authorization": "Bearer " + session["entrant_token"],
               "Content-Type": "application/json", "X-MarketWorld-Terminal-Ack": "v1"}
    PHASE = "ready"
    status, ready = exchange(base, "/ready", headers, time.monotonic()+5, method="POST")
    if status != 200 or ready != {"status": "ready", "terminal_ack": "v1"}:
        raise ValueError("missing terminal acknowledgement negotiation")
    strategy = Strategy()
    completed = 0
    last = time.monotonic()
    while time.monotonic() - last < args.idle_timeout:
        PHASE = "poll"
        status, msg = exchange(base, "/window", headers, last + args.idle_timeout)
        if status == 204:
            time.sleep(.025)
            continue
        if status != 200 or not isinstance(msg, dict):
            raise ValueError("invalid window")
        if "terminal" in msg:
            if completed == 0 or msg != {"terminal": "completed", "completed_rounds": completed}:
                raise ValueError("terminal mismatch")
            PHASE = "terminal-ack"
            try:
                status, outcome = exchange(base, f"/terminal-ack?completed_rounds={completed}",
                                           headers, time.monotonic()+2., method="POST")
                if status != 200 or outcome != {"status": "acknowledged"}:
                    raise ValueError("terminal acknowledgement mismatch")
            except HTTPError as exc:
                if exc.code != 410:
                    raise
            except TimeoutError:
                # Operator independently gates successful report on authenticated
                # ACK; validated terminal completion is never inferred from a disconnect.
                pass
            return
        PHASE = "strategy"
        decision = strategy.decide(msg)
        payload = json.dumps(decision, separators=(",", ":"), allow_nan=False).encode()
        PHASE = "decision"
        status, outcome = exchange(base, "/decision", headers,
                                   min(time.monotonic()+5, last+args.idle_timeout),
                                   method="POST", payload=payload)
        if status != 202 or outcome not in ({"status": "received"}, {"status": "already_received"}):
            raise ValueError("decision transport rejected")
        completed += 1
        last = time.monotonic()
    raise TimeoutError("idle timeout")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Never print the raw exception or any request, credential, URL or file path.
        diag = {"phase": PHASE, "error_type": type(exc).__name__}
        if isinstance(exc, HTTPError):
            diag["http_status"] = exc.code
        print(json.dumps(diag, separators=(",", ":")), file=sys.stderr)
        raise SystemExit(1) from None
