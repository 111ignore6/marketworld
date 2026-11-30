"""Participant credentials, observations, action receipts, and idempotency."""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from hashlib import sha256
from secrets import token_urlsafe
from threading import RLock

from marketworld.market.accounting import LedgerError
from marketworld.market.exchange import Cancellation
from marketworld.market.market import MarketSnapshot
from marketworld.market.models import Order, Side, Trade
from marketworld.runs.experiment import (
    AdvanceResult,
    ExperimentConfig,
    ExperimentRun,
    RunStatus,
)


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
    """In-memory run and participant gateway.

    Credentials are stored only as SHA-256 digests. Idempotency receipts are
    currently process-local; the service boundary is designed to move these
    records into the transactional SQLite store in the persistence milestone.
    """

    OBSERVATION_SCOPE = "observation:read"
    TRADING_SCOPE = "market:trade"

    def __init__(self) -> None:
        self._runs: dict[str, ExperimentRun] = {}
        self._principals_by_digest: dict[bytes, ParticipantPrincipal] = {}
        self._receipts: dict[tuple[str, str, str], tuple[str, ActionReceipt]] = {}
        self._lock = RLock()

    def create_run(self, config: ExperimentConfig) -> ExperimentRun:
        with self._lock:
            if config.run_id in self._runs:
                raise ValueError(f"run already exists: {config.run_id}")
            run = ExperimentRun(config)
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
        with self._lock:
            run = self._run_for(run_id)
            allowed = {self.OBSERVATION_SCOPE, self.TRADING_SCOPE}
            if not scopes or not set(scopes).issubset(allowed):
                raise ValueError("participant scopes are invalid")
            run.register_participant(participant_id, cash_minor, positions)
            token = token_urlsafe(32)
            digest = sha256(token.encode("utf-8")).digest()
            self._principals_by_digest[digest] = ParticipantPrincipal(
                run_id, participant_id, frozenset(scopes)
            )
            return token

    def start_run(self, run_id: str) -> None:
        with self._lock:
            self._run_for(run_id).start()

    def advance_run(
        self, run_id: str, until_tick: int, max_events: int | None = None
    ) -> AdvanceResult:
        with self._lock:
            return self._run_for(run_id).advance(until_tick, max_events)

    def get_run(self, run_id: str) -> ExperimentRun:
        with self._lock:
            return self._run_for(run_id)

    def authenticate(self, run_id: str, token: str) -> ParticipantPrincipal:
        if not token:
            raise AuthenticationError("missing bearer token")
        digest = sha256(token.encode("utf-8")).digest()
        with self._lock:
            principal = self._principals_by_digest.get(digest)
            if principal is None or principal.run_id != run_id:
                raise AuthenticationError("invalid bearer token")
            return principal

    def observation(self, principal: ParticipantPrincipal) -> ParticipantObservation:
        with self._lock:
            self._require_scope(principal, self.OBSERVATION_SCOPE)
            run = self._run_for(principal.run_id)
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

        def execute(run: ExperimentRun) -> ActionReceipt:
            tick = run.current_tick
            if run.status is not RunStatus.RUNNING:
                return self._rejected(
                    action_id, principal, "submit_order", tick, run.market_revision,
                    "run_not_running", "the experiment is not accepting actions"
                )
            if expected_revision is not None and expected_revision != run.market_revision:
                return self._rejected(
                    action_id, principal, "submit_order", tick, run.market_revision,
                    "stale_observation", "market revision no longer matches the observation"
                )
            try:
                order = Order(
                    order_id, principal.participant_id, instrument_id, side,
                    price_ticks, quantity, tick
                )
                trades = run.submit_order(order)
                return ActionReceipt(
                    action_id, principal.run_id, principal.participant_id,
                    "submit_order", True, tick, run.market_revision, tuple(trades)
                )
            except (ValueError, LedgerError, KeyError) as exc:
                return self._rejected(
                    action_id, principal, "submit_order", tick, run.market_revision,
                    type(exc).__name__.lower(), str(exc)
                )

        return self._idempotent(principal, action_id, payload, execute)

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

        def execute(run: ExperimentRun) -> ActionReceipt:
            tick = run.current_tick
            if run.status is not RunStatus.RUNNING:
                return self._rejected(
                    action_id, principal, "cancel_order", tick, run.market_revision,
                    "run_not_running", "the experiment is not accepting actions"
                )
            if expected_revision is not None and expected_revision != run.market_revision:
                return self._rejected(
                    action_id, principal, "cancel_order", tick, run.market_revision,
                    "stale_observation", "market revision no longer matches the observation"
                )
            try:
                cancellation: Cancellation = run.cancel_order(order_id)
                return ActionReceipt(
                    action_id=action_id,
                    run_id=principal.run_id,
                    participant_id=principal.participant_id,
                    action_type="cancel_order",
                    accepted=True,
                    accepted_tick=tick,
                    market_revision=run.market_revision,
                    cancelled_order_id=cancellation.order.order_id,
                    remaining_quantity=cancellation.remaining_quantity,
                    released_cash_minor=cancellation.released_cash_minor,
                )
            except (ValueError, LedgerError, KeyError) as exc:
                return self._rejected(
                    action_id, principal, "cancel_order", tick, run.market_revision,
                    type(exc).__name__.lower(), str(exc)
                )

        return self._idempotent(principal, action_id, payload, execute)

    def receipt(
        self, principal: ParticipantPrincipal, action_id: str
    ) -> ActionReceipt:
        with self._lock:
            self._require_scope(principal, self.OBSERVATION_SCOPE)
            key = (principal.run_id, principal.participant_id, action_id)
            stored = self._receipts.get(key)
            if stored is None:
                raise ReceiptNotFoundError(f"receipt not found: {action_id}")
            return stored[1]

    def _idempotent(
        self,
        principal: ParticipantPrincipal,
        action_id: str,
        payload: Mapping[str, object],
        execute: Callable[[ExperimentRun], ActionReceipt],
    ) -> ActionReceipt:
        if not action_id or action_id.strip() != action_id:
            raise ValueError("Idempotency-Key must be non-empty and have no surrounding whitespace")
        fingerprint = sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        key = (principal.run_id, principal.participant_id, action_id)
        with self._lock:
            existing = self._receipts.get(key)
            if existing is not None:
                if existing[0] != fingerprint:
                    raise IdempotencyConflictError(
                        "Idempotency-Key was already used with a different request"
                    )
                return existing[1]
            run = self._run_for(principal.run_id)
            receipt = execute(run)
            self._receipts[key] = (fingerprint, receipt)
            return receipt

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

    def _run_for(self, run_id: str) -> ExperimentRun:
        try:
            return self._runs[run_id]
        except KeyError as exc:
            raise RunNotFoundError(f"run not found: {run_id}") from exc

    @staticmethod
    def _require_scope(principal: ParticipantPrincipal, scope: str) -> None:
        if scope not in principal.scopes:
            raise AuthorizationError(f"required scope is missing: {scope}")
