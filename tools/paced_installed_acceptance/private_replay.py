"""Independent replay of each actual five-second market quote boundary."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from typing import Any, cast

from marketworld.market.instruments import InstrumentSpec
from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun, RunStatus
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.v10_init import InitManifest

MAX_TAPE_ROW = 256 * 1024


def audit_private_boundaries(
    store: SQLiteStore,
    manifest: InitManifest,
    entrant_id: str,
    *,
    offset: int,
    path: Path,
    expected_digest: str,
    market_windows: int,
    decision_stride: int = 4,
    on_capture: Callable[[ExperimentRun, int], None] | None = None,
) -> None:
    """Reconstruct the quote after background actions, before any entrant action.

    A tick without an entrant order is captured before the next committed advance.
    Existing recovery verifies checkpoints and the durable hash chain separately.
    """
    if market_windows < 1 or manifest.duration_ticks != offset + market_windows + 1:
        raise ValueError("invalid market tape manifest")
    config = ExperimentConfig(
        run_id=manifest.run_id,
        seed=manifest.seed,
        duration_ticks=manifest.duration_ticks,
        fee_bps=manifest.fee_bps,
        equity_sample_interval_ticks=manifest.equity_sample_interval_ticks,
        instruments=tuple(InstrumentSpec(**item.model_dump()) for item in manifest.instruments),
    )
    participants = {p.participant_id: p for p in manifest.participants}
    run = ExperimentRun(config)
    executor = RunManager()
    registered: set[str] = set()
    count = 0
    captured = False
    digest = sha256()
    with path.open("rb") as tape:

        def capture(head_sequence: int) -> None:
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
            captured = True
            if on_capture is not None:
                on_capture(run, head_sequence)

        for raw in store.iter_timeline(manifest.run_id, include_trades=True):
            event = cast(dict[str, Any], raw)
            kind, payload = event["event_type"], event["payload"]
            if kind == "run_created":
                if event["sequence"] != 1 or payload != RunManager._config_payload(config):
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
                capture(event["sequence"] - 1)
                if payload != {"until_tick": run.current_tick + 1, "max_events": None}:
                    raise ValueError("intraday advances must be sequential")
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
                    capture(event["sequence"] - 1)
                elif captured:
                    raise ValueError("background action after the market quote boundary")
                principal = ParticipantPrincipal(
                    manifest.run_id,
                    pid,
                    frozenset(participant.scopes),
                )
                event_copy: dict[str, Any] = {**event, "run_id": manifest.run_id}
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
        if (
            run.status is not RunStatus.COMPLETED
            or count != market_windows
            or tape.read(1)
            or digest.hexdigest() != expected_digest
        ):
            raise ValueError("market tape incomplete, trailing, or digest differs")
