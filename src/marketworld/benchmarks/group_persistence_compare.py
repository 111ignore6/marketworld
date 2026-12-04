"""Paired lab comparison for group-level bulk persistence."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import statistics
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.benchmarks.wal_budget_compare import lab_writer
from marketworld.market.models import Side
from marketworld.storage.group_commit import Cancel, Submit
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.v10_init import InitManifest, initialize_v10

ARMS = (
    ("transaction_local_bulk", True),
    ("transaction_local_single", False),
)


def _percentile(values: Sequence[float], quantile: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(quantile * len(ordered)) - 1)]


def _values_row_count(statement: str) -> int:
    """Count top-level VALUES tuples in SQLite's expanded trace statement."""
    values_start = statement.upper().find(" VALUES ")
    if values_start < 0:
        return 0
    depth = 0
    in_string = False
    rows = 0
    index = values_start + len(" VALUES ")
    while index < len(statement):
        char = statement[index]
        if in_string:
            if char == "'":
                if index + 1 < len(statement) and statement[index + 1] == "'":
                    index += 1
                else:
                    in_string = False
        elif char == "'":
            in_string = True
        elif char == "(":
            if depth == 0:
                rows += 1
            depth += 1
        elif char == ")":
            depth -= 1
        index += 1
    return rows


def _remember_timeline_shape(shapes: dict[str, int], statement: str) -> bool:
    """Parse an expanded INSERT once even if SQLite traces its trigger repeatedly."""
    if statement in shapes:
        return False
    shapes[statement] = _values_row_count(statement)
    return True


def _sample(
    source: Path, root: Path, run_id: str,
    commands: tuple[Submit | Cancel, ...], *,
    bulk_persistence: bool, trace_sql: bool, scenario: str,
) -> tuple[dict[str, float | int], dict[str, Any]]:
    arm = next(name for name, bulk in ARMS if bulk == bulk_persistence)
    path = root / f"{arm}.sqlite3"
    shutil.copyfile(source, path)
    counts: Counter[str] = Counter()
    timeline_shapes: dict[str, int] = {}
    with lab_writer(path, run_id, None) as writer:
        writer._batch_absence = True
        store = writer._store
        if not bulk_persistence:
            def insert_each_action(
                _timeline_values: tuple[object, ...],
                _trades: Sequence[Mapping[str, object]],
            ) -> bool:
                return False

            setattr(store, "_stage_group_action", insert_each_action)  # noqa: B010
        db = store._connection
        if trace_sql:
            def trace(statement: str) -> None:
                normalized = " ".join(statement.split())
                if normalized.startswith("SELECT r.head_sequence,r.head_hash"):
                    counts["fused_head_reads"] += 1
                if normalized.upper().startswith((
                    "INSERT INTO TIMELINE ", "INSERT INTO TIMELINE("
                )):
                    if _remember_timeline_shape(timeline_shapes, normalized):
                        counts["timeline_shape_parse_count"] += 1

            db.set_trace_callback(trace)
        started = time.perf_counter()
        accepted_actions = 0
        rejected_actions = 0
        trade_count = 0
        group_commit_latencies: list[float] = []
        for offset in range(0, len(commands), 256):
            group_started = time.perf_counter()
            receipts = writer.commit(commands[offset:offset + 256])
            group_commit_latencies.append(time.perf_counter() - group_started)
            accepted_actions += sum(receipt.accepted for receipt in receipts)
            rejected_actions += sum(not receipt.accepted for receipt in receipts)
            trade_count += sum(len(receipt.trades) for receipt in receipts)
        elapsed = time.perf_counter() - started
        if trace_sql:
            db.set_trace_callback(None)
            counts["unique_timeline_insert_sql_shapes"] = len(timeline_shapes)
            counts["max_timeline_rows_per_statement"] = max(
                timeline_shapes.values(), default=0,
            )
    expected_rejections = (
        0 if scenario == "matched"
        else 2 * sum(index % 4 == 2 for index in range(len(commands) // 2))
    )
    expected_trades = (
        len(commands) // 2 if scenario == "matched"
        else sum(index % 4 in (0, 3) for index in range(len(commands) // 2))
    )
    if rejected_actions != expected_rejections or trade_count != expected_trades:
        raise RuntimeError(
            "paired workload produced unexpected receipts or fills: "
            f"rejections={rejected_actions}/{expected_rejections}, "
            f"trades={trade_count}/{expected_trades}"
        )
    recovered = recover_hybrid(path)
    if recovered.get("verified") is not True:
        raise RuntimeError("paired candidate failed independent recovery")
    row: dict[str, float | int] = {
        "accepted_actions": accepted_actions,
        "rejected_actions": rejected_actions,
        "trade_records": trade_count,
    }
    if trace_sql:
        row.update(counts)
    else:
        row.update({
            "write_seconds": elapsed,
            "write_actions_per_second": len(commands) / elapsed,
            "group_commit_p50_ms": _percentile(group_commit_latencies, 0.50) * 1000,
            "group_commit_p95_ms": _percentile(group_commit_latencies, 0.95) * 1000,
            "group_commit_p99_ms": _percentile(group_commit_latencies, 0.99) * 1000,
            "group_commit_samples": len(group_commit_latencies),
        })
    return row, recovered


def compare(
    root: Path, *, pairs: int = 1000, repeats: int = 3,
    scenario: str = "matched",
) -> dict[str, Any]:
    if type(pairs) is not int or not 16 <= pairs <= 5000:
        raise ValueError("pairs must be between 16 and 5000")
    if type(repeats) is not int or not 1 <= repeats <= 5:
        raise ValueError("repeats must be between 1 and 5")
    if scenario not in {"matched", "mixed"}:
        raise ValueError("scenario must be 'matched' or 'mixed'")
    root.mkdir(parents=True, exist_ok=False)
    run_id = "group-persistence"
    source = root / "initial.sqlite3"
    manifest = InitManifest.model_validate({
        "run_id": run_id,
        "seed": 42,
        "duration_ticks": 10,
        "instruments": [{"instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100}],
        "participants": [
            {"participant_id": "buyer", "cash_minor": 100 * pairs},
            {"participant_id": "seller", "cash_minor": 0, "positions": {"ACME": pairs}},
        ],
    })
    initial = initialize_v10(source, manifest)
    tokens = initial["participant_tokens"]
    if not isinstance(tokens, dict):
        raise RuntimeError("initialization did not return participant tokens")
    command_rows: list[Submit | Cancel] = []
    for index in range(pairs):
        seller = tokens["seller"]
        buyer = tokens["buyer"]
        kind = index % 4
        if scenario == "matched" or kind in (0, 3):
            quantity = 2 if scenario == "mixed" and kind == 3 else 1
            command_rows.extend((
                Submit(
                    seller, f"ask-{index}", f"ask-{index}",
                    "ACME", Side.SELL, 100, quantity,
                ),
                Submit(
                    buyer, f"bid-{index}", f"bid-{index}",
                    "ACME", Side.BUY, 100, quantity,
                ),
            ))
        elif kind == 1:
            resting_id = f"rest-{index}"
            command_rows.extend((
                Submit(seller, f"resting-{index}", resting_id, "ACME", Side.SELL, 200, 1),
                Cancel(seller, f"cancel-{index}", resting_id),
            ))
        else:
            command_rows.extend((
                Submit(seller, f"reject-buy-{index}", f"reject-buy-{index}",
                       "ACME", Side.BUY, 100, 1, expected_revision=0),
                Submit(buyer, f"reject-sell-{index}", f"reject-sell-{index}",
                       "ACME", Side.SELL, 100, 1, expected_revision=0),
            ))
    commands = tuple(command_rows)
    samples: dict[str, list[dict[str, float | int]]] = {name: [] for name, _ in ARMS}
    expected: dict[str, Any] | None = None
    with TemporaryDirectory(dir=root) as scratch:
        work = Path(scratch)
        for repeat in range(repeats):
            arms = ARMS if repeat % 2 == 0 else tuple(reversed(ARMS))
            for name, bulk_persistence in arms:
                (work / f"{name}.sqlite3").unlink(missing_ok=True)
                row, recovered = _sample(
                    source, work, run_id, commands,
                    bulk_persistence=bulk_persistence, trace_sql=False,
                    scenario=scenario,
                )
                samples[name].append(row)
                if expected is None:
                    expected = recovered
                elif recovered != expected:
                    raise RuntimeError("paired recovered states differ")
        trace_rows: dict[str, dict[str, float | int]] = {}
        for name, bulk_persistence in ARMS:
            (work / f"{name}.sqlite3").unlink(missing_ok=True)
            row, recovered = _sample(
                source, work, run_id, commands,
                bulk_persistence=bulk_persistence, trace_sql=True,
                scenario=scenario,
            )
            if recovered != expected:
                raise RuntimeError("traced recovery differs from timed samples")
            trace_rows[name] = row
    medians = {
        name: {
            "write_seconds": statistics.median(row["write_seconds"] for row in rows),
            "write_actions_per_second": statistics.median(
                row["write_actions_per_second"] for row in rows
            ),
            "group_commit_p50_ms": statistics.median(
                row["group_commit_p50_ms"] for row in rows
            ),
            "group_commit_p95_ms": statistics.median(
                row["group_commit_p95_ms"] for row in rows
            ),
            "group_commit_p99_ms": statistics.median(
                row["group_commit_p99_ms"] for row in rows
            ),
        }
        for name, rows in samples.items()
    }
    result = {
        "actions": len(commands), "pairs": pairs, "repeats": repeats,
        "scenario": scenario,
        "group_limit": 256, "batch_absence_enabled": True,
        "journal_mode": "DELETE", "synchronous": "FULL",
        "medians": medians, "samples": samples,
        "sql_trace_samples": trace_rows, "exact_independent_recovery_match": True,
        "notes": [
            "Disposable V10 lab files use the same FULL/DELETE durability and source copy.",
            "Timing runs omit SQL tracing; SQL counts come from separate diagnostic runs.",
            "Single-persistence arms force the writer's existing per-action INSERT path.",
            "Both arms reuse the transaction-local head; this isolates persistence batching.",
            "Results measure GroupWriter local write throughput, not HTTP throughput.",
            "Commit percentiles measure each 256-action GroupWriter acknowledgment; "
            "they are not API request latency.",
        ],
    }
    (root / "group-persistence-compare.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=1000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--scenario", choices=("matched", "mixed"), default="matched")
    args = parser.parse_args(argv)
    print(json.dumps(compare(
        args.workdir, pairs=args.pairs, repeats=args.repeats, scenario=args.scenario,
    ), indent=2))


if __name__ == "__main__":
    main()
