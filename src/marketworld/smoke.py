"""End-to-end smoke check: write a run, checkpoint it, recover it, compare state.

This is the answer to "does this installation actually work" that does not need a
million actions: it exercises the same code paths a real run takes - the store, the
run manager, the exchange, the checkpoint writer and the independent recovery - on
a small deterministic workload.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager


def run_smoke(pairs: int = 500, *, keep: Path | None = None) -> dict[str, Any]:
    """Write, checkpoint, recover and compare. Returns a report dict."""
    if pairs <= 0:
        raise ValueError("pairs must be positive")
    workspace = Path(keep) if keep is not None else Path(tempfile.mkdtemp(prefix="mw-smoke-"))
    workspace.mkdir(parents=True, exist_ok=True)
    database = workspace / "smoke.sqlite3"
    run_id = "smoke"
    report: dict[str, Any] = {"schema": "marketworld-smoke-v1", "workspace": str(workspace)}

    from marketworld.market.instruments import InstrumentSpec
    from marketworld.runs.experiment import ExperimentConfig
    from marketworld.storage.sqlite import SQLiteStore

    store = SQLiteStore(database)
    manager = RunManager(store)
    manager.create_run(
        ExperimentConfig(run_id, 7, (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),), 4)
    )
    seller_token = manager.register_participant(run_id, "seller", positions={"ACME": pairs + 1})
    buyer_token = manager.register_participant(run_id, "buyer", cash_minor=100 * pairs + 1)
    seller = manager.authenticate(run_id, seller_token)
    buyer = manager.authenticate(run_id, buyer_token)
    manager.start_run(run_id)

    trades = 0
    for index in range(pairs):
        receipt = manager.submit_order(
            seller, f"ask-{index}", f"ask-order-{index}", "ACME", Side.SELL, 100, 1,
        )
        trades += len(receipt.trades)
        receipt = manager.submit_order(
            buyer, f"bid-{index}", f"bid-order-{index}", "ACME", Side.BUY, 100, 1,
        )
        trades += len(receipt.trades)
    manager.advance_run(run_id, 2)
    written = manager.get_run(run_id).export_state(include_journal=False)
    written_fingerprint = _state_fingerprint(written)
    checkpoint_seconds, checkpoint_skipped = _take_checkpoint(manager, run_id)
    head_sequence = store.timeline_head_sequence(run_id)
    store.close()
    report["write"] = {
        "pairs": pairs,
        "trades": trades,
        "state_fingerprint": written_fingerprint,
        "checkpoint_seconds": checkpoint_seconds,
        "checkpoint_skipped": checkpoint_skipped,
        "head_sequence": head_sequence,
    }

    # recover_hybrid reads a hybrid candidate, which is what a real run writes; the
    # plain store above is its source, exactly as the certification builds one.
    hybrid = workspace / "smoke-hybrid.sqlite3"
    from marketworld.storage.hybrid_direct import build_hybrid_direct

    build_hybrid_direct(
        database, hybrid, run_id, through_sequence=head_sequence,
    )
    recovered = recover_hybrid(hybrid)
    runs = recovered.get("runs") if isinstance(recovered, dict) else None
    recovered_entry = runs.get(run_id) if isinstance(runs, dict) else None
    recovered_fingerprint = (
        recovered_entry.get("state_fingerprint") if isinstance(recovered_entry, dict) else None
    )
    report["recovery"] = {
        "verified": recovered.get("verified") if isinstance(recovered, dict) else None,
        "direct_recovery": (
            recovered.get("direct_recovery") if isinstance(recovered, dict) else None
        ),
        "runs": len(runs) if isinstance(runs, dict) else 0,
        "state_fingerprint": recovered_fingerprint,
        "matches_written_state": recovered_fingerprint == written_fingerprint,
    }

    with open_hybrid_manager(hybrid) as reopened:
        live_fingerprint = _state_fingerprint(
            reopened.get_run(run_id).export_state(include_journal=False)
        )
    report["reopen"] = {
        "state_fingerprint": live_fingerprint,
        "matches_written_state": live_fingerprint == written_fingerprint,
    }
    report["ok"] = bool(
        report["recovery"]["matches_written_state"]
        and report["reopen"]["matches_written_state"]
    )
    return report


def _take_checkpoint(manager: RunManager, run_id: str) -> tuple[float | None, str | None]:
    import time

    from marketworld.runs.checkpoint import CheckpointSizeBudgetError

    started = time.perf_counter()
    try:
        manager.checkpoint_run(run_id)
    except CheckpointSizeBudgetError:
        return None, "state_exceeds_budget"
    return time.perf_counter() - started, None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marketworld-smoke",
        description="Write a small run, checkpoint it, recover it and compare the state.",
    )
    parser.add_argument("--pairs", type=int, default=500)
    parser.add_argument("--keep", default=None, help="keep the workspace at this path")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    report = run_smoke(arguments.pairs, keep=Path(arguments.keep) if arguments.keep else None)
    if arguments.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        write = report["write"]
        print(f"workspace      {report['workspace']}")
        print(f"actions        {write['pairs'] * 2}  trades {write['trades']}")
        if write["checkpoint_skipped"]:
            checkpoint = f"skipped: {write['checkpoint_skipped']}"
        else:
            checkpoint = f"{write['checkpoint_seconds']:.3f} s"
        print(f"checkpoint     {checkpoint}")
        print(f"state          {write['state_fingerprint'][:16]}")
        recovered = report["recovery"]["state_fingerprint"]
        print(f"independent    {recovered[:16] if recovered else 'missing'}")
        print(f"reopened       {report['reopen']['state_fingerprint'][:16]}")
        print(f"result         {'ok' if report['ok'] else 'MISMATCH'}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
