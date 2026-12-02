"""Measure filtered multi-segment lookup and file-backed packed admission."""

from __future__ import annotations

import argparse
import json
import platform
import random
import statistics
import time
import tracemalloc
from collections.abc import Sequence
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.storage.filtered_locator import FilteredLocator
from marketworld.storage.mapped_locator import open_mapped_locator
from marketworld.storage.packed_locator import PackedLocator, write_locator
from marketworld.storage.segmented_locator import SegmentedLocator


def compare(root: Path, *, rounds: int = 31, batch: int = 4000,
            repeats: int = 9) -> dict[str, Any]:
    if not 1 <= rounds <= 127 or not 1 <= batch or rounds * batch > 1_000_000:
        raise ValueError("invalid locator workload")
    if not 1 <= repeats <= 15:
        raise ValueError("invalid repetition count")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    rng = random.Random(42)
    snapshot = SegmentedLocator()
    rows = []
    for j in range(rounds):
        new = sorted(
            (rng.getrandbits(64).to_bytes(8, "big"), i)
            for i in range(j * batch + 1, (j + 1) * batch + 1)
        )
        snapshot, _ = snapshot.append((j + 1) * batch, new, count=len(new))
        rows.extend(new)
    tick = time.perf_counter()
    filtered = FilteredLocator(snapshot)
    build = time.perf_counter() - tick
    hits = [fp for fp, _ in rng.sample(rows, min(3000, len(rows)))]
    misses = [rng.getrandbits(64).to_bytes(8, "big") for _ in range(3000)]
    mixed = hits[:1000] + misses[:2000]
    rng.shuffle(mixed)
    results: dict[str, Any] = {}
    for name, queries in (("existing", hits), ("random", misses), ("mixed", mixed)):
        expected = [snapshot.candidates(fp) for fp in queries]
        if [filtered.candidates(fp) for fp in queries] != expected:
            raise RuntimeError("filter changed lookup")
        samples: dict[str, list[float]] = {"plain": [], "filtered": []}
        for j in range(repeats):
            order = ("plain", "filtered") if j % 2 == 0 else ("filtered", "plain")
            for arm in order:
                locator = snapshot if arm == "plain" else filtered
                tick = time.perf_counter()
                actual = [locator.candidates(fp) for fp in queries]
                samples[arm].append(time.perf_counter() - tick)
                if actual != expected:
                    raise RuntimeError("filter changed repeated lookup")
        medians = {arm: statistics.median(values) for arm, values in samples.items()}
        total = len(queries) * len(snapshot.segments)
        probes = sum(
            bloom is None or bloom.may_contain(fp)
            for fp in queries for bloom in filtered._filters
        )
        results[name] = {
            "queries": len(queries), "samples_seconds": samples,
            "medians_seconds": medians, "speedup": medians["plain"] / medians["filtered"],
            "segment_probes": probes, "unfiltered_segment_probes": total,
        }
    with TemporaryDirectory(dir=root) as directory:
        path = Path(directory) / "index.bin"
        with path.open("xb") as file:
            write_locator(file, sorted(rows), count=len(rows), maximum=len(rows))
        digest = sha256(path.read_bytes()).digest()
        mapping: dict[str, Any] = {"file_bytes": path.stat().st_size}
        for arm in ("bytes", "mapped"):
            tracemalloc.start()
            tick = time.perf_counter()
            try:
                if arm == "bytes":
                    data = path.read_bytes()
                    if sha256(data).digest() != digest:
                        raise RuntimeError("packed digest differs")
                    plain = PackedLocator.open(data)
                    elapsed = time.perf_counter() - tick
                    peak = tracemalloc.get_traced_memory()[1]
                    tracemalloc.stop()
                    expected = [plain.candidates(fp) for fp in mixed]
                    del plain, data
                else:
                    with open_mapped_locator(path, expected_digest=digest) as mapped:
                        elapsed = time.perf_counter() - tick
                        peak = tracemalloc.get_traced_memory()[1]
                        tracemalloc.stop()
                        if [mapped.candidates(fp) for fp in mixed] != expected:
                            raise RuntimeError("mapping changed lookup")
            finally:
                if tracemalloc.is_tracing():
                    tracemalloc.stop()
            mapping[arm] = {
                "traced_python_peak_bytes": peak, "digest_and_admission_seconds": elapsed,
            }
    report = {
        "rows": snapshot.count, "segments": len(snapshot.segments),
        "packed_bytes": snapshot.bytes, "filter_bytes": filtered.filter_bytes,
        "filter_build_seconds": build, "queries": results, "mapping": mapping,
        "exact_lookup_match": True, "repeats": repeats,
        "python": platform.python_version(), "platform": platform.system(),
        "notes": [
            "Synthetic random fingerprints, warm lookups, alternating arm order.",
            "Filters are rebuilt from admitted rows; no serialized filter trust.",
            "Random keys are not forced misses, all candidate lists checked exactly.",
            "Mapping compares one fresh digest+format admission per arm with tracemalloc.",
            "Python heap trace excludes mapped pages, OS cache and total process RSS.",
            "No authoritative DB replacement or end-to-end market throughput claim.",
        ],
    }
    (root / "locator-acceleration.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return report


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=31)
    parser.add_argument("--batch", type=int, default=4000)
    parser.add_argument("--repeats", type=int, default=9)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, rounds=args.rounds, batch=args.batch,
                             repeats=args.repeats), indent=2))


if __name__ == "__main__":
    main()
