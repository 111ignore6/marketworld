"""Explicit bounded operator group commit for the experimental hybrid writer.

Commands execute sequentially under one SQLite transaction. No receipt escapes
until commit succeeds; a failed group invalidates its in-memory manager.
This is not transparent coalescing of independent HTTP requests.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock

from marketworld.market.models import Side
from marketworld.participants.service import ActionReceipt, RunManager
from marketworld.runs.checkpoint import DEFAULT_CHECKPOINT_LAYOUT
from marketworld.storage import action_locator
from marketworld.storage.hybrid_writer import (
    _HybridWriteStore,
    _operator_store,
    _seal_in_transaction,
    _validate_seal_request,
    _verify_hot_preflight,
)
from marketworld.storage.prepared_seal import PreparedSeal, prepare_seal
from marketworld.storage.sqlite import StorageError

MAX_GROUP_ACTIONS = 256
MAX_IDENTIFIER_BYTES = 4096


@dataclass(frozen=True, slots=True)
class Submit:
    token: str = field(repr=False)
    action_id: str
    order_id: str
    instrument_id: str
    side: Side
    price_ticks: int
    quantity: int
    expected_revision: int | None = None


@dataclass(frozen=True, slots=True)
class Cancel:
    token: str = field(repr=False)
    action_id: str
    order_id: str
    expected_revision: int | None = None


Command = Submit | Cancel


class GroupWriter:
    """Restricted operator handle; no mutable market or speculative receipt API."""

    def __init__(self, store: _HybridWriteStore, manager: RunManager, run_id: str) -> None:
        self._store = store
        self._manager = manager
        self._run_id = run_id
        self._usable = True
        self._batch_absence = False
        self._data_version = self._store._connection.execute(
            "PRAGMA data_version"
        ).fetchone()[0]
        self._lock = RLock()

    def _require_usable(self) -> None:
        if not self._usable:
            raise StorageError("group writer invalidated; close and recover before continuing")

    def _require_owned_snapshot(self) -> None:
        db = self._store._connection
        if not db.in_transaction:
            raise StorageError("writer ownership check requires a transaction")
        if db.execute("PRAGMA data_version").fetchone()[0] != self._data_version:
            raise StorageError("external database commit detected; close and recover")
        self._manager.get_run(self._run_id)

    def commit(self, commands: Sequence[Command]) -> tuple[ActionReceipt, ...]:
        """Accept at most 256 commands; rejected orders are ordinary durable receipts.

        Authentication, identity conflicts and unexpected exceptions abort the
        entire group. A failed or uncertain commit invalidates this handle.
        """
        if not 1 <= len(commands) <= MAX_GROUP_ACTIONS:
            raise ValueError("invalid action group size")
        batch = tuple(commands)
        if not 1 <= len(batch) <= MAX_GROUP_ACTIONS:
            raise ValueError("invalid action group size")
        for command in batch:
            if type(command) not in (Submit, Cancel):
                raise TypeError("unsupported group command")
            strings: tuple[str, ...] = (command.token, command.action_id, command.order_id)
            if isinstance(command, Submit):
                strings += (command.instrument_id,)
                if not isinstance(command.side, Side):
                    raise ValueError("invalid group order side")
                if any(
                    type(value) is not int or not -(2**63) <= value < 2**63
                    for value in (command.price_ticks, command.quantity)
                ):
                    raise ValueError("group order integers exceed storage bounds")
            if any(
                not isinstance(value, str) or not 1 <= len(value.encode("utf-8"))
                <= MAX_IDENTIFIER_BYTES for value in strings
            ):
                raise ValueError("invalid group identifier")
            revision = command.expected_revision
            if revision is not None and (
                type(revision) is not int or not 0 <= revision < 2**63
            ):
                raise ValueError("invalid expected revision")
        with self._lock:
            self._require_usable()
            receipts: list[ActionReceipt] = []
            try:
                with self._store.action_group():
                    self._require_owned_snapshot()
                    principals = None
                    if self._batch_absence and len(batch) > 1:
                        principals = tuple(
                            self._manager.authenticate(self._run_id, command.token)
                            for command in batch
                        )
                        self._store.prefetch_absent_actions(self._run_id, tuple(dict.fromkeys(
                            (principal.participant_id, command.action_id)
                            for command, principal in zip(batch, principals, strict=True)
                        )))
                    for index, command in enumerate(batch):
                        principal = (
                            principals[index] if principals is not None else
                            self._manager.authenticate(self._run_id, command.token)
                        )
                        if isinstance(command, Submit):
                            receipt = self._manager.submit_order(
                                principal, command.action_id, command.order_id,
                                command.instrument_id, command.side, command.price_ticks,
                                command.quantity, command.expected_revision,
                            )
                        else:
                            receipt = self._manager.cancel_order(
                                principal, command.action_id, command.order_id,
                                command.expected_revision,
                            )
                        receipts.append(receipt)
                return tuple(receipts)
            except BaseException:
                self._usable = False
                raise

    def checkpoint(self) -> int:
        with self._lock:
            self._require_usable()
            try:
                with self._store.action_group():
                    self._require_owned_snapshot()
                    sequence = self._manager.checkpoint_run(self._run_id)
                return sequence
            except BaseException:
                self._usable = False
                raise

    def seal(
        self, *, through_sequence: int, block_rows: int = 1024, codec: str = "deflate",
        anchor_token: bytes | None = None, key: bytes | None = None,
        hot_preflight: bool = False, omit_chain_hashes: bool = False,
        compact_hex_identifiers: bool = False,
        reference_trade_order_ids: bool = False,
    ) -> dict[str, int | bool | bytes]:
        """Seal while retaining the already recovered private manager.

        Default: full pre/post verification. Optional hot preflight checks
        only original mutable rows before the same complete post-seal audit.
        The caller
        must exclude all other writers and file replacement for the session.
        Returned anchor is committed but not yet published externally.
        """
        if (type(hot_preflight) is not bool or type(omit_chain_hashes) is not bool
                or type(compact_hex_identifiers) is not bool
                or type(reference_trade_order_ids) is not bool):
            raise ValueError("seal options must be boolean")
        old = _validate_seal_request(through_sequence, block_rows, anchor_token, key)
        with self._lock:
            self._require_usable()
            try:
                with self._store.transaction() as db:
                    self._require_owned_snapshot()
                    reader = self._store._reader(self._run_id)
                    if action_locator.locator_uses_run_id_elided_ranges(reader.version):
                        omit_chain_hashes = True
                        compact_hex_identifiers = True
                    if compact_hex_identifiers and not omit_chain_hashes:
                        raise ValueError("compact identifiers require hashless ranges")
                    if reference_trade_order_ids and not compact_hex_identifiers:
                        raise ValueError("trade order references require compact identifiers")
                    checked = None
                    if hot_preflight:
                        checked = _verify_hot_preflight(self._store, db, self._run_id)
                    elif not self._store.verify_hash_chain(self._run_id):
                        raise StorageError("invalid original hybrid evidence")
                    report = _seal_in_transaction(
                        self._store, db, self._run_id, through_sequence=through_sequence,
                        block_rows=block_rows, codec=codec, old=old, key=key,
                        omit_chain_hashes=omit_chain_hashes,
                        compact_hex_identifiers=compact_hex_identifiers,
                        reference_trade_order_ids=reference_trade_order_ids,
                    )
                    self._manager.get_run(self._run_id)
                    if checked is not None:
                        report["hot_preflight_rows"] = checked
                return report
            except BaseException:
                self._usable = False
                raise

    def prepare_seal(
        self, *, through_sequence: int, block_rows: int = 256, codec: str = "deflate",
        omit_chain_hashes: bool = False, compact_hex_identifiers: bool = False,
        reference_trade_order_ids: bool = False,
    ) -> PreparedSeal:
        """Read-only candidate preparation without holding the writer lock."""
        with self._lock:
            self._require_usable()
            path = Path(self._store.path)
        return prepare_seal(
            path, self._run_id, through_sequence=through_sequence,
            block_rows=block_rows, codec=codec, omit_chain_hashes=omit_chain_hashes,
            compact_hex_identifiers=compact_hex_identifiers,
            reference_trade_order_ids=reference_trade_order_ids,
        )

    def publish_prepared(self, plan: PreparedSeal) -> dict[str, int | bool | bytes]:
        """Publish only exact current evidence; retain complete pre-commit audit."""
        with self._lock:
            self._require_usable()
            try:
                with self._store.transaction() as db:
                    self._require_owned_snapshot()
                    checked = _verify_hot_preflight(self._store, db, self._run_id)
                    report = _seal_in_transaction(
                        self._store, db, self._run_id, through_sequence=plan.through,
                        block_rows=plan.block_rows, codec=plan.codec, old=None, key=None,
                        omit_chain_hashes=plan.omit_chain_hashes,
                        compact_hex_identifiers=plan.compact_hex_identifiers,
                        reference_trade_order_ids=plan.reference_trade_order_ids,
                        prepared=plan,
                    )
                    self._manager.get_run(self._run_id)
                    report["hot_preflight_rows"] = checked
                return report
            except BaseException:
                self._usable = False
                raise

    def close(self) -> None:
        with self._lock:
            self._usable = False


@contextmanager
def open_group_writer(
    path: Path, run_id: str, *, required_version: int | None = None,
    checkpoint_layout: str = DEFAULT_CHECKPOINT_LAYOUT,
) -> Iterator[GroupWriter]:
    """Exclusive cooperative operator session, with original FULL/DELETE durability."""
    with _operator_store(path) as store:
        with store.snapshot():
            if required_version is not None and store._connection.execute(
                "PRAGMA user_version"
            ).fetchone()[0] != required_version:
                raise StorageError("group writer schema version differs")
            manager = RunManager(store, checkpoint_layout=checkpoint_layout)
            manager.get_run(run_id)
            writer = GroupWriter(store, manager, run_id)
        try:
            yield writer
        finally:
            writer.close()
