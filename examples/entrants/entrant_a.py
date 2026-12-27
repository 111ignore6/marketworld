"""Entrant A: bounded, price-history mean reversion; JSONL only."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from collections import defaultdict, deque
from typing import Any

PROTOCOLS = {"marketworld-decision-window-v1.1", "marketworld-decision-window-v2.1"}


class Policy:
    def __init__(self) -> None:
        self.prices: dict[str, deque[int]] = defaultdict(lambda: deque(maxlen=8))
        # Position changes are conservative estimates from our own previous intents.
        # A buy intent consumes capacity even if the resulting order is rejected.
        self.acquisition_budget: dict[str, int] = defaultdict(int)
        self.last_round = 0

    def respond(self, request: dict[str, Any]) -> dict[str, Any]:
        protocol = request["protocol"]
        if protocol not in PROTOCOLS:
            raise ValueError("unsupported protocol")
        round_number = request["round"]
        if type(round_number) is not int or round_number <= self.last_round:
            raise ValueError("round must increase")
        self.last_round = round_number
        maximum = request["max_actions"]
        if type(maximum) is not int or maximum < 0:
            raise ValueError("invalid action limit")
        observation = request["observation"]
        actions: list[dict[str, Any]] = []
        # No private files, account outside own observation, or future data.
        for item in sorted(observation["instruments"], key=lambda x: x["instrument_id"]):
            if len(actions) >= min(maximum, 4):
                break
            if item["trading_halted"]:
                continue
            bid, ask = item["best_bid"], item["best_ask"]
            if not bid or not ask:
                continue
            b, a = bid[0], ask[0]
            if not (type(b) is int and type(a) is int and 0 < b <= a):
                continue
            key = item["instrument_id"]
            mid = (a + b) // 2
            history = self.prices[key]
            anchor = statistics.median(history) if history else mid
            history.append(mid)
            # Maximum four net acquisition intents per instrument; a later sell is
            # attempted only after at least one buy intent. One-lot crossing avoids
            # constructing accumulating quote ladders. No dependence on hidden fields.
            if round_number == 1 and self.acquisition_budget[key] == 0:
                side, px = "buy", a  # small initial inventory probe
            elif len(history) >= 3 and a < anchor and self.acquisition_budget[key] < 4:
                side, px = "buy", a
            elif len(history) >= 3 and b > anchor and self.acquisition_budget[key] > 0:
                side, px = "sell", b
            else:
                continue
            digest = hashlib.sha256(f"entrant-a:{round_number}:{key}:{side}".encode()).hexdigest()[
                :24
            ]
            actions.append(
                {
                    "kind": "submit",
                    "order_id": "ea-" + digest,
                    "instrument_id": key,
                    "side": side,
                    "price_ticks": px,
                    "quantity": 1,
                }
            )
            self.acquisition_budget[key] += 1 if side == "buy" else -1
        return {
            "protocol": protocol,
            "round": round_number,
            "observed_revision": observation["market_revision"],
            "actions": actions,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", action="store_true", required=True)
    parser.parse_args()
    policy = Policy()
    for line in sys.stdin.buffer:
        request = json.loads(line)
        if request.get("type") == "completed":
            break
        print(
            json.dumps(policy.respond(request), separators=(",", ":"), allow_nan=False), flush=True
        )


if __name__ == "__main__":
    main()
