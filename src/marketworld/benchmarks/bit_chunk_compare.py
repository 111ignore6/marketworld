"""Byte-exact comparison of bounded integer chunks and legacy scalar bit loops."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections.abc import Sequence
from random import Random
from typing import Any
from unittest.mock import patch

from marketworld.storage import event_blocks
from marketworld.storage.event_blocks import Reader, _pack, _unpack


def scalar_pack(values: Sequence[int], width: int) -> bytes:
    if width == 0:
        return b""
    output = bytearray()
    acc = used = 0
    for value in values:
        acc |= value << used
        used += width
        while used >= 8:
            output.append(acc & 255)
            acc >>= 8
            used -= 8
    if used:
        output.append(acc)
    return bytes(output)


def scalar_unpack(raw: bytes, count: int, width: int) -> list[int]:
    if width == 0:
        return [0] * count
    values: list[int] = []
    acc = used = pos = 0
    mask = (1 << width) - 1
    for _ in range(count):
        while used < width:
            acc |= raw[pos] << used
            pos += 1
            used += 8
        values.append(acc & mask)
        acc >>= width
        used -= width
    if acc:
        raise ValueError("nonzero padding bits")
    return values


def compare(count: int = 16384, repeats: int = 7) -> dict[str, Any]:
    if not 1 <= count <= 16384 or not 1 <= repeats <= 20:
        raise ValueError("invalid bit kernel sample")
    rng = Random(42)
    rows = []
    with patch.object(event_blocks, "native_kernel", return_value=None):
        for width in (1, 2, 4, 8, 12, 16, 24, 32, 48, 64, 65):
            values = [rng.getrandbits(width) for _ in range(count)]
            expected = scalar_pack(values, width)
            timings: dict[str, list[float]] = {
                "scalar_pack": [], "chunk_pack": [], "scalar_unpack": [], "chunk_unpack": [],
            }
            methods = tuple(timings)
            for index in range(repeats):
                for name in methods if index % 2 == 0 else tuple(reversed(methods)):
                    started = time.perf_counter()
                    if name == "scalar_pack":
                        encoded = scalar_pack(values, width)
                    elif name == "chunk_pack":
                        encoded = _pack(values, width)
                    elif name == "scalar_unpack":
                        decoded = scalar_unpack(expected, count, width)
                    else:
                        reader = Reader(expected)
                        decoded = _unpack(reader, count, width)
                        reader.finish()
                    timings[name].append(time.perf_counter() - started)
                    if name.endswith("_pack"):
                        if encoded != expected:
                            raise RuntimeError("bit packing bytes differ")
                    elif decoded != values:
                        raise RuntimeError("decoded values differ")
            medians = {name: statistics.median(samples) for name, samples in timings.items()}
            rows.append({
                "width": width, "encoded_bytes": len(expected), "median_seconds": medians,
                "pack_speedup": medians["scalar_pack"] / medians["chunk_pack"],
                "unpack_speedup": medians["scalar_unpack"] / medians["chunk_unpack"],
            })
    return {
        "values_per_sample": count, "repeats": repeats, "exact_bytes_and_values": True,
        "widths": rows, "scope": "Python fallback bit kernel only; native disabled",
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=16384)
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.count, args.repeats), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
