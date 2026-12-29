"""Standalone static-order-book liquidity diagnostic, never a score or fill.

The probe ignores the entrant's own orders and portfolio, does not submit/cancel
orders, and has no product or replay wiring. Attach only at independently
reconciled closed cuts in a future prospectively committed experiment.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
from typing import Any

from marketworld.evaluation.fee_settlement_trace_v2 import (
    FeeSettlementCutV2, FeeTraceIdentityV2, project_carry_fee,
)
from marketworld.evaluation.intraday_bound_quote_risk_v2 import _CutLocation, _reconcile_cut
from marketworld.evaluation.intraday_independent_valuation_research import _top, digest
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Order, Side
from marketworld.runs.checkpoint import config_fingerprint
from marketworld.runs.experiment import ExperimentRun, FeeBoundExperimentConfig

VERSION = "standardized-static-book-liquidity-v1-research"
NOTIONAL_TIERS_MINOR = (100_000, 1_000_000, 10_000_000)


@dataclass(frozen=True, slots=True)
class LiquidityPolicy:
    """Fixed comparable quantity targets; reference prices must be opening public prices."""

    start_tick: int
    end_tick: int
    stride: int
    reference_prices_ticks: tuple[tuple[str, int], ...]
    notional_tiers_minor: tuple[int, ...] = NOTIONAL_TIERS_MINOR
    maximum_quote_age_ticks: int = 4
    version: str = VERSION

    def __post_init__(self) -> None:
        if (
            self.version != VERSION
            or any(type(v) is not int for v in (
                self.start_tick, self.end_tick, self.stride, self.maximum_quote_age_ticks,
            ))
            or not 0 <= self.start_tick <= self.end_tick
            or not 1 <= self.stride <= 720
            or self.end_tick - self.start_tick > 720
            or (self.end_tick - self.start_tick) % self.stride
            or not 0 <= self.maximum_quote_age_ticks <= 720
            or type(self.reference_prices_ticks) is not tuple
            or not 1 <= len(self.reference_prices_ticks) <= 100
            or any(
                type(item) is not tuple or len(item) != 2
                or type(item[0]) is not str or not item[0]
                or type(item[1]) is not int or item[1] <= 0
                for item in self.reference_prices_ticks
            )
            or tuple(sorted(dict(self.reference_prices_ticks).items())) != self.reference_prices_ticks
            or type(self.notional_tiers_minor) is not tuple
            or not 1 <= len(self.notional_tiers_minor) <= 8
            or any(type(v) is not int or not 1 <= v <= 2**63 - 1 for v in self.notional_tiers_minor)
            or tuple(sorted(set(self.notional_tiers_minor))) != self.notional_tiers_minor
        ):
            raise ValueError("invalid liquidity policy")

    @property
    def commitment(self) -> str:
        return digest(asdict(self))


@dataclass(frozen=True, slots=True)
class StaticBook:
    """Immutable copy of an actual instrument book, including self orders for exclusion."""

    spec: InstrumentSpec
    tick: int
    halted: bool
    orders: tuple[tuple[Order, int, int], ...]


def _validate_book(book: StaticBook) -> None:
    if (
        type(book) is not StaticBook or type(book.spec) is not InstrumentSpec
        or type(book.tick) is not int or book.tick < 0 or type(book.halted) is not bool
        or type(book.orders) is not tuple
    ):
        raise ValueError("invalid static book")
    seen: set[int] = set()
    order_ids: set[str] = set()
    for item in book.orders:
        if type(item) is not tuple or len(item) != 3:
            raise ValueError("invalid resting tuple")
        order, quantity, sequence = item
        if (
            type(order) is not Order or type(order.side) is not Side
            or type(order.price_ticks) is not int or type(order.quantity) is not int
            or type(order.submitted_at) is not int or not 0 <= order.submitted_at <= book.tick
            or type(quantity) is not int or not 0 < quantity <= order.quantity
            or quantity % book.spec.lot_size
            or type(sequence) is not int or sequence < 0 or sequence in seen
            or order.order_id in order_ids
        ):
            raise ValueError("invalid reconstructed depth")
        book.spec.validate_order(order)
        seen.add(sequence)
        order_ids.add(order.order_id)


def _project_side(
    book: StaticBook, resting: list[tuple[Order, int, int]], side: Side,
    target: int, reference: int, tier: int, fee_bps: int, max_age: int,
    bid: dict[str, int] | None, ask: dict[str, int] | None,
) -> dict[str, Any]:
    # Each probe starts a separate synthetic zero-carry account with unlimited
    # buying power/inventory. No cross-tier consumption or settlement occurs.
    top = ask if side is Side.BUY else bid
    remaining, gross, fees, remainder, fresh, age_share = target, 0, 0, 0, 0, 0
    worst = None
    opposite = Side.SELL if side is Side.BUY else Side.BUY
    if not book.halted:
        for order, quantity, _ in sorted(
            (item for item in resting if item[0].side is opposite),
            key=lambda item: (
                item[0].price_ticks if side is Side.BUY else -item[0].price_ticks, item[2],
            ),
        ):
            take = min(remaining, quantity)
            if not take:
                break
            notional = take * order.price_ticks
            charge, remainder = project_carry_fee(notional, fee_bps, remainder)
            gross += notional
            fees += charge
            remaining -= take
            age = book.tick - order.submitted_at
            age_share += age * take
            fresh += take if age <= max_age else 0
            worst = order.price_ticks
    filled = target - remaining
    sign = 1 if side is Side.BUY else -1
    midpoint_x2 = bid["price_ticks"] + ask["price_ticks"] if bid and ask else None
    # Positive shortfall is worse for either side. Ratios are exact integer
    # numerators/denominators, not rounded or treated as zero when undefined.
    best = top["price_ticks"] if top is not None else None
    return {
        "probe_side": side.value, "requested_notional_minor": tier,
        "reference_price_ticks": reference, "target_quantity": target,
        "reference_target_minor": target * reference,
        "filled_quantity": filled, "residual_quantity": remaining,
        "reference_filled_minor": filled * reference,
        "full_static_fill": remaining == 0, "fresh_filled_quantity": fresh,
        "fill_fraction": (filled, target),
        "vwap_ticks": (gross, filled) if filled else None,
        "worst_fill_price_ticks": worst,
        "filled_age_ticks": (age_share, filled) if filled else None,
        "hypothetical_gross_minor": gross, "hypothetical_fee_minor": fees,
        "hypothetical_fee_remainder": remainder,
        "hypothetical_cash_cost_or_proceeds_minor": gross + sign * fees,
        "slippage_vs_best_bps": (
            sign * (gross - filled * best) * 10_000, filled * best,
        ) if filled and best is not None else None,
        "slippage_vs_midpoint_bps": (
            sign * (2 * gross - filled * midpoint_x2) * 10_000, filled * midpoint_x2,
        ) if filled and midpoint_x2 is not None else None,
        "opposite_top_fresh_support": (
            not book.halted and top is not None and top["fresh_quantity"] >= target
        ),
    }


def project_book(
    book: StaticBook, entrant: str, policy: LiquidityPolicy, fee_bps: int,
) -> dict[str, Any]:
    """Independent hypothetical single-symbol two-sided probes, never trade actions."""
    _validate_book(book)
    if type(entrant) is not str or not entrant or type(policy) is not LiquidityPolicy:
        raise ValueError("exact liquidity policy and excluded entrant required")
    project_carry_fee(0, fee_bps, 0)
    if (
        not policy.start_tick <= book.tick <= policy.end_tick
        or (book.tick - policy.start_tick) % policy.stride
    ):
        raise ValueError("book outside committed grid")
    reference = dict(policy.reference_prices_ticks).get(book.spec.instrument_id)
    if reference is None or reference != book.spec.initial_price_ticks:
        raise ValueError("reference differs from committed genesis price")
    other = [item for item in book.orders if item[0].participant_id != entrant]
    bid = _top(other, Side.BUY, book.tick, policy.maximum_quote_age_ticks)
    ask = _top(other, Side.SELL, book.tick, policy.maximum_quote_age_ticks)
    if bid and ask and bid["price_ticks"] >= ask["price_ticks"]:
        raise ValueError("crossed or locked independent book")
    sides = []
    for tier in policy.notional_tiers_minor:
        lot = book.spec.lot_size
        target = ((tier + reference * lot - 1) // (reference * lot)) * lot
        for side in (Side.BUY, Side.SELL):
            sides.append(_project_side(
                book, other, side, target, reference, tier, fee_bps,
                policy.maximum_quote_age_ticks, bid, ask,
            ))
    return {
        "instrument_id": book.spec.instrument_id, "tick": book.tick,
        "trading_halted": book.halted, "independent_bid": bid, "independent_ask": ask,
        "two_sided_quoted": bid is not None and ask is not None,
        "two_sided_fresh": bool(
            not book.halted and bid and ask and bid["fresh_quantity"] and ask["fresh_quantity"]
        ),
        "spread_ticks": ask["price_ticks"] - bid["price_ticks"] if bid and ask else None,
        "own_order_count_excluded": len(book.orders) - len(other),
        "probes": sides,
    }


class LiquidityDiagnostic:
    """Fixed-grid offline accumulator; capture requires actual reconciled fee cuts.

    Inputs must originate from the independent replay, not an entrant HTTP frame.
    Full cut grid must complete before result. No mutable book/account escapes.
    """

    def __init__(
        self, config: FeeBoundExperimentConfig, entrant: str, policy: LiquidityPolicy,
        *, expected_policy_sha256: str,
    ) -> None:
        if (
            type(config) is not FeeBoundExperimentConfig or type(policy) is not LiquidityPolicy
            or policy.commitment != expected_policy_sha256
            or type(entrant) is not str or not entrant
            or policy.end_tick > config.duration_ticks
            or tuple(sorted((s.instrument_id, s.initial_price_ticks) for s in config.instruments))
               != policy.reference_prices_ticks
        ):
            raise ValueError("bound liquidity config/grid/policy differs")
        self._config = config
        self._config_sha = config_fingerprint(config)
        self._entrant = entrant
        self._policy = policy
        self._next_tick = policy.start_tick
        self._last_sequence = 0
        self._first_observed_cut: dict[str, Any] | None = None
        self._last_observed_cut: dict[str, Any] | None = None
        self._identity: FeeTraceIdentityV2 | None = None
        self._rows_hash = sha256()
        self._symbol_cells = 0
        self._quote_cells = 0
        self._fresh_quote_cells = 0
        self._halt_cells = 0
        self._top_age = {
            side: {"quoted_cells": 0, "fresh_cells": 0, "oldest_age_ticks_sum": 0,
                   "newest_age_ticks_sum": 0, "oldest_age_ticks_max": 0,
                   "top_quantity": 0, "fresh_top_quantity": 0}
            for side in ("bid", "ask")
        }
        self._spread_ticks_sum = 0
        self._aggregates: dict[tuple[int, str], dict[str, int]] = {}

    def wants_tick(self, tick: int) -> bool:
        """True only for the next committed observation (not a missing-cut waiver)."""
        return tick == self._next_tick and tick <= self._policy.end_tick

    def capture_verified_cut(
        self, run: ExperimentRun, cut: FeeSettlementCutV2, identity: FeeTraceIdentityV2,
        *, sequence: int, event_hash_sha256: str, account_ids: set[str],
        trade_count: int, last_paid_cursor: tuple[int, int] | None,
    ) -> tuple[dict[str, Any], ...]:
        """Use exact durable replay location/count/cursor, independently reconciled.

        Future seam: replay_fee_bound_quote_risk_v2, at the closing advance cut
        after its existing _reconcile_cut. Caller can share that validated cut;
        this standalone entry point intentionally repeats reconciliation.
        """
        if (
            run.config != self._config or run.current_tick != self._next_tick
            or self._next_tick > self._policy.end_tick or sequence <= self._last_sequence
            or type(event_hash_sha256) is not str or len(event_hash_sha256) != 64
            or any(c not in "0123456789abcdef" for c in event_hash_sha256)
            or self._entrant not in account_ids
            or type(identity) is not FeeTraceIdentityV2
            or (self._identity is not None and identity != self._identity)
            or identity.run_id != self._config.run_id
            or identity.bound_config_fingerprint != self._config_sha
            or identity.fee_execution_binding != self._config.fee_execution_binding
        ):
            raise ValueError("liquidity cut identity/grid differs")
        _reconcile_cut(
            run, cut, identity, _CutLocation(sequence, event_hash_sha256, run.current_tick),
            account_ids, trade_count, last_paid_cursor,
        )
        market = run._market
        exchange = market._exchange
        # Copy only resting state while holding the same ordered locks as risk.
        with run._lock, market._lock, exchange._lock:
            books = tuple(
                StaticBook(
                    spec, run.current_tick, market._states[spec.instrument_id].trading_halted,
                    tuple(exchange._books[spec.instrument_id].state_view().iter_resting()),
                )
                for spec in sorted(run.config.instruments, key=lambda x: x.instrument_id)
            )
        rows = tuple(project_book(book, self._entrant, self._policy, cut.fee_bps) for book in books)
        # All projections validated before any aggregate advances; only scalar
        # counts and a streaming digest persist, not raw books or order IDs.
        self._rows_hash.update(bytes.fromhex(digest({
            "sequence": sequence, "head": event_hash_sha256, "rows": rows,
        })))
        for row in rows:
            self._symbol_cells += 1
            self._quote_cells += int(row["two_sided_quoted"])
            self._fresh_quote_cells += int(row["two_sided_fresh"])
            self._halt_cells += int(row["trading_halted"])
            if row["spread_ticks"] is not None:
                self._spread_ticks_sum += row["spread_ticks"]
            for side in ("bid", "ask"):
                top = row[f"independent_{side}"]
                if top is not None:
                    age = self._top_age[side]
                    age["quoted_cells"] += 1
                    age["fresh_cells"] += int(top["fresh_quantity"] > 0)
                    age["top_quantity"] += top["quantity"]
                    age["fresh_top_quantity"] += top["fresh_quantity"]
                    age["oldest_age_ticks_sum"] += top["oldest_age_ticks"]
                    age["newest_age_ticks_sum"] += top["newest_age_ticks"]
                    age["oldest_age_ticks_max"] = max(
                        age["oldest_age_ticks_max"], top["oldest_age_ticks"],
                    )
            for probe in row["probes"]:
                key = (probe["requested_notional_minor"], probe["probe_side"])
                agg = self._aggregates.setdefault(key, {
                    "cells": 0, "full_fill_cells": 0, "partial_fill_cells": 0,
                    "zero_fill_cells": 0, "fresh_top_support_cells": 0,
                    "reference_target_minor": 0, "reference_filled_minor": 0,
                    "reference_fresh_filled_minor": 0, "gross_minor": 0, "fee_minor": 0,
                    "filled_age_share_ticks": 0, "filled_age_shares": 0,
                    "best_slippage_bps_numerator": 0, "best_slippage_bps_denominator": 0,
                    "midpoint_slippage_bps_numerator": 0, "midpoint_slippage_bps_denominator": 0,
                    "midpoint_slippage_cells": 0,
                })
                agg["cells"] += 1
                agg["full_fill_cells"] += int(probe["full_static_fill"])
                agg["partial_fill_cells"] += int(0 < probe["filled_quantity"] < probe["target_quantity"])
                agg["zero_fill_cells"] += int(probe["filled_quantity"] == 0)
                agg["fresh_top_support_cells"] += int(probe["opposite_top_fresh_support"])
                agg["reference_target_minor"] += probe["reference_target_minor"]
                agg["reference_filled_minor"] += probe["reference_filled_minor"]
                agg["reference_fresh_filled_minor"] += (
                    probe["fresh_filled_quantity"] * probe["reference_price_ticks"]
                )
                agg["gross_minor"] += probe["hypothetical_gross_minor"]
                agg["fee_minor"] += probe["hypothetical_fee_minor"]
                if probe["filled_age_ticks"] is not None:
                    agg["filled_age_share_ticks"] += probe["filled_age_ticks"][0]
                    agg["filled_age_shares"] += probe["filled_age_ticks"][1]
                for field in ("best", "midpoint"):
                    value = probe[f"slippage_vs_{field}_bps"]
                    if value is not None:
                        agg[f"{field}_slippage_bps_numerator"] += value[0]
                        agg[f"{field}_slippage_bps_denominator"] += value[1]
                        if field == "midpoint":
                            agg["midpoint_slippage_cells"] += 1
        self._last_sequence = sequence
        location = {"tick": run.current_tick, "sequence": sequence, "event_hash_sha256": event_hash_sha256}
        if self._first_observed_cut is None:
            self._first_observed_cut = location
        self._last_observed_cut = location
        self._identity = identity
        self._next_tick += self._policy.stride
        return rows

    def result(self) -> dict[str, Any]:
        if self._next_tick <= self._policy.end_tick or self._identity is None:
            raise ValueError("committed liquidity grid incomplete")
        return {
            "version": VERSION, "policy": asdict(self._policy),
            "policy_sha256": self._policy.commitment,
            "bound_config_sha256": self._config_sha,
            "verified_trace_identity": asdict(self._identity),
            "last_observed_sequence": self._last_sequence,
            "first_observed_cut": dict(self._first_observed_cut or {}),
            "last_observed_cut": dict(self._last_observed_cut or {}),
            "rows_stream_sha256": self._rows_hash.hexdigest(),
            "symbol_cells": self._symbol_cells,
            "two_sided_quoted_cells": self._quote_cells,
            "two_sided_fresh_cells": self._fresh_quote_cells,
            "halted_cells": self._halt_cells,
            "mean_displayed_spread_ticks": (
                self._spread_ticks_sum, self._quote_cells
            ) if self._quote_cells else None,
            "top_quote_age_by_side": [
                {"book_side": side, **age,
                 "mean_oldest_age_ticks": (age["oldest_age_ticks_sum"], age["quoted_cells"])
                     if age["quoted_cells"] else None,
                 "mean_newest_age_ticks": (age["newest_age_ticks_sum"], age["quoted_cells"])
                     if age["quoted_cells"] else None,
                 "oldest_age_ticks_max": age["oldest_age_ticks_max"]
                     if age["quoted_cells"] else None}
                for side, age in sorted(self._top_age.items())
            ],
            "by_tier_and_side": [
                {"requested_notional_minor": tier, "probe_side": side, **values,
                 "mean_filled_age_ticks": (values["filled_age_share_ticks"], values["filled_age_shares"])
                     if values["filled_age_shares"] else None}
                for (tier, side), values in sorted(self._aggregates.items())
            ],
            "score_eligible": False, "ranking_eligible": False,
            "warning": (
                "Static, separate zero-carry probes; not actual or guaranteed fills. "
                "Fixed opening-price reference notional; slippage aggregates use exact "
                "filled-notional weights and exclude undefined points. No held risk imputation."
            ),
        }
