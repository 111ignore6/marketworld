"""Terminal order-book execution diagnostic, independent of equity-curve scoring."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY, account_carry_charge
from marketworld.market.models import Side
from marketworld.runs.experiment import ExperimentRun, RunStatus

LIQUIDATION_POLICY = "marketworld-terminal-bid-liquidation-v1"
CARRY_LIQUIDATION_POLICY = "marketworld-terminal-bid-liquidation-account-carry-v1"


@dataclass(frozen=True, slots=True)
class InstrumentLiquidation:
    instrument_id: str
    held_quantity: int
    reserved_sell_quantity: int
    lot_size: int
    trading_halted: bool
    mark_price_ticks: int | None
    mark_source: str | None
    mark_tick: int | None
    marked_value_minor: int | None
    executable_quantity: int
    residual_quantity: int
    gross_proceeds_minor: int
    fees_minor: int
    net_proceeds_minor: int
    filled_bid_orders: int
    residual_marked_value_minor: int | None
    executed_mark_shortfall_minor: int | None


@dataclass(frozen=True, slots=True)
class TerminalLiquidation:
    policy_version: str
    participant_id: str
    logical_tick: int
    market_revision: int
    fee_bps: int
    initial_marked_equity_minor: int | None
    terminal_marked_equity_minor: int | None
    terminal_marked_return: float | None
    settled_cash_minor: int
    reserved_cash_minor: int
    gross_proceeds_minor: int
    fees_minor: int
    partial_liquidation_cash_minor: int
    residual_marked_value_minor: int | None
    fully_executable: bool
    full_liquidation_equity_minor: int | None
    full_liquidation_return: float | None
    marked_inventory_executable_fraction: float | None
    positions: tuple[InstrumentLiquidation, ...]


def _ratio(numerator: int, denominator: int | None) -> float | None:
    if denominator is None or denominator <= 0:
        return None
    try:
        value = numerator / denominator
    except OverflowError:
        return None
    return value if isfinite(value) else None


def _return(value: int | None, initial: int | None) -> float | None:
    if value is None or initial is None:
        return None
    return _ratio(value - initial, initial)


def evaluate_terminal_liquidation(
    run: ExperimentRun, participant_id: str,
) -> TerminalLiquidation:
    """Counterfactual maximum immediate sales against the actual terminal book.

    This is a per-participant, read-only diagnostic. Assume costless cancellation
    of all of this participant's resting orders before submitting one aggressive
    sell per instrument. Never consume their own bids, invent external orders,
    change a halted instrument, or value unexecuted quantities as zero. Different
    participants' counterfactuals are independent and do not share the same
    finite depth simultaneously. Only the closed run's snapshot is admissible.
    """
    with run._lock:
        if run.status is not RunStatus.COMPLETED:
            raise ValueError("terminal liquidation requires a completed run")
        if participant_id not in run._participant_ids:
            raise ValueError("unknown participant")
        market = run._market
        exchange = market._exchange
        with market._lock, exchange._lock:
            account = run.account(participant_id)
            initial = None
            if run.config.equity_sample_interval_ticks is not None:
                samples = run.equity_samples(participant_id)
                if samples and samples[0].point.tick == 0:
                    initial = samples[0].point.equity_minor
            rows: list[InstrumentLiquidation] = []
            mark_total: int | None = 0
            residual_mark_total: int | None = 0
            executed_mark_total: int = 0
            gross = fees = 0
            fee_carry = account.fee_remainder
            specs = {spec.instrument_id: spec for spec in run.config.instruments}
            for instrument_id, quantity in sorted(account.positions.items()):
                if quantity == 0:
                    continue
                if quantity < 0:
                    raise ValueError("terminal liquidation v1 requires nonnegative positions")
                spec = specs[instrument_id]
                state = market._states[instrument_id]
                # Existing durable state view is shared by both book backends.
                # Do not call best_bid/snapshot: those can trim lazy heap entries.
                max_sell = quantity - quantity % spec.lot_size
                remaining = max_sell
                filled_orders = proceeds = fee = 0
                if not state.trading_halted and remaining:
                    bids = sorted(
                        (
                            (order.price_ticks, sequence, open_quantity)
                            for order, open_quantity, sequence in
                            exchange._books[instrument_id].state_view().iter_resting()
                            if order.side is Side.BUY and order.participant_id != participant_id
                        ),
                        key=lambda entry: (-entry[0], entry[1]),
                    )
                    for price, _, bid_quantity in bids:
                        if not remaining:
                            break
                        take = min(remaining, bid_quantity)
                        if take <= 0 or take % spec.lot_size:
                            raise ValueError("invalid resting size in liquidation input")
                        if not spec.min_price_ticks <= price <= spec.max_price_ticks:
                            raise ValueError("invalid resting price in liquidation input")
                        notional = price * take
                        proceeds += notional
                        # Match actual ledger floor rounding once per resting fill.
                        if run.config.fee_policy == ACCOUNT_CARRY_FEE_POLICY:
                            charge, fee_carry = account_carry_charge(
                                notional, run.config.fee_bps, fee_carry
                            )
                            fee += charge
                        else:
                            fee += notional * run.config.fee_bps // 10_000
                        filled_orders += 1
                        remaining -= take
                executed = max_sell - remaining
                residual = quantity - executed
                mark = state.last_price_ticks
                marked = quantity * mark if mark is not None else None
                residual_marked = (
                    0 if residual == 0 else residual * mark if mark is not None else None
                )
                executed_mark = (
                    0 if executed == 0 else executed * mark if mark is not None else None
                )
                net = proceeds - fee
                rows.append(InstrumentLiquidation(
                    instrument_id=instrument_id,
                    held_quantity=quantity,
                    reserved_sell_quantity=account.reserved_positions.get(instrument_id, 0),
                    lot_size=spec.lot_size,
                    trading_halted=state.trading_halted,
                    mark_price_ticks=mark,
                    mark_source=(None if mark is None else
                                 "initial" if state.last_trade_tick is None else "last_trade"),
                    mark_tick=state.last_trade_tick,
                    marked_value_minor=marked,
                    executable_quantity=executed,
                    residual_quantity=residual,
                    gross_proceeds_minor=proceeds,
                    fees_minor=fee,
                    net_proceeds_minor=net,
                    filled_bid_orders=filled_orders,
                    residual_marked_value_minor=residual_marked,
                    executed_mark_shortfall_minor=(
                        None if executed_mark is None else executed_mark - net
                    ),
                ))
                mark_total = (
                    None if marked is None or mark_total is None else mark_total + marked
                )
                residual_mark_total = (
                    None if residual_marked is None or residual_mark_total is None
                    else residual_mark_total + residual_marked
                )
                if executed_mark is not None:
                    executed_mark_total += executed_mark
                gross += proceeds
                fees += fee
            full = all(row.residual_quantity == 0 for row in rows)
            cash = account.cash_minor + gross - fees
            marked_equity = None if mark_total is None else account.cash_minor + mark_total
            liquidation_equity = cash if full else None
            coverage = _ratio(executed_mark_total, mark_total)
            return TerminalLiquidation(
                policy_version=(CARRY_LIQUIDATION_POLICY if run.config.fee_policy == ACCOUNT_CARRY_FEE_POLICY
                                else LIQUIDATION_POLICY),
                participant_id=participant_id,
                logical_tick=run._kernel.now,
                market_revision=run.market_revision,
                fee_bps=run.config.fee_bps,
                initial_marked_equity_minor=initial,
                terminal_marked_equity_minor=marked_equity,
                terminal_marked_return=_return(marked_equity, initial),
                settled_cash_minor=account.cash_minor,
                reserved_cash_minor=account.reserved_cash_minor,
                gross_proceeds_minor=gross,
                fees_minor=fees,
                partial_liquidation_cash_minor=cash,
                residual_marked_value_minor=residual_mark_total,
                fully_executable=full,
                full_liquidation_equity_minor=liquidation_equity,
                full_liquidation_return=_return(liquidation_equity, initial),
                marked_inventory_executable_fraction=coverage,
                positions=tuple(rows),
            )
