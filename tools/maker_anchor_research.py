"""Preregistered public-only maker-anchor probe and actual full-world audit.
Run from an exact source checkout using PYTHONPATH=src; one process per world.
No simulator changes. Candidate option is passed ONLY when explicitly selected.
"""

from __future__ import annotations

import argparse
import importlib.util
import inspect
import json
import sys
import traceback
from collections import defaultdict
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from marketworld.scenarios.economic_trial import TrialBudget, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.storage.hybrid_recovery import _HybridReadStore

MANIFEST_PATH = Path(__file__).with_name("maker_anchor_research_manifest.json")
MANIFEST = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
MIN_DISCOUNT = MANIFEST["probe"]["minimum_ask_discount_bps"]
LAST_ENTRY = MANIFEST["probe"]["last_entry_round"]


def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(path):
    h = sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def save(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)


def gap_bps(price, ref):
    return None if price is None or not ref else (ref - price) * 10000 // ref


def make_action(kind, order_id, **values):
    return {"kind": kind, "order_id": order_id, **values}


class Probe:
    """Policy state contains only previously sent IDs and participant observations."""

    def __init__(self):
        self.attempts = {}
        self.sent = {}
        self.rejected = set()
        self.cancelled = set()

    def decide(self, request):
        n = request["round"]
        obs = request["observation"]
        quotes = {q["instrument_id"]: q for q in obs["instruments"]}
        positions = {p["instrument_id"]: p for p in obs["account"]["positions"]}
        fee = request["trading_rules"]["fee_bps"]
        lots = request["trading_rules"]["lot_sizes"]
        for receipt in request.get("previous_receipts", []):
            oid = self.sent.get(receipt["action_id"])
            if oid is not None and not receipt["accepted"]:
                self.rejected.add(oid)
            if receipt["accepted"] and receipt.get("cancelled_order_id"):
                self.cancelled.add(receipt["cancelled_order_id"])
        actions = []
        cap = request["max_actions"]

        def add(action):
            if len(actions) >= cap:
                return False
            self.sent[f"world-decision:{n}:{len(actions)}"] = action["order_id"]
            actions.append(action)
            return True

        for symbol, entry in sorted(self.attempts.items()):
            if entry["done"]:
                continue
            p = positions[symbol]
            q = quotes[symbol]
            if p["quantity"] == 0:
                if entry["sell_id"] is not None:
                    entry["done"] = True
                elif entry["buy_id"] in self.rejected or entry["buy_id"] in self.cancelled:
                    entry["done"] = True
                elif not entry["buy_cancel_requested"] and add(
                    make_action("cancel", entry["buy_id"])
                ):
                    entry["buy_cancel_requested"] = True
                continue
            # Entry actually visible in account. At most a single lot/share.
            if p["available_quantity"] >= 1 and not q["trading_halted"] and q["best_bid"]:
                oid = f"probe-sell-{symbol}-{n}"
                if add(
                    make_action(
                        "submit",
                        oid,
                        instrument_id=symbol,
                        side="sell",
                        price_ticks=q["best_bid"][0],
                        quantity=1,
                    )
                ):
                    entry["sell_id"] = oid
                    entry["sell_cancel_requested"] = False
            elif (
                p["reserved_quantity"] > 0
                and entry["sell_id"]
                and not entry["sell_cancel_requested"]
                and add(make_action("cancel", entry["sell_id"]))
            ):
                entry["sell_cancel_requested"] = True
        if n > LAST_ENTRY:
            return actions
        ref = dict(request["world"]["reference_ticks"])
        candidates = []
        for symbol, q in quotes.items():
            ask = q["best_ask"]
            bid = q["best_bid"]
            g = gap_bps(ask[0], ref[symbol]) if ask else None
            if (
                symbol not in self.attempts
                and q["last_trade_tick"] is None
                and not q["trading_halted"]
                and bid
                and ask
                and bid[0] <= ask[0]
                and min(bid[1], ask[1]) >= 1
                and lots[symbol] == 1
                and g is not None
                and g >= MIN_DISCOUNT
            ):
                candidates.append((g, symbol, ask[0]))
        cash = obs["account"]["available_cash_minor"]
        for _, symbol, price in sorted(candidates, key=lambda x: (-x[0], x[1])):
            cost = price + price * fee // 10000
            if cash < cost:
                continue
            oid = f"probe-buy-{symbol}-{n}"
            if not add(
                make_action(
                    "submit", oid, instrument_id=symbol, side="buy", price_ticks=price, quantity=1
                )
            ):
                break
            cash -= cost
            self.attempts[symbol] = {
                "buy_id": oid,
                "round": n,
                "sell_id": None,
                "done": False,
                "buy_cancel_requested": False,
                "sell_cancel_requested": False,
            }
        return actions


class Recorder:
    def __init__(self, kind, evidence):
        self.kind = kind
        self.probe = Probe()
        self.tape = evidence
        self.exogenous = sha256()
        self.first = None
        self.records = []
        self.actions = []
        self.fills = {}
        self.receipts = []
        self.fill_gap = False
        if kind == "momentum":
            path = Path(__file__).resolve().parents[1] / "examples/entrants/economic_baseline.py"
            spec = importlib.util.spec_from_file_location("ordinary_public_momentum", path)
            assert spec and spec.loader
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.ordinary = module.Baseline("momentum", 0)

    def __call__(self, req):
        n = req["round"]
        obs = req["observation"]
        ref = dict(req["world"]["reference_ticks"])
        assert n == len(self.records) + 1
        exogenous = {
            "world": req["world"],
            "public_sentiment_bps": req.get("public_sentiment_bps"),
            "profiles": req.get("public_company_profiles"),
            "reference_history": req.get("public_reference_history"),
        }
        self.exogenous.update(canonical(exogenous) + b"\n")
        if n == 1:
            bars = req["public_traded_history"]
            founders = set(ref)
            traded_symbols = {bar["symbol"] for bar in bars if bar["trade_count"] > 0}
            self.first = {
                "history_bars": len(bars),
                "history_bars_without_trades": sum(b["trade_count"] == 0 for b in bars),
                "never_traded_prehistory_symbols": sorted(founders - traded_symbols),
                "initial_cash_minor": obs["account"]["cash_minor"],
            }
        qs = []
        for q in obs["instruments"]:
            bid, ask = q["best_bid"], q["best_ask"]
            qs.append(
                {
                    "symbol": q["instrument_id"],
                    "reference": ref[q["instrument_id"]],
                    "bid": bid,
                    "ask": ask,
                    "ask_discount_bps": gap_bps(ask[0], ref[q["instrument_id"]]) if ask else None,
                    "last_trade_tick": q["last_trade_tick"],
                    "last_price_ticks": q["last_price_ticks"],
                    "halted": q["trading_halted"],
                }
            )
        if self.kind == "untraded-gap-probe":
            actions = self.probe.decide(req)
        elif self.kind == "cash":
            actions = []
        else:
            actions = self.ordinary.decide(req)["actions"]
        record = {
            "round": n,
            "tick": req["tick"],
            "quotes": qs,
            "account": obs["account"],
            "actions": actions,
            "previous_receipts": req.get("previous_receipts", []),
            "execution_updates": req.get("execution_updates", {}),
        }
        self.tape.write(canonical(record).decode() + "\n")
        self.tape.flush()
        self.records.append(record)
        self.actions.extend([(n, a) for a in actions])
        self.receipts.extend(record["previous_receipts"])
        self.fill_gap |= bool(record["execution_updates"].get("has_more", False))
        for f in record["execution_updates"].get("fills", []):
            self.fills[(f["sequence"], f["trade_index"])] = f
        return json.dumps(
            {
                "protocol": req["protocol"],
                "round": n,
                "observed_revision": obs["market_revision"],
                "actions": actions,
            },
            allow_nan=False,
        )


def durable_audit(world, report):
    db = world / "market.sqlite3"
    before = digest(db)
    fills = []
    entrant_actions = []
    action_count = 0
    all_trades = 0
    bg_trades = 0
    with closing(_HybridReadStore(db)) as store:
        if not store.verify_hash_chain("economic-trial"):
            raise ValueError("durable hash chain mismatch")
        for row in store.iter_timeline("economic-trial", include_trades=True):
            if row["event_type"] in ("submit_order", "cancel_order"):
                action_count += 1
                if row["participant_id"] == "entrant":
                    entrant_actions.append(
                        {
                            "action_id": row["action_id"],
                            "tick": row["tick"],
                            "accepted": row["accepted"],
                            "payload": row["payload"],
                        }
                    )
                for trade in row["trades"]:
                    all_trades += 1
                    if trade["buyer_id"] == "entrant" or trade["seller_id"] == "entrant":
                        buy = trade["buyer_id"] == "entrant"
                        fills.append(
                            {
                                "side": "buy" if buy else "sell",
                                "order_id": trade[
                                    "buy_order_id" if buy else "sell_order_id"
                                ].removeprefix("entrant:"),
                                "symbol": trade["instrument_id"],
                                "price": trade["price_ticks"],
                                "quantity": trade["quantity"],
                                "tick": trade["executed_at"],
                                "trade_id": trade["trade_id"],
                            }
                        )
                    else:
                        bg_trades += 1
    if before != digest(db):
        raise ValueError("audit modified database")
    if action_count != report["storage_profile"]["durable_submit_cancel_actions"]:
        raise ValueError("action count differs")
    if len(entrant_actions) != report["entrant_actions"]:
        raise ValueError("entrant action count differs")
    if (
        all_trades
        != report["traded_prehistory"]["trade_count"]
        + report["background_fills_on_actions"]
        + report["entrant_fills_on_actions"]
    ):
        raise ValueError("durable fill count differs")
    return {
        "database_sha256": before,
        "durable_action_count": action_count,
        "durable_trade_count": all_trades,
        "background_only_trade_count": bg_trades,
        "entrant_actions": entrant_actions,
        "entrant_fills": fills,
    }


def summarize(rec, report, audit):
    initial = rec.records[0]["quotes"]
    first = rec.first
    eligible = lambda q: (  # noqa: E731 - preserve preregistered AST
        q["last_trade_tick"] is None
        and not q["halted"]
        and q["bid"]
        and q["ask"]
        and q["ask_discount_bps"] is not None
        and q["ask_discount_bps"] >= MIN_DISCOUNT
    )
    qual = [q for q in initial if eligible(q)]
    probes = []
    funds = defaultdict(
        lambda: {
            "buy_qty": 0,
            "sell_qty": 0,
            "buy_notional": 0,
            "sell_notional": 0,
            "fees": 0,
            "buy_fills": [],
            "sell_fills": [],
        }
    )
    for f in audit["entrant_fills"]:
        row = funds[f["symbol"]]
        side = f["side"]
        v = f["price"] * f["quantity"]
        row[side + "_qty"] += f["quantity"]
        row[side + "_notional"] += v
        row["fees"] += v * 5 // 10000
        row[side + "_fills"].append(f)
    if rec.kind == "untraded-gap-probe":
        for n, a in rec.actions:
            if a["kind"] != "submit" or a["side"] != "buy":
                continue
            sym = a["instrument_id"]
            entry = next(q for q in rec.records[n - 1]["quotes"] if q["symbol"] == sym)
            following = next(q for q in rec.records[n]["quotes"] if q["symbol"] == sym)
            f = funds[sym]
            complete = f["buy_qty"] == f["sell_qty"] == 1
            net = f["sell_notional"] - f["buy_notional"] - f["fees"] if complete else None
            probes.append(
                {
                    "symbol": sym,
                    "entry_round": n,
                    "entry": entry,
                    "next_window": following,
                    "actual": f,
                    "complete_round_trip": complete,
                    "net_minor": net,
                    "next_window_sell_fill": complete
                    and f["sell_fills"][0]["tick"] == rec.records[n]["tick"],
                }
            )
    completed = [p for p in probes if p["complete_round_trip"]]
    totalbuy = sum(p["actual"]["buy_notional"] for p in completed)
    net = sum(p["net_minor"] for p in completed)
    return {
        "first": first,
        "initial_untraded_quotes": [q for q in initial if q["last_trade_tick"] is None],
        "initial_eligible_symbols": [q["symbol"] for q in qual],
        "probe_attempts": len(probes),
        "actual_complete_round_trips": len(completed),
        "positive_round_trips": sum(p["net_minor"] > 0 for p in completed),
        "next_window_sells": sum(p["next_window_sell_fill"] for p in completed),
        "net_completed_round_trip_minor": net,
        "gross_buy_completed_minor": totalbuy,
        "net_completed_round_trip_return": net / totalbuy if totalbuy else None,
        "filled_unclosed_symbols": [
            symbol for symbol, v in funds.items() if v["buy_qty"] != v["sell_qty"]
        ],
        "probe_details": probes,
        "observed_entrant_fill_count": len(rec.fills),
        "observed_fill_page_has_more": rec.fill_gap,
        "exogenous_observation_sha256": rec.exogenous.hexdigest(),
        "full_report_fields": {
            k: report.get(k)
            for k in (
                "public_projection_sha256",
                "recovery_verified",
                "state_fingerprint",
                "decision_windows",
                "entrant_actions",
                "entrant_accepted",
                "entrant_fills_on_actions",
                "background_submitted",
                "background_cancelled",
                "background_rejected",
                "background_fills_on_actions",
                "instrument_windows",
                "two_sided_instrument_windows",
                "missing_bid_windows",
                "missing_ask_windows",
                "empty_book_windows",
                "halted_instrument_windows",
                "terminal_liquidation",
                "independent_metrics",
                "evaluation_error",
                "database_bytes",
                "storage_profile",
                "resource_samples",
                "wall_seconds",
                "window_p95_ms",
                "window_p99_ms",
                "traded_prehistory",
            )
        },
    }


def run(args):
    if (
        args.scenario not in MANIFEST["scenes"]
        or args.seed not in MANIFEST["seeds"]
        or args.arm not in MANIFEST["arms"]
        or args.policy not in MANIFEST["policies"]
    ):
        raise ValueError("outside preregistered manifest")
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    save(
        root / "run-input.json",
        {
            "source": args.source,
            "manifest_sha256": digest(MANIFEST_PATH),
            "harness_sha256": digest(Path(__file__)),
            "scene": args.scenario,
            "seed": args.seed,
            "arm": args.arm,
            "policy": args.policy,
        },
    )
    w = MANIFEST["world"]
    world = root / "world"
    result = {
        "scene": args.scenario,
        "seed": args.seed,
        "arm": args.arm,
        "policy": args.policy,
        "status": "failed",
    }
    try:
        with (root / "public-tape.jsonl").open("x", encoding="utf-8") as tape:
            rec = Recorder(args.policy, tape)
            options = {
                k: w[k]
                for k in (
                    "background_group_traders",
                    "maker_policy",
                    "liquidity_profile",
                    "history_mode",
                    "range_codec",
                )
            }
            if args.arm != "legacy":
                if (
                    "maker_quote_anchor_policy"
                    not in inspect.signature(run_economic_trial).parameters
                ):
                    raise ValueError("candidate backend absent")
                options["maker_quote_anchor_policy"] = args.arm
            report = run_economic_trial(
                WorldConfig(
                    args.seed,
                    args.scenario,
                    firms=w["firms"],
                    background_traders=w["background_traders"],
                ),
                world,
                rec,
                budget=TrialBudget(
                    wall_seconds=w["wall_seconds"],
                    rss_bytes=w["rss_bytes"],
                    workspace_bytes=w["workspace_bytes"],
                ),
                **options,
            )
        if (
            report["status"] != "completed"
            or not report["recovery_verified"]
            or report["decision_windows"] != 180
            or report["traded_prehistory"]["history_days"] != 120
        ):
            raise ValueError("incomplete full-world acceptance")
        audit = durable_audit(world, report)
        save(root / "durable-audit.json", audit)
        result.update(summarize(rec, report, audit))
        result["status"] = "completed_verified"
    except Exception as exc:
        result.update(
            error_type=type(exc).__name__, error_message=str(exc), traceback=traceback.format_exc()
        )
        if (world / "failure.json").exists():
            result["world_failure"] = json.loads((world / "failure.json").read_text())
    save(root / "result.json", result)
    print(
        json.dumps(
            {
                k: result.get(k)
                for k in (
                    "scene",
                    "seed",
                    "arm",
                    "policy",
                    "status",
                    "error_message",
                    "probe_attempts",
                    "actual_complete_round_trips",
                    "positive_round_trips",
                    "net_completed_round_trip_minor",
                )
            }
        ),
        flush=True,
    )
    return int(result["status"] != "completed_verified")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--scenario", required=True)
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--arm", required=True)
    p.add_argument("--policy", required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--source", required=True)
    sys.exit(run(p.parse_args()))


if __name__ == "__main__":
    main()
