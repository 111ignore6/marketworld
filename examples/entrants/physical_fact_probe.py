"""Frozen policy: buy-hold then reduce sector on authorized commitment or public confirmation."""
from __future__ import annotations

import argparse
import json
import re
import runpy
import sys
from hashlib import sha256

RATE = re.compile(r"capacity (\d+) bps, demand (\d+) bps, service (\d+) bps")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline", required=True)
    p.add_argument("--policy-seed", type=int, required=True)
    p.add_argument("--evidence", required=True)
    args = p.parse_args()
    baseline = runpy.run_path(args.baseline)["Baseline"]("buy-hold", args.policy_seed)
    sectors = {}
    reduce = set()
    evidence = open(args.evidence, "x", encoding="utf-8", newline="\n")
    for line in sys.stdin:
        request = json.loads(line)
        response = baseline.decide(request)
        for info in request.get("public_company_profiles", []):
            sectors[info["symbol"]] = info["industry"]
        packet = request.get("private_physical_fact")
        if packet is not None:
            body = {k: v for k, v in packet.items() if k != "content_sha256"}
            digest = sha256(json.dumps(body,sort_keys=True,separators=(",",":"),
                                       allow_nan=False).encode()).hexdigest()
            if (
                packet["content_sha256"] != digest
                or packet["version"] != "physical-selective-fact-research-v1"
                or packet["kind"] != "committed_future_physical_action"
                or packet["issuer"] != "authenticated-physical-operator"
                or packet["recipient_id"] != "entrant"
                or (request["world"]["day"],request["world"]["window"]) != (
                    packet["release_day"],packet["release_window"]
                )
            ):
                raise ValueError("invalid selective physical fact")
            action = packet["action"]
            if action["target_kind"] == "industry" and (
                action["capacity_bps"] < 10000 or action["demand_bps"] < 10000
                or action["service_bps"] > 10000
            ):
                reduce.add(action["target"])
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
        # Record only the controlled private packet (if received) and timing, no credentials,
        # world truth, account values or arbitrary participant request contents.
        evidence.write(json.dumps({"round":request["round"],"tick":request["tick"],
                                  "private_fact":packet},separators=(",",":"),
                                  allow_nan=False)+"\n")
        evidence.flush()
        print(json.dumps(response, separators=(",", ":"), allow_nan=False), flush=True)
    evidence.close()


if __name__ == "__main__":
    main()
