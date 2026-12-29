"""Minimal owner Agent example: buy a small executable lot, attempt to sell, otherwise HOLD."""
import json
import sys

VERSION="marketworld-owner-agent-jsonl-v1"
symbol=None
for line in sys.stdin:
    frame=json.loads(line)
    if frame["version"]!=VERSION: raise ValueError("protocol version differs")
    if frame["kind"]=="terminal":
        break
    if frame["kind"]!="window":
        continue
    window=frame["value"]["window"]
    n=window["round"]
    observation=window["observation"]
    quotes={q["instrument_id"]:q for q in observation["instruments"]}
    actions=[]
    if n==1:
        for key,q in sorted(quotes.items()):
            ask=q["best_ask"]
            if not q["trading_halted"] and ask and ask[1]>=10:
                symbol=key
                actions=[{"kind":"submit","order_id":"owner-example-buy","instrument_id":symbol,
                    "side":"buy","price_ticks":ask[0],"quantity":10}]
                break
    elif symbol is not None:
        q=quotes[symbol]
        position=next((p for p in observation["account"]["positions"] if p["instrument_id"]==symbol),None)
        if position and position["available_quantity"]>0 and q["best_bid"] and not q["trading_halted"]:
            actions=[{"kind":"submit","order_id":f"owner-example-sell-{n}","instrument_id":symbol,
                      "side":"sell","price_ticks":q["best_bid"][0],
                      "quantity":min(position["available_quantity"],q["best_bid"][1])}]
    print(json.dumps({"version":VERSION,"round":n,"actions":actions},separators=(",",":")),flush=True)
