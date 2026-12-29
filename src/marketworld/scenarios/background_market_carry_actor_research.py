"""Staged PR63 actor refresh + role/prior-close with bound account carry reserve.

These are real accounts submitting real orders to the common matching engine.
Public reference marks inform strategies but never directly set traded prices.
An intent is causal: it uses only the current public snapshot, declared current
reference mark, trader identity and window-keyed random stream. No hidden truth
or future events are passed here.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal, TypeVar

from marketworld.market.accounting import AccountState
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY, unit_lot_buy_reserve
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import MarketSnapshot
from marketworld.market.models import Side
from marketworld.participants.service import (
    ParticipantPrincipal,
    RunManager,
)
from marketworld.runs.experiment import FeeBoundExperimentConfig
from marketworld.scenarios.endogenous_policy import ALLOCATION, EndogenousPolicy
from marketworld.scenarios.randomness import SeededRandomStreams
from marketworld.storage.group_commit import MAX_GROUP_ACTIONS
from marketworld.storage.hybrid_writer import _HybridWriteStore
from marketworld.storage.v10_init import ParticipantInput

MakerPolicy = Literal["legacy", "inventory-v1"]
RoleSizingPolicy = Literal["fixed-lots-v1", "role-notional-sizing-v1"]
MomentumAnchorPolicy = Literal["genesis-open-v1", "prior-traded-close-v1"]
ROLE_INTENSITY_BPS = {
    "value": (300, 700),
    "momentum": (200, 500),
    "noise": (100, 300),
    "liquidity": (300, 600),
}
MakerQuoteAnchorPolicy = Literal["initial-or-last-v1", "reference-on-untraded-v1"]
DEFAULT_MAKER_QUOTE_ANCHOR: MakerQuoteAnchorPolicy = "initial-or-last-v1"
MAKER_QUOTE_ANCHOR_POLICIES = ("initial-or-last-v1", "reference-on-untraded-v1")
BackgroundRoleAllocationPolicy = Literal["cyclic-v1", "seeded-stratified-v1", "seeded-value-coverage-v1"]
DEFAULT_BACKGROUND_ROLE_ALLOCATION: BackgroundRoleAllocationPolicy = "cyclic-v1"
BACKGROUND_ROLE_ALLOCATION_POLICIES = ("cyclic-v1", "seeded-stratified-v1", ALLOCATION)
LiquidityProfile = Literal["legacy", "notional-v1"]
WillingnessPolicy = Literal["unbounded", "bounded-willingness-v1"]
DEFAULT_WILLINGNESS_POLICY: WillingnessPolicy = "unbounded"
WILLINGNESS_POLICIES = ("unbounded", "bounded-willingness-v1")
Role = Literal["maker", "value", "momentum", "noise", "liquidity"]
ROLES: tuple[Role, ...] = ("maker", "value", "momentum", "noise", "liquidity")
MAX_BACKGROUND_TRADERS = 1000
_MAX_BACKGROUND_LOOKUP_CANDIDATES = 192
_T = TypeVar("_T")


@dataclass(frozen=True, slots=True)
class BackgroundTrader:
    participant_id: str
    symbol: str
    role: Role
    lots: int
    initial_cash_minor: int
    initial_quantity: int

    def participant(self) -> ParticipantInput:
        return ParticipantInput(
            participant_id=self.participant_id,
            cash_minor=self.initial_cash_minor,
            positions={self.symbol: self.initial_quantity},
        )


@dataclass(frozen=True, slots=True)
class PriorTradedClose:
    price_ticks: int | None
    last_trade_tick: int | None
    completed_through_tick: int

    def __post_init__(self) -> None:
        if (type(self.completed_through_tick) is not int or self.completed_through_tick < 0
                or (self.price_ticks is None) != (self.last_trade_tick is None)):
            raise ValueError("invalid prior traded close")
        if self.price_ticks is not None and (
                type(self.price_ticks) is not int or self.price_ticks <= 0
                or type(self.last_trade_tick) is not int
                or not 0 <= self.last_trade_tick <= self.completed_through_tick):
            raise ValueError("prior traded close must precede or equal completed boundary")


def capture_prior_traded_closes(
    manager: RunManager, run_id: str, completed_through_tick: int,
) -> dict[str, PriorTradedClose]:
    """Trusted operator capture before next simulated-day advance; actual trades only."""
    run = manager.get_run(run_id)
    if run.current_tick != completed_through_tick:
        raise ValueError("anchor capture requires exact completed prior boundary")
    result = {}
    for spec in run.config.instruments:
        q = run.snapshot(spec.instrument_id)
        # Initial valuation without an actual trade has no anchor.
        price = q.last_price_ticks if q.last_trade_tick is not None else None
        result[spec.instrument_id] = PriorTradedClose(price, q.last_trade_tick, completed_through_tick)
    return result


@dataclass(frozen=True, slots=True)
class Intent:
    slot: Literal["bid", "ask", "act"]
    side: Side
    price_ticks: int
    quantity: int


@dataclass(frozen=True, slots=True)
class BackgroundWindowResult:
    submitted: int
    accepted: int
    cancelled: int
    cancelled_accepted: int
    rejected: int
    fills_on_actions: int


def build_roster(
    instruments: Sequence[InstrumentSpec], count: int, seed: int,
    *, cash_minor: int = 100_000_000, inventory_lots: int = 256,
    maker_depth_multiplier: int = 1,
    liquidity_profile: LiquidityProfile = "legacy",
    listed_shares: Mapping[str, int] | None = None,
    background_role_allocation_policy: BackgroundRoleAllocationPolicy = (
        DEFAULT_BACKGROUND_ROLE_ALLOCATION
    ),
) -> tuple[BackgroundTrader, ...]:
    """Provision each instrument with a maker, then distribute strategies.

    Each account receives finite seeded holdings and equal cash, once at
    genesis. The operator never replenishes trading capital during a run.
    """
    specs = tuple(sorted(instruments, key=lambda item: item.instrument_id))
    if (
        type(count) is not int or not 1 <= len(specs) <= count <= MAX_BACKGROUND_TRADERS
        or len({item.instrument_id for item in specs}) != len(specs)
        or type(cash_minor) is not int or not 0 <= cash_minor <= 2**63 - 1
        or type(inventory_lots) is not int or not 1 <= inventory_lots <= 10000
        or type(maker_depth_multiplier) is not int or not 1 <= maker_depth_multiplier <= 16
        or background_role_allocation_policy not in BACKGROUND_ROLE_ALLOCATION_POLICIES
        or liquidity_profile not in ("legacy", "notional-v1")
        or (liquidity_profile == "notional-v1" and maker_depth_multiplier != 1)
    ):
        raise ValueError("invalid background roster or capital")
    streams = SeededRandomStreams(seed)
    offsets: dict[str, int] = {}
    if background_role_allocation_policy in ("seeded-stratified-v1", ALLOCATION):
        # A separate RNG namespace leaves all existing account RNG streams
        # untouched. Shuffled ranks balance role offsets in full roster blocks.
        shuffled_symbols = [spec.instrument_id for spec in specs]
        streams.stream("background-role-allocation:seeded-stratified-v1").shuffle(shuffled_symbols)
        offsets = {symbol: rank % len(ROLES) for rank, symbol in enumerate(shuffled_symbols)}
    roster = []
    for index in range(count):
        spec = specs[index % len(specs)]
        rng = streams.stream(f"background-roster:{index}")
        if index < len(specs):
            role: Role = "maker"
        elif background_role_allocation_policy in ("seeded-stratified-v1", ALLOCATION):
            extra_round = (index - len(specs)) // len(specs)
            role = ROLES[(offsets[spec.instrument_id] + extra_round) % len(ROLES)]
        else:
            role = ROLES[(index - len(specs) + 1) % len(ROLES)]
        depth = maker_depth_multiplier if role == "maker" else 1
        inventory = (
            inventory_lots + rng.randrange(max(1, inventory_lots // 4))
        ) * spec.lot_size * depth
        if inventory > 2**63 - 1:
            raise ValueError("background inventory exceeds durable integer bounds")
        roster.append(BackgroundTrader(
            f"bg-{index+1:04d}", spec.instrument_id, role,
            rng.randint(1, 4) * depth, cash_minor, inventory,
        ))
    original_lots = (
        {t.participant_id: t.lots for t in roster}
        if background_role_allocation_policy == ALLOCATION else {}
    )
    if liquidity_profile == "notional-v1":
        if listed_shares is None or set(listed_shares) != {s.instrument_id for s in specs}:
            raise ValueError("notional liquidity requires declared listed shares")
        for spec in specs:
            mark = spec.initial_price_ticks
            shares = listed_shares[spec.instrument_id]
            if (mark is None or type(shares) is not int or shares <= 0
                or cash_minor < mark * spec.lot_size):
                raise ValueError("invalid listed shares or opening valuation")
            makers = [i for i, trader in enumerate(roster)
                      if trader.symbol == spec.instrument_id and trader.role == "maker"]
            other_shares = sum(t.initial_quantity for t in roster
                               if t.symbol == spec.instrument_id and t.role != "maker")
            # At most 80% of listed shares are held by active simulated accounts.
            # The unmodeled remainder never enters the trading ledger.
            allowance = (shares * 8 // 10 - other_shares) // len(makers)
            inventory = min(allowance, cash_minor // mark) // spec.lot_size * spec.lot_size
            lot_cap = (2**31 - 1) // (2 * spec.lot_size)
            if inventory < spec.lot_size or not lot_cap:
                raise ValueError("insufficient declared float or bounded lot size")
            lots = min(lot_cap, max(1, min(
                cash_minor // (10 * mark * spec.lot_size), inventory // (10 * spec.lot_size),
            )))
            for index in makers:
                roster[index] = replace(roster[index], initial_quantity=inventory, lots=lots)
    if background_role_allocation_policy == ALLOCATION:
        # Canonical 20/100 research roster only. After allocating the original
        # notional-v1 assets, reassign a duplicate maker where a value actor is
        # absent. All account identities, cash and shares remain identical.
        if len(specs) != 20 or count != 100 or liquidity_profile != "notional-v1":
            raise ValueError("public-value coverage requires exact 20/100 notional roster")
        for spec in specs:
            local = [i for i, t in enumerate(roster) if t.symbol == spec.instrument_id]
            if not any(roster[i].role == "value" for i in local):
                makers = [i for i in local if roster[i].role == "maker"]
                if len(makers) < 2:
                    raise ValueError("cannot provide valuation coverage without a maker")
                i = makers[-1]
                roster[i] = replace(roster[i], role="value",
                                    lots=original_lots[roster[i].participant_id])
        if set(t.role for t in roster) != set(ROLES):
            raise ValueError("public-value roster dropped a background role")
    if listed_shares is not None:
        if set(listed_shares) != {spec.instrument_id for spec in specs} or any(
            type(shares) is not int or shares <= 0 for shares in listed_shares.values()
        ):
            raise ValueError("invalid listed share universe")
        totals: Counter[str] = Counter()
        for trader in roster:
            totals[trader.symbol] += trader.initial_quantity
        if any(quantity > listed_shares[symbol] for symbol, quantity in totals.items()):
            raise ValueError("genesis roster exceeds declared listed shares")
    return tuple(roster)


def _price(spec: InstrumentSpec, tick: int) -> int:
    return min(spec.max_price_ticks, max(spec.min_price_ticks, tick))


def _carry_affordable_units(spec: InstrumentSpec, price: int, cash_minor: int, fee_bps: int) -> int:
    """Maximum unit shares under the exact conservative account-carry reservation."""
    if spec.lot_size != 1 or type(cash_minor) is not int or cash_minor < 0:
        raise ValueError("carry affordability requires unit lots and nonnegative integer cash")
    return cash_minor // unit_lot_buy_reserve(price, 1, fee_bps)


def _fresh_cash_submission(
    intent: Intent, trader: BackgroundTrader, spec: InstrumentSpec, fee_bps: int,
    read_account: Callable[[str], AccountState],
) -> Intent | None:
    """Fresh final buy cap, immediately before each actual submit inside its group.

    Never reuse the actor-generation account or a pre-group cash snapshot.
    SELL semantics stay inventory-based in the existing policies and ledger.
    """
    if intent.side is not Side.BUY:
        return intent
    account = read_account(trader.participant_id)
    if account.account_id != trader.participant_id or spec.instrument_id != trader.symbol:
        raise ValueError("carry submission account/symbol differs")
    affordable = _carry_affordable_units(spec, intent.price_ticks, account.available_cash_minor, fee_bps)
    quantity = min(intent.quantity, affordable)
    if quantity <= 0:
        return None
    if unit_lot_buy_reserve(intent.price_ticks, quantity, fee_bps) > account.available_cash_minor:
        raise RuntimeError("carry fresh submission exceeded exact reservation")
    return intent if quantity == intent.quantity else replace(intent, quantity=quantity)


def _inventory_maker_intents(
    trader: BackgroundTrader, spec: InstrumentSpec, snapshot: MarketSnapshot,
    midpoint: int, spread: int, account: AccountState, fee_bps: int,
) -> tuple[Intent, ...]:
    """Finite-inventory, passive quotes using only the maker's own balances."""
    if account.account_id != trader.participant_id or not 0 <= fee_bps <= 10_000:
        raise ValueError("invalid maker account or fee")
    target = trader.initial_quantity
    position = account.positions.get(trader.symbol, 0)
    available = account.available_position(trader.symbol)
    cash = account.available_cash_minor
    if target <= 0 or not 0 <= available <= position or cash < 0:
        raise ValueError("invalid maker capital")
    # Above target, quote lower and favor offers; below, quote higher and
    # favor bids. Cap skew at two base spreads, never oracle-based.
    imbalance = min(10_000, max(-10_000, (position - target) * 10_000 // target))
    center = midpoint - imbalance * 2 * spread // 10_000
    bid = _price(spec, center - spread)
    ask = _price(spec, center + spread)
    # Remain strictly passive to the observed opposite best. If already at a
    # price boundary, that side is unavailable instead of crossing at any cost.
    if snapshot.best_ask is not None:
        bid = min(bid, snapshot.best_ask[0] - 1)
    if snapshot.best_bid is not None:
        ask = max(ask, snapshot.best_bid[0] + 1)
    if bid >= ask:
        return ()
    # Quote 1.5x baseline lots when balanced, skew size by at most half the
    # baseline rather than removing normal depth simply for a mild deviation.
    bid_lots = max(1, trader.lots * (30_000 - imbalance) // 20_000)
    ask_lots = max(1, trader.lots * (30_000 + imbalance) // 20_000)
    result = []
    if spec.min_price_ticks <= bid <= spec.max_price_ticks:
        affordable = _carry_affordable_units(spec, bid, cash, fee_bps)
        quantity = min(bid_lots, affordable)
        if quantity > 0:
            result.append(Intent("bid", Side.BUY, bid, quantity))
    if spec.min_price_ticks <= ask <= spec.max_price_ticks:
        quantity = min(ask_lots, available // spec.lot_size) * spec.lot_size
        if quantity > 0:
            result.append(Intent("ask", Side.SELL, ask, quantity))
    return tuple(result)


def _bounded_price_taker(
    trader: BackgroundTrader, spec: InstrumentSpec, intent: Intent, mark: int,
    seed: int, window: int, account: AccountState | None, fee_bps: int,
) -> tuple[Intent, ...]:
    """Research-only individual willingness; no exchange-wide price clamp."""
    if account is None or account.account_id != trader.participant_id:
        raise ValueError("bounded price taker requires own account")
    if not 0 <= fee_bps <= 10_000:
        raise ValueError("invalid fee")
    lo, hi = (200, 800) if trader.role == "liquidity" else (500, 1500)
    streams = SeededRandomStreams(seed)
    urgency = streams.stream(
        f"bounded-willingness-v1:{trader.participant_id}"
    ).randint(lo, hi)
    jitter = streams.stream(
        f"bounded-willingness-v1:{trader.participant_id}:{window}"
    ).randint(-100, 100)
    urgency = max(lo, min(hi, urgency + jitter))
    if intent.side is Side.BUY:
        if intent.price_ticks * 10_000 > mark * (10_000 + urgency):
            return ()
        affordable = _carry_affordable_units(
            spec, intent.price_ticks, account.available_cash_minor, fee_bps
        )
    else:
        if intent.price_ticks * 10_000 < mark * (10_000 - urgency):
            return ()
        affordable = account.available_position(trader.symbol)
    quantity = min(intent.quantity, affordable // spec.lot_size * spec.lot_size)
    if quantity <= 0:
        return ()
    return (Intent(intent.slot, intent.side, intent.price_ticks, quantity),)


def background_intents(
    trader: BackgroundTrader, spec: InstrumentSpec, snapshot: MarketSnapshot,
    mark: int, seed: int, window: int, *, sentiment_bps: int = 0,
    maker_policy: MakerPolicy = "legacy", account: AccountState | None = None,
    fee_bps: int = 0,
    maker_quote_anchor_policy: MakerQuoteAnchorPolicy = DEFAULT_MAKER_QUOTE_ANCHOR,
    willingness_policy: WillingnessPolicy = DEFAULT_WILLINGNESS_POLICY,
    momentum_anchor_policy: MomentumAnchorPolicy = "genesis-open-v1",
    momentum_anchor: PriorTradedClose | None = None,
    maker_center_reference: int | None = None,
    maker_center_audit: dict[str, Any] | None = None,
) -> tuple[Intent, ...]:
    """Compute market-facing intentions, not guaranteed executions.

    The random stream depends only on the world seed, participant and window.
    Current actual market snapshots may differ between entrant strategies;
    this is intentional endogenous feedback, not a shifted external RNG.
    """
    if (
        type(window) is not int or window < 1 or type(mark) is not int or mark <= 0
        or type(sentiment_bps) is not int or not -10_000 <= sentiment_bps <= 10_000
        or maker_policy not in ("legacy", "inventory-v1")
        or maker_quote_anchor_policy not in MAKER_QUOTE_ANCHOR_POLICIES
        or willingness_policy not in WILLINGNESS_POLICIES
        or momentum_anchor_policy not in ("genesis-open-v1", "prior-traded-close-v1")
    ):
        raise ValueError("invalid background window, mark, or public sentiment")
    if ((maker_center_reference is None) != (maker_center_audit is None)
            or maker_center_reference is not None and (
                type(maker_center_reference) is not int or maker_center_reference <= 0
                or trader.role != "maker" or not 313 <= window <= 840
                or maker_policy != "inventory-v1" or account is None
                or maker_quote_anchor_policy != "reference-on-untraded-v1")):
        raise ValueError("maker-center research input requires exact post-effect maker scope")
    if trader.symbol != spec.instrument_id or snapshot.instrument_id != trader.symbol:
        raise ValueError("mismatched background instrument")
    if maker_center_audit is not None:
        assert account is not None and maker_center_reference is not None
        maker_center_audit.update({"participant_id": trader.participant_id, "symbol": trader.symbol,
            "logical_tick": window, "true_reference_input": mark,
            "shadow_reference_input": maker_center_reference, "sentiment_bps": sentiment_bps,
            "fee_bps": fee_bps, "snapshot": asdict(snapshot),
            "account": asdict(account), "trader": asdict(trader), "terms": None})
    if snapshot.trading_halted:
        return ()
    rng = SeededRandomStreams(seed).stream(f"background-intent:{trader.participant_id}:{window}")
    reference = _price(spec, mark)
    last = snapshot.last_price_ticks or reference
    spread = max(1, reference // 1000)
    quantity = trader.lots * spec.lot_size
    # Only a behavioral shift in the limits these actors choose. The actual
    # exchange price still depends on matched orders. Value traders ignore it.
    shading = reference * sentiment_bps // 80_000
    if trader.role == "maker":
        # Both the published estimate and actual trading history matter.
        # An initial valuation is not an executed trade. The experimental
        # policy uses only the already-public reference when no print exists;
        # genuine last trades and all inventory/passivity rules are unchanged.
        maker_last = (
            reference if maker_quote_anchor_policy == "reference-on-untraded-v1"
            and snapshot.last_trade_tick is None else last
        )
        # Only this coefficient term is changed in the opt-in diagnostic.
        center_ref = reference if maker_center_reference is None else _price(spec, maker_center_reference)
        midpoint = (3 * center_ref + maker_last) // 4 + shading
        if maker_center_audit is not None:
            maker_center_audit["terms"] = {"reference": reference, "center_reference": center_ref,
                "maker_last": maker_last, "spread": spread, "shading": shading, "midpoint": midpoint}
        if maker_policy == "inventory-v1":
            if account is None:
                raise ValueError("inventory-aware maker requires own account")
            return _inventory_maker_intents(
                trader, spec, snapshot, midpoint, spread, account, fee_bps,
            )
        maker_bid = _price(spec, midpoint - spread)
        maker_ask = _price(spec, midpoint + spread)
        if maker_bid >= maker_ask:
            return ()
        return (
            Intent("bid", Side.BUY, maker_bid, quantity),
            Intent("ask", Side.SELL, maker_ask, quantity),
        )
    bid = snapshot.best_bid[0] if snapshot.best_bid else None
    ask = snapshot.best_ask[0] if snapshot.best_ask else None
    if trader.role == "value":
        # React to current executable quotes, rather than trade at a phantom mark.
        if ask is not None and ask + spread <= reference:
            return (Intent("act", Side.BUY, ask, quantity),)
        if bid is not None and bid - spread >= reference:
            return (Intent("act", Side.SELL, bid, quantity),)
        return ()
    if trader.role == "momentum":
        if momentum_anchor_policy == "prior-traded-close-v1":
            if momentum_anchor is None or momentum_anchor.completed_through_tick >= window:
                raise ValueError("missing or non-prior momentum anchor")
            if momentum_anchor.price_ticks is None or snapshot.last_trade_tick is None:
                return ()
            if snapshot.last_price_ticks is None or not (
                    momentum_anchor.last_trade_tick <= snapshot.last_trade_tick <= window):
                raise ValueError("current actual mark incompatible with frozen prior close")
            if (snapshot.last_trade_tick == momentum_anchor.last_trade_tick
                    and snapshot.last_price_ticks != momentum_anchor.price_ticks):
                raise ValueError("same actual trade has inconsistent price")
            momentum = snapshot.last_price_ticks - momentum_anchor.price_ticks + shading
        else:
            opened = snapshot.open_price_ticks or reference
            momentum = last - opened + shading
        if momentum == 0:
            return ()
        side = Side.BUY if momentum > 0 else Side.SELL
    elif trader.role == "noise" and sentiment_bps != 0:
        buy_probability = max(1000, min(9000, 5000 + 2 * sentiment_bps))
        side = Side.BUY if rng.randrange(10_000) < buy_probability else Side.SELL
    else:
        side = Side.BUY if rng.randrange(2) == 0 else Side.SELL
    if trader.role == "liquidity" or trader.role == "momentum":
        executable = ask if side is Side.BUY else bid
        if executable is None:
            # No opposite book: an ordinary passive limit, never assumed filled.
            executable = last
        intent = Intent("act", side, _price(spec, executable), quantity)
        if willingness_policy == "bounded-willingness-v1":
            return _bounded_price_taker(trader, spec, intent, mark, seed, window, account, fee_bps)
        return (intent,)
    # A bounded noise trader sometimes posts an aggressive limit and sometimes
    # supplies liquidity. The order book, not a fitted price formula, settles.
    offset = rng.randint(-2 * spread, 2 * spread)
    tick = _price(spec, (reference + last) // 2 + offset + shading)
    return (Intent("act", side, tick, quantity),)


def _size_nonmaker_intents(
    intents: tuple[Intent, ...], trader: BackgroundTrader, spec: InstrumentSpec,
    mark: int, seed: int, account: AccountState, fee_bps: int,
    audit: dict[str, dict[str, int]] | None = None,
    quantity_cap: int | None = None,
) -> tuple[Intent, ...]:
    """Opt-in deterministic role risk budget; preserve existing side/limit gate.

    Risk amount uses the lesser of initial cash and initial inventory valued at
    the current public mark. Actor-keyed intensity does not consume direction
    streams. Exact reservation uses conservative carry fee ceiling per unit.
    No minimum quantity forced, no extra issuance, no unavailable side.
    """
    if (trader.role not in ROLE_INTENSITY_BPS or account.account_id != trader.participant_id
            or not 0 <= fee_bps <= 10000 or mark <= 0 or spec.lot_size != 1
            or min(account.available_cash_minor, account.available_position(trader.symbol)) < 0
            or len(intents) > 1
            or (quantity_cap is not None and (type(quantity_cap) is not int or quantity_cap < 0))):
        raise ValueError("invalid role sizing inputs")
    counters = (audit.setdefault(trader.role, {}) if audit is not None else {})
    def count(key: str, value: int = 1) -> None:
        counters[key] = counters.get(key, 0) + value
    count("windows")
    if not intents:
        count("original_no_intent")
        return ()
    count("original_intents")
    base = intents[0]
    if base.slot != "act" or base.price_ticks <= 0:
        raise ValueError("unexpected role intent")
    lo, hi = ROLE_INTENSITY_BPS[trader.role]
    intensity = SeededRandomStreams(seed).stream(
        f"role-notional-sizing-v1:{trader.participant_id}"
    ).randint(lo, hi)
    budget = min(trader.initial_cash_minor, trader.initial_quantity * mark) * intensity // 10000
    unit = base.price_ticks * spec.lot_size
    durable_lots = (2**31 - 1) // spec.lot_size
    if base.side is Side.BUY:
        budget_lots = _carry_affordable_units(spec, base.price_ticks, budget, fee_bps)
        available_lots = _carry_affordable_units(
            spec, base.price_ticks, account.available_cash_minor, fee_bps
        )
        cap_name = "cash"
    else:
        budget_lots = budget // unit
        available_lots = account.available_position(trader.symbol) // spec.lot_size
        cap_name = "inventory"
    lots = min(budget_lots, available_lots, durable_lots)
    if quantity_cap is not None and quantity_cap < lots * spec.lot_size:
        count("capped_passive_target")
        lots = quantity_cap // spec.lot_size
    if lots <= 0:
        count("sizing_skips")
        if budget_lots <= 0:
            count("skip_budget")
        if available_lots <= 0:
            count("skip_" + cap_name)
        if durable_lots <= 0:
            count("skip_quantity_bound")
        return ()
    if available_lots < budget_lots:
        count("capped_" + cap_name)
    if durable_lots < min(budget_lots, available_lots):
        count("capped_quantity_bound")
    quantity = lots * spec.lot_size
    notional = quantity * base.price_ticks
    if (quantity > 2**31 - 1
            or (base.side is Side.BUY and
                unit_lot_buy_reserve(base.price_ticks, quantity, fee_bps) > min(budget, account.available_cash_minor))
            or (base.side is Side.SELL and
                (notional > budget or quantity > account.available_position(trader.symbol)))):
        raise RuntimeError("role sizing violated finite budget")
    count("sized_intents")
    return (replace(base, quantity=quantity),)


def _record_final_role_intent(
    role: Role, original_quantity: int, sized: Intent, final: Intent | None,
    audit: dict[str, dict[str, int]] | None,
) -> None:
    """Record actual emitted intents after the per-submit fresh guard.

    A final cash skip belongs to sizing_skips, not emitted_intents. This keeps
    the retained aggregate role audit aligned with the actual submitted rows.
    """
    if audit is None:
        return
    counters = audit.setdefault(role, {})
    def count(key: str, value: int = 1) -> None:
        counters[key] = counters.get(key, 0) + value
    if final is None:
        count("sizing_skips")
        count("skip_cash")
        count("fresh_cash_skipped")
        return
    if final.quantity < sized.quantity:
        count("fresh_cash_capped")
    count("emitted_intents")
    count("original_quantity", original_quantity)
    count("emitted_quantity", final.quantity)
    count("emitted_notional", final.quantity * final.price_ticks)
    count("emitted_" + final.side.value)


def _order_id(trader: BackgroundTrader, window: int, slot: str) -> str:
    return f"world:{trader.participant_id}:{window}:{slot}"


def validate_maker_center_scope(window: int, references: Mapping[str, int] | None,
                                symbols: set[str], audit: list[dict[str, Any]] | None) -> None:
    if ((references is None) != (audit is None)
            or references is not None and (
                type(window) is not int or not 313 <= window <= 840 or set(references) != symbols
                or any(type(v) is not int or v <= 0 for v in references.values())
                or audit != [])):
        raise ValueError("invalid post-effect maker-center map/coverage/audit")


def execute_background_window(
    manager: RunManager, run_id: str, roster: Sequence[BackgroundTrader],
    principals: Mapping[str, ParticipantPrincipal],
    references: Mapping[str, int], seed: int, window: int, *, group_traders: int = 1,
    sentiments: Mapping[str, int] | None = None,
    maker_policy: MakerPolicy = "inventory-v1",
    experimental_large_groups: bool = False,
    maker_quote_anchor_policy: MakerQuoteAnchorPolicy = DEFAULT_MAKER_QUOTE_ANCHOR,
    willingness_policy: WillingnessPolicy = DEFAULT_WILLINGNESS_POLICY,
    role_sizing_policy: RoleSizingPolicy = "fixed-lots-v1",
    role_sizing_audit: dict[str, dict[str, int]] | None = None,
    momentum_anchor_policy: MomentumAnchorPolicy = "genesis-open-v1",
    momentum_anchors: Mapping[str, PriorTradedClose] | None = None,
    formal_tick_offset: int = 120,
    windows_per_day: int = 24,
    actor_refresh_policy: str = "seeded-phase-permutation-v1",
    maker_center_references: Mapping[str, int] | None = None,
    maker_center_audit: list[dict[str, Any]] | None = None,
    endogenous: EndogenousPolicy | None = None,
) -> BackgroundWindowResult:
    """Cancel existing previous-window orders and submit this window's intent.

    Two deterministic phases: refresh makers, then decision traders. Every
    cancellation and submission is a durable RunManager action. The outer
    operator must advance logical time and decide when entrants can act.
    Rejections are counted, not rewritten into successful activity.
    """
    # Larger internal groups are an explicitly selected diagnostic, not a
    # change to the published trial/matrix admission range.
    if actor_refresh_policy != "seeded-phase-permutation-v1":
        raise ValueError("bound carry actor requires seeded phase permutation")
    max_traders = MAX_GROUP_ACTIONS if experimental_large_groups else 64
    if (type(window) is not int or window < 1 or type(group_traders) is not int
            or type(experimental_large_groups) is not bool
            or not 1 <= group_traders <= max_traders
            or maker_policy not in ("legacy", "inventory-v1")
            or maker_quote_anchor_policy not in MAKER_QUOTE_ANCHOR_POLICIES
            or willingness_policy not in WILLINGNESS_POLICIES
            or role_sizing_policy not in ("fixed-lots-v1", "role-notional-sizing-v1")
            or momentum_anchor_policy not in ("genesis-open-v1", "prior-traded-close-v1")):
        raise ValueError("invalid world window or background batch size")
    run = manager.get_run(run_id)
    if (type(run.config) is not FeeBoundExperimentConfig or run.config.fee_policy != ACCOUNT_CARRY_FEE_POLICY
            or type(formal_tick_offset) is not int or formal_tick_offset != 120
            or type(windows_per_day) is not int or windows_per_day != 24
            or window != run.current_tick or maker_policy != "inventory-v1"
            or maker_quote_anchor_policy != "reference-on-untraded-v1"
            or willingness_policy != "bounded-willingness-v1"):
        raise ValueError("unbound or incompatible carry actor execution")
    if window <= formal_tick_offset:
        if (role_sizing_policy != "fixed-lots-v1" or momentum_anchor_policy != "genesis-open-v1"
                or momentum_anchors is not None):
            raise ValueError("historical carry actor requires fixed sizing and genesis-open direction")
    elif role_sizing_policy != "role-notional-sizing-v1" or momentum_anchor_policy != "prior-traded-close-v1":
        raise ValueError("formal carry actor requires role sizing and prior close")
    specs = {item.instrument_id: item for item in run.config.instruments}
    if any(spec.lot_size != 1 for spec in specs.values()):
        raise ValueError("bound carry actor supports unit lots only")
    signals = sentiments if sentiments is not None else {}
    if momentum_anchor_policy == "prior-traded-close-v1":
        if (type(formal_tick_offset) is not int or formal_tick_offset < 0
                or windows_per_day not in (6, 24) or window <= formal_tick_offset
                or momentum_anchors is None or set(momentum_anchors) != set(specs)):
            raise ValueError("invalid formal momentum anchor mapping")
        boundary = formal_tick_offset + ((window-formal_tick_offset-1)//windows_per_day)*windows_per_day
        if any(not isinstance(v, PriorTradedClose) or v.completed_through_tick != boundary
               for v in momentum_anchors.values()):
            raise ValueError("momentum anchor must match latest completed prior day")
    if (
        set(principals) != {item.participant_id for item in roster}
        or (endogenous is None and (set(references) != set(specs)
                                    or any(type(v) is not int or v <= 0 for v in references.values())))
        or (endogenous is not None and bool(references))
        or not set(signals) <= set(specs)
        or any(type(v) is not int or not -10_000 <= v <= 10_000 for v in signals.values())
        or any(item.symbol not in specs for item in roster)
        or len(set(principals)) != len(roster)
        or any(p.run_id != run_id or p.participant_id != pid for pid, p in principals.items())
    ):
        raise ValueError("market inputs do not match registered background population")
    validate_maker_center_scope(window, maker_center_references, set(specs), maker_center_audit)
    if endogenous is not None:
        if type(endogenous) is not EndogenousPolicy or maker_center_references is not None:
            raise ValueError("public-value profile cannot compose with a normative maker mask")
        endogenous.start_market_window(
            specs, {symbol: run.snapshot(symbol) for symbol in specs}, window,
        )
    submitted = accepted = cancelled = cancelled_accepted = rejected = fills = 0
    # A bounded background-only transaction never encloses entrant code or
    # wall-clock waiting. If a group fails the entire trial must be abandoned;
    # never reuse the speculative RunManager or publish its score.
    store = manager._store
    if group_traders > 1 and not isinstance(store, _HybridWriteStore):
        raise ValueError("grouped backgrounds require the authoritative hybrid writer")

    def chunks(items: Sequence[_T], size: int) -> Iterator[Sequence[_T]]:
        for offset in range(0, len(items), size):
            yield items[offset:offset + size]

    def transaction() -> AbstractContextManager[None]:
        if group_traders == 1:
            return nullcontext()
        assert isinstance(store, _HybridWriteStore)
        return store.action_group()

    # Exact previous order IDs make the policy reconstructible without a hidden
    # rolling in-memory list. No unrelated entrant orders are touched.
    if window > 1:
        for group in chunks(roster, group_traders):
            # Exact live-order checks must run against the committed head.
            # The group writer stages timeline rows until the group commits.
            # Every pending cancellation is unique and belongs to that trader;
            # cancelling one cannot fill or remove a different live order.
            candidates = tuple(
                (principals[trader.participant_id], _order_id(trader, window - 1, slot))
                for trader in group
                for slot in ("bid", "ask", "act")
            )
            pending = tuple(
                pair
                for batch in chunks(candidates, _MAX_BACKGROUND_LOOKUP_CANDIDATES)
                for pair in manager._own_live_order_pairs(run_id, batch)
            )
            # The read bound is independent of the transaction bound. Preserve
            # exact cancellation order even if a large group needs two commits.
            for cancel_group in chunks(pending, MAX_GROUP_ACTIONS):
                with transaction():
                    if group_traders > 1:
                        assert isinstance(store, _HybridWriteStore)
                        store.prefetch_absent_actions(run_id, tuple(
                            (principal.participant_id, f"{previous}:cancel")
                            for principal, previous in cancel_group
                        ))
                    for principal, previous in cancel_group:
                        receipt = manager.cancel_order(principal, f"{previous}:cancel", previous)
                        cancelled += 1
                        cancelled_accepted += int(receipt.accepted)
                        rejected += int(not receipt.accepted)
    for phase in (True, False):
        subset = tuple(trader for trader in roster if (trader.role == "maker") == phase)
        if actor_refresh_policy == "seeded-phase-permutation-v1":
            actors = sorted(subset, key=lambda actor: actor.participant_id)
            label = "maker" if phase else "taker"
            SeededRandomStreams(seed).stream(
                f"background-refresh:seeded-phase-permutation-v1:{label}:{window}"
            ).shuffle(actors)
            subset = tuple(actors)
        # Each maker can submit at most two intents, each other role one.
        # No transaction may exceed the operator's existing action bound.
        max_phase_traders = MAX_GROUP_ACTIONS // (2 if phase else 1)
        for group in chunks(subset, min(group_traders, max_phase_traders)):
            with transaction():
                if group_traders > 1:
                    assert isinstance(store, _HybridWriteStore)
                    # IDs depend only on the roster/window, not order decisions.
                    # Prove candidate absence against this same owned transaction;
                    # the store still checks exact keys and expected append head.
                    slots = ("bid", "ask") if phase else ("act",)
                    store.prefetch_absent_actions(run_id, tuple(
                        (trader.participant_id, _order_id(trader, window, slot))
                        for trader in group for slot in slots
                    ))
                for trader in group:
                    principal = principals[trader.participant_id]
                    snapshot = run.snapshot(trader.symbol)
                    audit_row: dict[str, Any] | None = ({} if phase and maker_center_references is not None else None)
                    if endogenous is not None:
                        # Profile dispatch exists only on explicit bound source.
                        # Neither the individual intent nor its notional budget
                        # receives a public analyst mark.
                        account = run.account(trader.participant_id)
                        intents = endogenous.intentions(
                            trader, specs[trader.symbol], snapshot, seed, window, account,
                            run.config.fee_bps, signals.get(trader.symbol, 0),
                            momentum_anchors[trader.symbol] if momentum_anchors is not None else None,
                        )
                        actor_scale = endogenous.reserve_scale(
                            trader, specs[trader.symbol], snapshot, seed, window,
                        )
                    else:
                        actor_scale = references[trader.symbol]
                        intents = background_intents(
                            trader, specs[trader.symbol], snapshot,
                            references[trader.symbol], seed, window,
                            sentiment_bps=signals.get(trader.symbol, 0), maker_policy=maker_policy,
                            account=(run.account(trader.participant_id)
                                     if ((phase and maker_policy == "inventory-v1") or
                                         (willingness_policy == "bounded-willingness-v1"
                                          and trader.role in ("liquidity", "momentum")))
                                     else None),
                            fee_bps=run.config.fee_bps,
                            maker_quote_anchor_policy=maker_quote_anchor_policy,
                            willingness_policy=willingness_policy,
                            momentum_anchor_policy=momentum_anchor_policy,
                            momentum_anchor=(momentum_anchors[trader.symbol]
                                             if momentum_anchor_policy == "prior-traded-close-v1" else None),
                            maker_center_reference=(maker_center_references[trader.symbol]
                                if phase and maker_center_references is not None else None),
                            maker_center_audit=audit_row,
                        )
                    if audit_row is not None:
                        audit_row["intents"] = [asdict(i) for i in intents]
                        audit_row["submissions"] = []
                    role_sized = not phase and role_sizing_policy == "role-notional-sizing-v1"
                    original_quantity = intents[0].quantity if intents else 0
                    if role_sized:
                        quantity_cap = (
                            endogenous.passive_quantity_cap(
                                trader, snapshot, run.account(trader.participant_id), intents[0], seed,
                            ) if endogenous is not None and intents else None
                        )
                        intents = _size_nonmaker_intents(
                            intents, trader, specs[trader.symbol], actor_scale,
                            seed, run.account(trader.participant_id), run.config.fee_bps,
                            role_sizing_audit, quantity_cap=quantity_cap,
                        )
                    if len(intents) > (2 if phase else 1):
                        raise RuntimeError("background intent count exceeds group bound")
                    for sized_intent in intents:
                        # In a grouped transaction the actual in-memory account is
                        # updated after each accepted action. Read it again here,
                        # with no pre-group or previous-actor account cache.
                        intent = _fresh_cash_submission(
                            sized_intent, trader, specs[trader.symbol], run.config.fee_bps, run.account,
                        )
                        if role_sized:
                            _record_final_role_intent(
                                trader.role, original_quantity, sized_intent, intent, role_sizing_audit
                            )
                        if intent is None:
                            continue
                        order_id = _order_id(trader, window, intent.slot)
                        receipt = manager.submit_order(
                            principal, order_id, order_id, trader.symbol,
                            intent.side, intent.price_ticks, intent.quantity,
                        )
                        if endogenous is not None:
                            endogenous.record_submission(
                                trader, window, intent, receipt.accepted, len(receipt.trades),
                            )
                        if audit_row is not None:
                            audit_row["submissions"].append({"order_id": order_id,
                                "intent": asdict(intent), "accepted": receipt.accepted})
                        submitted += 1
                        accepted += int(receipt.accepted)
                        rejected += int(not receipt.accepted)
                        fills += len(receipt.trades)
                    if audit_row is not None:
                        assert maker_center_audit is not None
                        maker_center_audit.append(audit_row)
    return BackgroundWindowResult(
        submitted, accepted, cancelled, cancelled_accepted, rejected, fills,
    )
