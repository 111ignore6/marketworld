"""Frozen entrant B: executable-quote momentum + staged voluntary exit.

No imports from MarketWorld, no network or filesystem access, no seed or host
knowledge. A separate contract adapter must construct Frame solely from the
current authenticated, verified participant response (see README).
"""
from dataclasses import dataclass
from collections import defaultdict, deque

POLICY = "entrant-b-quote-trend-v1"
BPS = 10_000
MAX_INT = 2**31 - 1


@dataclass(frozen=True)
class Quote:
    symbol: str
    bid: int | None
    ask: int | None
    bid_fifo: int | None
    ask_fifo: int | None


@dataclass(frozen=True)
class Position:
    symbol: str
    quantity: int
    reserved: int


@dataclass(frozen=True)
class OwnOrder:
    order_id: str
    symbol: str


@dataclass(frozen=True)
class Frame:
    round: int
    total_rounds: int
    max_actions: int
    fee_bps: int
    cash_minor: int
    available_cash_minor: int
    quotes: tuple[Quote, ...]
    positions: tuple[Position, ...]
    active_orders: tuple[OwnOrder, ...]
    # Only already delivered, unambiguous, authorized adverse facts.
    # Unknown meaning, unknown schema, and absence => empty. No inference
    # from rumor or unpublished timestamps; never assume fixed release time.
    adverse_fact_symbols: tuple[str, ...] = ()


def valid_int(n, minimum=0):
    return type(n) is int and n >= minimum


def safe_id(s):
    return type(s) is str and bool(s) and len(s) <= 96 and not any(c.isspace() for c in s)


def valid_side(price, quantity):
    return all(valid_int(x, 1) and x <= MAX_INT for x in (price, quantity))


def valid_quote(q):
    # Crossed two-sided quotes are unusable. A lone bid remains sufficient
    # for a voluntary sale; no fabricated opposite-side quote.
    return (safe_id(q.symbol)
            and valid_side(q.bid, q.bid_fifo)
            and valid_side(q.ask, q.ask_fifo)
            and q.bid <= q.ask)


def valid_sale(q):
    return (safe_id(q.symbol) and valid_side(q.bid, q.bid_fifo)
            and ((q.ask is None and q.ask_fifo is None) or valid_quote(q)))


def ceil_fee(notional, fee):
    return (notional * fee + BPS - 1) // BPS


class Policy:
    def __init__(self):
        self.last_round = 0
        self.initial_cash = None
        self.quotes = defaultdict(lambda: deque(maxlen=12))
        self.blocked = set()

    def choose(self, frame: Frame):
        # Adapter must reject unverifiable state. Here fail closed on
        # malformed positions/cash; no guessed sizes, prices or missing data.
        if not (valid_int(frame.round, 1)
                and valid_int(frame.total_rounds, 1)
                and frame.round <= frame.total_rounds
                and frame.round == self.last_round + 1
                and valid_int(frame.max_actions)
                and valid_int(frame.fee_bps) and frame.fee_bps <= BPS
                and valid_int(frame.cash_minor)
                and valid_int(frame.available_cash_minor)
                and frame.available_cash_minor <= frame.cash_minor):
            raise ValueError("invalid or non-consecutive Frame")
        if not all(safe_id(p.symbol) and valid_int(p.quantity)
                   and valid_int(p.reserved) and p.reserved <= p.quantity
                   for p in frame.positions):
            raise ValueError("invalid own position")
        if not all(safe_id(o.order_id) and safe_id(o.symbol)
                   for o in frame.active_orders):
            raise ValueError("invalid active own order")
        if (len({p.symbol for p in frame.positions}) != len(frame.positions)
                or len({o.order_id for o in frame.active_orders}) != len(frame.active_orders)
                or len({q.symbol for q in frame.quotes}) != len(frame.quotes)):
            raise ValueError("duplicate symbols or order identifiers")

        self.last_round = frame.round
        if self.initial_cash is None:
            self.initial_cash = frame.cash_minor
        self.blocked.update(s for s in frame.adverse_fact_symbols if safe_id(s))
        quotes = {q.symbol: q for q in frame.quotes if valid_quote(q)}
        sell_quotes = {q.symbol: q for q in frame.quotes if valid_sale(q)}
        positions = {p.symbol: p for p in frame.positions}
        open_symbols = {o.symbol for o in frame.active_orders}
        limit = min(16, frame.max_actions)

        # No stale observations or fabricated previous marks. A break in
        # current two-sided quote availability resets that symbol's history.
        for symbol in list(self.quotes):
            if symbol not in quotes:
                self.quotes[symbol].clear()
        for symbol, q in quotes.items():
            self.quotes[symbol].append(q.bid + q.ask)  # two times mid

        actions = []
        for o in sorted(frame.active_orders, key=lambda x: x.order_id):
            if len(actions) == limit:
                return actions
            actions.append({"kind": "cancel", "order_id": o.order_id})

        def add(side, q, quantity):
            if quantity <= 0 or len(actions) >= limit:
                return False
            actions.append({
                "kind": "submit",
                "order_id": f"ebv1-r{frame.round:03d}-{len(actions):02d}",
                "instrument_id": q.symbol, "side": side,
                "price_ticks": q.ask if side == "buy" else q.bid,
                "quantity": min(quantity, MAX_INT),
            })
            return True

        signals = {}
        for symbol, q in quotes.items():
            seq = self.quotes[symbol]
            if len(seq) < 12:
                continue
            # Four-window vs twelve-window moving-average gap, as integer
            # bps (floor). No floating-point ambiguity at equal scores.
            fast = 3 * sum(list(seq)[-4:])
            slow = sum(seq)
            trend = (fast - slow) * BPS // slow
            spread = (2 * (q.ask - q.bid) * BPS + q.bid + q.ask - 1) // (q.bid + q.ask)
            signals[symbol] = trend, spread

        # Keep the last quarter solely for voluntary, executable exits.
        # Never invent a fill, cross a missing quote, short, force a sale,
        # or alter the venue. Cancel-first and skip stale open-order symbols:
        # the following observation will tell us the release actually occurred.
        in_exit = 4 * frame.round >= 3 * frame.total_rounds
        for symbol, p in sorted(positions.items(),
                               key=lambda kv: (kv[0] not in self.blocked, kv[0])):
            q = sell_quotes.get(symbol)
            trend = signals.get(symbol)
            should_sell = (in_exit or symbol in self.blocked
                           or (trend is not None and trend[0] <= -10))
            if should_sell and q is not None and symbol not in open_symbols:
                add("sell", q, min(p.quantity - p.reserved, q.bid_fifo))
        if in_exit or not self.initial_cash:
            return actions

        # Only one new entry each decision. Conservative gross exposure cap
        # based on initial cash, not an optimistic mark. If any existing
        # holding lacks a verified two-sided quote, refuse additional risk.
        if any(p.quantity and p.symbol not in quotes for p in frame.positions):
            return actions
        gross = sum(p.quantity * quotes[p.symbol].ask
                    for p in frame.positions if p.quantity)
        # At least 55% initial cash reserve and 8% initial cash max per name.
        available = min(frame.available_cash_minor - self.initial_cash * 55 // 100,
                        self.initial_cash * 45 // 100 - gross)
        candidates = []
        for symbol, (trend, spread) in signals.items():
            q = quotes[symbol]
            p = positions.get(symbol)
            if symbol in self.blocked or symbol in open_symbols or (p and p.quantity):
                continue
            hurdle = spread + 2 * frame.fee_bps + 10
            if trend >= hurdle and spread <= 80:
                candidates.append((-(trend - hurdle), symbol, q))
        for _, _, q in sorted(candidates):
            budget = min(available, self.initial_cash * 8 // 100)
            if budget <= 0:
                break
            # Per-share ceil reserve is at least conservative enough for
            # fractional carried fees; never depend on cash from pending sales.
            quantity = min(q.ask_fifo, MAX_INT,
                           budget // (q.ask + ceil_fee(q.ask, frame.fee_bps)))
            if add("buy", q, quantity):
                break
        return actions
