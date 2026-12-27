"""Seven deterministic public-window baselines for synthetic economic trials.

Only stdin JSONL, explicit independent policy seed, and Python standard library.
These are reproducible benchmark comparators, not real-world investment advice.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import defaultdict, deque

PROTOCOL = "marketworld-economic-window-v1"
STRATEGIES = ("cash", "buy-hold", "equal-weight", "random", "momentum", "mean-reversion",
              "fundamental")
BPS = 10_000
REBALANCE = 6
BUILD_WINDOWS = 30
LOOKBACK = 12
MIN_OBSERVATIONS = 6
INVESTMENT_BPS = 9000


def _integer(value, *, minimum=0, maximum=None):
    if type(value) is not int or value < minimum or maximum is not None and value > maximum:
        raise ValueError("invalid public integer")
    return value


def _quote(value):
    if value is None:
        return None
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError("invalid public quote")
    return _integer(value[0], minimum=1), _integer(value[1], minimum=1)


def _cost(price, quantity, fee_bps):
    notional = price * quantity
    return notional + (notional * fee_bps) // BPS


def _affordable(cash, price, limit, lot, fee):
    """Exact integer reservation upper bound, including floor-rounded fee."""
    low, high = 0, limit // lot
    while low < high:
        middle = (low + high + 1) // 2
        if _cost(price, middle * lot, fee) <= cash:
            low = middle
        else:
            high = middle - 1
    return low * lot


class Baseline:
    def __init__(self, strategy, policy_seed):
        if strategy not in STRATEGIES:
            raise ValueError("unknown baseline strategy")
        self.strategy = strategy
        self.rng = random.Random(_integer(policy_seed))
        self.round = 0
        self.quote_history = defaultdict(lambda: deque(maxlen=LOOKBACK + 1))
        self.disclosures = {}
        self.shares = {}
        self.initial_cash = None
        self.buy_hold_targets = {}
        self.targets = {}
        self.pending_order_ids = []

    def _rules(self, request, symbols):
        rules = request.get("trading_rules")
        if rules is None:
            # The documented old economic-window-v1 contract fixes these values.
            return 5, dict.fromkeys(symbols, 1)
        fee = _integer(rules["fee_bps"], maximum=BPS)
        lots = rules["lot_sizes"]
        if set(lots) != set(symbols):
            raise ValueError("public rules do not cover observed instruments")
        return fee, {s: _integer(lots[s], minimum=1) for s in symbols}

    def _signals(self, number, quotes):
        signals = {}
        for symbol, (bid, ask, halted) in quotes.items():
            if halted or bid is None or ask is None or bid[0] > ask[0]:
                continue
            mid2 = bid[0] + ask[0]  # doubled observable quote midpoint, not a trade
            history = self.quote_history[symbol]
            prior = [v for seen, v in history if number - LOOKBACK <= seen < number]
            if self.strategy == "momentum" and len(prior) >= MIN_OBSERVATIONS:
                signals[symbol] = (mid2 - prior[0]) * BPS // prior[0]
            elif self.strategy == "mean-reversion" and len(prior) >= MIN_OBSERVATIONS:
                total = sum(prior)
                signals[symbol] = (total - mid2 * len(prior)) * BPS // total
            elif self.strategy == "fundamental" and symbol in self.disclosures:
                report = self.disclosures[symbol]
                shares = self.shares.get(symbol)
                if shares:
                    # Transparent comparator, not the world's private generator:
                    # relative book-plus-earnings yield, not private generator
                    # valuation. Rank positive claims cross-sectionally.
                    value = report["book_equity_minor"] + 20 * report["income_minor"]
                    signals[symbol] = value * BPS // (shares * ask[0])
            history.append((number, mid2))
        return signals

    def decide(self, request):
        if request["protocol"] != PROTOCOL:
            raise ValueError("unsupported economic protocol")
        number = _integer(request["round"], minimum=1)
        if number != self.round + 1:
            raise ValueError("nonsequential decision window")
        self.round = number
        obs = request["observation"]
        cap = _integer(request["max_actions"], maximum=16)
        account = obs["account"]
        quotes = {
            item["instrument_id"]: (
                _quote(item["best_bid"]), _quote(item["best_ask"]), item["trading_halted"],
            )
            for item in obs["instruments"]
        }
        symbols = sorted(quotes)
        if not symbols or len(symbols) != len(obs["instruments"]):
            raise ValueError("duplicate or empty instrument list")
        fee, lots = self._rules(request, symbols)
        cash = _integer(account["available_cash_minor"])
        settled_cash = _integer(account["cash_minor"])
        reserved_cash = _integer(account["reserved_cash_minor"])
        if cash + reserved_cash != settled_cash:
            raise ValueError("inconsistent own account cash")
        positions = dict.fromkeys(symbols, 0)
        available = dict.fromkeys(symbols, 0)
        for item in account["positions"]:
            symbol = item["instrument_id"]
            positions[symbol] = _integer(item["quantity"])
            available[symbol] = _integer(item["available_quantity"], maximum=positions[symbol])
        if self.initial_cash is None:
            self.initial_cash = settled_cash
        marks = {s: _integer(v, minimum=1) for s, v in request["world"]["reference_ticks"]}
        for profile in request.get("public_company_profiles", []):
            self.shares[profile["symbol"]] = _integer(profile["shares"], minimum=1)
        for report in request["world"]["disclosures"]:
            if report["published_day"] > request["world"]["day"]:
                raise ValueError("future disclosure in public request")
            self.disclosures[report["symbol"]] = report
        signals = self._signals(number, quotes)

        def response(actions):
            return {"protocol": PROTOCOL, "round": number,
                    "observed_revision": obs["market_revision"], "actions": actions}

        if self.strategy == "cash" or not cap:
            return response([])
        if reserved_cash or any(available[s] < positions[s] for s in symbols):
            # Normally fully marketable top-of-book orders do not rest.
            # Never self-cross or assume a pending reservation was released.
            actions = [{"kind": "cancel", "order_id": oid}
                       for oid in self.pending_order_ids[:cap]]
            return response(actions)
        self.pending_order_ids = []
        if self.strategy == "buy-hold":
            if number > BUILD_WINDOWS:
                return response([])
            allocation = self.initial_cash * INVESTMENT_BPS // (BPS * len(symbols))
            for symbol in symbols:
                _, ask, halted = quotes[symbol]
                if symbol not in self.buy_hold_targets and ask is not None and not halted:
                    self.buy_hold_targets[symbol] = _affordable(
                        allocation, ask[0], allocation // ask[0], lots[symbol], fee,
                    )
            self.targets = self.buy_hold_targets.copy()
        elif (number - 1) % REBALANCE == 0:
            # Valuations size portfolio targets; orders are always at actual
            # observed best bid/ask only. Missing valued positions are not zero.
            valuation = {}
            for s in symbols:
                bid, ask, halted = quotes[s]
                if bid is not None and ask is not None and not halted and bid[0] <= ask[0]:
                    valuation[s] = (bid[0] + ask[0]) // 2
                elif s in marks:
                    valuation[s] = marks[s]
            if any(positions[s] and s not in valuation for s in symbols):
                return response([])
            equity = settled_cash + sum(positions[s] * valuation.get(s, 0) for s in symbols)
            count = max(1, (len(symbols) + 2) // 3)
            if self.strategy == "equal-weight":
                selected = symbols
                self.targets = {}
            elif self.strategy == "random":
                selected = self.rng.sample(symbols, count)
                self.targets = {}
            else:
                selected = sorted(
                    (s for s in signals if signals[s] > 0),
                    key=lambda s: (-signals[s], s),
                )[:count]
                # Unknown signal means unchanged holdings, not a forced exit.
                self.targets = {s: positions[s] for s in symbols if s not in signals}
            for s in symbols:
                if s in selected and s in valuation:
                    target_value = equity * INVESTMENT_BPS // (BPS * len(selected))
                    lot = lots[s]
                    self.targets[s] = (target_value // valuation[s] // lot) * lot
                elif s not in self.targets:
                    self.targets[s] = 0

        # Sell first, but never spend assumed proceeds in the same decision.
        # Priority rotates so max_actions does not favor low symbols forever.
        offset = (number - 1) % len(symbols)
        ordered = symbols[offset:] + symbols[:offset]
        actions = []
        for side in ("sell", "buy"):
            if self.strategy == "buy-hold" and side == "sell":
                continue
            for s in ordered:
                if len(actions) == cap:
                    break
                bid, ask, halted = quotes[s]
                best = ask if side == "buy" else bid
                if (halted or best is None or s not in self.targets
                        or (bid is not None and ask is not None and bid[0] > ask[0])):
                    continue
                held, target = positions[s], self.targets[s]
                difference = target - held if side == "buy" else held - target
                limit = min(best[1], max(0, difference))
                lot = lots[s]
                if side == "sell":
                    quantity = min(limit, available[s]) // lot * lot
                else:
                    quantity = _affordable(cash, best[0], limit, lot, fee)
                if not quantity:
                    continue
                order_id = f"baseline-{self.strategy}-{number}-{len(actions)}"
                if side == "buy":
                    cash -= _cost(best[0], quantity, fee)
                actions.append({
                    "kind": "submit", "order_id": order_id, "instrument_id": s,
                    "side": side, "price_ticks": best[0], "quantity": quantity,
                })
                self.pending_order_ids.append(order_id)
        return response(actions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strategy", required=True, choices=STRATEGIES)
    parser.add_argument("--policy-seed", required=True, type=int,
                        help="independent comparator RNG seed, never the private world seed")
    args = parser.parse_args()
    baseline = Baseline(args.strategy, args.policy_seed)
    for line in sys.stdin:
        reply = baseline.decide(json.loads(line))
        print(json.dumps(reply, separators=(",", ":"), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
