"""Market aggregate: instrument rules, shared exchange, and observable market data."""

from collections.abc import Iterable
from dataclasses import dataclass
from threading import RLock
from typing import Literal

from marketworld.market.accounting import AccountState, JournalEntry, OrderReservation
from marketworld.market.exchange import Cancellation, Exchange
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY, LEGACY_FEE_POLICY, validate_fee_policy
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Order, Side, TopPriceDepth, Trade


@dataclass(frozen=True, slots=True)
class MarketSnapshot:
    instrument_id: str
    name: str
    revision: int
    best_bid: tuple[int, int] | None
    best_ask: tuple[int, int] | None
    last_price_ticks: int | None
    open_price_ticks: int | None
    high_price_ticks: int | None
    low_price_ticks: int | None
    cumulative_volume: int
    cumulative_turnover_minor: int
    last_trade_tick: int | None
    trading_halted: bool = False
    halt_reason: str | None = None


@dataclass(slots=True)
class _InstrumentState:
    spec: InstrumentSpec
    last_price_ticks: int | None
    open_price_ticks: int | None
    high_price_ticks: int | None
    low_price_ticks: int | None
    cumulative_volume: int = 0
    cumulative_turnover_minor: int = 0
    last_trade_tick: int | None = None
    trading_halted: bool = False
    halt_reason: str | None = None

    @classmethod
    def create(cls, spec: InstrumentSpec) -> "_InstrumentState":
        initial = spec.initial_price_ticks
        return cls(spec, initial, initial, initial, initial)

    def apply_trade(self, trade: Trade) -> None:
        if trade.instrument_id != self.spec.instrument_id:
            raise ValueError("trade instrument does not match market data state")
        price = trade.price_ticks
        if self.open_price_ticks is None:
            self.open_price_ticks = price
            self.high_price_ticks = price
            self.low_price_ticks = price
        else:
            self.high_price_ticks = max(self.high_price_ticks or price, price)
            self.low_price_ticks = min(self.low_price_ticks or price, price)
        self.last_price_ticks = price
        self.cumulative_volume += trade.quantity
        self.cumulative_turnover_minor += price * trade.quantity
        self.last_trade_tick = trade.executed_at


MARK_POLICY_VERSION = "last-trade-or-initial-v1"
PRICE_UNIT_VERSION = "one-minor-unit-per-tick-v1"


class MissingMarkError(ValueError):
    """A nonzero position has no defensible price under the selected policy."""


@dataclass(frozen=True, slots=True)
class PositionValuation:
    instrument_id: str
    quantity: int
    price_ticks: int
    mark_source: Literal["initial", "last_trade"]
    mark_tick: int | None
    value_minor: int


@dataclass(frozen=True, slots=True)
class PortfolioValuation:
    participant_id: str
    market_revision: int
    mark_policy_version: str
    price_unit_version: str
    cash_minor: int
    positions: tuple[PositionValuation, ...]
    equity_minor: int


class Market:
    """One simulated market with independent books and a shared portfolio ledger."""

    def __init__(self, instruments: Iterable[InstrumentSpec], fee_bps: int = 0, *,
                 fee_policy: str = LEGACY_FEE_POLICY) -> None:
        validate_fee_policy(fee_policy)
        specs = tuple(instruments)
        if fee_policy == ACCOUNT_CARRY_FEE_POLICY and any(spec.lot_size != 1 for spec in specs):
            raise ValueError("research carry fee requires unit lots")
        if not specs:
            raise ValueError("market requires at least one instrument")
        identifiers = tuple(spec.instrument_id for spec in specs)
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("instrument ids must be unique")
        self._specs = {spec.instrument_id: spec for spec in specs}
        self._states = {
            spec.instrument_id: _InstrumentState.create(spec) for spec in specs
        }
        self._exchange = Exchange(identifiers, fee_bps, fee_policy=fee_policy)
        self._revision = 0
        self._lock = RLock()

    @property
    def instrument_ids(self) -> tuple[str, ...]:
        return tuple(self._specs)

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    def register_participant(
        self,
        participant_id: str,
        cash_minor: int = 0,
        positions: dict[str, int] | None = None,
    ) -> None:
        with self._lock:
            self._exchange.register_participant(participant_id, cash_minor, positions)

    def submit_order(self, order: Order) -> list[Trade]:
        with self._lock:
            spec = self._spec_for(order.instrument_id)
            spec.validate_order(order)
            state = self._state_for(order.instrument_id)
            if state.trading_halted:
                detail = f": {state.halt_reason}" if state.halt_reason else ""
                raise ValueError(f"instrument trading is halted{detail}")
            trades = self._exchange.submit_order(order)
            for trade in trades:
                self._states[trade.instrument_id].apply_trade(trade)
            self._revision += 1
            return trades

    def cancel_order(
        self, order_id: str, *, participant_id: str | None = None
    ) -> Cancellation:
        with self._lock:
            cancellation = self._exchange.cancel_order(order_id, participant_id=participant_id)
            self._revision += 1
            return cancellation

    def set_trading_halt(
        self, instrument_id: str, halted: bool, reason: str | None = None
    ) -> None:
        """Set an instrument-level trading halt without cancelling resting orders."""
        if not isinstance(halted, bool):
            raise ValueError("halted must be a boolean")
        if halted and (reason is None or not reason.strip()):
            raise ValueError("a non-empty reason is required when halting trading")
        normalized_reason = reason.strip() if halted and reason is not None else None
        with self._lock:
            state = self._state_for(instrument_id)
            if (
                state.trading_halted == halted
                and state.halt_reason == normalized_reason
            ):
                return
            state.trading_halted = halted
            state.halt_reason = normalized_reason
            self._revision += 1

    def account(self, participant_id: str) -> AccountState:
        with self._lock:
            return self._exchange.account(participant_id)

    def own_order(self, participant_id: str, order_id: str) -> OrderReservation | None:
        with self._lock:
            return self._exchange.own_order(participant_id, order_id)

    def value_portfolio(self, participant_id: str) -> PortfolioValuation:
        """Value settled resources atomically at the current market revision.

        V1 uses the last executed trade, falling back to the configured initial
        price. Resting quotes are not marks; reservations are not liabilities.
        """
        with self._lock:
            if participant_id.startswith("SYSTEM:"):
                raise ValueError("system accounts are not participant portfolios")
            account = self._exchange.account(participant_id)
            positions: list[PositionValuation] = []
            equity = account.cash_minor
            for instrument_id, quantity in sorted(account.positions.items()):
                if quantity == 0:
                    continue
                state = self._state_for(instrument_id)
                price = state.last_price_ticks
                if price is None:
                    raise MissingMarkError(f"no valuation mark for {instrument_id}")
                source: Literal["initial", "last_trade"] = (
                    "initial" if state.last_trade_tick is None else "last_trade"
                )
                value = price * quantity
                positions.append(
                    PositionValuation(
                        instrument_id, quantity, price, source, state.last_trade_tick, value
                    )
                )
                equity += value
            return PortfolioValuation(
                participant_id=participant_id,
                market_revision=self._revision,
                mark_policy_version=MARK_POLICY_VERSION,
                price_unit_version=PRICE_UNIT_VERSION,
                cash_minor=account.cash_minor,
                positions=tuple(positions),
                equity_minor=equity,
            )

    def top_price_depth(self, instrument_id: str, side: Side) -> TopPriceDepth | None:
        """Versioned consumers may request aggregated best-price liquidity.

        Existing snapshot fields deliberately retain FIFO-order quantities.
        """
        with self._lock:
            return self._exchange.top_price_depth_for(instrument_id, side)

    def snapshot(self, instrument_id: str) -> MarketSnapshot:
        with self._lock:
            state = self._state_for(instrument_id)
            return MarketSnapshot(
                instrument_id=instrument_id,
                name=state.spec.name,
                revision=self._revision,
                best_bid=self._exchange.best_bid_for(instrument_id),
                best_ask=self._exchange.best_ask_for(instrument_id),
                last_price_ticks=state.last_price_ticks,
                open_price_ticks=state.open_price_ticks,
                high_price_ticks=state.high_price_ticks,
                low_price_ticks=state.low_price_ticks,
                cumulative_volume=state.cumulative_volume,
                cumulative_turnover_minor=state.cumulative_turnover_minor,
                last_trade_tick=state.last_trade_tick,
                trading_halted=state.trading_halted,
                halt_reason=state.halt_reason,
            )

    def snapshots(self) -> tuple[MarketSnapshot, ...]:
        with self._lock:
            return tuple(self.snapshot(instrument_id) for instrument_id in self.instrument_ids)

    @property
    def journal(self) -> tuple[JournalEntry, ...]:
        with self._lock:
            return self._exchange.journal

    @property
    def fee_revenue_minor(self) -> int:
        with self._lock:
            return self._exchange.fee_revenue_minor

    @property
    def open_order_count(self) -> int:
        with self._lock:
            return self._exchange.open_order_count

    def _spec_for(self, instrument_id: str) -> InstrumentSpec:
        try:
            return self._specs[instrument_id]
        except KeyError as exc:
            raise ValueError(f"unknown instrument: {instrument_id}") from exc

    def _state_for(self, instrument_id: str) -> _InstrumentState:
        try:
            return self._states[instrument_id]
        except KeyError as exc:
            raise ValueError(f"unknown instrument: {instrument_id}") from exc
