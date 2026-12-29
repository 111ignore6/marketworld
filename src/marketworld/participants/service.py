"""Participant gateway with durable idempotency and deterministic run recovery."""

import json
import logging
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from hashlib import sha256
from json.encoder import encode_basestring_ascii
from pathlib import Path
from secrets import token_urlsafe
from threading import RLock
from typing import Any, Protocol, cast

from marketworld.market.accounting import JournalEntry, JournalPosting, LedgerError
from marketworld.market.exchange import Cancellation
from marketworld.market.fee_policy import (
    ACCOUNT_CARRY_FEE_POLICY, LEGACY_FEE_POLICY, account_carry_charge,
)
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import MarketSnapshot
from marketworld.market.models import Order, Side, Trade
from marketworld.runs.checkpoint import (
    DEFAULT_CHECKPOINT_INTERVAL_EVENTS,
    DEFAULT_CHECKPOINT_LAYOUT,
    EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
    SUPPORTED_CHECKPOINT_COMPRESSIONS,
    SUPPORTED_CHECKPOINT_LAYOUTS,
    CheckpointError,
    check_checkpoint_capacity,
    checkpoint_compression,
    checkpoint_compression_for_layout,
    decode_checkpoint,
    encode_checkpoint,
    export_run_state,
    restore_run_state,
)
from marketworld.runs.equity_history_lab import (
    EquityPrefix,
    append_rows,
    create_delta,
    decode_delta,
    expected_ticks,
    verify_live_delta,
)
from marketworld.runs.equity_history_lab import canonical as canonical_equity_history
from marketworld.runs.experiment import (
    EQUITY_SAMPLING_POLICY,
    AdvanceResult,
    EquitySample,
    ExperimentConfig,
    ExperimentRun,
    FeeBoundExperimentConfig,
    FeeExecutionBinding,
    RunStatus,
    bind_fee_execution_config,
    fee_execution_binding_record,
)
from marketworld.scenarios.events import (
    ScenarioEvent,
    ScenarioEventRegistry,
    default_scenario_event_registry,
)
from marketworld.storage.event_blocks import Row
from marketworld.storage.sqlite import (
    DEFAULT_CHECKPOINT_RETENTION,
    SQLiteStore,
    StaleRunError,
    StorageError,
)
from marketworld.storage.stage_profile import profile_stage
from marketworld.storage.wire_schema import TRADES

logger = logging.getLogger(__name__)

_EXPERIMENTAL_REGISTRATION_PROJECTION: ContextVar[bool] = ContextVar(
    "experimental_checkpoint_registration_projection", default=False,
)


@contextmanager
def experimental_checkpoint_registration_projection() -> Iterator[None]:
    """Explicit experiment; no change to ordinary recovery or durable evidence."""
    token = _EXPERIMENTAL_REGISTRATION_PROJECTION.set(True)
    try:
        yield
    finally:
        _EXPERIMENTAL_REGISTRATION_PROJECTION.reset(token)


class _CheckpointJournalTradeRowStore(Protocol):
    def iter_checkpoint_journal_trade_rows(
        self, run_id: str, through_sequence: int,
    ) -> Iterator[Row]: ...


class _CheckpointHistoryMarkerStore(Protocol):
    def iter_checkpoint_history_markers(
        self, run_id: str, through_sequence: int,
    ) -> Iterator[dict[str, object]]: ...


def _canonical_json_scalar(value: object) -> str | None:
    if value is None:
        return "null"
    if type(value) is bool:
        return "true" if value else "false"
    if type(value) is int:
        return str(value)
    return None


class GatewayError(Exception):
    """Base class for participant gateway errors."""


class AuthenticationError(GatewayError):
    """The bearer credential is invalid or belongs to another run."""


class AuthorizationError(GatewayError):
    """The participant does not have the required scope."""


class RunNotFoundError(GatewayError):
    """The requested experiment run does not exist."""


class ReceiptNotFoundError(GatewayError):
    """No action receipt exists for the requested action identifier."""


class FillFeedUnavailableError(GatewayError):
    """The durable fill feed requires persistent evidence storage."""


class OpenOrderNotFoundError(GatewayError):
    """No live order belongs to the requesting participant."""


class IdempotencyConflictError(GatewayError):
    """An idempotency key was reused with a different request payload."""


@dataclass(frozen=True, slots=True)
class ParticipantPrincipal:
    run_id: str
    participant_id: str
    scopes: frozenset[str]


@dataclass(frozen=True, slots=True)
class PositionObservation:
    instrument_id: str
    quantity: int
    reserved_quantity: int
    available_quantity: int


@dataclass(frozen=True, slots=True)
class AccountObservation:
    cash_minor: int
    reserved_cash_minor: int
    available_cash_minor: int
    positions: tuple[PositionObservation, ...]


@dataclass(frozen=True, slots=True)
class ParticipantObservation:
    run_id: str
    run_status: RunStatus
    current_tick: int
    market_revision: int
    instruments: tuple[MarketSnapshot, ...]
    account: AccountObservation


@dataclass(frozen=True, slots=True)
class OwnOrderObservation:
    order_id: str
    instrument_id: str
    side: Side
    limit_price_ticks: int
    remaining_quantity: int
    reserved_cash_minor: int
    current_tick: int
    market_revision: int


@dataclass(frozen=True, slots=True)
class PrivateFill:
    sequence: int
    trade_index: int
    trade_id: str
    instrument_id: str
    side: Side
    order_id: str
    price_ticks: int
    quantity: int
    executed_at: int


@dataclass(frozen=True, slots=True)
class FillPage:
    fills: tuple[PrivateFill, ...]
    next_sequence: int
    next_trade_index: int
    head_sequence: int
    has_more: bool
    market_revision: int


@dataclass(frozen=True, slots=True)
class ActionReceipt:
    action_id: str
    run_id: str
    participant_id: str
    action_type: str
    accepted: bool
    accepted_tick: int
    market_revision: int
    trades: tuple[Trade, ...] = ()
    cancelled_order_id: str | None = None
    remaining_quantity: int | None = None
    released_cash_minor: int | None = None
    error_code: str | None = None
    error_message: str | None = None


class RunManager:
    """Own runs, credentials, participant actions, and durable action receipts.

    With a SQLiteStore, run configuration, participant credential digests,
    action receipts, accepted-action timeline, and run transitions survive
    process restarts. Active state is rebuilt by replaying the verified timeline.
    Scenario callback closures are intentionally not persisted; production
    scenarios use versioned typed event definitions and a registered handler set.
    """

    OBSERVATION_SCOPE = "observation:read"
    TRADING_SCOPE = "market:trade"

    def __init__(
        self,
        store: SQLiteStore | None = None,
        recover: bool = True,
        scenario_registry: ScenarioEventRegistry | None = None,
        checkpoint_interval_events: int | None = DEFAULT_CHECKPOINT_INTERVAL_EVENTS,
        checkpoint_layout: str = DEFAULT_CHECKPOINT_LAYOUT,
        checkpoint_zstd_buffered: bool = False,
    ) -> None:
        if type(checkpoint_zstd_buffered) is not bool:
            raise ValueError("checkpoint_zstd_buffered must be bool")
        if (
            not isinstance(checkpoint_layout, str)
            or checkpoint_layout not in SUPPORTED_CHECKPOINT_LAYOUTS
        ):
            raise ValueError("unsupported checkpoint_layout")
        if checkpoint_layout != DEFAULT_CHECKPOINT_LAYOUT:
            checkpoint_compression_for_layout(checkpoint_layout)
        if checkpoint_interval_events is not None and (
            isinstance(checkpoint_interval_events, bool)
            or not isinstance(checkpoint_interval_events, int)
            or checkpoint_interval_events <= 0
        ):
            raise ValueError(
                "checkpoint_interval_events must be a positive integer or None"
            )
        self._store = store
        self._checkpoint_interval_events = checkpoint_interval_events
        self._checkpoint_layout = checkpoint_layout
        self._checkpoint_zstd_buffered = checkpoint_zstd_buffered
        self._scenario_registry = (
            default_scenario_event_registry()
            if scenario_registry is None
            else scenario_registry
        )
        self._runs: dict[str, ExperimentRun] = {}
        self._principals_by_digest: dict[bytes, ParticipantPrincipal] = {}
        self._receipts: dict[tuple[str, str, str], tuple[str, ActionReceipt]] = {}
        self._quarantined: set[str] = set()
        self._heads: dict[str, int] = {}
        self._checkpoint_sequences: dict[str, int | None] = {}
        self._checkpoint_errors: dict[str, str] = {}
        self._equity_prefixes: dict[str, EquityPrefix] = {}
        self._lock = RLock()
        if self._store is not None and recover:
            with profile_stage("state_replay") as sample:
                if sample is not None:
                    try:
                        sample.input_bytes = Path(self._store.path).stat().st_size
                    except (AttributeError, OSError, TypeError, ValueError):
                        pass
                self._restore_from_store()

    def create_run(self, config: ExperimentConfig) -> ExperimentRun:
        with self._lock:
            if config.run_id in self._runs:
                raise ValueError(f"run already exists: {config.run_id}")
            run = ExperimentRun(config)
            if self._store is not None:
                self._store.create_run(config.run_id, self._config_payload(config))
                self._heads[config.run_id] = 1
                self._checkpoint_sequences[config.run_id] = None
            self._runs[config.run_id] = run
            return run

    def register_participant(
        self,
        run_id: str,
        participant_id: str,
        cash_minor: int = 0,
        positions: dict[str, int] | None = None,
        scopes: tuple[str, ...] = (OBSERVATION_SCOPE, TRADING_SCOPE),
    ) -> str:
        """Register a participant with a newly generated random token."""
        return self._register_participant(
            run_id, participant_id, cash_minor, positions, scopes,
            participant_token=None,
        )

    def _register_participant_with_token(
        self,
        run_id: str,
        participant_id: str,
        cash_minor: int = 0,
        positions: dict[str, int] | None = None,
        scopes: tuple[str, ...] = (OBSERVATION_SCOPE, TRADING_SCOPE),
        *,
        token: str,
    ) -> str:
        """Register with a caller-supplied token for trusted V10 initialization."""
        return self._register_participant(
            run_id, participant_id, cash_minor, positions, scopes,
            participant_token=token,
        )

    def _register_participant(
        self,
        run_id: str,
        participant_id: str,
        cash_minor: int,
        positions: dict[str, int] | None,
        scopes: tuple[str, ...],
        *,
        participant_token: str | None,
    ) -> str:
        with self._lock:
            run = self._run_for(run_id)
            allowed = {self.OBSERVATION_SCOPE, self.TRADING_SCOPE}
            if not scopes or not set(scopes).issubset(allowed):
                raise ValueError("participant scopes are invalid")
            token = token_urlsafe(32) if participant_token is None else participant_token
            run.register_participant(participant_id, cash_minor, positions)
            digest = sha256(token.encode("utf-8")).digest()
            if self._store is not None:
                try:
                    self._heads[run_id] = self._store.register_participant(
                        run_id, participant_id, digest, scopes, cash_minor, positions or {},
                        expected_head=self._heads[run_id],
                    )
                except Exception as exc:
                    self._quarantine(run, exc)
                    raise
            self._principals_by_digest[digest] = ParticipantPrincipal(
                run_id, participant_id, frozenset(scopes)
            )
            return token

    def schedule_scenario_event(self, run_id: str, event: ScenarioEvent) -> None:
        """Validate, persist, then enqueue a versioned scenario event."""
        with self._lock:
            run = self._run_for(run_id)
            run.validate_scenario_event(event, self._scenario_registry)
            if self._store is not None:
                try:
                    self._heads[run_id] = self._store.record_event(
                        run_id,
                        run.current_tick,
                        "scenario_event_scheduled",
                        event.to_record(),
                        {"scheduled": True},
                        expected_head=self._heads[run_id],
                    )
                except Exception as exc:
                    self._quarantine(run, exc)
                    raise StorageError("failed to persist scenario event") from exc
            try:
                run.schedule_scenario_event(event, self._scenario_registry)
            except Exception as exc:
                run.mark_failed(f"scenario event scheduling failure: {exc}")
                if self._store is not None:
                    self._persist_failure(run, exc)
                raise

    def start_run(self, run_id: str) -> None:
        with self._lock:
            run = self._run_for(run_id)
            plan = run.plan_start()
            if self._store is not None:
                try:
                    self._heads[run_id] = self._store.record_event(
                        run_id, run.current_tick, "start", {},
                        {"status": RunStatus.RUNNING.value},
                        run_status=RunStatus.RUNNING.value,
                        expected_head=self._heads[run_id],
                    )
                except Exception as exc:
                    self._quarantine(run, exc)
                    raise StorageError("failed to persist run transition") from exc
            try:
                run.apply_start(plan)
            except Exception as exc:
                if self._store is not None:
                    self._quarantine(run, exc)
                    raise StorageError("failed to apply recorded run transition") from exc
                raise

    def pause_run(self, run_id: str) -> None:
        with self._lock:
            run = self._run_for(run_id)
            self._record_lifecycle_command(run, "pause", RunStatus.RUNNING, RunStatus.PAUSED)

    def resume_run(self, run_id: str) -> None:
        with self._lock:
            run = self._run_for(run_id)
            self._record_lifecycle_command(run, "resume", RunStatus.PAUSED, RunStatus.RUNNING)

    def _record_lifecycle_command(
        self, run: ExperimentRun, command: str, before: RunStatus, after: RunStatus
    ) -> None:
        """Preflight, durably record, then apply simple status-only commands."""
        if run.status is not before:
            raise RuntimeError(
                f"operation requires run status {before.value}; "
                f"current status is {run.status.value}"
            )
        if self._store is not None:
            try:
                self._heads[run.config.run_id] = self._store.record_event(
                    run.config.run_id, run.current_tick, command, {},
                    {"status": after.value}, run_status=after.value,
                    expected_head=self._heads[run.config.run_id],
                )
            except Exception as exc:
                self._quarantine(run, exc)
                raise StorageError("failed to persist run transition") from exc
        try:
            if command == "pause":
                run.pause()
            elif command == "resume":
                run.resume()
            else:
                raise ValueError(f"unsupported lifecycle command {command}")
        except Exception as exc:
            if self._store is not None:
                self._quarantine(run, exc)
                raise StorageError("failed to apply recorded run transition") from exc
            raise

    def advance_run(
        self, run_id: str, until_tick: int, max_events: int | None = None
    ) -> AdvanceResult:
        with self._lock:
            run = self._run_for(run_id)
            try:
                result = run.advance(until_tick, max_events)
            except Exception as exc:
                if self._store is not None and run.status is RunStatus.FAILED:
                    self._persist_failure(run, exc)
                raise
            self._persist_transition(
                run,
                "advance",
                {"until_tick": until_tick, "max_events": max_events},
                self._advance_response(result),
            )
            # Automatic snapshots run only after the advance transition is
            # durably committed. Participant order/cancel requests never wait
            # for snapshot serialization or compression.
            self._maybe_checkpoint_after_advance(run)
            return result

    @staticmethod
    def _advance_response(result: AdvanceResult) -> dict[str, object]:
        return {
            "current_tick": result.current_tick,
            "events_executed": result.events_executed,
            "pending_events": result.pending_events,
            "status": result.status.value,
        }

    def checkpoint_run(self, run_id: str) -> int:
        """Persist a validated snapshot anchored to the current timeline head."""
        with self._lock:
            if self._store is None:
                raise StorageError("checkpoints require a durable SQLite store")
            run = self._run_for(run_id)
            self._check_fresh(run)
            base_sequence = self._heads[run_id]
            base_record = self._store.timeline_record(
                run_id, base_sequence, include_trades=False
            )
            if base_record is None:
                raise StorageError(f"missing timeline head for checkpoint: {run_id}")
            base_hash = cast(bytes, base_record["event_hash"]).hex()
            check_checkpoint_capacity(run)
            compression = (
                checkpoint_compression()
                if self._checkpoint_layout == DEFAULT_CHECKPOINT_LAYOUT
                else checkpoint_compression_for_layout(self._checkpoint_layout)
            )
            externalized = compression == EQUITY_HISTORY_CHECKPOINT_COMPRESSION
            previous_prefix = self._equity_prefixes.get(run_id)
            if (
                (previous_prefix is not None and not externalized)
                or (previous_prefix is None and externalized
                    and self._checkpoint_sequences.get(run_id) is not None)
            ):
                raise CheckpointError("equity checkpoint layout cannot change within a run")
            delta = None
            next_prefix = None
            if externalized:
                if (run.status is RunStatus.CREATED
                        or run.config.equity_sample_interval_ticks is None):
                    raise CheckpointError("external equity checkpoints require started sampling")
                with run._lock:
                    delta, next_prefix = create_delta(
                        run._equity_samples, previous_prefix or EquityPrefix(),
                        tuple(sorted(run._participant_ids)),
                        run.config.equity_sample_interval_ticks,
                        base_sequence, base_hash,
                    )
                    if not run._participant_ids or next_prefix.ticks != expected_ticks(
                        run.current_tick, run.config.equity_sample_interval_ticks,
                        run.status is RunStatus.COMPLETED,
                    ):
                        raise CheckpointError("external equity checkpoint sample coverage differs")
                    state = export_run_state(
                        run, include_journal=False, equity_history_prefix=next_prefix.record(),
                    )
            else:
                state = run.export_state(include_journal=False)
            envelope: dict[str, object] = {
                "format": "marketworld-run-checkpoint-equity-v1" if externalized
                else "marketworld-run-checkpoint-v1",
                "base_sequence": base_sequence,
                "base_hash": base_hash,
                "run_state": state,
            }
            state_blob = (
                encode_checkpoint(envelope, compression, zstd_buffered=True)
                if self._checkpoint_zstd_buffered else encode_checkpoint(envelope, compression)
            )
            try:
                if delta is None:
                    sequence = self._store.record_checkpoint(
                        run_id, run.current_tick, run.status.value, compression,
                        state_blob, expected_head=base_sequence,
                    )
                else:
                    sequence = self._store.record_checkpoint(
                        run_id, run.current_tick, run.status.value, compression,
                        state_blob, expected_head=base_sequence, equity_history=delta,
                    )
            except Exception as exc:
                self._quarantine(run, exc)
                raise StorageError("failed to persist run checkpoint") from exc
            self._heads[run_id] = sequence
            if next_prefix is not None:
                self._equity_prefixes[run_id] = next_prefix
            self._checkpoint_sequences[run_id] = sequence
            self._checkpoint_errors.pop(run_id, None)
            return sequence

    def checkpoint_status(self, run_id: str) -> dict[str, object]:
        """Describe checkpoint cadence progress without loading snapshot blobs."""
        with self._lock:
            run = self._run_for(run_id)
            self._check_fresh(run)
            enabled = (
                self._store is not None
                and self._checkpoint_interval_events is not None
            )
            if self._store is None:
                head_sequence: int | None = None
                last_sequence: int | None = None
                events_since_checkpoint = 0
            else:
                head_sequence = self._heads[run_id]
                last_sequence = self._checkpoint_sequences.get(run_id)
                baseline = 1 if last_sequence is None else last_sequence
                events_since_checkpoint = max(0, head_sequence - baseline)
            interval = self._checkpoint_interval_events
            due = (
                enabled
                and interval is not None
                and events_since_checkpoint >= interval
            )
            return {
                "enabled": enabled,
                "interval_events": interval,
                "last_checkpoint_sequence": last_sequence,
                "timeline_head_sequence": head_sequence,
                "events_since_checkpoint": events_since_checkpoint,
                "due": due,
                "trigger_boundary": "after_advance" if enabled else None,
                "last_error": self._checkpoint_errors.get(run_id),
            }

    def _maybe_checkpoint_after_advance(self, run: ExperimentRun) -> None:
        """Service a due snapshot at the end of a committed clock-advance command."""
        if self._store is None or self._checkpoint_interval_events is None:
            return
        run_id = run.config.run_id
        last_sequence = self._checkpoint_sequences.get(run_id)
        baseline = 1 if last_sequence is None else last_sequence
        events_since_checkpoint = self._heads[run_id] - baseline
        if events_since_checkpoint < self._checkpoint_interval_events:
            return
        try:
            self.checkpoint_run(run_id)
        except CheckpointError as exc:
            # An unsupported/oversized snapshot must not turn an already
            # committed advance into an ambiguous failure. Keep it due and
            # retry at the next safe boundary; storage uncertainty still
            # raises StorageError and quarantines the run in checkpoint_run.
            message = f"{type(exc).__name__}: {exc}"
            self._checkpoint_errors[run_id] = message
            if (
                self._checkpoint_layout == EQUITY_HISTORY_CHECKPOINT_COMPRESSION
                or run_id in self._equity_prefixes
            ):
                raise StorageError(
                    "external equity checkpoint failed; committed advance retained",
                ) from exc
            logger.warning(
                "automatic checkpoint deferred",
                extra={
                    "run_id": run_id,
                    "events_since_checkpoint": events_since_checkpoint,
                    "checkpoint_error": message,
                },
            )

    def get_run(self, run_id: str) -> ExperimentRun:
        with self._lock:
            run = self._run_for(run_id)
            self._check_fresh(run)
            return run

    def authenticate(self, run_id: str, token: str) -> ParticipantPrincipal:
        if not token:
            raise AuthenticationError("missing bearer token")
        digest = sha256(token.encode("utf-8")).digest()
        with self._lock:
            principal = self._principals_by_digest.get(digest)
            if principal is None and self._store is not None:
                stored = self._store.participant_by_token_hash(digest)
                if stored is not None:
                    principal = ParticipantPrincipal(
                        str(stored["run_id"]),
                        str(stored["participant_id"]),
                        frozenset(cast(list[str], stored["scopes"])),
                    )
                    self._principals_by_digest[digest] = principal
            if principal is None or principal.run_id != run_id:
                raise AuthenticationError("invalid bearer token")
            return principal

    def research_fee_observation(self, principal: ParticipantPrincipal) -> dict[str, object]:
        """Scope-checked own-account fee carry; not a legacy HTTP projection."""
        with self._lock:
            self._require_scope(principal, self.OBSERVATION_SCOPE)
            run = self._run_for(principal.run_id)
            self._check_fresh(run)
            if run.config.fee_policy != ACCOUNT_CARRY_FEE_POLICY:
                raise ValueError("research fee observation requires account-carry policy")
            account = run.account(principal.participant_id)
            return {
                "fee_policy": run.config.fee_policy,
                "fee_bps": run.config.fee_bps,
                "fee_remainder": account.fee_remainder,
                "fee_remainder_denominator": 10_000,
            }

    def observation(self, principal: ParticipantPrincipal) -> ParticipantObservation:
        with self._lock:
            self._require_scope(principal, self.OBSERVATION_SCOPE)
            run = self._run_for(principal.run_id)
            self._check_fresh(run)
            account = run.account(principal.participant_id)
            positions = tuple(
                PositionObservation(
                    instrument_id=instrument.instrument_id,
                    quantity=account.positions.get(instrument.instrument_id, 0),
                    reserved_quantity=account.reserved_positions.get(
                        instrument.instrument_id, 0
                    ),
                    available_quantity=account.available_position(instrument.instrument_id),
                )
                for instrument in run.config.instruments
            )
            account_view = AccountObservation(
                cash_minor=account.cash_minor,
                reserved_cash_minor=account.reserved_cash_minor,
                available_cash_minor=account.available_cash_minor,
                positions=positions,
            )
            return ParticipantObservation(
                run_id=principal.run_id,
                run_status=run.status,
                current_tick=run.current_tick,
                market_revision=run.market_revision,
                instruments=tuple(
                    run.snapshot(instrument.instrument_id)
                    for instrument in run.config.instruments
                ),
                account=account_view,
            )

    def submit_order(
        self,
        principal: ParticipantPrincipal,
        action_id: str,
        order_id: str,
        instrument_id: str,
        side: Side,
        price_ticks: int,
        quantity: int,
        expected_revision: int | None = None,
    ) -> ActionReceipt:
        self._require_scope(principal, self.TRADING_SCOPE)
        payload = {
            "action_type": "submit_order",
            "order_id": order_id,
            "instrument_id": instrument_id,
            "side": side.value,
            "price_ticks": price_ticks,
            "quantity": quantity,
            "expected_revision": expected_revision,
        }

        return self._idempotent(
            principal, action_id, payload,
            lambda run: self._execute_action(run, principal, action_id, payload),
        )

    def cancel_order(
        self,
        principal: ParticipantPrincipal,
        action_id: str,
        order_id: str,
        expected_revision: int | None = None,
    ) -> ActionReceipt:
        self._require_scope(principal, self.TRADING_SCOPE)
        payload = {
            "action_type": "cancel_order",
            "order_id": order_id,
            "expected_revision": expected_revision,
        }

        return self._idempotent(
            principal, action_id, payload,
            lambda run: self._execute_action(run, principal, action_id, payload),
        )

    def _execute_action(
        self, run: ExperimentRun, principal: ParticipantPrincipal,
        action_id: str, payload: Mapping[str, Any],
    ) -> ActionReceipt:
        """Apply the same command semantics during live execution and replay."""
        action_type = payload["action_type"]
        tick = run.current_tick
        expected_revision = payload["expected_revision"]
        if run.status is not RunStatus.RUNNING:
            return self._rejected(
                action_id, principal, action_type, tick, run.market_revision,
                "run_not_running", "the experiment is not accepting actions"
            )
        if expected_revision is not None and expected_revision != run.market_revision:
            return self._rejected(
                action_id, principal, action_type, tick, run.market_revision,
                "stale_observation", "market revision no longer matches the observation"
            )
        try:
            if action_type == "submit_order":
                order = Order(
                    payload["order_id"], principal.participant_id, payload["instrument_id"],
                    Side(payload["side"]), payload["price_ticks"], payload["quantity"], tick,
                )
                trades = run.submit_order(order)
                return ActionReceipt(
                    action_id, principal.run_id, principal.participant_id,
                    action_type, True, tick, run.market_revision, tuple(trades)
                )
            if action_type == "cancel_order":
                cancellation: Cancellation = run.cancel_order(
                    payload["order_id"], participant_id=principal.participant_id
                )
                return ActionReceipt(
                    action_id=action_id,
                    run_id=principal.run_id,
                    participant_id=principal.participant_id,
                    action_type=action_type,
                    accepted=True,
                    accepted_tick=tick,
                    market_revision=run.market_revision,
                    cancelled_order_id=cancellation.order.order_id,
                    remaining_quantity=cancellation.remaining_quantity,
                    released_cash_minor=cancellation.released_cash_minor,
                )
            raise StorageError(f"unsupported action type {action_type!r}")
        except (ValueError, LedgerError, KeyError) as exc:
            if run.failure_reason is not None:
                raise
            return self._rejected(
                action_id, principal, action_type, tick, run.market_revision,
                type(exc).__name__.lower(), str(exc)
            )

    def own_order(
        self, principal: ParticipantPrincipal, order_id: str,
    ) -> OwnOrderObservation:
        """Exact private live-order lookup under the ordinary observation scope."""
        with self._lock:
            self._require_scope(principal, self.OBSERVATION_SCOPE)
            run = self._run_for(principal.run_id)
            self._check_fresh(run)
            reservation = run.own_order(principal.participant_id, order_id)
            if reservation is None:
                raise OpenOrderNotFoundError("live order not found")
            return OwnOrderObservation(
                order_id=reservation.order_id,
                instrument_id=reservation.instrument_id,
                side=reservation.side,
                limit_price_ticks=reservation.limit_price_ticks,
                remaining_quantity=reservation.remaining_quantity,
                reserved_cash_minor=reservation.cash_reserved_minor,
                current_tick=run.current_tick,
                market_revision=run.market_revision,
            )

    def _own_live_order_pairs(
        self, run_id: str, candidates: Sequence[tuple[ParticipantPrincipal, str]],
    ) -> tuple[tuple[ParticipantPrincipal, str], ...]:
        """Bounded internal background lookup, preserving candidate order.

        Each exact private lookup retains the observation-scope and owner
        checks. One committed-head check per bounded read replaces repeated
        checks per slot; no speculative cache or existence guess is returned.
        """
        if len(candidates) > 192:
            raise ValueError("background lookup exceeds group bounds")
        with self._lock:
            run = self._run_for(run_id)
            self._check_fresh(run)
            found = []
            for principal, order_id in candidates:
                self._require_scope(principal, self.OBSERVATION_SCOPE)
                if principal.run_id != run_id:
                    raise AuthorizationError("background lookup run mismatch")
                if run.own_order(principal.participant_id, order_id) is not None:
                    found.append((principal, order_id))
            self._check_fresh(run)
            return tuple(found)

    def fills(
        self, principal: ParticipantPrincipal, sequence: int = 1,
        trade_index: int = 0, limit: int = 128,
    ) -> FillPage:
        """Cursor-based private fill polling, including passive execution."""
        if (
            type(sequence) is not int or type(trade_index) is not int
            or type(limit) is not int or not 1 <= sequence <= 2**63 - 1
            or not 0 <= trade_index <= 2**63 - 1 or not 1 <= limit <= 256
        ):
            raise ValueError("invalid fill cursor or page size")
        with self._lock:
            self._require_scope(principal, self.OBSERVATION_SCOPE)
            run = self._run_for(principal.run_id)
            if self._store is None:
                raise FillFeedUnavailableError("durable fill feed requires persistent storage")
            self._check_fresh(run)
            head = self._heads[principal.run_id]
            if sequence > head + 1 or (sequence == head + 1 and trade_index != 0):
                raise ValueError("fill cursor exceeds committed head")
            through = min(head, sequence + 2047)
            rows = self._store.participant_fill_rows(
                principal.run_id, principal.participant_id,
                sequence, trade_index, through, limit + 1,
            )
            fills = []
            for row in rows[:limit]:
                buy = row["buyer_id"] == principal.participant_id
                fills.append(PrivateFill(
                    sequence=cast(int, row["sequence"]),
                    trade_index=cast(int, row["trade_index"]),
                    trade_id=cast(str, row["trade_id"]),
                    instrument_id=cast(str, row["instrument_id"]),
                    side=Side.BUY if buy else Side.SELL,
                    order_id=cast(str, row["buy_order_id"] if buy else row["sell_order_id"]),
                    price_ticks=cast(int, row["price_ticks"]),
                    quantity=cast(int, row["quantity"]),
                    executed_at=cast(int, row["executed_at"]),
                ))
            if len(rows) > limit:
                next_sequence = cast(int, rows[limit]["sequence"])
                next_index = cast(int, rows[limit]["trade_index"])
            else:
                next_sequence, next_index = through + 1, 0
            return FillPage(
                tuple(fills), next_sequence, next_index, head,
                next_sequence <= head, run.market_revision,
            )

    def receipt(
        self, principal: ParticipantPrincipal, action_id: str
    ) -> ActionReceipt:
        with self._lock:
            self._require_scope(principal, self.OBSERVATION_SCOPE)
            key = (principal.run_id, principal.participant_id, action_id)
            stored = self._receipts.get(key)
            if stored is not None:
                return stored[1]
            if self._store is not None:
                record = self._store.action_record(*key)
                if record is not None:
                    return self._receipt_from_record(record)
            raise ReceiptNotFoundError(f"receipt not found: {action_id}")

    @staticmethod
    def _request_fingerprint(payload: Mapping[str, object]) -> str:
        action_type = payload.get("action_type")
        if (
            type(action_type) is str and action_type == "submit_order"
            and len(payload) == 7 and all(key in payload for key in (
                "order_id", "instrument_id", "side", "price_ticks", "quantity",
                "expected_revision",
            ))
        ):
            order_id = payload["order_id"]
            instrument_id = payload["instrument_id"]
            side = payload["side"]
            price = payload["price_ticks"]
            quantity = payload["quantity"]
            revision = payload["expected_revision"]
            encoded_revision = _canonical_json_scalar(revision)
            encoded_price = _canonical_json_scalar(price)
            encoded_quantity = _canonical_json_scalar(quantity)
            if (
                isinstance(order_id, str) and isinstance(instrument_id, str)
                and isinstance(side, str)
                and type(price) in (int, bool) and type(quantity) in (int, bool)
                and encoded_revision is not None and encoded_price is not None
                and encoded_quantity is not None
            ):
                canonical = (
                    '{"action_type":"submit_order","expected_revision":'
                    f"{encoded_revision},\"instrument_id\":{encode_basestring_ascii(instrument_id)},"
                    f"\"order_id\":{encode_basestring_ascii(order_id)},"
                    f'"price_ticks":{encoded_price},"quantity":{encoded_quantity},'
                    f'"side":{encode_basestring_ascii(side)}' + "}"
                )
                return sha256(canonical.encode("utf-8")).hexdigest()
        elif (
            type(action_type) is str and action_type == "cancel_order"
            and len(payload) == 3
            and all(key in payload for key in ("order_id", "expected_revision"))
        ):
            order_id = payload["order_id"]
            revision = payload["expected_revision"]
            encoded_revision = _canonical_json_scalar(revision)
            if isinstance(order_id, str) and encoded_revision is not None:
                canonical = (
                    '{"action_type":"cancel_order","expected_revision":'
                    f"{encoded_revision},\"order_id\":{encode_basestring_ascii(order_id)}"
                    "}"
                )
                return sha256(canonical.encode("utf-8")).hexdigest()
        return sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    def _idempotent(
        self,
        principal: ParticipantPrincipal,
        action_id: str,
        payload: Mapping[str, object],
        execute: Callable[[ExperimentRun], ActionReceipt],
    ) -> ActionReceipt:
        if not action_id or action_id.strip() != action_id:
            raise ValueError("Idempotency-Key must be non-empty and have no surrounding whitespace")
        fingerprint = self._request_fingerprint(payload)
        key = (principal.run_id, principal.participant_id, action_id)
        with self._lock:
            existing = self._receipts.get(key)
            if existing is not None:
                if existing[0] != fingerprint:
                    raise IdempotencyConflictError(
                        "Idempotency-Key was already used with a different request"
                    )
                return existing[1]

            if self._store is not None:
                record = self._store.action_record(*key)
                if record is not None:
                    if record["request_hash"] != fingerprint:
                        raise IdempotencyConflictError(
                            "Idempotency-Key was already used with a different request"
                        )
                    return self._receipt_from_record(record)

            run = self._run_for(principal.run_id)
            try:
                receipt = execute(run)
            except Exception as exc:
                if run.status is not RunStatus.FAILED:
                    run.mark_failed(f"unexpected action failure: {exc}")
                if self._store is not None:
                    self._persist_failure(run, exc)
                raise

            if self._store is not None:
                # Timeline columns hold identity, action type, acceptance and tick.
                # response_json stores only receipt fields not represented elsewhere.
                response: dict[str, object] = {
                    "market_revision": receipt.market_revision,
                }
                if receipt.cancelled_order_id is not None:
                    response["cancelled_order_id"] = receipt.cancelled_order_id
                if receipt.remaining_quantity is not None:
                    response["remaining_quantity"] = receipt.remaining_quantity
                if receipt.released_cash_minor is not None:
                    response["released_cash_minor"] = receipt.released_cash_minor
                if receipt.error_code is not None:
                    response["error_code"] = receipt.error_code
                if receipt.error_message is not None:
                    response["error_message"] = receipt.error_message
                trades: list[dict[str, object]] = [
                    {
                        "trade_id": trade.trade_id,
                        "instrument_id": trade.instrument_id,
                        "buyer_id": trade.buyer_id,
                        "seller_id": trade.seller_id,
                        "price_ticks": trade.price_ticks,
                        "quantity": trade.quantity,
                        "buy_order_id": trade.buy_order_id,
                        "sell_order_id": trade.sell_order_id,
                        "executed_at": trade.executed_at,
                    }
                    for trade in receipt.trades
                ]
                try:
                    self._heads[principal.run_id] = self._store.record_action(
                        principal.run_id,
                        principal.participant_id,
                        action_id,
                        receipt.action_type,
                        receipt.accepted_tick,
                        fingerprint,
                        payload,
                        receipt.accepted,
                        response,
                        trades,
                        run_status=run.status.value,
                        expected_head=self._heads[principal.run_id],
                        known_absent=True,
                    )
                except Exception as exc:
                    self._quarantine(run, exc)
                    raise StorageError("failed to persist action and receipt") from exc

            if self._store is None:
                self._receipts[key] = (fingerprint, receipt)
            return receipt

    def _restore_checkpoint_prefix(
        self,
        run_id: str,
        config: ExperimentConfig,
        participant_records: dict[str, dict[str, Any]],
    ) -> tuple[
        tuple[ExperimentRun, int, set[str], dict[bytes, ParticipantPrincipal]] | None,
        bool,
    ]:
        """Try the newest retained checkpoint first, then older valid snapshots."""
        assert self._store is not None
        chain_verified = [False]
        for sequence in self._store.recent_checkpoint_sequences(
            run_id, limit=DEFAULT_CHECKPOINT_RETENTION
        ):
            checkpoint = self._store.checkpoint_record(run_id, sequence)
            if checkpoint is None:
                continue
            if checkpoint["valid"] is not True:
                continue
            restored = self._restore_checkpoint_candidate(
                run_id,
                config,
                participant_records,
                checkpoint,
                verify_chain=not chain_verified[0],
                chain_verified=chain_verified,
            )
            del checkpoint
            if restored is not None:
                return restored, chain_verified[0]
        return None, chain_verified[0]

    def _checkpoint_journal_source(
        self,
        run_id: str,
        through_sequence: int,
        participant_records: dict[str, dict[str, Any]],
        fee_bps: int,
        fee_policy: str = LEGACY_FEE_POLICY,
    ) -> Iterator[JournalEntry]:
        """Rebuild compact accounting entries from verified registration and fill rows."""
        assert self._store is not None
        if not 0 <= fee_bps <= 10_000:
            raise CheckpointError("checkpoint journal fee rate is invalid")
        entry_sequence = 0

        def registration_ids() -> Iterator[str]:
            assert self._store is not None
            source = self._store.iter_participant_registration_ids(run_id, through_sequence)
            if not _EXPERIMENTAL_REGISTRATION_PROJECTION.get():
                yield from source
                return
            # Valid registrations are unique and immutable; the complete prefix
            # visitor (after journal restoration) still checks every registration,
            # all genesis assets and exact roster at start. Stop this *projection*
            # only once every known participant has been observed in actual rows.
            # No skip of full hash/locator/semantic verification is authorized.
            remaining = set(participant_records)
            try:
                for participant_id in source:
                    if participant_id not in remaining:
                        raise CheckpointError("unexpected or duplicate journal registration")
                    remaining.remove(participant_id)
                    yield participant_id
                    if not remaining:
                        return
            finally:
                close = getattr(source, "close", None)
                if callable(close):
                    close()

        for participant_id in registration_ids():
            participant = participant_records.get(participant_id)
            if participant is None:
                raise CheckpointError(
                    f"journal registration references unknown participant {participant_id}"
                )
            cash_value = participant.get("initial_cash_minor")
            if (
                isinstance(cash_value, bool)
                or not isinstance(cash_value, int)
                or cash_value < 0
            ):
                raise CheckpointError("participant opening cash is invalid")
            positions_value = participant.get("initial_positions")
            if not isinstance(positions_value, dict):
                raise CheckpointError("participant opening positions are invalid")
            postings: list[JournalPosting] = []
            if cash_value:
                postings.extend(
                    (
                        JournalPosting(participant_id, "CASH", cash_value),
                        JournalPosting("SYSTEM:ISSUANCE", "CASH", -cash_value),
                    )
                )
            for instrument_id, quantity in sorted(positions_value.items()):
                if (
                    not isinstance(instrument_id, str)
                    or not instrument_id
                    or isinstance(quantity, bool)
                    or not isinstance(quantity, int)
                    or quantity < 0
                ):
                    raise CheckpointError("participant opening position is invalid")
                if quantity:
                    asset = f"POSITION:{instrument_id}"
                    postings.extend(
                        (
                            JournalPosting(participant_id, asset, quantity),
                            JournalPosting("SYSTEM:ISSUANCE", asset, -quantity),
                        )
                    )
            if postings:
                entry_sequence += 1
                yield JournalEntry(
                    f"J{entry_sequence:012d}",
                    "account_opening",
                    participant_id,
                    tuple(postings),
                )

        def trade_rows() -> Iterator[Mapping[str, object] | Row]:
            assert self._store is not None
            compact_source = getattr(
                self._store, "iter_checkpoint_journal_trade_rows", None,
            )
            if callable(compact_source):
                store = cast(_CheckpointJournalTradeRowStore, self._store)
                yield from store.iter_checkpoint_journal_trade_rows(
                    run_id, through_sequence,
                )
                return
            yield from self._store.iter_trade_records(run_id, through_sequence)

        remainders: dict[str, int] = {}
        for trade_row in trade_rows():
            if isinstance(trade_row, Mapping):
                trade_id = trade_row.get("trade_id")
                instrument_id = trade_row.get("instrument_id")
                buyer_id = trade_row.get("buyer_id")
                seller_id = trade_row.get("seller_id")
                price_ticks = trade_row.get("price_ticks")
                quantity = trade_row.get("quantity")
            else:
                if len(trade_row) != len(TRADES):
                    raise CheckpointError(
                        "normalized trade row is invalid for journal reconstruction"
                    )
                # EvidenceReader normalizes all versions to the frozen TRADES row.
                trade_id = trade_row[3]
                instrument_id = trade_row[4]
                buyer_id = trade_row[5]
                seller_id = trade_row[6]
                price_ticks = trade_row[7]
                quantity = trade_row[8]
            if (
                not isinstance(trade_id, str)
                or not trade_id
                or not isinstance(instrument_id, str)
                or not instrument_id
                or not isinstance(buyer_id, str)
                or not buyer_id
                or not isinstance(seller_id, str)
                or not seller_id
                or isinstance(price_ticks, bool)
                or not isinstance(price_ticks, int)
                or price_ticks <= 0
                or isinstance(quantity, bool)
                or not isinstance(quantity, int)
                or quantity <= 0
                or buyer_id == seller_id
            ):
                raise CheckpointError("normalized trade row is invalid for journal reconstruction")
            notional = price_ticks * quantity
            if fee_policy == ACCOUNT_CARRY_FEE_POLICY:
                buyer_fee, remainders[buyer_id] = account_carry_charge(
                    notional, fee_bps, remainders.get(buyer_id, 0)
                )
                seller_fee, remainders[seller_id] = account_carry_charge(
                    notional, fee_bps, remainders.get(seller_id, 0)
                )
            else:
                buyer_fee = (notional * fee_bps) // 10_000
                seller_fee = (notional * fee_bps) // 10_000
            trade_postings = (
                JournalPosting(buyer_id, "CASH", -(notional + buyer_fee)),
                JournalPosting(seller_id, "CASH", notional - seller_fee),
                JournalPosting("SYSTEM:FEES", "CASH", buyer_fee + seller_fee),
                JournalPosting(buyer_id, f"POSITION:{instrument_id}", quantity),
                JournalPosting(seller_id, f"POSITION:{instrument_id}", -quantity),
            )
            entry_sequence += 1
            yield JournalEntry(
                f"J{entry_sequence:012d}",
                "trade_settlement",
                trade_id,
                trade_postings,
            )

    def _load_equity_checkpoint_history(
        self, run_id: str, config: ExperimentConfig, roster: tuple[str, ...], sequence: int,
    ) -> tuple[dict[str, list[EquitySample]], EquityPrefix]:
        assert self._store is not None
        prefix = EquityPrefix()
        samples: dict[str, list[EquitySample]] = {}
        last = None
        selective = getattr(self._store, "iter_checkpoint_history_markers", None)
        if callable(selective):
            source = cast(_CheckpointHistoryMarkerStore, self._store)
            events = source.iter_checkpoint_history_markers(run_id, sequence)
        else:
            events = self._store.iter_timeline(run_id, include_trades=False)
        for event_raw in events:
            event = cast(dict[str, Any], event_raw)
            if event["sequence"] > sequence:
                break
            if event["event_type"] != "checkpoint_created":
                continue
            payload = event["payload"]
            if payload.get("compression") != EQUITY_HISTORY_CHECKPOINT_COMPRESSION:
                raise CheckpointError("mixed equity checkpoint layouts")
            previous = bytes(event["previous_hash"]).hex()
            if (payload.get("base_hash") != previous
                    or payload.get("base_sequence") != event["sequence"] - 1):
                raise CheckpointError("external equity marker anchor differs")
            rows, updated = decode_delta(
                payload.get("equity_history"), prefix, roster,
                config.equity_sample_interval_ticks, event["sequence"] - 1, previous,
            )
            if updated.ticks != expected_ticks(
                event["tick"], config.equity_sample_interval_ticks,
                payload.get("run_status") == RunStatus.COMPLETED.value,
            ):
                raise CheckpointError("external equity marker sample coverage differs")
            append_rows(samples, rows, roster, config.equity_sample_interval_ticks, prefix)
            prefix = updated
            last = event["sequence"]
        if last != sequence:
            raise CheckpointError("external equity checkpoint marker missing")
        return samples, prefix

    def _restore_checkpoint_candidate(
        self,
        run_id: str,
        config: ExperimentConfig,
        participant_records: dict[str, dict[str, Any]],
        checkpoint: dict[str, object],
        *,
        verify_chain: bool,
        chain_verified: list[bool],
    ) -> tuple[ExperimentRun, int, set[str], dict[bytes, ParticipantPrincipal]] | None:
        """Validate one checkpoint blob against its marker and preceding evidence."""
        assert self._store is not None
        try:
            sequence_value = checkpoint["sequence"]
            tick_value = checkpoint["tick"]
            if (
                isinstance(sequence_value, bool)
                or not isinstance(sequence_value, int)
                or isinstance(tick_value, bool)
                or not isinstance(tick_value, int)
            ):
                return None
            sequence = sequence_value
            base_sequence = sequence - 1
            tick = tick_value
            blob = cast(bytes, checkpoint["state_blob"])
            state_hash = cast(bytes, checkpoint["state_hash"])
            compression = str(checkpoint["compression"])
            if sequence <= 1 or compression not in SUPPORTED_CHECKPOINT_COMPRESSIONS:
                return None
            marker = self._store.timeline_record(run_id, sequence, include_trades=False)
            base_record = self._store.timeline_record(
                run_id, base_sequence, include_trades=False
            )
            if marker is None or base_record is None:
                return None
            base_event_hash = cast(bytes, base_record["event_hash"])
            base_hash = base_event_hash.hex()
            marker_payload = cast(dict[str, Any], marker["payload"])
            expected_payload = {
                "base_sequence": base_sequence,
                "base_hash": base_hash,
                "tick": tick,
                "run_status": marker_payload.get("run_status"),
                "compression": compression,
                "state_hash": state_hash.hex(),
                "state_size_bytes": len(blob),
            }
            externalized_equity = compression == EQUITY_HISTORY_CHECKPOINT_COMPRESSION
            if externalized_equity:
                expected_payload["equity_history"] = marker_payload.get("equity_history")
            if (
                marker["event_type"] != "checkpoint_created"
                or marker["tick"] != tick
                or marker_payload != expected_payload
                or marker["previous_hash"] != base_event_hash
                or marker["response"] != {
                    "checkpoint_sequence": sequence,
                    "state_hash": state_hash.hex(),
                }
            ):
                return None

            envelope = decode_checkpoint(blob, compression)
            if (
                envelope.get("format") != ("marketworld-run-checkpoint-equity-v1"
                    if externalized_equity else "marketworld-run-checkpoint-v1")
                or envelope.get("base_sequence") != base_sequence
                or envelope.get("base_hash") != base_hash
            ):
                return None
            run_state = envelope.get("run_state")
            if not isinstance(run_state, dict):
                return None
            market_state = run_state.get("market")
            exchange_state = (
                market_state.get("exchange")
                if isinstance(market_state, dict)
                else None
            )
            externalized_seen_order_ids = False
            if isinstance(exchange_state, dict):
                externalized_marker = exchange_state.get(
                    "seen_order_ids_externalized"
                )
                if externalized_marker is not None:
                    if (
                        externalized_marker is not True
                        or compression not in (
                            "lab-reservation-history-v1", EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
                        )
                    ):
                        return None
                    externalized_seen_order_ids = True
            reconstructed_seen_order_ids: set[str] | None = (
                set() if externalized_seen_order_ids else None
            )
            journal_source = self._checkpoint_journal_source(
                run_id, base_sequence, participant_records, config.fee_bps, config.fee_policy
            )
            equity_source = None
            equity_prefix = None
            if externalized_equity:
                equity_source, equity_prefix = self._load_equity_checkpoint_history(
                    run_id, config, tuple(sorted(participant_records)), sequence,
                )
                if canonical_equity_history(run_state.get("equity_history_prefix")) != (
                    canonical_equity_history(equity_prefix.record())
                ):
                    return None
            run = restore_run_state(
                ExperimentRun,
                config,
                run_state,
                self._scenario_registry,
                consume_state=True,
                journal_source=journal_source,
                equity_source=equity_source,
            )
            if (
                run.current_tick != tick
                or run.status.value != marker_payload.get("run_status")
            ):
                return None
            # The restored run now owns its domain objects. Release the decoded
            # JSON tree and compressed blob before scanning the timeline prefix.
            checkpoint.pop("state_blob", None)
            del run_state, envelope, blob

            registered: set[str] = set()
            scenario_ids: set[str] = set()
            principals: dict[bytes, ParticipantPrincipal] = {}
            expected_status = RunStatus.CREATED
            expected_tick = 0
            has_created = False
            prefix_valid = True

            def check_prefix_event(event_raw: dict[str, object]) -> bool:
                nonlocal expected_status, expected_tick, has_created
                event = cast(dict[str, Any], event_raw)
                event_sequence = int(event["sequence"])
                if event_sequence > base_sequence:
                    return True
                event_type = str(event["event_type"])
                payload = cast(dict[str, Any], event["payload"])
                event_tick = int(event["tick"])
                response = event["response"]
                if event_type == "run_created":
                    if (
                        has_created
                        or event_sequence != 1
                        or event_tick != 0
                        or not self._matches_config_payload(config, payload)
                    ):
                        return False
                    has_created = True
                elif not has_created:
                    return False
                elif event_type == "participant_registered":
                    if expected_status is not RunStatus.CREATED or event_tick != expected_tick:
                        return False
                    participant_id = payload.get("participant_id")
                    if (
                        not isinstance(participant_id, str)
                        or participant_id in registered
                        or participant_id not in participant_records
                    ):
                        return False
                    participant = participant_records[participant_id]
                    expected_payload = {
                        "participant_id": participant_id,
                        "token_hash": bytes(participant["token_hash"]).hex(),
                        "scopes": participant["scopes"],
                        "initial_cash_minor": participant["initial_cash_minor"],
                        "initial_positions": participant["initial_positions"],
                    }
                    if payload != expected_payload:
                        return False
                    scopes = frozenset(cast(list[str], participant["scopes"]))
                    digest = bytes(participant["token_hash"])
                    principals[digest] = ParticipantPrincipal(run_id, participant_id, scopes)
                    registered.add(participant_id)
                elif event_type == "scenario_event_scheduled":
                    if (
                        expected_status not in (RunStatus.CREATED, RunStatus.RUNNING)
                        or event_tick != expected_tick
                    ):
                        return False
                    scenario_event = ScenarioEvent.from_record(payload)
                    if scenario_event.event_id in scenario_ids:
                        return False
                    self._scenario_registry.validate(run, scenario_event)
                    scenario_ids.add(scenario_event.event_id)
                elif event_type == "start":
                    if (
                        expected_status is not RunStatus.CREATED
                        or event_tick != expected_tick
                        or registered != set(participant_records)
                        or response != {"status": RunStatus.RUNNING.value}
                    ):
                        return False
                    expected_status = RunStatus.RUNNING
                elif event_type == "advance":
                    if expected_status is not RunStatus.RUNNING or event_tick < expected_tick:
                        return False
                    if (
                        not isinstance(response, dict)
                        or response.get("current_tick") != event_tick
                        or response.get("status")
                        not in (RunStatus.RUNNING.value, RunStatus.COMPLETED.value)
                    ):
                        return False
                    expected_status = RunStatus(str(response["status"]))
                    expected_tick = event_tick
                elif event_type == "pause":
                    if (
                        expected_status is not RunStatus.RUNNING
                        or event_tick != expected_tick
                        or response != {"status": RunStatus.PAUSED.value}
                    ):
                        return False
                    expected_status = RunStatus.PAUSED
                elif event_type == "resume":
                    if (
                        expected_status is not RunStatus.PAUSED
                        or event_tick != expected_tick
                        or response != {"status": RunStatus.RUNNING.value}
                    ):
                        return False
                    expected_status = RunStatus.RUNNING
                elif event_type == "failure":
                    if (
                        event_tick != expected_tick
                        or response != {"status": RunStatus.FAILED.value}
                        or payload.get("failure_policy")
                        not in (None, "last-committed-prefix-v1")
                    ):
                        return False
                    expected_status = RunStatus.FAILED
                elif event_type in {"submit_order", "cancel_order"}:
                    participant_id = event["participant_id"]
                    action_id = event["action_id"]
                    if (
                        event_tick != expected_tick
                        or not isinstance(participant_id, str)
                        or participant_id not in registered
                        or not isinstance(action_id, str)
                        or not action_id
                        or not isinstance(response, dict)
                        or event["accepted"] not in (True, False)
                        or payload.get("action_type") != event_type
                        or event["request_hash"] != self._request_fingerprint(payload)
                    ):
                        return False
                    action_scopes = frozenset(
                        cast(list[str], participant_records[participant_id]["scopes"])
                    )
                    if self.TRADING_SCOPE not in action_scopes:
                        return False
                    if (
                        reconstructed_seen_order_ids is not None
                        and event_type == "submit_order"
                    ):
                        accepted = event["accepted"]
                        order_id = payload.get("order_id")
                        if (
                            type(accepted) is not bool
                            or not isinstance(order_id, str)
                            or not order_id
                        ):
                            return False
                        if accepted:
                            if order_id in reconstructed_seen_order_ids:
                                return False
                            reconstructed_seen_order_ids.add(order_id)
                elif event_type == "checkpoint_created":
                    if (
                        (payload.get("compression") == EQUITY_HISTORY_CHECKPOINT_COMPRESSION)
                        != externalized_equity
                        or ("equity_history" in payload) != externalized_equity
                    ):
                        return False
                    previous_hash = event["previous_hash"]
                    expected_previous = (
                        "" if previous_hash is None else bytes(previous_hash).hex()
                    )
                    if (
                        event_tick != expected_tick
                        or payload.get("base_sequence") != event_sequence - 1
                        or payload.get("base_hash") != expected_previous
                        or payload.get("tick") != event_tick
                        or payload.get("run_status") != expected_status.value
                        or not isinstance(payload.get("state_hash"), str)
                        or response
                        != {
                            "checkpoint_sequence": event_sequence,
                            "state_hash": payload.get("state_hash"),
                        }
                    ):
                        return False
                else:
                    return False

                if event_type not in {"run_created", "advance"} and event_tick != expected_tick:
                    return False
                if event_type == "run_created" and event_tick != 0:
                    return False
                return True

            def visit_prefix_event(event_raw: dict[str, object]) -> None:
                nonlocal prefix_valid
                if not prefix_valid:
                    return
                try:
                    prefix_valid = check_prefix_event(event_raw)
                except (CheckpointError, KeyError, TypeError, ValueError):
                    prefix_valid = False

            if verify_chain:
                if not self._store.verify_hash_chain_with_events(
                    run_id,
                    visit_prefix_event,
                    through_sequence=base_sequence,
                ):
                    chain_verified[0] = True
                    raise StorageError(f"timeline hash chain is invalid for run {run_id}")
                chain_verified[0] = True
            else:
                for event_raw in self._store.iter_timeline(run_id, include_trades=False):
                    event = event_raw
                    if cast(int, event["sequence"]) > base_sequence:
                        break
                    visit_prefix_event(event)
                    if not prefix_valid:
                        break

            if (
                not prefix_valid
                or not has_created
                or scenario_ids != run._scenario_event_ids
                or registered != run._participant_ids
                or expected_status is not run.status
                or expected_tick != run.current_tick
            ):
                return None
            if reconstructed_seen_order_ids is not None:
                exchange = run._market._exchange
                if not exchange._restore_id_history(reconstructed_seen_order_ids):
                    return None
            if equity_prefix is not None:
                self._equity_prefixes[run_id] = equity_prefix
            return run, sequence, registered, principals
        except StorageError:
            if verify_chain and chain_verified[0]:
                raise
            return None
        except (CheckpointError, KeyError, TypeError, ValueError):
            return None

    def _restore_from_store(self) -> None:
        assert self._store is not None
        for stored_run_raw in self._store.list_runs():
            stored_run = cast(dict[str, Any], stored_run_raw)
            run_id = str(stored_run["run_id"])
            expected_head = int(stored_run["head_sequence"])
            config_data = cast(dict[str, Any], stored_run["config"])
            instrument_data = cast(list[dict[str, Any]], config_data["instruments"])
            instruments = tuple(self._instrument_from_record(item) for item in instrument_data)
            config = ExperimentConfig(
                run_id=run_id,
                seed=int(config_data["seed"]),
                instruments=instruments,
                duration_ticks=int(config_data["duration_ticks"]),
                fee_bps=int(config_data["fee_bps"]),
                equity_sample_interval_ticks=config_data.get("equity_sample_interval_ticks"),
                fee_policy=config_data.get("fee_policy", LEGACY_FEE_POLICY),
            )
            if "fee_execution_binding" in config_data:
                try:
                    config = bind_fee_execution_config(
                        config, FeeExecutionBinding.from_record(config_data["fee_execution_binding"])
                    )
                    # Bound versions are strict, including primitive JSON types.
                    # Equality alone would equate booleans with integers.
                    if not self._matches_config_payload(config, config_data):
                        raise ValueError("noncanonical or mixed bound config record")
                except ValueError as exc:
                    raise StorageError(f"invalid persisted fee execution binding for {run_id}") from exc
            if (
                config.equity_sample_interval_ticks is not None
                and config_data.get("equity_sampling_policy") != EQUITY_SAMPLING_POLICY
            ):
                raise StorageError(f"unsupported equity sampling policy for {run_id}")
            participant_records: dict[str, dict[str, Any]] = {}
            for participant_raw in self._store.participants_for_run(run_id):
                participant = cast(dict[str, Any], participant_raw)
                participant_id = str(participant["participant_id"])
                participant_records[participant_id] = participant

            replay_principals = {
                participant_id: ParticipantPrincipal(
                    run_id, participant_id, frozenset(cast(list[str], record["scopes"]))
                )
                for participant_id, record in participant_records.items()
            }
            with profile_stage("checkpoint_prefix_restore") as sample:
                try:
                    checkpoint_bytes = Path(self._store.path).stat().st_size
                except (AttributeError, OSError, TypeError, ValueError):
                    checkpoint_bytes = 0
                if sample is not None:
                    sample.input_bytes = checkpoint_bytes
                checkpoint, chain_verified = self._restore_checkpoint_prefix(
                    run_id, config, participant_records
                )
            if not chain_verified and not self._store.verify_hash_chain(run_id):
                raise StorageError(f"timeline hash chain is invalid for run {run_id}")
            if checkpoint is None:
                run = ExperimentRun(config)
                replay_after = 0
                has_run_created_event = False
                seen_participant_events: set[str] = set()
            else:
                run, replay_after, seen_participant_events, principals = checkpoint
                has_run_created_event = True
                self._principals_by_digest.update(principals)

            has_checkpoint_marker = replay_after > 0
            for event_raw in self._store.iter_timeline(
                run_id, include_trades=True, after_sequence=replay_after
            ):
                event = cast(dict[str, Any], event_raw)
                event_type = str(event["event_type"])
                payload = cast(dict[str, Any], event["payload"])
                tick = int(event["tick"])
                if not has_run_created_event and event_type != "run_created":
                    raise StorageError(f"missing initial run creation evidence for {run_id}")
                if event_type == "run_created":
                    if has_run_created_event or not self._matches_config_payload(config, payload):
                        raise StorageError(f"run configuration evidence mismatch for {run_id}")
                    has_run_created_event = True
                elif event_type == "participant_registered":
                    if run.status is not RunStatus.CREATED:
                        raise StorageError(f"late participant registration in {run_id}")
                    participant_id = str(payload["participant_id"])
                    stored_participant = participant_records.get(participant_id)
                    if stored_participant is None or participant_id in seen_participant_events:
                        raise StorageError(
                            f"participant registration evidence mismatch for {participant_id}"
                        )
                    expected_payload = {
                        "participant_id": participant_id,
                        "token_hash": bytes(stored_participant["token_hash"]).hex(),
                        "scopes": stored_participant["scopes"],
                        "initial_cash_minor": stored_participant["initial_cash_minor"],
                        "initial_positions": stored_participant["initial_positions"],
                    }
                    if payload != expected_payload:
                        raise StorageError(
                            f"participant allocation evidence mismatch for {participant_id}"
                        )
                    scopes = cast(list[str], stored_participant["scopes"])
                    positions = cast(dict[str, int], stored_participant["initial_positions"])
                    run.register_participant(
                        participant_id, int(stored_participant["initial_cash_minor"]), positions
                    )
                    self._principals_by_digest[bytes(stored_participant["token_hash"])] = (
                        ParticipantPrincipal(run_id, participant_id, frozenset(scopes))
                    )
                    seen_participant_events.add(participant_id)
                elif event_type == "scenario_event_scheduled":
                    try:
                        scenario_event = ScenarioEvent.from_record(payload)
                        run.schedule_scenario_event(
                            scenario_event, self._scenario_registry
                        )
                    except Exception as exc:
                        raise StorageError(
                            f"cannot recover scenario event in run {run_id}"
                        ) from exc
                elif event_type == "start":
                    if seen_participant_events != set(participant_records):
                        raise StorageError(
                            f"incomplete participant registration at start of {run_id}"
                        )
                    run.start()
                    if event["response"] != {"status": run.status.value}:
                        raise StorageError(f"start evidence mismatch for {run_id}")
                elif event_type == "advance":
                    max_events_value = payload.get("max_events")
                    max_events = (
                        None if max_events_value is None else int(max_events_value)
                    )
                    result = run.advance(int(payload["until_tick"]), max_events)
                    if event["response"] != self._advance_response(result):
                        raise StorageError(f"advance evidence mismatch for {run_id}")
                elif event_type == "pause":
                    run.pause()
                    if event["response"] != {"status": run.status.value}:
                        raise StorageError(f"pause evidence mismatch for {run_id}")
                elif event_type == "resume":
                    run.resume()
                    if event["response"] != {"status": run.status.value}:
                        raise StorageError(f"resume evidence mismatch for {run_id}")
                elif event_type == "checkpoint_created":
                    externalized = (
                        payload.get("compression") == EQUITY_HISTORY_CHECKPOINT_COMPRESSION
                    )
                    prefix = self._equity_prefixes.get(run_id)
                    if (
                        ("equity_history" in payload) != externalized
                        or (has_checkpoint_marker and externalized != (prefix is not None))
                    ):
                        raise StorageError("mixed equity checkpoint layouts")
                    if externalized:
                        try:
                            self._equity_prefixes[run_id] = verify_live_delta(
                                payload["equity_history"], run._equity_samples,
                                prefix or EquityPrefix(), tuple(sorted(run._participant_ids)),
                                config.equity_sample_interval_ticks, int(event["sequence"]) - 1,
                                bytes(event["previous_hash"]).hex(),
                            )
                        except CheckpointError as exc:
                            raise StorageError("external equity timeline evidence differs") from exc
                    has_checkpoint_marker = True
                    previous_hash = event["previous_hash"]
                    expected_previous = (
                        "" if previous_hash is None else bytes(previous_hash).hex()
                    )
                    if (
                        tick != run.current_tick
                        or payload.get("base_sequence") != int(event["sequence"]) - 1
                        or payload.get("base_hash") != expected_previous
                        or payload.get("tick") != tick
                        or payload.get("run_status") != run.status.value
                        or event["response"]
                        != {
                            "checkpoint_sequence": event["sequence"],
                            "state_hash": payload.get("state_hash"),
                        }
                    ):
                        raise StorageError(
                            f"checkpoint timeline evidence mismatch for {run_id}"
                        )
                elif event_type == "failure":
                    if event["response"] != {"status": RunStatus.FAILED.value}:
                        raise StorageError(f"failure evidence mismatch for {run_id}")
                    policy = payload.get("failure_policy")
                    if policy not in (None, "last-committed-prefix-v1"):
                        raise StorageError(f"unknown failure policy for {run_id}")
                    run.mark_failed(str(payload.get("reason", "recovered failed run")))
                elif event_type in {"submit_order", "cancel_order"}:
                    participant_id = event["participant_id"]
                    action_id = event["action_id"]
                    response = event["response"]
                    if (
                        not isinstance(participant_id, str)
                        or participant_id not in seen_participant_events
                        or not isinstance(action_id, str)
                        or not action_id
                        or not isinstance(response, dict)
                        or event["accepted"] not in (True, False)
                        or payload.get("action_type") != event_type
                    ):
                        raise StorageError(
                            f"incomplete action evidence at sequence {event['sequence']}"
                        )
                    fingerprint = self._request_fingerprint(payload)
                    if event["request_hash"] != fingerprint:
                        raise StorageError(f"request fingerprint mismatch for {action_id}")
                    principal = replay_principals[participant_id]
                    if self.TRADING_SCOPE not in principal.scopes:
                        raise StorageError(f"action scope mismatch for {action_id}")
                    recorded = self._receipt_from_record({**event, "run_id": run_id})
                    try:
                        actual = self._execute_action(run, principal, action_id, payload)
                    except Exception as exc:
                        raise StorageError(f"cannot replay action {action_id}") from exc
                    if actual != recorded:
                        raise StorageError(f"replayed action receipt mismatch for {action_id}")
                    # Compare all fields and ordered fills; retain no historical receipts.
                else:
                    raise StorageError(
                        f"unsupported timeline event type {event_type!r} in run {run_id}"
                    )

                if run.current_tick != tick:
                    raise StorageError(
                        f"simulation tick mismatch at sequence {event['sequence']} in {run_id}"
                    )

            if not has_run_created_event:
                raise StorageError(f"missing run creation evidence for {run_id}")
            if seen_participant_events != set(participant_records):
                raise StorageError(f"participant registration evidence is incomplete for {run_id}")

            stored_status = str(stored_run["status"])
            if run.status.value != stored_status:
                raise StorageError(
                    f"recovered status mismatch for {run_id}: "
                    f"{run.status.value} != {stored_status}"
                )
            if run.current_tick != int(stored_run["current_tick"]):
                raise StorageError(
                    f"recovered tick mismatch for {run_id}: "
                    f"{run.current_tick} != {stored_run['current_tick']}"
                )
            if self._store.timeline_head_sequence(run_id) != expected_head:
                raise StaleRunError(f"timeline changed during recovery for {run_id}")
            self._heads[run_id] = expected_head
            self._checkpoint_sequences[run_id] = (
                self._store.latest_checkpoint_marker_sequence(run_id)
            )
            self._runs[run_id] = run

    def _persist_transition(
        self,
        run: ExperimentRun,
        event_type: str,
        payload: Mapping[str, object],
        response: Mapping[str, object],
    ) -> None:
        if self._store is None:
            return
        try:
            self._heads[run.config.run_id] = self._store.record_event(
                run.config.run_id,
                run.current_tick,
                event_type,
                payload,
                response,
                run_status=run.status.value,
                expected_head=self._heads[run.config.run_id],
            )
        except Exception as exc:
            self._quarantine(run, exc)
            raise StorageError("failed to persist run transition") from exc

    def _persist_failure(self, run: ExperimentRun, error: Exception) -> None:
        if self._store is None:
            return
        # The failed command may have changed state or advanced time before
        # throwing. Only its last durable prefix is safe to publish/replay.
        run_id = run.config.run_id
        try:
            record = self._store.run_record(run_id)
            if record is None:
                raise StorageError(f"missing durable run {run_id}")
            committed_tick = cast(int, record["current_tick"])
            self._heads[run_id] = self._store.record_event(
                run_id,
                committed_tick,
                "failure",
                {
                    "reason": f"{type(error).__name__}: {error}",
                    "attempted_tick": run.current_tick,
                    "failure_policy": "last-committed-prefix-v1",
                },
                {"status": RunStatus.FAILED.value},
                run_status=RunStatus.FAILED.value,
                expected_head=self._heads[run_id],
            )
        except Exception as exc:
            self._quarantine(run, exc)
            raise StorageError("failed to persist run failure") from exc
        self._quarantined.add(run_id)

    def _quarantine(self, run: ExperimentRun, error: Exception) -> None:
        """Never expose speculative state after an uncertain persistence outcome."""
        self._quarantined.add(run.config.run_id)
        run.mark_failed(f"persistence outcome uncertain: {error}")

    @staticmethod
    def _config_payload(config: ExperimentConfig) -> dict[str, object]:
        payload: dict[str, object] = {
            "run_id": config.run_id,
            "seed": config.seed,
            "duration_ticks": config.duration_ticks,
            "fee_bps": config.fee_bps,
            **({"fee_policy": config.fee_policy} if config.fee_policy != LEGACY_FEE_POLICY else {}),
            **fee_execution_binding_record(config),
            "instruments": [asdict(instrument) for instrument in config.instruments],
        }
        if config.equity_sample_interval_ticks is not None:
            payload["equity_sample_interval_ticks"] = config.equity_sample_interval_ticks
            payload["equity_sampling_policy"] = EQUITY_SAMPLING_POLICY
        return payload

    @staticmethod
    def _matches_config_payload(config: ExperimentConfig, payload: object) -> bool:
        expected = RunManager._config_payload(config)
        if type(config) is FeeBoundExperimentConfig:
            try:
                return json.dumps(payload, sort_keys=True, allow_nan=False) == json.dumps(
                    expected, sort_keys=True, allow_nan=False
                )
            except (TypeError, ValueError):
                return False
        return payload == expected

    @staticmethod
    def _instrument_from_record(record: Mapping[str, Any]) -> InstrumentSpec:
        initial_price = record["initial_price_ticks"]
        return InstrumentSpec(
            instrument_id=str(record["instrument_id"]),
            name=str(record["name"]),
            lot_size=int(record["lot_size"]),
            min_price_ticks=int(record["min_price_ticks"]),
            max_price_ticks=int(record["max_price_ticks"]),
            initial_price_ticks=None if initial_price is None else int(initial_price),
        )

    @staticmethod
    def _receipt_from_record(record: Mapping[str, Any]) -> ActionReceipt:
        response = cast(dict[str, Any], record["response"])
        stored_trades = cast(list[dict[str, Any]], record["trades"])
        trades = tuple(
            Trade(
                trade_id=str(item["trade_id"]),
                instrument_id=str(item["instrument_id"]),
                buyer_id=str(item["buyer_id"]),
                seller_id=str(item["seller_id"]),
                price_ticks=int(item["price_ticks"]),
                quantity=int(item["quantity"]),
                buy_order_id=str(item["buy_order_id"]),
                sell_order_id=str(item["sell_order_id"]),
                executed_at=int(item["executed_at"]),
            )
            for item in stored_trades
        )
        return ActionReceipt(
            action_id=str(record.get("action_id", response.get("action_id"))),
            run_id=str(record.get("run_id", response.get("run_id"))),
            participant_id=str(
                record.get("participant_id", response.get("participant_id"))
            ),
            action_type=str(record.get("event_type", response.get("action_type"))),
            accepted=bool(record.get("accepted", response.get("accepted"))),
            accepted_tick=int(record.get("tick", response.get("accepted_tick"))),
            market_revision=int(response["market_revision"]),
            trades=trades,
            cancelled_order_id=(
                None
                if response.get("cancelled_order_id") is None
                else str(response["cancelled_order_id"])
            ),
            remaining_quantity=(
                None
                if response.get("remaining_quantity") is None
                else int(response["remaining_quantity"])
            ),
            released_cash_minor=(
                None
                if response.get("released_cash_minor") is None
                else int(response["released_cash_minor"])
            ),
            error_code=(
                None if response.get("error_code") is None else str(response["error_code"])
            ),
            error_message=(
                None
                if response.get("error_message") is None
                else str(response["error_message"])
            ),
        )

    def _rejected(
        self,
        action_id: str,
        principal: ParticipantPrincipal,
        action_type: str,
        tick: int,
        revision: int,
        error_code: str,
        error_message: str,
    ) -> ActionReceipt:
        return ActionReceipt(
            action_id=action_id,
            run_id=principal.run_id,
            participant_id=principal.participant_id,
            action_type=action_type,
            accepted=False,
            accepted_tick=tick,
            market_revision=revision,
            error_code=error_code,
            error_message=error_message,
        )

    def _check_fresh(self, run: ExperimentRun) -> None:
        """Detect a stale in-memory view before exposing an observation."""
        if self._store is None:
            return
        run_id = run.config.run_id
        if self._store.timeline_head_sequence(run_id) != self._heads[run_id]:
            error = StaleRunError(f"stale timeline head for {run_id}; recover before use")
            self._quarantine(run, error)
            raise error

    def _run_for(self, run_id: str) -> ExperimentRun:
        if run_id in self._quarantined:
            raise StorageError("run quarantined; restart from durable evidence")
        try:
            return self._runs[run_id]
        except KeyError as exc:
            raise RunNotFoundError(f"run not found: {run_id}") from exc

    @staticmethod
    def _require_scope(principal: ParticipantPrincipal, scope: str) -> None:
        if scope not in principal.scopes:
            raise AuthorizationError(f"required scope is missing: {scope}")
