"""Independent public-JSONL entrant: bounded, inventory-aware mean reversion."""

import json
import sys
from collections import deque

PROTOCOLS = {"marketworld-decision-window-v1.1", "marketworld-decision-window-v2.1"}


def quote(value):
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        p, q = value[:2]
        if type(p) is int and type(q) is int and p > 0 and q > 0:
            return p, q
    return None


class Entrant:
    def __init__(self):
        self.prices = {}
        self.initial_inventory = {}
        self.opened = {}
        self.pending = {}
        self.last_round = 0
        self.counter = 0

    def reply(self, request):
        protocol = request["protocol"]
        if protocol not in PROTOCOLS:
            raise ValueError("unsupported protocol")
        rnd = request["round"]
        obs = request["observation"]
        rev = obs["market_revision"]
        if type(rnd) is not int or rnd <= self.last_round:
            raise ValueError("non-monotonic round")
        self.last_round = rnd
        account = obs["account"]
        cash = account["available_cash_minor"]
        positions = {p["instrument_id"]: p for p in account["positions"]}
        total = {s: p["quantity"] for s, p in positions.items()}
        actions = []
        cap = max(0, min(request["max_actions"], 4))

        # Cross one quoted unit at a time. If inventory did not move by the
        # next observation, conservatively cancel before trading that asset.
        # Do not infer fills from order submissions or V2.1 fill-feed backlog.
        blocked_symbols = set()
        for sym, (oid, old_qty) in sorted(self.pending.items()):
            if total.get(sym, 0) == old_qty:
                blocked_symbols.add(sym)
                if len(actions) >= cap:
                    continue
                actions.append({"kind": "cancel", "order_id": oid})
            self.pending.pop(sym, None)
        for instrument in obs["instruments"]:
            sym = instrument["instrument_id"]
            quantity = total.get(sym, 0)
            available = positions.get(sym, {}).get("available_quantity", 0)
            initial = self.initial_inventory.setdefault(sym, quantity)
            tilt = quantity - initial
            if tilt:
                self.opened.setdefault(sym, rnd)
            else:
                self.opened.pop(sym, None)
            bid = quote(instrument.get("best_bid"))
            ask = quote(instrument.get("best_ask"))
            history = self.prices.setdefault(sym, deque(maxlen=8))
            if not bid or not ask or instrument.get("trading_halted") or bid[0] > ask[0]:
                continue
            previous_count = len(history)
            previous_sum = sum(history)
            history.append(bid[0] + ask[0])
            if (
                len(actions) >= cap
                or previous_count < 2
                or sym in blocked_symbols
                or sym in self.pending
            ):
                continue
            # Compare executable quotes against lagged midpoint mean.
            # Integers represent 2*price, avoiding rounding/float dependence.
            margin = max(1, (ask[0] - bid[0]) // 2)
            cheap = 2 * ask[0] * previous_count < previous_sum - margin * previous_count
            dear = 2 * bid[0] * previous_count > previous_sum + margin * previous_count
            aged = rnd - self.opened.get(sym, rnd) >= 5
            recovering = tilt < 0 and (cheap or aged)
            reducing = tilt > 0 and (dear or aged)
            if recovering or (tilt == 0 and cheap):
                side, price = "buy", ask[0]
                # Reserve a 2% conservative fee cushion; actual gateway is
                # authoritative and may reject at different fee rates.
                cost = price + max(1, (price + 49) // 50)
                if cash < cost:
                    continue
                cash -= cost
            elif reducing or (tilt == 0 and dear):
                side, price = "sell", bid[0]
                if available < 1:
                    continue
            else:
                continue
            self.counter += 1
            oid = f"mr-{rnd}-{self.counter}"
            self.pending[sym] = (oid, quantity)
            actions.append(
                {
                    "kind": "submit",
                    "order_id": oid,
                    "instrument_id": sym,
                    "side": side,
                    "price_ticks": price,
                    "quantity": 1,
                }
            )
        return {"protocol": protocol, "round": rnd, "observed_revision": rev, "actions": actions}


def main():
    agent = Entrant()
    for line in sys.stdin.buffer:
        request = json.loads(line)
        if request.get("type") == "completed":
            return
        print(json.dumps(agent.reply(request), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
