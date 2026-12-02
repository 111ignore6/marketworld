"""Paired exact-byte benchmark of old and native JSON journal hashing."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections.abc import Iterable, Iterator, Sequence
from hashlib import sha256
from typing import Any

from marketworld.market.accounting import JournalEntry, JournalPosting
from marketworld.market.journal_digest import journal_entry_record
from marketworld.runs.checkpoint import _journal_fingerprint


def entries(count: int) -> Iterator[JournalEntry]:
    for index in range(1, count + 1):
        asset = f"POSITION:asset-{index % 4}"
        yield JournalEntry(
            f"J{index:012d}", "trade_settlement", f"T{index:012d}",
            (
                JournalPosting("buyer", "CASH", -100),
                JournalPosting("seller", "CASH", 100),
                JournalPosting("SYSTEM:FEES", "CASH", 0),
                JournalPosting("buyer", asset, 1),
                JournalPosting("seller", asset, -1),
            ),
        )


def legacy(journal: Iterable[JournalEntry]) -> str:
    encoder = json.JSONEncoder(
        sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    )
    digest = sha256(b"marketworld-ledger-journal-v1\x00[")
    for index, entry in enumerate(journal):
        if index:
            digest.update(b",")
        for chunk in encoder.iterencode(journal_entry_record(entry)):
            digest.update(chunk.encode("utf-8"))
    digest.update(b"]")
    return digest.hexdigest()


def compare(count: int, repeats: int = 5) -> dict[str, Any]:
    if not 1 <= count <= 500_000 or not 1 <= repeats <= 10:
        raise ValueError("invalid benchmark size")
    samples: dict[str, list[float]] = {"legacy": [], "native_json": []}
    expected = None
    functions = {"legacy": legacy, "native_json": _journal_fingerprint}
    for index in range(repeats):
        order = ("legacy", "native_json") if index % 2 == 0 else ("native_json", "legacy")
        for name in order:
            start = time.perf_counter()
            digest = functions[name](entries(count))
            samples[name].append(time.perf_counter() - start)
            if expected is None:
                expected = digest
            elif digest != expected:
                raise RuntimeError("canonical journal digest changed")
    medians = {name: statistics.median(values) for name, values in samples.items()}
    return {
        "journal_entries": count, "repeats": repeats, "digest": expected,
        "exact_digest_match": True, "samples_seconds": samples, "median_seconds": medians,
        "speedup": medians["legacy"] / medians["native_json"],
        "scope": "synthetic entry generation plus canonical JSON digest, not whole recovery",
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entries", type=int, default=100_000)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.entries, args.repeats), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
