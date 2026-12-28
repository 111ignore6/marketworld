"""Independent replay of each actual five-second market quote boundary."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any, cast

from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.runs.checkpoint import config_fingerprint
from marketworld.runs.experiment import (
    ExperimentConfig, ExperimentRun, FeeBoundExperimentConfig, FeeExecutionBinding, RunStatus,
)
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.continuous_history import HISTORY_TICKS, _validate_history_manifest
from marketworld.scenarios.fee_replay_context import (
    replayed_fee_state_sha256, require_legacy_replay_config,
)
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.v10_init import InitManifest

MAX_TAPE_ROW = 256 * 1024


@dataclass(frozen=True, slots=True)
class BoundTapeAudit:
    fee_execution_binding: FeeExecutionBinding
    bound_config_fingerprint: str
    terminal_state_fingerprint: str
    terminal_replayed_fee_state_sha256: str
    market_windows: int
    quote_tape_sha256: str


def audit_market_tape(
    store: SQLiteStore,
    manifest: InitManifest,
    entrant_id: str,
    *,
    offset: int,
    path: Path,
    expected_digest: str,
    market_windows: int,
    decision_stride: int = 4,
) -> None:
    """Legacy quote-tape audit, unchanged result type and cadence arguments."""
    if type(manifest) is not InitManifest:
        raise ValueError("legacy tape requires legacy manifest")
    if market_windows < 1 or manifest.duration_ticks != offset + market_windows + 1:
        raise ValueError("invalid market tape manifest")
    config = require_legacy_replay_config(store, manifest)
    _audit_market_tape_worker(
        store, manifest, config, entrant_id, offset=offset, path=path,
        expected_digest=expected_digest, market_windows=market_windows,
        decision_stride=decision_stride,
    )


def audit_fee_bound_market_tape(
    store: SQLiteStore, context: PreparedFeeExecution, entrant_id: str, *,
    path: Path, expected_digest: str,
) -> BoundTapeAudit:
    """Bound continuous-history 24-grid quote tape; unchanged public contract."""
    return _audit_bound_market_tape_with_callbacks(
        store, context, entrant_id, path=path, expected_digest=expected_digest,
    )


def _audit_bound_market_tape_with_callbacks(
    store: SQLiteStore, context: PreparedFeeExecution, entrant_id: str, *,
    path: Path, expected_digest: str,
    capture_extra: Callable[[ExperimentRun, int, int, bytes], None] | None = None,
    before_advance_extra: Callable[[ExperimentRun, int], None] | None = None,
    before_action_extra: Callable[[ExperimentRun, dict[str, Any]], None] | None = None,
) -> BoundTapeAudit:
    """Private trusted composition hook; callers must not accept entrant callbacks."""
    if type(context) is not PreparedFeeExecution:
        raise ValueError("bound tape requires verified immutable execution context")
    manifest = context.genesis()
    _validate_history_manifest(manifest, entrant_id)
    market_windows = manifest.duration_ticks - HISTORY_TICKS - 1
    if market_windows < 1 or market_windows % 4 != 0:
        raise ValueError("bound tape requires complete stride-four windows after continuous history")
    if (
        type(expected_digest) is not str or len(expected_digest) != 64
        or any(char not in "0123456789abcdef" for char in expected_digest)
    ):
        raise ValueError("bound tape needs exact committed quote digest")
    context.verify_store_opening(store)
    if not store.verify_hash_chain(context.config.run_id):
        raise ValueError("bound tape chain failed verification")
    terminal, fees = _audit_market_tape_worker(
        store, manifest, context.config, entrant_id, offset=HISTORY_TICKS, path=path,
        expected_digest=expected_digest, market_windows=market_windows, decision_stride=4,
        capture_extra=capture_extra, before_advance_extra=before_advance_extra,
        before_action_extra=before_action_extra,
    )
    if terminal is None or fees is None:
        raise ValueError("bound tape incomplete fee/state replay")
    return BoundTapeAudit(
        context.config.fee_execution_binding, config_fingerprint(context.config),
        terminal, fees, market_windows, expected_digest,
    )


def _audit_market_tape_worker(
    store: SQLiteStore, manifest: InitManifest, config: ExperimentConfig, entrant_id: str, *,
    offset: int, path: Path, expected_digest: str, market_windows: int, decision_stride: int,
    capture_extra: Callable[[ExperimentRun, int, int, bytes], None] | None = None,
    before_advance_extra: Callable[[ExperimentRun, int], None] | None = None,
    before_action_extra: Callable[[ExperimentRun, dict[str, Any]], None] | None = None,
) -> tuple[str | None, str | None]:
    """Shared legacy algorithm; only validated wrappers supply the replay config."""
    if market_windows < 1 or manifest.duration_ticks != offset + market_windows + 1:
        raise ValueError("invalid market tape manifest")
    participants = {p.participant_id: p for p in manifest.participants}
    run = ExperimentRun(config)
    executor = RunManager()
    registered: set[str] = set()
    count = 0
    captured = False
    last_sequence = 0
    last_event_hash = b""
    digest = sha256()
    with path.open("rb") as tape:

        def capture() -> None:
            nonlocal count, captured
            if captured or not offset < run.current_tick <= offset + market_windows:
                return
            count += 1
            if run.current_tick != offset + count:
                raise ValueError("market tape missing or unordered window")
            expected = {
                "market_window": count,
                "logical_tick": run.current_tick,
                "market_revision": run.market_revision,
                "quotes": [asdict(run.snapshot(i.instrument_id)) for i in config.instruments],
            }
            canonical = (
                json.dumps(
                    expected,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode()
                + b"\n"
            )
            row = tape.readline(MAX_TAPE_ROW + 1)
            if row != canonical:
                raise ValueError("intraday market quote differs from durable replay")
            digest.update(row)
            if capture_extra is not None:
                capture_extra(run, count, last_sequence, last_event_hash)
            captured = True

        for raw in store.iter_timeline(manifest.run_id, include_trades=True):
            event = cast(dict[str, Any], raw)
            kind, payload = event["event_type"], event["payload"]
            if kind == "run_created":
                if event["sequence"] != 1 or not RunManager._matches_config_payload(config, payload):
                    raise ValueError("intraday genesis differs")
            elif kind == "participant_registered":
                pid = payload["participant_id"]
                participant = participants.get(pid)
                if participant is None or pid in registered or run.status is not RunStatus.CREATED:
                    raise ValueError("intraday participant registration differs")
                if (
                    payload["initial_cash_minor"] != participant.cash_minor
                    or payload["initial_positions"] != participant.positions
                    or sorted(payload["scopes"]) != sorted(participant.scopes)
                ):
                    raise ValueError("intraday participant allocation differs")
                run.register_participant(pid, participant.cash_minor, participant.positions)
                registered.add(pid)
            elif kind == "start":
                if registered != set(participants):
                    raise ValueError("intraday participant roster differs")
                run.start()
                if event["response"] != {"status": run.status.value}:
                    raise ValueError("intraday start differs")
            elif kind == "advance":
                capture()
                if payload != {"until_tick": run.current_tick + 1, "max_events": None}:
                    raise ValueError("intraday advances must be sequential")
                if before_advance_extra is not None:
                    before_advance_extra(run, payload["until_tick"])
                result = run.advance(payload["until_tick"])
                if RunManager._advance_response(result) != event["response"]:
                    raise ValueError("intraday advance differs")
                captured = False
            elif kind in ("submit_order", "cancel_order"):
                pid, action_id = event["participant_id"], event["action_id"]
                participant = participants.get(pid)
                if participant is None or pid not in registered or not isinstance(action_id, str):
                    raise ValueError("intraday action has invalid principal")
                if pid == entrant_id:
                    if (
                        not offset < run.current_tick <= offset + market_windows
                        or (run.current_tick - offset - 1) % decision_stride != 0
                    ):
                        raise ValueError("entrant action outside intraday decision tick")
                    capture()
                elif captured:
                    raise ValueError("background action after the market quote boundary")
                principal = ParticipantPrincipal(
                    manifest.run_id,
                    pid,
                    frozenset(participant.scopes),
                )
                event_copy: dict[str, Any] = {**event, "run_id": manifest.run_id}
                if before_action_extra is not None:
                    # Trusted private audit only. Actual replay still verifies the
                    # unchanged action, exact request hash, and durable receipt.
                    before_action_extra(run, event_copy)
                if RunManager._request_fingerprint(payload) != event[
                    "request_hash"
                ] or executor._execute_action(
                    run, principal, action_id, payload
                ) != RunManager._receipt_from_record(event_copy):
                    raise ValueError("intraday replayed action differs")
            elif kind == "checkpoint_created":
                # Checkpoint verification belongs to the authoritative normal recoverer.
                pass
            else:
                raise ValueError("unsupported intraday lifecycle event")
            if event["tick"] != run.current_tick:
                raise ValueError("intraday replay tick differs")
            if capture_extra is not None:
                if type(event["sequence"]) is not int or type(event["event_hash"]) is not bytes:
                    raise ValueError("intraday replay durable coordinate differs")
                last_sequence = event["sequence"]
                last_event_hash = event["event_hash"]
        if (
            run.status is not RunStatus.COMPLETED
            or count != market_windows
            or tape.read(1)
            or digest.hexdigest() != expected_digest
        ):
            raise ValueError("market tape incomplete, trailing, or digest differs")
    if type(config) is FeeBoundExperimentConfig:
        return stream_state_fingerprint(run), replayed_fee_state_sha256(run, participants)
    return None, None
