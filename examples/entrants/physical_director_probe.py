"""Frozen public-only comparator: buy-hold then reduce adverse disclosed sector."""
from __future__ import annotations

import argparse
import json
import re
import runpy
import sys

RATE = re.compile(r"capacity (\d+) bps, demand (\d+) bps, service (\d+) bps")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline", required=True)
    p.add_argument("--policy-seed", type=int, required=True)
    args = p.parse_args()
    baseline = runpy.run_path(args.baseline)["Baseline"]("buy-hold", args.policy_seed)
    sectors = {}
    reduce = set()
    for line in sys.stdin:
        request = json.loads(line)
        response = baseline.decide(request)
        for info in request.get("public_company_profiles", []):
            sectors[info["symbol"]] = info["industry"]
        for note in request["world"]["news"]:
            event_id = note["event_id"]
            if note["unverified"] or not event_id.startswith("physical-director-"):
                continue
            sector = event_id.removeprefix("physical-director-")
            # Restrict this frozen comparator to disclosed industry-wide changes.
            if not note["headline"].startswith(f"Physical change {sector};"):
                continue
            rates = RATE.search(note["headline"])
            if rates is None:
                raise ValueError("malformed public physical director notice")
            cap, demand, service = map(int, rates.groups())
            if cap < 10000 or demand < 10000 or service > 10000:
                reduce.add(sector)
        if reduce:
            obs = request["observation"]
            positions = {x["instrument_id"]: x["available_quantity"]
                         for x in obs["account"]["positions"]}
            lots = request["trading_rules"]["lot_sizes"]
            orders = []
            for item in sorted(obs["instruments"], key=lambda x: x["instrument_id"]):
                symbol = item["instrument_id"]
                bid = item["best_bid"]
                if (
                    sectors.get(symbol) not in reduce or item["trading_halted"]
                    or bid is None or len(orders) >= request["max_actions"]
                ):
                    continue
                price, size = bid
                qty = min(size, positions.get(symbol, 0)) // lots[symbol] * lots[symbol]
                if qty > 0:
                    orders.append({"kind":"submit",
                                   "order_id":f"physical-reduce-{request['round']}-{len(orders)}",
                                   "instrument_id":symbol,"side":"sell",
                                   "price_ticks":price,"quantity":qty})
            response["actions"] = orders
        print(json.dumps(response, separators=(",", ":"), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
