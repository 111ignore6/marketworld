"""Deterministic genuine external process probe, no live information transport."""
import json,sys,time
late="--late" in sys.argv
invalid="--invalid" in sys.argv
for line in sys.stdin:
 r=json.loads(line); snap=r["snapshot"]; n=r["round"]
 assert "public_information_http" not in r and r["origin"]["market_window"]==1+4*(n-1)
 time.sleep(13 if late else (10.75 if n==1 else .1))
 if n==1:
  q=next(q for q in snap["observation"]["instruments"] if q["best_ask"] is not None)
  sym=q["instrument_id"]
  acts=[{"kind":"limit","order_id":"origin-limit","instrument":sym,"side":"buy","price_ticks":q["best_ask"][0],"quantity":1},
        {"kind":"limit","order_id":"passive","instrument":sym,"side":"buy","price_ticks":snap["min_prices"][sym],"quantity":1}]
 elif n==2:
  order=next(o for o in snap["own_orders"] if o["order_id"]=="passive")
  # Two origin-valid cancellations: the second is stale only after first applies.
  acts=[{"kind":"cancel","order_id":"passive","generation":order["generation"]}]*2
 else:
  acts=[]
 if invalid: r["origin"]["market_revision"]+=1
 print(json.dumps({**{k:r[k] for k in ("protocol","round","origin","ticket","apply_window")},"actions":acts}),flush=True)

