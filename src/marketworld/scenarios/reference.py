"""Run a reproducible reference market using only ordinary participant commands."""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Sequence
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.market.models import Side
from marketworld.participants.service import ActionReceipt, RunManager
from marketworld.runs.experiment import RunStatus
from marketworld.scenarios.manifest import MAX_MANIFEST_BYTES, ScenarioManifest
from marketworld.scenarios.randomness import SeededRandomStreams
from marketworld.storage.sqlite import SQLiteStore

PROVIDER = "reference-provider"
TAKER = "reference-taker"


def load_manifest(path: Path) -> ScenarioManifest:
    with path.open("rb") as stream:
        data = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(data) > MAX_MANIFEST_BYTES:
        raise ValueError("manifest exceeds input budget")
    return ScenarioManifest.model_validate_json(data)


def run_reference(
    manifest: ScenarioManifest, root: Path, run_id: str = "reference",
) -> dict[str, Any]:
    """Execute one isolated world; no external models or real trading."""
    # Serialize and validate again before creating any durable state.
    canonical = json.dumps(
        manifest.model_dump(mode="json"), sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    )
    manifest = ScenarioManifest.model_validate_json(canonical)
    config = manifest.experiment(run_id)
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    with (root / "manifest.json").open("x", encoding="utf-8") as stream:
        stream.write(canonical + "\n")
    database = root / "market.sqlite3"
    started = time.perf_counter()
    store = SQLiteStore(database)
    actions = fills = volume = skipped = 0

    def require(receipt: ActionReceipt) -> None:
        nonlocal actions, fills, volume
        actions += 1
        if not receipt.accepted:
            raise RuntimeError(f"reference action rejected: {receipt.error_code}")
        fills += len(receipt.trades)
        volume += sum(trade.quantity for trade in receipt.trades)

    try:
        manager = RunManager(store)
        run = manager.create_run(config)
        cash = sum(
            item.max_price_ticks * item.lot_size * manifest.rounds * 3
            for item in manifest.instruments
        )
        inventory = {
            item.instrument_id: item.lot_size * manifest.rounds
            for item in manifest.instruments
        }
        provider = manager.authenticate(run_id, manager.register_participant(
            run_id, PROVIDER, cash, inventory.copy(),
        ))
        taker = manager.authenticate(run_id, manager.register_participant(
            run_id, TAKER, cash, inventory.copy(),
        ))
        for event in manifest.events:
            manager.schedule_scenario_event(run_id, event.event())
        manager.start_run(run_id)
        policy = manifest.reference_policy
        rng = SeededRandomStreams(manifest.seed)
        mid = {item.instrument_id: item.initial_price_ticks for item in manifest.instruments}
        for round_index in range(1, manifest.rounds + 1):
            tick = round_index * policy.interval_ticks
            manager.advance_run(run_id, tick)
            for instrument_index, item in enumerate(manifest.instruments):
                instrument = item.instrument_id
                movement = rng.stream(f"reference-mid-v1:{instrument}").randint(
                    -policy.max_mid_move_ticks, policy.max_mid_move_ticks,
                )
                take_buy = bool(rng.stream(f"reference-side-v1:{instrument}").getrandbits(1))
                spread = policy.half_spread_ticks
                midpoint = min(
                    item.max_price_ticks - spread,
                    max(item.min_price_ticks + spread, mid[instrument] + movement),
                )
                mid[instrument] = midpoint
                if run.snapshot(instrument).trading_halted:
                    skipped += 1
                    continue
                key = f"ref-{round_index}-{instrument_index}"
                bid, ask = key + "-bid", key + "-ask"
                quantity = item.lot_size
                require(manager.submit_order(
                    provider, bid, bid, instrument, Side.BUY, midpoint - spread, quantity,
                ))
                require(manager.submit_order(
                    provider, ask, ask, instrument, Side.SELL, midpoint + spread, quantity,
                ))
                receipt = manager.submit_order(
                    taker, key + "-take", key + "-take", instrument,
                    Side.BUY if take_buy else Side.SELL,
                    midpoint + spread if take_buy else midpoint - spread, quantity,
                )
                require(receipt)
                if len(receipt.trades) != 1 or receipt.trades[0].quantity != quantity:
                    raise RuntimeError("reference market did not clear one lot")
                # Only the unfilled opposite quote remains; cancel through the gateway.
                require(manager.cancel_order(provider, key + "-cancel", bid if take_buy else ask))
        manager.advance_run(run_id, config.duration_ticks)
        if run.status is not RunStatus.COMPLETED:
            raise RuntimeError("reference run did not complete")
        if not store.verify_hash_chain(run_id):
            raise RuntimeError("reference run evidence chain failed")
        state = _state_fingerprint(run.export_state(include_journal=False))
        market = [asdict(run.snapshot(item.instrument_id)) for item in manifest.instruments]
        metrics = {
            name: asdict(run.evaluate_participant(name)) for name in (PROVIDER, TAKER)
        }
        if any(item["best_bid"] is not None or item["best_ask"] is not None for item in market):
            raise RuntimeError("reference market left unexpected open orders")
    finally:
        store.close()
    reopened = SQLiteStore(database)
    try:
        recovered = RunManager(reopened).get_run(run_id)
        if _state_fingerprint(recovered.export_state(include_journal=False)) != state:
            raise RuntimeError("reference market state changed on restart")
    finally:
        reopened.close()
    report = {
        "report_version": 1,
        "scenario_id": manifest.scenario_id,
        "manifest_sha256": sha256(canonical.encode("utf-8")).hexdigest(),
        "reference_policy": policy.version,
        "run_id": run_id,
        "state_fingerprint": state,
        "recovery_verified": True,
        "actions": actions,
        "fills": fills,
        "volume": volume,
        "skipped_halted_rounds": skipped,
        "market": market,
        "independent_metrics": metrics,
        "database_bytes": database.stat().st_size,
        "wall_seconds_including_recovery": time.perf_counter() - started,
        "scope": "isolated scripted reference market; not an AI competition or fair ranking",
    }
    with (root / "report.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")
    return report


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--run-id", default="reference")
    args = parser.parse_args(argv)
    report = run_reference(load_manifest(args.manifest), args.workdir, args.run_id)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
