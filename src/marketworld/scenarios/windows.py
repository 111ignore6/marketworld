"""Versioned JSONL decision windows for arbitrary external participant systems."""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager, nullcontext
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal, TextIO

from pydantic import BaseModel, ConfigDict, Field

from marketworld.api.receipts import participant_receipt
from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.evaluation.audit import audit_metrics
from marketworld.evaluation.metrics import EvaluationInputError
from marketworld.market.models import Side
from marketworld.participants.service import ActionReceipt, ParticipantPrincipal, RunManager
from marketworld.runs.checkpoint import (
    RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    CheckpointSizeBudgetError,
)
from marketworld.runs.experiment import RunStatus
from marketworld.scenarios.information import (
    InformationPlan,
    InformationSchedule,
    load_information,
)
from marketworld.scenarios.manifest import MAX_REFERENCE_ACTIONS, ScenarioManifest
from marketworld.scenarios.randomness import SeededRandomStreams
from marketworld.scenarios.reference import load_manifest
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import (
    _HybridWriteStore,
    open_hybrid_manager,
    seal_hybrid_hot,
)
from marketworld.storage.readonly import ReadOnlyV8Store
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.v10_init import InitManifest, initialize_v10

PROTOCOL = "marketworld-decision-window-v1.1"
PROTOCOL_V2 = "marketworld-decision-window-v2.1"
ENTRANT = "entrant"
PROVIDER = "window-provider"
MAX_ACTIONS = 16
MAX_REPLY_CHARS = 65536
OrderID = Annotated[str, Field(min_length=1, max_length=96, pattern=r"^\S+$")]


class WindowModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Submit(WindowModel):
    kind: Literal["submit"]
    order_id: OrderID
    instrument_id: Annotated[str, Field(min_length=1, max_length=128)]
    side: Literal["buy", "sell"]
    price_ticks: Annotated[int, Field(gt=0, le=2**31 - 1)]
    quantity: Annotated[int, Field(gt=0, le=2**31 - 1)]


class Cancel(WindowModel):
    kind: Literal["cancel"]
    order_id: OrderID


WindowAction = Annotated[Submit | Cancel, Field(discriminator="kind")]


class Decision(WindowModel):
    protocol: Literal["marketworld-decision-window-v1.1", "marketworld-decision-window-v2.1"]
    round: Annotated[int, Field(gt=0)]
    observed_revision: Annotated[int, Field(ge=0)]
    actions: Annotated[tuple[WindowAction, ...], Field(max_length=MAX_ACTIONS)]


DecisionProvider = Callable[[dict[str, Any]], str]
WindowEngine = Literal["v8", "v14-lab"]


def _public_receipt(receipt: ActionReceipt) -> dict[str, Any]:
    if receipt.participant_id != ENTRANT:
        raise ValueError("unexpected participant in decision receipt")
    view = participant_receipt(receipt).model_dump(mode="json")
    for fill in view["trades"]:
        fill["order_id"] = fill["order_id"].removeprefix("entrant:")
    if view["cancelled_order_id"] is not None:
        view["cancelled_order_id"] = view["cancelled_order_id"].removeprefix("entrant:")
    return view


def replay_scores(
    db: Path, manifest: ScenarioManifest, run_id: str = "interactive",
    *, storage_engine: WindowEngine = "v8",
) -> tuple[str, dict[str, Any] | None, str | None]:
    """Recover and score a closed decision world without reading any report."""
    # Require the committed engine; do not silently score a rehydrated or
    # substituted database as an optimized product run.
    if storage_engine not in ("v8", "v14-lab"):
        raise ValueError("unsupported decision world engine")
    expected_version = 14 if storage_engine == "v14-lab" else 8
    with closing(
        _HybridReadStore(db) if storage_engine == "v14-lab" else ReadOnlyV8Store(db)
    ) as store:
        if store._connection.execute("PRAGMA user_version").fetchone()[0] != expected_version:
            raise ValueError("decision world storage version differs")
        if storage_engine == "v14-lab":
            codecs = store._connection.execute(
                "SELECT DISTINCT compression FROM checkpoints WHERE run_id=?", (run_id,),
            ).fetchall()
            if [row[0] for row in codecs] != [RESERVATION_HISTORY_CHECKPOINT_COMPRESSION]:
                raise ValueError("decision world checkpoint layout differs")
        if len(store.list_runs()) != 1:
            raise ValueError("expected a single decision world")
        recovered = RunManager(store).get_run(run_id)
        if (
            recovered.config != manifest.experiment(run_id)
            or recovered.status is not RunStatus.COMPLETED
        ):
            raise ValueError("saved world does not match the completed scenario")
        fingerprint = _state_fingerprint(recovered.export_state(include_journal=False))
        try:
            metrics = recovered.evaluate_participant(ENTRANT)
            audit_metrics([s.point for s in recovered.equity_samples(ENTRANT)], metrics)
            return fingerprint, asdict(metrics), None
        except EvaluationInputError as exc:
            return fingerprint, None, str(exc)


@contextmanager
def _open_window_market(
    manifest: ScenarioManifest, db: Path, run_id: str, storage_engine: WindowEngine,
) -> Iterator[tuple[RunManager, ParticipantPrincipal, ParticipantPrincipal]]:
    """One live authority; the V14 genesis bootstrap is private and temporary."""
    cash = sum(
        item.max_price_ticks * item.lot_size * manifest.rounds * 3
        for item in manifest.instruments
    )
    inventory = {
        item.instrument_id: item.lot_size * manifest.rounds
        for item in manifest.instruments
    }
    if storage_engine == "v14-lab":
        config = InitManifest.model_validate({
            "run_id": run_id, "seed": manifest.seed,
            "duration_ticks": manifest.duration_ticks,
            "fee_bps": manifest.fee_bps,
            "equity_sample_interval_ticks": manifest.equity_sample_interval_ticks,
            "instruments": [item.model_dump() for item in manifest.instruments],
            "participants": [
                {"participant_id": pid, "cash_minor": cash, "positions": inventory}
                for pid in (PROVIDER, ENTRANT)
            ],
            "events": [
                {"event_id": event.event_id, "event_type": event.event_type,
                 "schema_version": event.schema_version, "tick": event.tick,
                 "payload": event.payload}
                for event in (item.event() for item in manifest.events)
            ],
        })
        initialized = initialize_v10(db, config, codec="zstd-19", engine="v14-lab")
        tokens = initialized["participant_tokens"]
        assert isinstance(tokens, dict)
        with open_hybrid_manager(
            db, checkpoint_layout=RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
        ) as manager:
            yield manager, manager.authenticate(run_id, tokens[PROVIDER]), manager.authenticate(
                run_id, tokens[ENTRANT]
            )
        return
    if storage_engine != "v8":
        raise ValueError("unsupported decision world engine")
    with closing(SQLiteStore(db)) as store:
        manager = RunManager(store)
        manager.create_run(manifest.experiment(run_id))
        provider = manager.authenticate(run_id, manager.register_participant(
            run_id, PROVIDER, cash, inventory.copy(),
        ))
        entrant = manager.authenticate(run_id, manager.register_participant(
            run_id, ENTRANT, cash, inventory.copy(),
        ))
        for event in manifest.events:
            manager.schedule_scenario_event(run_id, event.event())
        manager.start_run(run_id)
        yield manager, provider, entrant


def run_windows(
    manifest: ScenarioManifest,
    root: Path,
    decide: DecisionProvider,
    run_id: str = "interactive",
    *, information: InformationPlan | None = None,
    storage_engine: WindowEngine = "v8",
) -> dict[str, Any]:
    """One entrant, one isolated market, deterministic logical-time arbitration.

    The operator owns the callback. It receives only participant-visible data,
    must not receive the manifest, seed, provider account or future events.
    No external participant code runs inside the market engine by default.
    """
    canonical = json.dumps(
        manifest.model_dump(mode="json"), sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    )
    manifest = ScenarioManifest.model_validate_json(canonical)
    if manifest.rounds * (MAX_ACTIONS + 4 * len(manifest.instruments)) > MAX_REFERENCE_ACTIONS:
        raise ValueError("decision-window action budget exceeded")
    protocol = PROTOCOL_V2 if information is not None else PROTOCOL
    information_json = None
    schedule = None
    if information is not None:
        information_json = information.canonical()
        information = InformationPlan.model_validate_json(information_json)
        information.validate_for(manifest)
        schedule = InformationSchedule(information)
    config = manifest.experiment(run_id)
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    (root / "manifest.json").write_text(canonical + "\n", encoding="utf-8")
    if information_json is not None:
        (root / "information.json").write_text(information_json + "\n", encoding="utf-8")
    db = root / "market.sqlite3"
    started = time.perf_counter()
    entrant_actions = accepted = fills = provider_actions = 0
    previous_receipts: list[dict[str, Any]] = []
    fill_sequence, fill_index = 1, 0
    fill_count_delivered = 0
    news_count_delivered = 0
    with _open_window_market(manifest, db, run_id, storage_engine) as (manager, provider, entrant):
        run = manager.get_run(run_id)
        store = manager._store
        assert store is not None
        policy = manifest.reference_policy
        rng = SeededRandomStreams(manifest.seed)
        mid = {item.instrument_id: item.initial_price_ticks for item in manifest.instruments}
        for index in range(1, manifest.rounds + 1):
            tick = index * policy.interval_ticks
            manager.advance_run(run_id, tick)
            news, shifts = schedule.advance(tick) if schedule is not None else ([], {})
            quotes: list[str] = []
            # This is one private deterministic quote phase, not a public
            # observation boundary. Commit all its actions before exposing the
            # observation or waiting for an external decision. If a group
            # fails, the enclosing context discards the live manager and the
            # trial never publishes a report from rolled-back in-memory state.
            with (store.action_group() if isinstance(store, _HybridWriteStore) else nullcontext()):
                for instrument_index, item in enumerate(manifest.instruments):
                    instrument = item.instrument_id
                    move = rng.stream(f"window-mid-v1:{instrument}").randint(
                        -policy.max_mid_move_ticks, policy.max_mid_move_ticks,
                    )
                    spread = policy.half_spread_ticks
                    midpoint = min(
                        item.max_price_ticks - spread,
                        max(
                            item.min_price_ticks + spread,
                            mid[instrument] + move + shifts.get(instrument, 0),
                        ),
                    )
                    mid[instrument] = midpoint
                    if run.snapshot(instrument).trading_halted:
                        continue
                    for side, price in ((Side.BUY, midpoint - spread),
                                        (Side.SELL, midpoint + spread)):
                        order = f"window-{index}-{instrument_index}-{side.value}"
                        receipt = manager.submit_order(
                            provider, order, order, instrument, side, price, item.lot_size,
                        )
                        provider_actions += 1
                        if not receipt.accepted:
                            raise RuntimeError(f"provider quote rejected: {receipt.error_code}")
                        quotes.append(order)
            observation = manager.observation(entrant)
            request = {
                "protocol": protocol,
                "round": index,
                "tick": tick,
                "max_actions": MAX_ACTIONS,
                "observation": asdict(observation),
                "previous_receipts": previous_receipts,
            }
            if schedule is not None:
                page = manager.fills(entrant, fill_sequence, fill_index, limit=256)
                private_fills = [asdict(fill) for fill in page.fills]
                for fill in private_fills:
                    fill["order_id"] = fill["order_id"].removeprefix("entrant:")
                request["news"] = news
                request["execution_updates"] = {
                    "fills": private_fills, "has_more": page.has_more,
                    "next_sequence": page.next_sequence,
                    "next_trade_index": page.next_trade_index,
                }
                fill_sequence, fill_index = page.next_sequence, page.next_trade_index
                fill_count_delivered += len(private_fills)
                news_count_delivered += len(news)
            reply = decide(request)
            if not isinstance(reply, str) or len(reply) > MAX_REPLY_CHARS:
                raise ValueError("decision response exceeds protocol budget")
            decision = Decision.model_validate_json(reply)
            if (
                decision.protocol != protocol or decision.round != index
                or decision.observed_revision != observation.market_revision
            ):
                raise ValueError("decision does not match current observation window")
            previous_receipts = []
            # The response has already arrived and passed protocol validation.
            # Actions and quote cleanup are private until the next observation.
            # Preserve sequential matching, rejection receipts and event order
            # while making this bounded phase one durable transaction.
            with (store.action_group() if isinstance(store, _HybridWriteStore) else nullcontext()):
                for slot, action in enumerate(decision.actions):
                    action_id = f"decision-{index}-{slot}"
                    # Entrant-local IDs cannot collide with operator quote IDs.
                    order_id = "entrant:" + action.order_id
                    if isinstance(action, Submit):
                        receipt = manager.submit_order(
                            entrant, action_id, order_id, action.instrument_id,
                            Side(action.side), action.price_ticks, action.quantity,
                        )
                    else:
                        receipt = manager.cancel_order(entrant, action_id, order_id)
                    entrant_actions += 1
                    accepted += int(receipt.accepted)
                    fills += len(receipt.trades)
                    public = _public_receipt(receipt)
                    if schedule is not None:
                        # V2 sends private fill details through the separate feed.
                        public["fill_count"] = len(public.pop("trades"))
                    previous_receipts.append(public)
                # Quotes can have filled against entrant resting orders or actions.
                # Cancel all quote IDs through the ordinary gateway; a missing/filled
                # quote is a legitimate durable rejection, not a fabricated success.
                for order in quotes:
                    manager.cancel_order(provider, order + "-close", order)
                    provider_actions += 1
        manager.advance_run(run_id, config.duration_ticks)
        if run.status is not RunStatus.COMPLETED or not store.verify_hash_chain(run_id):
            raise RuntimeError("interactive experiment did not complete or verify")
        final_updates = None
        if schedule is not None:
            page = manager.fills(entrant, fill_sequence, fill_index, limit=256)
            final_updates = asdict(page)
            for fill in final_updates["fills"]:
                fill["order_id"] = fill["order_id"].removeprefix("entrant:")
        state = _state_fingerprint(run.export_state(include_journal=False))
        metrics: dict[str, Any] | None = None
        evaluation_error: str | None = None
        try:
            metrics = asdict(run.evaluate_participant(ENTRANT))
        except EvaluationInputError as exc:
            # A bankrupt/undefined curve is a valid completed experiment, not
            # a fabricated metric or a storage failure.
            evaluation_error = str(exc)
        market = [asdict(run.snapshot(item.instrument_id)) for item in manifest.instruments]
        if storage_engine == "v14-lab":
            try:
                manager.checkpoint_run(run_id)
            except CheckpointSizeBudgetError:
                # The full durable history remains independently replayable.
                pass
            head = store.timeline_head_sequence(run_id)
    if storage_engine == "v14-lab":
        # Release the full live state before independent seal/recovery.
        del manager, run, store
        sealed = seal_hybrid_hot(
            db, run_id, through_sequence=head, codec="zstd-19",
            omit_chain_hashes=True, compact_hex_identifiers=True,
            reference_trade_order_ids=True,
        )
        if sealed.get("verified") is not True:
            raise RuntimeError("decision world sealing did not verify")
    if replay_scores(db, manifest, run_id, storage_engine=storage_engine) != (
        state, metrics, evaluation_error,
    ):
        raise RuntimeError("interactive experiment recovery or scoring differs")
    report = {
        "protocol": protocol, "report_version": 1, "run_id": run_id,
        "scenario_id": manifest.scenario_id,
        "manifest_sha256": sha256(canonical.encode("utf-8")).hexdigest(),
        "state_fingerprint": state, "recovery_verified": True,
        "rounds": manifest.rounds, "entrant_actions": entrant_actions,
        "entrant_accepted": accepted, "entrant_action_fills": fills,
        "provider_actions": provider_actions,
        "independent_metrics": metrics, "evaluation_error": evaluation_error, "market": market,
        "final_receipts": previous_receipts,
        "database_bytes": db.stat().st_size,
        "wall_seconds_including_decisions_and_recovery": time.perf_counter() - started,
        "scope": "single entrant isolated quote-window-v1; not leaderboard certified",
    }
    if storage_engine != "v8":
        report["storage_engine"] = storage_engine
    if information_json is not None:
        report.update({
            "information_sha256": sha256(information_json.encode("utf-8")).hexdigest(),
            "news_delivered": news_count_delivered,
            "execution_updates_delivered": fill_count_delivered,
            "final_execution_updates": final_updates,
            "scope": "single entrant isolated quote-window-v2; synthetic information shocks",
        })
    with (root / "report.json").open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")
    return report


def stdio_decider(reader: TextIO, writer: TextIO) -> DecisionProvider:
    """Synchronous JSONL transport; the operator controls process/time limits."""
    def decide(request: dict[str, Any]) -> str:
        writer.write(json.dumps(request, ensure_ascii=False, allow_nan=False) + "\n")
        writer.flush()
        line = reader.readline(MAX_REPLY_CHARS + 2)
        if not line or not line.endswith("\n") or len(line) > MAX_REPLY_CHARS + 1:
            raise ValueError("missing, incomplete or oversized decision line")
        return line.rstrip("\n")
    return decide


def participant_summary(report: dict[str, Any]) -> dict[str, Any]:
    """Only send the entrant's own outcome on the interactive stdout channel."""
    return {key: report[key] for key in (
        "protocol", "rounds", "entrant_actions", "entrant_accepted", "entrant_action_fills",
        "independent_metrics", "final_receipts", "final_execution_updates",
    ) if key in report}


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--run-id", default="interactive")
    parser.add_argument("--information", type=Path)
    args = parser.parse_args(argv)
    try:
        report = run_windows(
            load_manifest(args.manifest), args.workdir,
            stdio_decider(sys.stdin, sys.stdout), args.run_id,
            information=load_information(args.information) if args.information else None,
        )
        completed = {"type": "completed", "report": participant_summary(report)}
        print(json.dumps(completed, allow_nan=False), flush=True)
    except Exception as exc:
        parser.exit(2, f"marketworld: {type(exc).__name__}: {exc}\n")


if __name__ == "__main__":
    main()
