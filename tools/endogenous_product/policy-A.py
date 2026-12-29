"""Independent synthetic MarketWorld participant A; normalized-view policy only.

No network, filesystem, randomness, clock, simulation state, or external data.
The verified participant SDK/adapter owns observation acquisition and admission.
"""
from statistics import median_low

MAX_INT = 2**31 - 1
BPS = 10_000
MAX_SUBMITS = 5


def integer(value, name, low=0, high=None):
    if type(value) is not int or value < low or (high is not None and value > high):
        raise ValueError(f"invalid {name}")
    return value


def key(value, name):
    if not isinstance(value, str) or not value or any(c.isspace() for c in value):
        raise ValueError(f"invalid {name}")
    return value


def quote(raw, side):
    p = raw[f"{side}_ticks"]
    q = raw[f"{side}_fifo_quantity"]
    if p is None:
        if q != 0:
            raise ValueError("absent quote must have zero quantity")
        return None, 0
    return integer(p, side, 1, MAX_INT), integer(q, f"{side} quantity", 1)


def return_bps(a, b):
    return (b - a) * BPS // a


def momentum(closes):
    """Require actual daily closes in every one of the most recent 21 sessions."""
    if not isinstance(closes, list):
        raise ValueError("invalid calendar-aligned closes")
    for p in closes:
        if p is not None:
            integer(p, "close", 1, MAX_INT)
    if len(closes) < 21 or any(p is None for p in closes[-21:]):
        return None
    xs = closes[-21:]
    daily = [abs(return_bps(a, b)) for a, b in zip(xs[:-1], xs[1:])]
    return return_bps(xs[-6], xs[-1]), return_bps(xs[0], xs[-1]), median_low(daily)


def choose_actions(view):
    """Return a deterministic action list for one verified snapshot.

    Raises ValueError on malformed normalized input. All positions are long-only.
    The caller must not substitute guessed fields or fabricate missing data.
    """
    rnd = integer(view["round"], "round", 1)
    total = integer(view["total_rounds"], "total_rounds", rnd)
    max_actions = integer(view["max_actions"], "max_actions", 0, 16)
    fee_bps = integer(view["fee_bps"], "fee_bps", 0)
    fee_denominator = integer(view["fee_denominator"], "fee_denominator", 1)
    fee_bp_equiv = (fee_bps * BPS + fee_denominator - 1) // fee_denominator
    cash = integer(view["cash_minor"], "cash")
    available_cash = integer(view["available_cash_minor"], "available cash", 0, cash)
    instruments = {}
    for raw in view["instruments"]:
        symbol = key(raw["instrument_id"], "instrument_id")
        if symbol in instruments:
            raise ValueError("duplicate instrument")
        bid, bid_qty = quote(raw, "bid")
        ask, ask_qty = quote(raw, "ask")
        # Crossed snapshots are untrustworthy; never invent an executable quote.
        if bid is not None and ask is not None and bid >= ask:
            bid, ask, bid_qty, ask_qty = None, None, 0, 0
        closes = raw["traded_closes_ticks"]
        signal = momentum(closes)
        mark = bid
        if mark is None:
            mark = next((p for p in reversed(closes) if p is not None), None)
        sector = raw.get("sector")
        if sector is not None:
            if not isinstance(sector, str) or not sector.strip():
                raise ValueError("invalid sector")
        instruments[symbol] = dict(bid=bid, bid_qty=bid_qty, ask=ask,
                                   ask_qty=ask_qty, mark=mark, signal=signal,
                                   sector=sector)
    holdings = {}
    free = {}
    for raw in view["positions"]:
        symbol = key(raw["instrument_id"], "position instrument")
        if symbol not in instruments or symbol in holdings:
            raise ValueError("unknown/duplicate position")
        holdings[symbol] = integer(raw["quantity"], "quantity")
        free[symbol] = integer(raw["available_quantity"], "available quantity",
                               0, holdings[symbol])

    actions = []
    busy = set()
    ids = set()
    # Cancel stale own working orders first. Never assume their release this round.
    orders = []
    for order in view["active_orders"]:
        oid = key(order["order_id"], "order_id")
        symbol = key(order["instrument_id"], "order instrument")
        if oid in ids or symbol not in instruments:
            raise ValueError("unknown/duplicate active order")
        ids.add(oid)
        busy.add(symbol)
        orders.append((oid, symbol))
    for oid, _ in sorted(orders)[:max_actions]:
        actions.append({"kind": "cancel", "order_id": oid})

    # Only explicit, current, authorized directional facts (not inferred rumors).
    # Adapter may include no facts; unknown/mixed direction must not be guessed.
    adverse = set()
    favorable = set()
    for fact in view.get("active_directional_facts", []):
        symbol = key(fact["instrument_id"], "fact instrument")
        if symbol not in instruments:
            raise ValueError("unknown fact instrument")
        direction = fact["direction"]
        if direction == "adverse":
            adverse.add(symbol)
        elif direction == "favorable":
            favorable.add(symbol)
        else:
            raise ValueError("non-directional fact must be omitted by adapter")

    # Conservative book-value estimate for sizing only, never claimed as P&L.
    marked = all(instruments[s]["mark"] is not None for s, qty in holdings.items() if qty)
    equity = cash + sum(qty * (instruments[s]["mark"] or 0)
                        for s, qty in holdings.items())
    if equity <= 0:
        return actions

    # Public traded-price relative strength, not reference or hypothetical prices.
    valid = [q["signal"] for q in instruments.values() if q["signal"] is not None]
    rank = {}
    if len(valid) >= 3:
        base5 = median_low([s[0] for s in valid])
        base20 = median_low([s[1] for s in valid])
        for symbol, q in instruments.items():
            if q["signal"] is None or q["bid"] is None or q["ask"] is None:
                continue
            r5, r20, volatility = q["signal"]
            spread = (q["ask"] - q["bid"]) * BPS // q["ask"]
            # Require both positive short/long absolute trend to deploy risk.
            # Relative strength must cover spread, round-trip nominal fee and risk.
            score = (2 * (r5 - base5) + (r20 - base20)) // 3 - volatility // 2
            if symbol in favorable and symbol not in adverse:
                score += 30  # modest bump, never turns negative trend into entry
            if (symbol not in adverse and r5 > 0 and r20 > 0 and
                    spread <= 150 and score > spread + 2 * fee_bp_equiv + 25):
                rank[symbol] = score

    # Taper long exposure over last 25% of the run; begin full voluntary exit
    # with the last 15% remaining. Earlier exit when adverse/eligibility lost.
    remaining = total - rnd + 1
    exit_span = max(1, (total * 15 + 99) // 100)
    taper_span = max(exit_span + 1, (total * 25 + 99) // 100)
    scale = min(taper_span - exit_span, max(0, remaining - exit_span))
    denom = taper_span - exit_span
    target = {}
    sectors = {}
    if remaining > exit_span and marked:
        each = equity * 12 * scale // (100 * denom)
        for symbol in sorted(rank, key=lambda s: (-rank[s], s)):
            if len(target) == 5:
                break
            sector = instruments[symbol]["sector"]
            # Sector cap 30% of equity if an actual classification is supplied.
            # Unknown classification is not guessed.
            val = each
            if sector is not None:
                val = min(val, max(0, equity * 30 // 100 - sectors.get(sector, 0)))
            if val <= 0:
                continue
            target[symbol] = val
            if sector is not None:
                sectors[sector] = sectors.get(sector, 0) + val

    submits = 0

    def has_room():
        return len(actions) < max_actions and submits < MAX_SUBMITS

    def submit(symbol, side, price, quantity):
        nonlocal submits
        if quantity <= 0 or not has_room():
            return
        oid = f"A-next-{rnd}-{submits+1}"
        if oid in ids:
            raise ValueError("fresh order id collides")
        actions.append({"kind": "submit", "order_id": oid,
                        "instrument_id": symbol, "side": side,
                        "price_ticks": price, "quantity": min(quantity, MAX_INT)})
        submits += 1

    band = max(1, equity // 200)
    sales = []
    # Prioritize real reductions; no forecast proceeds credited to later buys.
    for symbol, qty in holdings.items():
        q = instruments[symbol]
        bid = q["bid"]
        if not qty or bid is None or symbol in busy:
            continue
        excess = qty * bid - target.get(symbol, 0)
        urgent = symbol in adverse or remaining <= exit_span
        if excess <= 0 or (not urgent and excess < band):
            continue
        # Exit completely if no target; otherwise round down without overselling.
        sell_qty = min(free[symbol], q["bid_qty"], excess // bid, MAX_INT)
        if not urgent:
            sell_qty = min(sell_qty, max(1, equity // (10 * bid)))
        if sell_qty:
            sales.append((0 if urgent else 1, -excess, symbol, bid, sell_qty))
    for _, _, symbol, price, sell_qty in sorted(sales):
        if not has_room():
            break
        submit(symbol, "sell", price, sell_qty)

    # Buy only from currently verified available cash, retain a cash buffer,
    # and do not use expected liquidation proceeds or canceled reserves.
    # Guard worst-case fee by rounding each per-order cost upward.
    gross_marked = equity - cash
    gross_cap = equity * 60 * scale // (100 * denom)
    buy_cash = max(0, min(available_cash - equity // 5, gross_cap - gross_marked))
    sector_marked = {}
    for symbol, qty in holdings.items():
        sector = instruments[symbol]["sector"]
        if sector is not None:
            sector_marked[sector] = sector_marked.get(sector, 0) + qty * (instruments[symbol]["mark"] or 0)
    if marked and remaining > exit_span:
        for symbol in sorted(target, key=lambda s: (-rank[s], s)):
            if not has_room():
                break
            q = instruments[symbol]
            if symbol in busy or q["ask"] is None:
                continue
            price = q["ask"]
            deficit = target[symbol] - holdings.get(symbol, 0) * price
            if deficit < band:
                continue
            unit_reserve = (price * (fee_denominator + fee_bps) +
                            fee_denominator - 1) // fee_denominator
            sector = q["sector"]
            sector_room = buy_cash if sector is None else max(0, equity * 30 // 100 - sector_marked.get(sector, 0))
            size = min(deficit // price, buy_cash // unit_reserve, sector_room // price, q["ask_qty"],
                       max(1, equity // (10 * price)), MAX_INT)
            if size <= 0:
                continue
            submit(symbol, "buy", price, size)
            buy_cash -= size * unit_reserve
            if sector is not None:
                sector_marked[sector] = sector_marked.get(sector, 0) + size * price
    return actions
