"""Experiment-run aggregate coordinating time, scenarios, and market actions."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from random import Random
from threading import RLock
from typing import Self, cast

from marketworld.evaluation.metrics import EquityPoint, EvaluationResult, evaluate_equity_curve
from marketworld.market.accounting import AccountState, OrderReservation
from marketworld.market.exchange import Cancellation
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY, LEGACY_FEE_POLICY, validate_fee_policy
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import Market, MarketSnapshot, PortfolioValuation
from marketworld.market.models import Order, Side, TopPriceDepth, Trade
from marketworld.scenarios.events import ScenarioEvent, ScenarioEventRegistry
from marketworld.scenarios.randomness import SeededRandomStreams
from marketworld.simulation.kernel import SimulationKernel

EQUITY_SAMPLING_POLICY = "initial-and-closed-tick-v1"
MAX_EQUITY_SAMPLES = 1_000_000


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
    equity_sample_interval_ticks: int | None = None
    fee_policy: str = LEGACY_FEE_POLICY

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
        validate_fee_policy(self.fee_policy)
        if self.fee_policy == ACCOUNT_CARRY_FEE_POLICY and type(self.fee_bps) is not int:
            raise ValueError("research fee rate must be an integer")
        if self.fee_policy == ACCOUNT_CARRY_FEE_POLICY and any(i.lot_size != 1 for i in self.instruments):
            raise ValueError("research carry fee requires unit lots")
        interval = self.equity_sample_interval_ticks
        if interval is not None and (
            isinstance(interval, bool)
            or not isinstance(interval, int)
            or interval <= 0
            or self.duration_ticks % interval != 0
        ):
            raise ValueError("equity sampling interval must positively divide run duration")
        if interval is not None and self.duration_ticks // interval + 1 > MAX_EQUITY_SAMPLES:
            raise ValueError("equity sampling exceeds the per-run sample budget")


@dataclass(frozen=True, slots=True)
class FeeExecutionBinding:
    """Exact external v2 commitments persisted in the run-created chain."""

    schema_version: int
    manifest_sha256: str
    edition_sha256: str

    def __post_init__(self) -> None:
        if type(self.schema_version) is not int or self.schema_version != 2:
            raise ValueError("invalid fee execution binding version")
        for value in (self.manifest_sha256, self.edition_sha256):
            if (
                type(value) is not str or len(value) != 64
                or any(char not in "0123456789abcdef" for char in value)
            ):
                raise ValueError("invalid fee execution commitment")

    def record(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "manifest_sha256": self.manifest_sha256,
            "edition_sha256": self.edition_sha256,
        }

    @classmethod
    def from_record(cls, value: object) -> Self:
        if type(value) is not dict or set(value) != {
            "schema_version", "manifest_sha256", "edition_sha256",
        }:
            raise ValueError("invalid execution binding record")
        return cls(
            schema_version=value["schema_version"],
            manifest_sha256=value["manifest_sha256"],
            edition_sha256=value["edition_sha256"],
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class FeeBoundExperimentConfig(ExperimentConfig):
    """Separate v2 execution config. The old dataclass is unchanged."""

    fee_execution_binding: FeeExecutionBinding

    def __post_init__(self) -> None:
        ExperimentConfig.__post_init__(self)
        if (
            self.fee_policy != ACCOUNT_CARRY_FEE_POLICY
            or type(self.fee_execution_binding) is not FeeExecutionBinding
        ):
            raise ValueError("fee execution binding requires explicit carry policy")


def bind_fee_execution_config(
    config: ExperimentConfig, binding: FeeExecutionBinding,
) -> FeeBoundExperimentConfig:
    if type(config) is not ExperimentConfig or config.fee_policy != ACCOUNT_CARRY_FEE_POLICY:
        raise ValueError("only verified unbound carry config may receive a v2 binding")
    return FeeBoundExperimentConfig(
        config.run_id, config.seed, config.instruments, config.duration_ticks,
        config.fee_bps, config.equity_sample_interval_ticks, config.fee_policy,
        fee_execution_binding=binding,
    )


def fee_execution_binding_record(config: ExperimentConfig) -> dict[str, object]:
    # Conditional field: preserve all old/unbound record bytes.
    if type(config) is FeeBoundExperimentConfig:
        return {"fee_execution_binding": config.fee_execution_binding.record()}
    if isinstance(config, FeeBoundExperimentConfig):
        raise ValueError("unsupported bound configuration subclass")
    return {}


@dataclass(frozen=True, slots=True)
class AdvanceResult:
    current_tick: int
    events_executed: int
    pending_events: int
    status: RunStatus


@dataclass(frozen=True, slots=True)
class EquitySample:
    point: EquityPoint
    market_revision: int


@dataclass(frozen=True, slots=True)
class StartPlan:
    run_id: str
    market_revision: int
    participant_ids: tuple[str, ...]
    initial_samples: tuple[tuple[str, EquitySample], ...]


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
        self._market = Market(config.instruments, fee_bps=config.fee_bps, fee_policy=config.fee_policy)
        self._kernel = SimulationKernel()
        self._random = SeededRandomStreams(config.seed)
        self._status = RunStatus.CREATED
        self._failure_reason: str | None = None
        self._scenario_event_ids: set[str] = set()
        self._scenario_events_by_sequence: dict[int, ScenarioEvent] = {}
        self._participant_ids: set[str] = set()
        self._equity_samples: dict[str, list[EquitySample]] = {}
        self._next_equity_tick = 0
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
            self._participant_ids.add(participant_id)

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
            sequence_holder: list[int] = []

            def dispatch(_: SimulationKernel) -> None:
                try:
                    registry.dispatch(self, event)
                finally:
                    if sequence_holder:
                        self._scenario_events_by_sequence.pop(sequence_holder[0], None)

            sequence = self._kernel.schedule(
                event.tick,
                f"{event.event_type}:{event.event_id}",
                dispatch,
            )
            sequence_holder.append(sequence)
            self._scenario_event_ids.add(event.event_id)
            self._scenario_events_by_sequence[sequence] = event
            return sequence

    def plan_start(self) -> StartPlan:
        """Validate starting conditions without changing the experiment."""
        with self._lock:
            self._require_status(RunStatus.CREATED)
            interval = self.config.equity_sample_interval_ticks
            participants = tuple(sorted(self._participant_ids))
            samples: list[tuple[str, EquitySample]] = []
            if interval is not None:
                count = (self.config.duration_ticks // interval + 1) * len(participants)
                if count > MAX_EQUITY_SAMPLES:
                    raise ValueError("equity sampling exceeds the per-run sample budget")
                for pid in participants:
                    mark = self._market.value_portfolio(pid)
                    samples.append(
                        (pid, EquitySample(EquityPoint(0, mark.equity_minor), mark.market_revision))
                    )
            return StartPlan(
                self.config.run_id, self._market.revision, participants, tuple(samples)
            )

    def apply_start(self, plan: StartPlan) -> None:
        """Apply a preflighted start under the caller's run ownership boundary."""
        with self._lock:
            self._require_status(RunStatus.CREATED)
            if (
                plan.run_id != self.config.run_id
                or plan.market_revision != self._market.revision
                or plan.participant_ids != tuple(sorted(self._participant_ids))
            ):
                raise RuntimeError("start plan no longer matches the experiment")
            self._equity_samples = {
                pid: [sample] for pid, sample in plan.initial_samples
            }
            interval = self.config.equity_sample_interval_ticks
            if interval is not None:
                self._next_equity_tick = interval
            self._status = RunStatus.RUNNING

    def start(self) -> None:
        with self._lock:
            self.apply_start(self.plan_start())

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
                executed = self._kernel.run(
                    until=until_tick,
                    max_events=max_events,
                    before_time_advance=(
                        self._sample_before_advance
                        if self.config.equity_sample_interval_ticks is not None
                        else None
                    ),
                )
            except Exception as exc:
                self._mark_failed(exc)
                raise
            next_tick = self._kernel.next_event_tick
            if (
                self._kernel.now >= self.config.duration_ticks
                and (next_tick is None or next_tick > self.config.duration_ticks)
            ):
                try:
                    self._sample_before_advance(self._kernel.now, self._kernel.now + 1)
                except Exception as exc:
                    self._mark_failed(exc)
                    raise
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

    def top_price_depth(self, instrument_id: str, side: Side) -> TopPriceDepth | None:
        """Read gross public best-level liquidity without order identities."""
        with self._lock:
            return self._market.top_price_depth(instrument_id, side)

    def set_trading_halt(
        self, instrument_id: str, halted: bool, reason: str | None = None
    ) -> None:
        """Apply a scenario-controlled instrument halt while the run is active."""
        with self._lock:
            self._require_status(RunStatus.RUNNING)
            self._market.set_trading_halt(instrument_id, halted, reason)

    def _sample_before_advance(self, old_tick: int, new_tick: int) -> None:
        """Close every due sample tick strictly before the next logical time."""
        interval = self.config.equity_sample_interval_ticks
        if interval is None or not self._equity_samples:
            return
        if self._next_equity_tick >= new_tick:
            return
        if self._next_equity_tick < old_tick:
            raise RuntimeError("equity sampling cursor fell behind logical time")
        marks = {
            pid: self._market.value_portfolio(pid) for pid in self._equity_samples
        }
        while self._next_equity_tick < new_tick:
            tick = self._next_equity_tick
            for pid, mark in marks.items():
                self._equity_samples[pid].append(
                    EquitySample(EquityPoint(tick, mark.equity_minor), mark.market_revision)
                )
            self._next_equity_tick += interval

    def equity_samples(self, participant_id: str) -> tuple[EquitySample, ...]:
        """Read closed samples; current unfinished ticks are never synthesized."""
        with self._lock:
            if self.config.equity_sample_interval_ticks is None:
                raise ValueError("equity sampling is disabled for this run")
            if participant_id not in self._participant_ids:
                raise ValueError("unknown participant")
            return tuple(self._equity_samples.get(participant_id, ()))

    def evaluate_participant(self, participant_id: str) -> EvaluationResult:
        """Only complete experiments can supply comparable evaluation windows."""
        with self._lock:
            self._require_status(RunStatus.COMPLETED)
            return evaluate_equity_curve([sample.point for sample in self.equity_samples(
                participant_id
            )])

    def value_portfolio(self, participant_id: str) -> tuple[int, PortfolioValuation]:
        """Return the logical tick and atomic valuation without advancing time."""
        with self._lock:
            return self._kernel.now, self._market.value_portfolio(participant_id)

    def account(self, participant_id: str) -> AccountState:
        with self._lock:
            return self._market.account(participant_id)

    def own_order(self, participant_id: str, order_id: str) -> OrderReservation | None:
        with self._lock:
            return self._market.own_order(participant_id, order_id)

    def random_stream(self, namespace: str) -> Random:
        """Return an internal scenario RNG stream; never expose it through the participant API."""
        with self._lock:
            return self._random.stream(namespace)

    def export_state(self, *, include_journal: bool = True) -> dict[str, object]:
        """Return a versioned JSON-compatible state snapshot.

        Durable checkpoint callers may externalize the append-only journal when
        they can reconstruct it from the verified persistence evidence. The
        default remains a self-contained state suitable for in-memory restore.
        """
        from marketworld.runs.checkpoint import export_run_state

        with self._lock:
            return export_run_state(self, include_journal=include_journal)

    @classmethod
    def from_state(
        cls,
        config: ExperimentConfig,
        state: Mapping[str, object],
        registry: ScenarioEventRegistry,
    ) -> Self:
        """Restore a validated checkpoint without replaying its committed prefix."""
        from marketworld.runs.checkpoint import restore_run_state

        return cast(Self, restore_run_state(cls, config, state, registry))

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
