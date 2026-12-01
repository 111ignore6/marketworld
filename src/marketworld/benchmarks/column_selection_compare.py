"""Byte-exact integer-column reference and paired selection benchmark."""
from __future__ import annotations

import argparse
import gc
import json
import statistics
import time
import tracemalloc
from collections.abc import Callable, Sequence
from random import Random
from typing import Any
from unittest.mock import patch

from marketworld.storage import event_blocks
from marketworld.storage.event_blocks import I64, U32, Value, _bits, _pack, _scalar, _zigzag


def _peak_traced_python_bytes(call: Callable[[], bytes]) -> int:
    """Measure one encoder call separately from timing, excluding its input."""
    if tracemalloc.is_tracing():
        raise RuntimeError("peak allocation measurement requires an inactive tracer")
    gc.collect()
    tracemalloc.start()
    try:
        output = call()
        _, peak_bytes = tracemalloc.get_traced_memory()
        del output
        return peak_bytes
    finally:
        tracemalloc.stop()


def legacy_integer_column(values: Sequence[int]) -> bytes:
    """Original v1 integer path, kept only as an independent differential oracle."""
    symbols: dict[int, int] = {}
    ids = [symbols.setdefault(value, len(symbols)) for value in values]
    scalars = [_scalar(value) for value in symbols]
    lengths = [len(item) for item in scalars]
    width = _bits(ids)
    base = min(values)
    offsets = [value - base for value in values]
    offset_width = _bits(offsets)
    deltas = [_zigzag(b - a) for a, b in zip(values, values[1:], strict=False)]
    delta_width = _bits(deltas)
    sizes = (
        1 + sum(lengths[i] for i in ids),
        6 + sum(lengths) + (len(ids) * width + 7) // 8,
        10 + (len(offsets) * offset_width + 7) // 8,
        10 + (len(deltas) * delta_width + 7) // 8,
    )
    tag = min(range(4), key=sizes.__getitem__)
    if tag == 0:
        return b"\x00" + b"".join(scalars[i] for i in ids)
    if tag == 1:
        return (b"\x01" + U32.pack(len(symbols)) + bytes([width])
                + b"".join(scalars) + _pack(ids, width))
    if tag == 2:
        return b"\x02" + bytes([offset_width]) + I64.pack(base) + _pack(offsets, offset_width)
    return b"\x03" + bytes([delta_width]) + I64.pack(values[0]) + _pack(deltas, delta_width)


def compare(count: int = 4096, repeats: int = 7, loops: int = 40) -> dict[str, Any]:
    if not 1 <= count <= 16384 or not 1 <= repeats <= 31 or not 1 <= loops <= 200:
        raise ValueError("invalid comparison bounds")
    rng = Random(41)
    cases = {
        "constant": [100] * count,
        "sequential": list(range(count)),
        "small_dictionary": [rng.randrange(8) for _ in range(count)],
        "random64": [rng.randrange(-(2**63), 2**63) for _ in range(count)],
        "random16": [rng.randrange(65536) for _ in range(count)],
        "wide_dictionary": [rng.choice((-(2**63), 2**63 - 1)) for _ in range(count)],
    }
    results: dict[str, Any] = {}
    with patch.object(event_blocks, "native_kernel", return_value=None):
        for name, values in cases.items():
            expected = legacy_integer_column(values)
            if event_blocks._column(values) != expected:
                raise RuntimeError("integer selection changed v1 bytes")
            samples: dict[str, list[float]] = {"legacy": [], "candidate": []}
            for repeat in range(repeats):
                order = ("legacy", "candidate") if repeat % 2 == 0 else ("candidate", "legacy")
                for method in order:
                    started = time.perf_counter()
                    for _ in range(loops):
                        if method == "legacy":
                            legacy_integer_column(values)
                        else:
                            event_blocks._column(values)
                    samples[method].append((time.perf_counter() - started) / loops)
            before = statistics.median(samples["legacy"])
            after = statistics.median(samples["candidate"])
            def legacy_call(current: Sequence[int] = values) -> bytes:
                return legacy_integer_column(current)

            def candidate_call(current: Sequence[Value] = values) -> bytes:
                return event_blocks._column(current)

            legacy_peak = _peak_traced_python_bytes(legacy_call)
            candidate_peak = _peak_traced_python_bytes(candidate_call)
            results[name] = {
                "tag": expected[0], "bytes": len(expected),
                "legacy_seconds": before, "candidate_seconds": after,
                "speedup": before / after,
                "traced_peak_python_bytes": {
                    "legacy": legacy_peak,
                    "candidate": candidate_peak,
                    "legacy_over_candidate": legacy_peak / candidate_peak,
                },
            }
    return {"count": count, "repeats": repeats, "loops": loops,
            "exact_bytes": True, "cases": results,
            "memory_note": (
                "Peak Python allocations are measured in separate calls; input values "
                "are excluded. This is not process RSS and excludes native allocations."
            )}


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=4096)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.count), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
