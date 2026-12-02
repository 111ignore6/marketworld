"""Same-code comparison of bounded exact-content cache and group-local decoding."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from marketworld.market.models import Side
from marketworld.participants.service import ActionReceipt
from marketworld.storage import evidence_reader
from marketworld.storage.event_blocks import Row
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sealed_range import RangeBlock, decode_range
from marketworld.storage.v10_init import InitManifest, initialize_v10

RUN = "receipt-cache"


def compare(root: Path, *, pairs: int = 2000, repeats: int = 3) -> dict[str, Any]:
    if not 1024 <= pairs <= 20000 or not 1 <= repeats <= 5:
        raise ValueError("invalid cache workload")
    root.mkdir(parents=True, exist_ok=False)
    samples: dict[str, list[dict[str, Any]]] = {"local": [], "shared": []}
    with TemporaryDirectory(dir=root) as directory:
        path = Path(directory) / "initial.db"
        report = initialize_v10(path, InitManifest.model_validate({
            "run_id": RUN, "seed": 42, "duration_ticks": 10,
            "instruments": [{"instrument_id": "ACME", "name": "Acme",
                             "initial_price_ticks": 100}],
            "participants": [
                {"participant_id": "buyer", "cash_minor": 100 * pairs},
                {"participant_id": "seller", "positions": {"ACME": pairs}},
            ],
        }))
        tokens = report["participant_tokens"]
        assert isinstance(tokens, dict)
        commands = [
            Submit(str(tokens[pid]), f"{pid}-{i}", f"{pid}-{i}", "ACME", side, 100, 1)
            for i in range(pairs)
            for pid, side in (("seller", Side.SELL), ("buyer", Side.BUY))
        ]
        receipts: list[ActionReceipt] = []
        with open_group_writer(path, RUN) as writer:
            for offset in range(0, len(commands), 32):
                receipts.extend(writer.commit(commands[offset:offset + 32]))
            if not all(receipt.accepted for receipt in receipts):
                raise RuntimeError("initial workload rejected")
            head = writer.checkpoint()
            writer.seal(through_sequence=head, codec="zstd")
        expected = recover_hybrid(path)
        # Alternate two 32-action windows in different blocks, each spanning
        # matched fills. No action mutation during timed retries.
        batches = [tuple(range(32)), tuple(range(1024, 1056))] * 10
        original = decode_range
        count = 0

        def counted(block: RangeBlock) -> tuple[list[Row], list[Row]]:
            nonlocal count
            count += 1
            return original(block)

        for repeat in range(repeats):
            arms = ("local", "shared") if repeat % 2 == 0 else ("shared", "local")
            for arm in arms:
                with open_group_writer(path, RUN) as writer:
                    if arm == "local":
                        writer._store._receipt_cache = None
                    count = 0
                    start = time.perf_counter()
                    with patch.object(evidence_reader, "decode_range", counted):
                        for batch in batches:
                            actual = writer.commit(tuple(commands[i] for i in batch))
                            if actual != tuple(receipts[i] for i in batch):
                                raise RuntimeError("retry receipts differ")
                    elapsed = time.perf_counter() - start
                    cache = writer._store._receipt_cache
                    samples[arm].append({
                        "seconds": elapsed, "decode_calls": count,
                        "receipts_per_second": 32 * len(batches) / elapsed,
                        "cache_rows": cache._rows if cache is not None else 0,
                        "cache_encoded_bytes": cache._bytes if cache is not None else 0,
                    })
                if recover_hybrid(path) != expected:
                    raise RuntimeError("retry workload mutated state")
    medians = {
        arm: {key: statistics.median(row[key] for row in rows)
              for key in ("seconds", "decode_calls", "receipts_per_second",
                          "cache_rows", "cache_encoded_bytes")}
        for arm, rows in samples.items()
    }
    result = {
        "pairs": pairs, "repeats": repeats, "receipts_per_sample": 640,
        "samples": samples, "medians": medians,
        "speedup": medians["shared"]["receipts_per_second"]
        / medians["local"]["receipts_per_second"],
        "exact_receipts_and_state": True,
        "notes": [
            "Same current V10 code, one sealed database; no writes in timed retries.",
            "Alternating two clustered windows in separate blocks; not random cold misses.",
            "Control disables only cross-transaction content cache, both use binary fill seeks.",
            "Includes exact locator and current block SQL reads; startup/recovery excluded.",
            "Cache encoded input and row budgets are not process RSS.",
        ],
    }
    (root / "receipt-cache.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=2000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, pairs=args.pairs, repeats=args.repeats), indent=2))


if __name__ == "__main__":
    main()
