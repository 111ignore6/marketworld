"""Trusted-local MarketWorld participant-only adapter (source-only).

The SDK owns transport and receipt verification. This module never reads host
files, quotes from later windows, future nominal information, or other agents.
No network calls beyond sdk.open/next_window/submit/finish. Freeze exact source
hashes externally before execution. Never run this program merely to test it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import types
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

LIMITATION = "No wire field supplies explicit, valid, issuer-level directional fact; no directional fact mapped."
TRACE_VERSION = "marketworld-endogenous-local-policy-trace-v1"
CONTROL_DOMAIN = b"marketworld-random-control-v1\0seed-commitment\0"


class AdapterError(ValueError):
    pass


def require(ok: Any, msg: str) -> None:
    if not ok:
        raise AdapterError(msg)


def integer(v: Any, minimum: int = 0) -> bool:
    return type(v) is int and v >= minimum


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def exact_file(path: Path, expected: str) -> bytes:
    require(not path.is_symlink(), "source symlink refused")
    p = path.lstat()
    require(not (getattr(p, "st_file_attributes", 0) & 0x400), "source reparse point refused")
    data = path.read_bytes()
    require(type(expected) is str and len(expected) == 64 and digest_bytes(data) == expected, "source hash mismatch")
    return data


def load_exact(name: str, raw: bytes, path: Path) -> types.ModuleType:
    require(name not in sys.modules, "duplicate source module")
    m = types.ModuleType(name)
    m.__file__ = str(path)
    sys.modules[name] = m
    exec(compile(raw, str(path), "exec"), m.__dict__)
    return m


def check_key(v: Any) -> str:
    require(type(v) is str and bool(v) and len(v) <= 96 and not any(c.isspace() for c in v), "invalid identifier")
    return v


def quote_side(v: Any) -> tuple[int | None, int | None]:
    """MarketSnapshot.best_bid/best_ask: current first FIFO price/quantity."""
    if v is None:
        return None, None
    require(type(v) in (tuple, list) and len(v) == 2
            and all(integer(x, 1) and x <= 2**31 - 1 for x in v), "invalid first FIFO quote")
    return v[0], v[1]


def unique_dict(rows: Any, key: str) -> dict[str, dict[str, Any]]:
    require(type(rows) in (list, tuple), "invalid row list")
    result = {}
    for r in rows:
        require(type(r) is dict and key in r, "missing row identifier")
        k = check_key(r[key])
        require(k not in result, "duplicate row identifier")
        result[k] = r
    return result


class History:
    """Calendar-aligned actual closes. No imputed marks, no carry-forward."""

    def __init__(self, history: dict[str, Any]) -> None:
        require(history.get("history_sessions") == 120, "history length differs")
        source = history["traded_history"]
        require(type(source) is list, "invalid history rows")
        bars: dict[tuple[str, int], int | None] = {}
        symbols = set()
        for row in source:
            require(type(row) is dict, "history bar not a record")
            sym = check_key(row["symbol"])
            day, count, quantity, close = row["day"], row["trade_count"], row["volume"], row["close_ticks"]
            require(type(day) is int and -120 <= day <= -1 and integer(count) and integer(quantity), "bar chronology/volume invalid")
            require((count > 0 and quantity > 0 and integer(close, 1))
                    or (count == 0 and quantity == 0 and close is None), "bar trade/close inconsistency")
            require((sym, day) not in bars, "duplicated history bar")
            bars[sym, day] = close
            symbols.add(sym)
        require(len(symbols) == 20 and len(bars) == 120 * len(symbols), "incomplete history universe")
        self.symbols = tuple(sorted(symbols))
        self.closes = {s: [bars[s, d] for d in range(-120, 0)] for s in self.symbols}
        self.digest = history["history_sha256"]
        self.completed_days = 0
        self.prior_hash: str | None = None

    def update(self, w: dict[str, Any]) -> None:
        # At decision n, day d=(n-1)//6. The prior map has its source boundary
        # at tick 120 + 24*d; only a print in that exact completed day is a
        # close. The map is reused during that day; append only once.
        n = w["round"]
        d = (n - 1) // 6
        prior = w["prior_traded_closes"]
        boundary = 120 + d * 24
        require(type(prior) is dict and set(prior) == {"market_window", "boundary", "mapping", "sha256"}
                and prior["market_window"] == 1 + d * 24 and prior["boundary"] == boundary,
                "prior-close boundary differs")
        mapping = prior["mapping"]
        require(type(mapping) is dict and set(mapping) == set(self.symbols)
                and digest_bytes(canonical(mapping)) == prior["sha256"], "prior-close map not verified")
        if d == self.completed_days and self.prior_hash is not None:
            require(prior["sha256"] == self.prior_hash, "prior-close changed within day")
            return
        require(d == self.completed_days + 1 or (d == self.completed_days == 0 and self.prior_hash is None),
                "skipped or duplicated completed formal day")
        vals = {}
        for sym, row in mapping.items():
            require(type(row) is dict and set(row) == {"price_ticks", "last_trade_tick", "completed_through_tick"}
                    and row["completed_through_tick"] == boundary, "bad prior-close row")
            t, price = row["last_trade_tick"], row["price_ticks"]
            require((t is None and price is None) or
                    (integer(t, 0) and t <= boundary and integer(price, 1)), "invalid actual print")
            if d == 0:
                # Last history session is one tick. History may contain null
                # despite a stale earlier prior print, which is not a close.
                if t == boundary:
                    require(price == self.closes[sym][-1], "history-close actual print mismatch")
                else:
                    require(self.closes[sym][-1] is None, "history-close missing actual print")
            else:
                vals[sym] = price if t is not None and boundary - 23 <= t <= boundary else None
        if d:
            for sym in self.symbols:
                self.closes[sym].append(vals[sym])
            self.completed_days = d
        self.prior_hash = prior["sha256"]


class Normalizer:
    def __init__(self, opened: dict[str, Any]) -> None:
        c = opened["contract"]
        require(type(c) is dict and c["decisions"] == 180 and c["market_windows"] == 720, "unsupported committed clock")
        fee = c["fee_execution"]
        require(type(fee) is dict and fee["fee_bps"] == 5 and fee["fee_denominator"] == 10000
                and fee["reserve_rule"] == "unit-share-ceil-v1", "unsupported fee/tick contract")
        self.history = History(opened["history"])
        self.round = 0
        self.sectors: dict[str, str | None] | None = None

    def view(self, raw: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        w, fee = raw["window"], raw["execution_fee_state"]
        n = w["round"]
        require(integer(n, 1) and n == self.round + 1 and n <= 180
                and w["tick"] == 121 + 4 * (n - 1) and w["market_window"] == 1 + 4 * (n - 1),
                "verified sequential decision coordinate differs")
        require(w["max_actions"] == 16 and w["trading_rules"]["fee_bps"] == 5
                and w["trading_rules"]["fee_policy"] == "account-carry-fee-v1"
                and w["trading_rules"]["lot_sizes"] == dict.fromkeys(self.history.symbols, 1),
                "unsupported fee/action/lot rules")
        o = w["observation"]
        rev = o["market_revision"]
        require(integer(rev) and rev == fee["market_revision"] and o["current_tick"] == w["tick"], "origin coordinate differs")
        if n == 1:
            anchor = w["public_history"]
            require(anchor["route"] == "/history" and anchor["history_sha256"] == self.history.digest
                    and anchor["sessions"] == 120, "public history anchor differs")
        self.history.update(w)
        profiles = unique_dict(w["public_company_profiles"], "symbol")
        require(set(profiles) == set(self.history.symbols), "issuer universe differs")
        sectors = {s: profiles[s]["industry"] for s in profiles}
        require(all(v is None or (type(v) is str and bool(v)) for v in sectors.values()), "invalid sector")
        if self.sectors is None:
            self.sectors = sectors
        else:
            require(sectors == self.sectors, "issuer sector changed")
        instruments = unique_dict(o["instruments"], "instrument_id")
        require(set(instruments) == set(self.history.symbols), "quote universe differs")
        a = o["account"]
        cash, av, reserved = a["cash_minor"], a["available_cash_minor"], a["reserved_cash_minor"]
        require(all(integer(x) for x in (cash, av, reserved)) and av + reserved == cash, "unreconciled cash")
        pos, own = unique_dict(a["positions"], "instrument_id"), unique_dict(w["own_orders"], "order_id")
        require(set(pos) <= set(instruments), "position symbol unknown")
        positions, r_positions = [], []
        for s, row in sorted(pos.items()):
            qty, res, available = row["quantity"], row["reserved_quantity"], row["available_quantity"]
            require(all(integer(x) for x in (qty, res, available)) and res + available == qty,
                    "own holding quantities differ")
            positions.append({"instrument_id": s, "quantity": qty, "available_quantity": available})
            r_positions.append({"instrument_id": s, "quantity": qty, "reserved_quantity": res})
        live = []
        r_live = []
        for oid, row in sorted(own.items()):
            require(row["instrument_id"] in instruments and integer(row["remaining_quantity"], 1)
                    and row["current_tick"] == w["tick"] and row["market_revision"] == rev,
                    "own order not from current observation")
            live.append({"instrument_id": row["instrument_id"], "order_id": oid})
            r_live.append({"instrument_id": row["instrument_id"], "order_id": oid})
        out, r_out = [], []
        for s, row in sorted(instruments.items()):
            bid, bq = quote_side(row["best_bid"])
            ask, aq = quote_side(row["best_ask"])
            halted = row["trading_halted"]
            require(type(halted) is bool, "invalid trading halt flag")
            r_bid, r_ask = (None if bid is None else [bid, bq]), (None if ask is None else [ask, aq])
            if halted:
                # Halted quotes are not executable. Keep raw value in full
                # SDK trace, but never expose them as executable to A/B.
                bid = bq = ask = aq = None
            out.append({"instrument_id": s, "bid_ticks": bid, "bid_fifo_quantity": bq or 0,
                        "ask_ticks": ask, "ask_fifo_quantity": aq or 0,
                        "traded_closes_ticks": list(self.history.closes[s]), "sector": sectors[s]})
            r_out.append({"instrument_id": s, "best_bid": r_bid,
                          "best_ask": r_ask, "trading_halted": halted})
        self.round = n
        # No directional issuer fact with explicit direction and validity exists
        # in this frozen contract. News/own facts recorded in raw SDK trace only.
        common = {"round": n, "total_rounds": 180, "max_actions": 16, "fee_bps": 5,
                  "fee_denominator": 10000, "cash_minor": cash, "available_cash_minor": av}
        normalized = {**common, "instruments": out, "positions": positions, "active_orders": live,
                      "active_directional_facts": []}
        r = {"round": n, "max_actions": 16, "observation": {"market_revision": rev,
                "account": {"cash_minor": cash, "available_cash_minor": av, "positions": r_positions},
                "instruments": r_out}, "public_company_profiles": [
                    {"symbol": s, "industry": sectors[s]} for s in self.history.symbols],
             "own_orders": r_live}
        return normalized, r


def b_frame(policy: Any, view: dict[str, Any]) -> Any:
    return policy.Frame(
        view["round"], view["total_rounds"], view["max_actions"], view["fee_bps"],
        view["cash_minor"], view["available_cash_minor"],
        tuple(policy.Quote(x["instrument_id"], x["bid_ticks"], x["ask_ticks"],
                           x["bid_fifo_quantity"] or None, x["ask_fifo_quantity"] or None)
              for x in view["instruments"]),
        tuple(policy.Position(x["instrument_id"], x["quantity"], x["quantity"]-x["available_quantity"])
              for x in view["positions"]),
        tuple(policy.OwnOrder(x["order_id"], x["instrument_id"]) for x in view["active_orders"]),
        (),  # no mapped explicit adverse facts, as documented
    )


def check_actions(actions: Any, max_actions: int) -> list[dict[str, Any]]:
    require(type(actions) is list and len(actions) <= max_actions, "invalid policy action count/type")
    # SDK and actual engine independently validate action details and receipts.
    # No adapter edits to action ids/prices/quantity or policy decisions.
    require(all(type(x) is dict for x in actions), "invalid action record")
    return actions


class TraceWriter:
    def __init__(self, file: Path, secrets: list[bytes]) -> None:
        self.file = file.open("xb")
        self.secrets = [x for x in secrets if x]
        self.digest = hashlib.sha256()
        self.rows = 0
    def write(self, obj: Any) -> None:
        raw = canonical(obj) + b"\n"
        require(not any(s in raw for s in self.secrets), "credential accidentally reached trace")
        self.file.write(raw)
        self.file.flush()
        self.digest.update(raw)
        self.rows += 1
    def close(self) -> None:
        self.file.close()
    def sha(self) -> str:
        return self.digest.hexdigest()


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Frozen participant-only local runner (calls actual SDK only when explicitly launched)")
    for n in ("sdk-adapter", "base-sdk", "policy", "trace", "selector-trace", "status"):
        p.add_argument("--"+n, type=Path, required=True)
    for n in ("sdk-adapter-sha256", "base-sdk-sha256", "policy-sha256"):
        p.add_argument("--"+n, required=True)
    p.add_argument("--entrant", choices=("A","B","HOLD","RANDOM"), required=True)
    p.add_argument("--control-key", type=Path)
    p.add_argument("--control-key-commitment")
    return p


def main() -> int:
    args = parser().parse_args()
    adapter = exact_file(args.sdk_adapter, args.sdk_adapter_sha256)
    base = exact_file(args.base_sdk, args.base_sdk_sha256)
    praw = exact_file(args.policy, args.policy_sha256)
    key = None
    if args.entrant == "RANDOM":
        require(args.control_key is not None and args.control_key_commitment is not None,
                "R control needs frozen key commitment")
        key = args.control_key.read_bytes()
        require(len(key) == 32 and digest_bytes(CONTROL_DOMAIN + key) == args.control_key_commitment,
                "R key commitment differs")
    else:
        require(args.control_key is None and args.control_key_commitment is None, "unexpected control key")
    bearer = os.environ.get("MW_PRODUCT_ENTRANT_TOKEN", "").encode()
    require(bool(bearer), "missing scoped bearer")
    secrets = [bearer]
    if key is not None:
        secrets.extend((key, key.hex().encode(), __import__("base64").b64encode(key)))
    sdk_trace = TraceWriter(args.trace, secrets)
    policy_trace = TraceWriter(args.selector_trace, secrets)
    phase = "source"
    completed = 0
    terminal_ack = False
    code = 1
    err = None
    try:
        sdk_mod = load_exact("_mw_frozen_participant_sdk_adapter", adapter, args.sdk_adapter)
        SDK = sdk_mod.load_sdk_bytes(base)
        policy = load_exact("_mw_frozen_independent_policy", praw, args.policy)
        b = policy.Policy() if args.entrant == "B" else None
        control = policy.RandomControl(key, args.control_key_commitment) if args.entrant == "RANDOM" else None
        h = policy.HoldControl() if args.entrant == "HOLD" else None
        policy_trace.write({"kind":"start","version":TRACE_VERSION,"entrant":args.entrant,
                            "policy_sha256":args.policy_sha256,"sdk_adapter_sha256":args.sdk_adapter_sha256,
                            "base_sdk_sha256":args.base_sdk_sha256,"control_key_commitment":args.control_key_commitment,
                            "directional_fact_limitation":LIMITATION})
        def logger(kind: str, **data: Any) -> None:
            sdk_trace.write({"kind": kind, **data})  # old wire parser exact format
        phase = "open"
        with SDK.from_env(logger=logger) as sdk:
            opened = sdk.open()
            norm = Normalizer(opened)
            for _ in range(180):
                phase = "window"
                raw = sdk.next_window()
                phase = "select"
                t = time.perf_counter_ns()
                view, feasibility = norm.view(raw)
                rationale = None
                if args.entrant == "A":
                    normalized = view
                    actions = policy.choose_actions(view)
                elif args.entrant == "B":
                    frame = b_frame(policy, view)
                    normalized = asdict(frame)
                    actions = b.choose(frame)
                elif args.entrant == "HOLD":
                    normalized = {"round":view["round"],"observed_revision":feasibility["observation"]["market_revision"]}
                    actions, rationale = h.choose(normalized)
                else:
                    normalized = feasibility
                    actions, rationale = control.choose(feasibility)
                actions = check_actions(actions, view["max_actions"])
                elapsed = time.perf_counter_ns() - t
                phase = "submit"
                # Apply exact SDK submission first. Logging of extra normalized
                # trace occurs after the deadline-sensitive submission.
                admitted = sdk.submit(actions, reason=args.entrant + "-frozen-policy")
                completed += 1
                policy_trace.write({"kind":"verified_window","round":completed,"value":raw})
                policy_trace.write({"kind":"selection","round":completed,"normalized":normalized,
                                    "actions":actions,"rationale":rationale,"admission":admitted,
                                    "normalize_and_select_elapsed_ns":elapsed})
            phase = "terminal"
            result = sdk.finish()
            terminal_ack = result["ack"]["status"] == "acknowledged"
            require(terminal_ack, "SDK completion without ACK")
            policy_trace.write({"kind":"verified_terminal","value":result})
            phase = "complete"
            code = 0
    except BaseException as exc:
        # Never print arbitrary exception detail which could contain tokens.
        err = type(exc).__name__
    finally:
        sdk_trace.close()
        policy_trace.close()
        status = {"version":TRACE_VERSION,"status":"complete" if code==0 else "failed",
                  "entrant":args.entrant,"phase":phase,"failure_class":err,
                  "sdk_trace_sha256":sdk_trace.sha(),"selector_trace_sha256":policy_trace.sha(),
                  "sdk_rows":sdk_trace.rows,"selector_rows":policy_trace.rows,
                  "admitted_decisions":completed,"terminal_ack":terminal_ack,
                  "policy_sha256":args.policy_sha256,"directional_fact_mapping":"unmapped-no-inference",
                  "ranking_eligible":False}
        with args.status.open("xb") as f:
            f.write(canonical(status))
    return code


if __name__ == "__main__":
    raise SystemExit(main())

