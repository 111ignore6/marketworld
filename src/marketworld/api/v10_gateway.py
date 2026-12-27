"""Single-run V10 participant gateway with fenced, durable request boundaries."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future
from contextlib import contextmanager
from contextvars import Context
from dataclasses import asdict, dataclass, field
from pathlib import Path
from threading import RLock
from time import perf_counter_ns
from typing import TypeVar

from marketworld.api.admission import ActionAdmission
from marketworld.market.models import Side
from marketworld.participants.service import (
    ActionReceipt,
    AuthenticationError,
    AuthorizationError,
    FillFeedUnavailableError,
    FillPage,
    IdempotencyConflictError,
    OpenOrderNotFoundError,
    OwnOrderObservation,
    ParticipantObservation,
    ParticipantPrincipal,
    ReceiptNotFoundError,
    RunManager,
    RunNotFoundError,
)
from marketworld.runs.checkpoint import (
    DEFAULT_CHECKPOINT_LAYOUT,
    RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
)
from marketworld.runs.experiment import AdvanceResult, RunStatus
from marketworld.storage.action_locator import (
    FINGERPRINT_VERSION,
    K_WAY_SINGLE_RUN_VERSION,
    SINGLE_RUN_FINGERPRINT_VERSION,
    SINGLE_RUN_ROW_LOCATOR_VERSION,
)
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.hybrid_writer import (
    _HybridWriteStore,
    _operator_store,
    _seal_in_transaction,
)
from marketworld.storage.sealed_range import SealError
from marketworld.storage.sqlite import StorageError

_T = TypeVar("_T")


class ControlConflict(RuntimeError):
    """Operator request conflicts with the committed run status or clock."""


@dataclass(frozen=True, slots=True)
class ActionIdentity:
    """Untrusted credential envelope, resolved inside the action transaction."""

    run_id: str
    token: str = field(repr=False)


class V10Gateway:
    """One exclusive cooperative session; no public mutable manager escape."""

    def __init__(
        self, store: _HybridWriteStore, manager: RunManager, run_id: str,
        *, group_size: int = 32, wait_seconds: float = 0.0,
        admission_context: Context | None = None,
    ) -> None:
        self._store = store
        self._manager = manager
        self._run_id = run_id
        self._lock = RLock()
        self._usable = True
        self._data_version = store._connection.execute("PRAGMA data_version").fetchone()[0]
        self._phase_ns = dict.fromkeys(
            ("lock", "begin_and_fence", "actions", "commit", "auth"), 0,
        )
        self._admission = ActionAdmission[ActionReceipt](
            self._commit_actions, group_size=group_size, wait_seconds=wait_seconds,
            worker_context=admission_context,
        )

    def _check(self) -> None:
        db = self._store._connection
        if not self._usable:
            raise StorageError("V10 gateway requires restart")
        if not db.in_transaction:
            raise StorageError("V10 gateway requires a pinned transaction")
        self._manager.get_run(self._run_id)
        if db.execute("PRAGMA data_version").fetchone()[0] != self._data_version:
            raise StorageError("external database commit detected")

    def _read(self, operation: Callable[[], _T]) -> _T:
        with self._lock:
            try:
                with self._store.snapshot():
                    self._check()
                    return operation()
            except SealError as exc:
                self._usable = False
                raise StorageError("V10 evidence unavailable") from exc
            except (
                AuthenticationError, AuthorizationError, ReceiptNotFoundError,
                OpenOrderNotFoundError, RunNotFoundError, FillFeedUnavailableError, ControlConflict,
                ValueError,
            ):
                raise
            except Exception as exc:
                self._usable = False
                raise StorageError("V10 read requires operator recovery") from exc

    def _write(self, operation: Callable[[], _T]) -> _T:
        with self._lock:
            try:
                with self._store.action_group():
                    self._check()
                    return operation()
            except (
                AuthorizationError, IdempotencyConflictError, RunNotFoundError, ControlConflict,
            ):
                # These are checked before command execution by RunManager.
                raise
            except Exception as exc:
                self._usable = False
                raise StorageError("V10 write requires operator recovery") from exc

    def _commit_actions(
        self, operations: Sequence[Callable[[], ActionReceipt]],
    ) -> Sequence[ActionReceipt | Exception]:
        started = perf_counter_ns()
        with self._lock:
            locked = perf_counter_ns()
            outcomes: list[ActionReceipt | Exception] = []
            try:
                with self._store.action_group():
                    self._check()
                    fenced = perf_counter_ns()
                    for operation in operations:
                        try:
                            outcomes.append(operation())
                        except (
                            AuthenticationError, AuthorizationError, IdempotencyConflictError,
                        ) as exc:
                            # RunManager raises these before market mutation.
                            outcomes.append(exc)
                    executed = perf_counter_ns()
                committed = perf_counter_ns()
                self._phase_ns["lock"] += locked - started
                self._phase_ns["begin_and_fence"] += fenced - locked
                self._phase_ns["actions"] += executed - fenced
                self._phase_ns["commit"] += committed - executed
                return outcomes
            except BaseException as exc:
                self._usable = False
                raise StorageError("V10 action group requires recovery") from exc

    def close(self) -> None:
        self._admission.close()
        with self._lock:
            self._usable = False

    def ready(self) -> None:
        self._read(lambda: None)

    def authenticate(self, run_id: str, token: str) -> ParticipantPrincipal:
        if not 1 <= len(token) <= 4096:
            raise AuthenticationError("invalid bearer token")
        return self._read(lambda: self._manager.authenticate(run_id, token))

    def _action_principal(
        self, identity: ParticipantPrincipal | ActionIdentity,
    ) -> ParticipantPrincipal:
        if isinstance(identity, ActionIdentity):
            if not 1 <= len(identity.token) <= 4096:
                raise AuthenticationError("invalid bearer token")
            started = perf_counter_ns()
            try:
                return self._manager.authenticate(identity.run_id, identity.token)
            finally:
                self._phase_ns["auth"] += perf_counter_ns() - started
        return identity

    def observation(self, principal: ParticipantPrincipal) -> ParticipantObservation:
        return self._read(lambda: self._manager.observation(principal))

    def fills(
        self, principal: ParticipantPrincipal, sequence: int, trade_index: int, limit: int,
    ) -> FillPage:
        return self._read(lambda: self._manager.fills(principal, sequence, trade_index, limit))

    def own_order(self, principal: ParticipantPrincipal, order_id: str) -> OwnOrderObservation:
        return self._read(lambda: self._manager.own_order(principal, order_id))

    def receipt(self, principal: ParticipantPrincipal, action_id: str) -> ActionReceipt:
        return self._read(lambda: self._manager.receipt(principal, action_id))

    @staticmethod
    def _validate_action(
        identifiers: tuple[str, ...], expected_revision: int | None,
    ) -> None:
        if any(not 1 <= len(value.encode("utf-8")) <= 4096 for value in identifiers):
            raise ValueError("action identifier exceeds bounds")
        if expected_revision is not None and not 0 <= expected_revision < 2**63:
            raise ValueError("expected revision exceeds bounds")

    def enqueue_submit_order(
        self, principal: ParticipantPrincipal | ActionIdentity, action_id: str, order_id: str,
        instrument_id: str, side: Side, price_ticks: int, quantity: int,
        expected_revision: int | None = None,
    ) -> Future[ActionReceipt]:
        self._validate_action((action_id, order_id, instrument_id), expected_revision)
        if not 1 <= price_ticks < 2**63 or not 1 <= quantity < 2**63:
            raise ValueError("order integer exceeds bounds")
        return self._admission.enqueue(lambda: self._manager.submit_order(
            self._action_principal(principal), action_id, order_id, instrument_id,
            side, price_ticks, quantity,
            expected_revision,
        ))

    def enqueue_cancel_order(
        self, principal: ParticipantPrincipal | ActionIdentity, action_id: str, order_id: str,
        expected_revision: int | None = None,
    ) -> Future[ActionReceipt]:
        self._validate_action((action_id, order_id), expected_revision)
        return self._admission.enqueue(lambda: self._manager.cancel_order(
            self._action_principal(principal), action_id, order_id, expected_revision,
        ))

    def status(self) -> dict[str, object]:
        def read() -> dict[str, object]:
            run = self._manager.get_run(self._run_id)
            return {
                "run_id": self._run_id,
                "status": run.status.value,
                "current_tick": run.current_tick,
                "duration_ticks": run.config.duration_ticks,
                "market_revision": run.market_revision,
                "checkpoint": self._manager.checkpoint_status(self._run_id),
                "admission": self._admission.stats(),
                "writer_phase_ns": dict(self._phase_ns),
            }
        return self._read(read)

    def advance(self, until_tick: int, max_events: int) -> AdvanceResult:
        def write() -> AdvanceResult:
            run = self._manager.get_run(self._run_id)
            if run.status is not RunStatus.RUNNING:
                raise ControlConflict("experiment is not running")
            if not run.current_tick <= until_tick <= run.config.duration_ticks:
                raise ControlConflict("target tick outside the committed run range")
            return self._manager.advance_run(self._run_id, until_tick, max_events)
        return self._write(write)

    def pause(self) -> None:
        def write() -> None:
            if self._manager.get_run(self._run_id).status is not RunStatus.RUNNING:
                raise ControlConflict("experiment is not running")
            self._manager.pause_run(self._run_id)
        self._write(write)

    def resume(self) -> None:
        def write() -> None:
            if self._manager.get_run(self._run_id).status is not RunStatus.PAUSED:
                raise ControlConflict("experiment is not paused")
            self._manager.resume_run(self._run_id)
        self._write(write)

    def evaluate(self, participant_id: str) -> dict[str, object]:
        def read() -> dict[str, object]:
            run = self._manager.get_run(self._run_id)
            if run.status is not RunStatus.COMPLETED:
                raise ControlConflict("experiment must be completed before evaluation")
            return {
                "run_id": self._run_id,
                "participant_id": participant_id,
                "metrics": asdict(run.evaluate_participant(participant_id)),
            }
        return self._read(read)

    def checkpoint(self) -> int:
        return self._write(lambda: self._manager.checkpoint_run(self._run_id))


    def seal(
        self, *, omit_chain_hashes: bool = False,
        compact_hex_identifiers: bool = False,
    ) -> dict[str, object]:
        """Seal the committed head without restarting the service or copying a database."""
        if (type(omit_chain_hashes) is not bool
                or type(compact_hex_identifiers) is not bool
                or (compact_hex_identifiers and not omit_chain_hashes)):
            raise ValueError("invalid seal encoding options")
        def write() -> dict[str, object]:
            db = self._store._connection
            reader = EvidenceReader(db, self._run_id)
            if not self._store.verify_hash_chain(self._run_id):
                raise StorageError("invalid original V10 evidence")
            if reader.head == reader.prefix:
                return {
                    "sealed_through": reader.prefix, "head_sequence": reader.head,
                    "new_blocks": 0, "verified": True,
                }
            report = _seal_in_transaction(
                self._store, db, self._run_id, through_sequence=reader.head,
                block_rows=1024,
                codec="zstd-19" if reader.version == K_WAY_SINGLE_RUN_VERSION else "deflate",
                old=None, key=None,
                omit_chain_hashes=omit_chain_hashes or reader.version == K_WAY_SINGLE_RUN_VERSION,
                compact_hex_identifiers=(
                    compact_hex_identifiers or reader.version == K_WAY_SINGLE_RUN_VERSION
                ),
                reference_trade_order_ids=reader.version == K_WAY_SINGLE_RUN_VERSION,
            )
            self._manager.get_run(self._run_id)
            return dict(report)

        return self._write(write)


@contextmanager
def open_v10_gateway(
    path: Path, *, group_size: int = 32, wait_seconds: float = 0.0,
    experimental_wal: bool = False, admission_context: Context | None = None,
) -> Iterator[V10Gateway]:
    """Acquire the operator lock and fully recover before accepting requests."""
    with _operator_store(path) as store:
        if experimental_wal:
            # Only the benchmark uses this private-copy experiment.
            db = store._connection
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise StorageError("WAL experiment unavailable")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA wal_autocheckpoint=1000")
        with store.snapshot():
            db = store._connection
            version = int(db.execute("PRAGMA user_version").fetchone()[0])
            if version not in (
                FINGERPRINT_VERSION, SINGLE_RUN_FINGERPRINT_VERSION,
                SINGLE_RUN_ROW_LOCATOR_VERSION, K_WAY_SINGLE_RUN_VERSION,
            ):
                raise StorageError("V10 service requires a supported single-run schema")
            rows = db.execute("SELECT run_id FROM runs LIMIT 2").fetchall()
            if len(rows) != 1:
                raise StorageError("V10 service requires exactly one run")
            run_id = str(rows[0][0])
            manager = RunManager(
                store, checkpoint_interval_events=None,
                checkpoint_layout=(
                    RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
                    if version == K_WAY_SINGLE_RUN_VERSION else DEFAULT_CHECKPOINT_LAYOUT
                ),
            )
            manager.get_run(run_id)
            gateway = V10Gateway(
                store, manager, run_id, group_size=group_size, wait_seconds=wait_seconds,
                admission_context=admission_context,
            )
        try:
            yield gateway
        finally:
            gateway.close()
            if experimental_wal:
                db = store._connection
                if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] != 0:
                    raise StorageError("WAL experiment checkpoint busy")
                if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                    raise StorageError("WAL experiment could not restore DELETE mode")
