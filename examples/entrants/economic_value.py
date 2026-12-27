"""Simple independent reference-value entrant for synthetic economic world v1.

Only uses public data supplied in the current JSONL decision. Not investment
advice and not a live LLM. It submits a small, executable limit only when its
public valuation differs from the observed quote; there is no hidden oracle.
"""
import json
import sys


def decide(request):
    marks = dict(request["world"]["reference_ticks"])
    positions = {
        item["instrument_id"]: item["available_quantity"]
        for item in request["observation"]["account"]["positions"]
    }
    cash = request["observation"]["account"]["available_cash_minor"]
    proposals = []
    for quote in request["observation"]["instruments"]:
        symbol = quote["instrument_id"]
        mark = marks[symbol]
        if quote["trading_halted"]:
            continue
        # One share only, 1% disagreement after a conservative fee cushion.
        if quote["best_ask"] is not None:
            ask = quote["best_ask"][0]
            if (mark - ask) * 100 >= mark and ask * 2 <= cash:
                proposals.append(((mark - ask) * 10_000 // mark, symbol, "buy", ask))
        if quote["best_bid"] is not None and positions.get(symbol, 0) > 0:
            bid = quote["best_bid"][0]
            if (bid - mark) * 100 >= mark:
                proposals.append(((bid - mark) * 10_000 // mark, symbol, "sell", bid))
    actions = []
    if proposals:
        _, symbol, side, price = max(proposals)
        actions.append({
            "kind": "submit", "order_id": f"value-{request['round']}", "instrument_id": symbol,
            "side": side, "price_ticks": price, "quantity": 1,
        })
    return {
        "protocol": request["protocol"], "round": request["round"],
        "observed_revision": request["observation"]["market_revision"], "actions": actions,
    }


if __name__ == "__main__":
    for line in sys.stdin:
        request = json.loads(line)
        if request["protocol"] != "marketworld-economic-window-v1":
            raise RuntimeError("unsupported protocol")
        print(json.dumps(decide(request)), flush=True)
