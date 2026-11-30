"""Experiment-run aggregate coordinating time, scenarios, and market actions."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from random import Random
from threading import RLock

from marketworld.market.accounting import AccountState
from marketworld.market.exchange import Cancellation
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import Market, MarketSnapshot, PortfolioValuation
from marketworld.market.models import Order, Trade
from marketworld.scenarios.events import ScenarioEvent, ScenarioEventRegistry
from marketworld.scenarios.randomness import SeededRandomStreams
from marketworld.simulation.kernel import SimulationKernel


class RunStatus(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ExperimentConfig:
    run_id: str
    seed: int
    instruments: tuple[InstrumentSpec, ...]
    duration_ticks: int
    fee_bps: int = 0

    def __post_init__(self) -> None:
        if not self.run_id:
            raise ValueError("run_id must be non-empty")
        if not 0 <= self.seed < 2**256:
            raise ValueError("seed must be an unsigned 256-bit integer")
        if not self.instruments:
            raise ValueError("at least one instrument is required")
        if self.duration_ticks <= 0:
            raise ValueError("duration_ticks must be positive")
        if not 0 <= self.fee_bps <= 10_000:
            raise ValueError("fee_bps must be between 0 and 10000")


@dataclass(frozen=True, slots=True)
class AdvanceResult:
    current_tick: int
    events_executed: int
    pending_events: int
    status: RunStatus


RunEventHandler = Callable[["ExperimentRun"], None]


class ExperimentRun:
    """One isolated, seeded benchmark run.

    The run aggregate owns its market, logical event queue, and random streams.
    Participant actions are accepted only while running and must use the
    current logical tick. Due scenario events at that tick are drained before
    a participant action is applied, preserving deterministic causal ordering.
    Persistence and external authentication are separate services introduced
    in later milestones.
    """

    def __init__(self, config: ExperimentConfig) -> None:
        self.config = config
        self._market = Market(config.instruments, fee_bps=config.fee_bps)
        self._kernel = SimulationKernel()
        self._random = SeededRandomStreams(config.seed)
        self._status = RunStatus.CREATED
        self._failure_reason: str | None = None
        self._scenario_event_ids: set[str] = set()
        self._lock = RLock()

    @property
    def status(self) -> RunStatus:
        with self._lock:
            return self._status

    @property
    def current_tick(self) -> int:
        with self._lock:
            return self._kernel.now

    @property
    def failure_reason(self) -> str | None:
        with self._lock:
            return self._failure_reason

    @property
    def market_revision(self) -> int:
        with self._lock:
            return self._market.revision

    def register_participant(
        self,
        participant_id: str,
        cash_minor: int = 0,
        positions: dict[str, int] | None = None,
    ) -> None:
        with self._lock:
            self._require_status(RunStatus.CREATED)
            self._market.register_participant(participant_id, cash_minor, positions)

    def schedule_event(self, tick: int, name: str, handler: RunEventHandler) -> int:
        """Schedule an in-process callback; not durable and intended for tests only."""
        with self._lock:
            if self._status not in (RunStatus.CREATED, RunStatus.RUNNING):
                raise RuntimeError("events can only be scheduled before or during a run")
            if tick > self.config.duration_ticks:
                raise ValueError("event tick exceeds experiment duration")
            if not name:
                raise ValueError("event name must be non-empty")
            return self._kernel.schedule(tick, name, lambda _: handler(self))

    @property
    def instrument_ids(self) -> tuple[str, ...]:
        return self._market.instrument_ids

    def validate_scenario_event(
        self, event: ScenarioEvent, registry: ScenarioEventRegistry
    ) -> None:
        with self._lock:
            if self._status not in (RunStatus.CREATED, RunStatus.RUNNING):
                raise RuntimeError("events can only be scheduled before or during a run")
            if event.tick > self.config.duration_ticks:
                raise ValueError("event tick exceeds experiment duration")
            if event.tick < self._kernel.now:
                raise ValueError("cannot schedule an event in the past")
            if event.event_id in self._scenario_event_ids:
                raise ValueError(f"scenario event id already exists: {event.event_id}")
            registry.validate(self, event)

    def schedule_scenario_event(
        self, event: ScenarioEvent, registry: ScenarioEventRegistry
    ) -> int:
        with self._lock:
            self.validate_scenario_event(event, registry)
            sequence = self._kernel.schedule(
                event.tick,
                f"{event.event_type}:{event.event_id}",
                lambda _: registry.dispatch(self, event),
            )
            self._scenario_event_ids.add(event.event_id)
            return sequence

    def start(self) -> None:
        with self._lock:
            self._require_status(RunStatus.CREATED)
            self._status = RunStatus.RUNNING

    def pause(self) -> None:
        with self._lock:
            self._require_status(RunStatus.RUNNING)
            self._status = RunStatus.PAUSED

    def resume(self) -> None:
        with self._lock:
            self._require_status(RunStatus.PAUSED)
            self._status = RunStatus.RUNNING

    def advance(self, until_tick: int, max_events: int | None = None) -> AdvanceResult:
        with self._lock:
            self._require_status(RunStatus.RUNNING)
            if until_tick > self.config.duration_ticks:
                raise ValueError("cannot advance beyond experiment duration")
            if until_tick < self._kernel.now:
                raise ValueError("cannot advance simulation time backwards")
            if max_events is not None and max_events < 0:
                raise ValueError("max_events must be non-negative")
            try:
                executed = self._kernel.run(until=until_tick, max_events=max_events)
            except Exception as exc:
                self._mark_failed(exc)
                raise
            next_tick = self._kernel.next_event_tick
            if (
                self._kernel.now >= self.config.duration_ticks
                and (next_tick is None or next_tick > self.config.duration_ticks)
            ):
                self._status = RunStatus.COMPLETED
            return AdvanceResult(
                current_tick=self._kernel.now,
                events_executed=executed,
                pending_events=self._kernel.pending_events,
                status=self._status,
            )

    def submit_order(self, order: Order) -> list[Trade]:
        with self._lock:
            self._require_status(RunStatus.RUNNING)
            if order.submitted_at != self._kernel.now:
                raise ValueError("order submitted_at must equal the current simulation tick")
            self._drain_current_tick_events()
            return self._market.submit_order(order)

    def cancel_order(
        self, order_id: str, *, participant_id: str | None = None
    ) -> Cancellation:
        with self._lock:
            self._require_status(RunStatus.RUNNING)
            self._drain_current_tick_events()
            return self._market.cancel_order(order_id, participant_id=participant_id)

    def snapshot(self, instrument_id: str) -> MarketSnapshot:
        with self._lock:
            return self._market.snapshot(instrument_id)

    def set_trading_halt(
        self, instrument_id: str, halted: bool, reason: str | None = None
    ) -> None:
        """Apply a scenario-controlled instrument halt while the run is active."""
        with self._lock:
            self._require_status(RunStatus.RUNNING)
            self._market.set_trading_halt(instrument_id, halted, reason)

    def value_portfolio(self, participant_id: str) -> tuple[int, PortfolioValuation]:
        """Return the logical tick and atomic valuation without advancing time."""
        with self._lock:
            return self._kernel.now, self._market.value_portfolio(participant_id)

    def account(self, participant_id: str) -> AccountState:
        with self._lock:
            return self._market.account(participant_id)

    def random_stream(self, namespace: str) -> Random:
        """Return an internal scenario RNG stream; never expose it through the participant API."""
        with self._lock:
            return self._random.stream(namespace)

    def _drain_current_tick_events(self) -> None:
        try:
            self._kernel.run(until=self._kernel.now)
        except Exception as exc:
            self._mark_failed(exc)
            raise

    def mark_failed(self, reason: str) -> None:
        with self._lock:
            self._status = RunStatus.FAILED
            self._failure_reason = reason

    def _mark_failed(self, error: Exception) -> None:
        self._status = RunStatus.FAILED
        self._failure_reason = f"{type(error).__name__}: {error}"

    def _require_status(self, expected: RunStatus) -> None:
        if self._status is not expected:
            raise RuntimeError(
                f"operation requires run status {expected.value}; "
                f"current status is {self._status.value}"
            )
