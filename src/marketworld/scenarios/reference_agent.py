"""Small external JSONL agent for the batch runner's executable smoke example."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

PROTOCOLS = {"marketworld-decision-window-v1.1", "marketworld-decision-window-v2.1"}


def choose(request: dict[str, Any], policy: str) -> list[dict[str, Any]]:
    if policy == "hold" or request["round"] != 1:
        return []
    for instrument in request["observation"]["instruments"]:
        ask = instrument["best_ask"]
        if ask is not None and not instrument["trading_halted"]:
            return [{
                "kind": "submit", "order_id": "first-take",
                "instrument_id": instrument["instrument_id"],
                "side": "buy", "price_ticks": ask[0], "quantity": ask[1],
            }]
    return []


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", choices=("hold", "take-first"), default="hold")
    args = parser.parse_args(argv)
    for line in sys.stdin:
        request = json.loads(line)
        if request["protocol"] not in PROTOCOLS:
            raise ValueError("unsupported decision protocol")
        reply = {
            "protocol": request["protocol"],
            "round": request["round"],
            "observed_revision": request["observation"]["market_revision"],
            "actions": choose(request, args.policy),
        }
        print(json.dumps(reply, ensure_ascii=False, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
