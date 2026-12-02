"""Paired end-to-end comparison for common action encoding fast paths."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import statistics
import time
from collections.abc import Sequence
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from marketworld.benchmarks.wal_budget_compare import lab_writer
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.storage.group_commit import Cancel, Submit
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.v10_init import InitManifest, initialize_v10


def _reference_fingerprint(payload: dict[str, object]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _reference_uvarint(value: int) -> bytes:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 2**63:
        raise ValueError("compact action integer is outside the supported range")
    encoded = bytearray()
    while value >= 0x80:
        encoded.append((value & 0x7F) | 0x80)
        value >>= 7
    encoded.append(value)
    return bytes(encoded)


def _percentile(values: Sequence[float], quantile: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(quantile * len(ordered)) - 1)]


def _commands(tokens: dict[str, str], pairs: int, scenario: str) -> tuple[Submit | Cancel, ...]:
    commands: list[Submit | Cancel] = []
    for index in range(pairs):
        kind = index % 4
        if scenario == "matched" or kind in (0, 3):
            quantity = 2 if scenario == "mixed" and kind == 3 else 1
            commands.extend((
                Submit(tokens["seller"], f"ask-{index}", f"ask-{index}",
                       "ACME", Side.SELL, 100, quantity),
                Submit(tokens["buyer"], f"bid-{index}", f"bid-{index}",
                       "ACME", Side.BUY, 100, quantity),
            ))
        elif kind == 1:
            order_id = f"rest-{index}"
            commands.extend((
                Submit(tokens["seller"], f"resting-{index}", order_id,
                       "ACME", Side.SELL, 200, 1),
                Cancel(tokens["seller"], f"cancel-{index}", order_id),
            ))
        else:
            commands.extend((
                Submit(tokens["seller"], f"reject-buy-{index}", f"reject-buy-{index}",
                       "ACME", Side.BUY, 100, 1, expected_revision=0),
                Submit(tokens["buyer"], f"reject-sell-{index}", f"reject-sell-{index}",
                       "ACME", Side.SELL, 100, 1, expected_revision=0),
            ))
    return tuple(commands)


def _sample(
    source: Path, root: Path, run_id: str, commands: tuple[Submit | Cancel, ...],
    *, fast: bool, target: str,
) -> tuple[dict[str, float | int], dict[str, Any]]:
    path = root / ("fast.sqlite3" if fast else "reference.sqlite3")
    shutil.copyfile(source, path)
    patcher: Any
    if fast:
        patcher = nullcontext()
    elif target == "request-fingerprint":
        patcher = patch.object(
            RunManager, "_request_fingerprint", staticmethod(_reference_fingerprint),
        )
    else:
        patcher = patch.object(
            SQLiteStore, "_encode_uvarint", staticmethod(_reference_uvarint),
        )
    commit_latencies: list[float] = []
    accepted = rejected = trades = 0
    with patcher:
        with lab_writer(path, run_id, None) as writer:
            started = time.perf_counter()
            for offset in range(0, len(commands), 256):
                group_started = time.perf_counter()
                receipts = writer.commit(commands[offset:offset + 256])
                commit_latencies.append(time.perf_counter() - group_started)
                accepted += sum(receipt.accepted for receipt in receipts)
                rejected += sum(not receipt.accepted for receipt in receipts)
                trades += sum(len(receipt.trades) for receipt in receipts)
            elapsed = time.perf_counter() - started
    expected_rejected = (
        0 if all(isinstance(command, Submit) and command.expected_revision is None
                 for command in commands)
        else 2 * sum(index % 4 == 2 for index in range(len(commands) // 2))
    )
    expected_trades = (
        len(commands) // 2 if expected_rejected == 0 else
        sum(index % 4 in (0, 3) for index in range(len(commands) // 2))
    )
    if rejected != expected_rejected or accepted + rejected != len(commands):
        raise RuntimeError(f"unexpected receipts: accepted={accepted}, rejected={rejected}")
    if trades != expected_trades:
        raise RuntimeError(f"unexpected trade count: {trades}/{expected_trades}")
    recovered = recover_hybrid(path)
    if recovered.get("verified") is not True:
        raise RuntimeError("independent recovery failed")
    persistent_bytes = path.stat().st_size
    return ({
        "accepted_actions": accepted,
        "rejected_actions": rejected,
        "trade_records": trades,
        "write_seconds": elapsed,
        "write_actions_per_second": len(commands) / elapsed,
        "persistent_bytes": persistent_bytes,
        "group_ack_p50_ms": _percentile(commit_latencies, 0.50) * 1000,
        "group_ack_p95_ms": _percentile(commit_latencies, 0.95) * 1000,
        "group_ack_p99_ms": _percentile(commit_latencies, 0.99) * 1000,
    }, recovered)


def compare(
    root: Path, *, pairs: int = 1000, repeats: int = 3, scenario: str = "mixed",
    target: str = "request-fingerprint",
) -> dict[str, Any]:
    if type(pairs) is not int or not 16 <= pairs <= 5000:
        raise ValueError("pairs must be between 16 and 5000")
    if type(repeats) is not int or not 1 <= repeats <= 5:
        raise ValueError("repeats must be between 1 and 5")
    if scenario not in {"matched", "mixed"}:
        raise ValueError("scenario must be matched or mixed")
    if target not in {"request-fingerprint", "uvarint"}:
        raise ValueError("target must be request-fingerprint or uvarint")
    root.mkdir(parents=True, exist_ok=False)
    run_id = f"action-encoding-{target}"
    source = root / "initial.sqlite3"
    initial = initialize_v10(source, InitManifest.model_validate({
        "run_id": run_id,
        "seed": 42,
        "duration_ticks": 10,
        "instruments": [{"instrument_id": "ACME", "name": "Acme",
                         "initial_price_ticks": 100}],
        "participants": [
            {"participant_id": "buyer", "cash_minor": 100_000_000},
            {"participant_id": "seller", "cash_minor": 0,
             "positions": {"ACME": pairs * 2}},
        ],
    }))
    tokens = initial["participant_tokens"]
    if not isinstance(tokens, dict):
        raise RuntimeError("initialization did not return participant tokens")
    commands = _commands(tokens, pairs, scenario)
    samples: dict[str, list[dict[str, float | int]]] = {"reference": [], "fast": []}
    expected: dict[str, Any] | None = None
    with TemporaryDirectory(dir=root) as scratch:
        work = Path(scratch)
        for repeat in range(repeats):
            arms = (False, True) if repeat % 2 == 0 else (True, False)
            for fast in arms:
                (work / ("fast.sqlite3" if fast else "reference.sqlite3")).unlink(missing_ok=True)
                row, recovered = _sample(
                    source, work, run_id, commands, fast=fast, target=target,
                )
                samples["fast" if fast else "reference"].append(row)
                if expected is None:
                    expected = recovered
                elif recovered != expected:
                    raise RuntimeError("paired independently recovered states differ")
    medians = {
        arm: {
            key: statistics.median(row[key] for row in rows)
            for key in rows[0]
        }
        for arm, rows in samples.items()
    }
    paired_deltas = {
        key: statistics.median(
            (fast_row[key] / reference_row[key] - 1) * 100
            for reference_row, fast_row in zip(
                samples["reference"], samples["fast"], strict=True,
            )
        )
        for key in (
            "write_actions_per_second", "persistent_bytes", "group_ack_p50_ms",
            "group_ack_p95_ms", "group_ack_p99_ms",
        )
    }
    result = {
        "actions": len(commands), "pairs": pairs, "repeats": repeats,
        "scenario": scenario, "target": target, "group_limit": 256,
        "journal_mode": "DELETE", "synchronous": "FULL",
        "medians": medians, "paired_median_delta_percent": paired_deltas,
        "samples": samples,
        "exact_independent_recovery_match": True,
        "notes": [
            (
                "Fast arm uses field-specialized canonical JSON for exact submit/cancel shapes."
                if target == "request-fingerprint" else
                "Fast arm directly returns the one-byte uvarint representation."
            ),
            (
                "Reference arm uses json.dumps(sort_keys=True,separators=(',',':')) "
                "for every action."
                if target == "request-fingerprint" else
                "Reference arm uses the original bytearray uvarint loop for every value."
            ),
            "Both arms use the same FULL/DELETE GroupWriter, market rules, and recovery.",
            "Latency percentiles describe 256-action group acknowledgements, not each action/API.",
            f"Each sample has {math.ceil(len(commands) / 256)} group acknowledgements; "
            "nearest-rank tail estimates are coarse.",
        ],
    }
    (root / f"{target}-compare.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=1000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--scenario", choices=("matched", "mixed"), default="mixed")
    parser.add_argument(
        "--target", choices=("request-fingerprint", "uvarint"),
        default="request-fingerprint",
    )
    args = parser.parse_args(argv)
    print(json.dumps(compare(
        args.workdir, pairs=args.pairs, repeats=args.repeats, scenario=args.scenario,
        target=args.target,
    ), indent=2))


if __name__ == "__main__":
    main()
