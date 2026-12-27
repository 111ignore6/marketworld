"""A deterministic external execution probe, not an investment strategy.

Alternates genuine executable buys/sells where possible. A missing quote
stays missing; the probe never invents market depth. Uses only visible JSONL.
"""
import json
import sys


def decide(request):
    observation = request["observation"]
    positions = {
        item["instrument_id"]: item["available_quantity"]
        for item in observation["account"]["positions"]
    }
    cash = observation["account"]["available_cash_minor"]
    side = "buy" if request["round"] % 2 else "sell"
    instruments = sorted(observation["instruments"], key=lambda item: item["instrument_id"])
    # Rotate the query order so the probe isn't confined to the first company.
    offset = (request["round"] - 1) % len(instruments)
    actions = []
    for quote in instruments[offset:] + instruments[:offset]:
        if quote["trading_halted"]:
            continue
        symbol = quote["instrument_id"]
        best = quote["best_ask" if side == "buy" else "best_bid"]
        if best is None:
            continue
        price = best[0]
        if (side == "buy" and price * 2 > cash) or (
            side == "sell" and positions.get(symbol, 0) < 1
        ):
            continue
        actions.append({
            "kind": "submit", "order_id": f"execution-{request['round']}",
            "instrument_id": symbol, "side": side, "price_ticks": price, "quantity": 1,
        })
        break
    return {
        "protocol": request["protocol"], "round": request["round"],
        "observed_revision": observation["market_revision"], "actions": actions,
    }


if __name__ == "__main__":
    for line in sys.stdin:
        request = json.loads(line)
        if request["protocol"] != "marketworld-economic-window-v1":
            raise RuntimeError("unsupported protocol")
        print(json.dumps(decide(request)), flush=True)
