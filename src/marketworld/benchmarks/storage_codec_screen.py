"""Compare lossless cold block codecs on an existing V13 research database.

This offline screen never writes to or changes the source database. It measures
compressed event payloads only; candidates are not persisted format choices.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.metadata
import json
import lzma
import sqlite3
import time
from collections.abc import Callable, Sequence
from contextlib import closing
from pathlib import Path
from typing import Any, cast

from marketworld.storage.event_blocks import MAX_RAW, decompress
from marketworld.storage.sealed_range import RangeBlock, SealError, decode_range

type Encoder = Callable[[bytes], bytes]
type Decoder = Callable[[bytes, int], bytes]
MAX_SCREEN_RAW_BYTES = 256 * 1024 * 1024


def _zstd(level: int) -> tuple[Encoder, Decoder]:
    module = importlib.import_module("zstandard")
    compressor = module.ZstdCompressor(level=level)
    decompressor = module.ZstdDecompressor(max_window_size=MAX_RAW // 1024)

    def encode(data: bytes) -> bytes:
        return bytes(compressor.compress(data))

    def decode(data: bytes, expected: int) -> bytes:
        return bytes(decompressor.decompress(
            data, max_output_size=expected, allow_extra_data=False,
        ))

    return encode, decode


def _brotli() -> tuple[Encoder, Decoder] | None:
    try:
        module: Any = importlib.import_module("brotli")
    except ImportError:
        return None

    def encode(data: bytes) -> bytes:
        return bytes(module.compress(data, quality=11))

    def decode(data: bytes, expected: int) -> bytes:
        result = bytes(module.decompress(data))
        if len(result) != expected:
            raise ValueError("Brotli decoded length differs")
        return result

    return encode, decode


def _xz() -> tuple[Encoder, Decoder]:
    def encode(data: bytes) -> bytes:
        return lzma.compress(
            data, format=lzma.FORMAT_XZ,
            preset=9 | lzma.PRESET_EXTREME,
        )

    def decode(data: bytes, expected: int) -> bytes:
        decoder = lzma.LZMADecompressor(
            format=lzma.FORMAT_XZ, memlimit=max(64 * 1024 * 1024, MAX_RAW * 2),
        )
        result = decoder.decompress(data, max_length=expected + 1)
        if not decoder.eof or decoder.unused_data or len(result) != expected:
            raise ValueError("XZ decoded frame or length differs")
        return result

    return encode, decode


def _file_sha256(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _payloads(database: Path) -> tuple[list[bytes], str, int, int]:
    fields = (
        "version,run_id,first_sequence,last_sequence,previous_hash,head_hash,"
        "codec,timeline_count,trade_count,timeline_raw_bytes,trades_raw_bytes,"
        "timeline,trades,digest"
    )
    raw_payloads: list[bytes] = []
    expected_first = 1
    previous_head: bytes | None = None
    common_codec: str | None = None
    block_count = 0
    stored_payload_bytes = 0
    raw_payload_bytes = 0

    def keep(payload: bytes) -> None:
        nonlocal raw_payload_bytes
        if len(payload) > MAX_RAW or raw_payload_bytes + len(payload) > MAX_SCREEN_RAW_BYTES:
            raise ValueError("codec screen raw-payload memory budget exceeded")
        raw_payloads.append(payload)
        raw_payload_bytes += len(payload)

    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        if int(db.execute("PRAGMA user_version").fetchone()[0]) != 13:
            raise ValueError("codec screen requires a V13 research database")
        for row in db.execute(
            f"SELECT {fields} FROM sealed_blocks ORDER BY first_sequence"
        ):
            block = RangeBlock(*row)
            if (
                block.first_sequence != expected_first
                or block.previous_hash != previous_head
            ):
                raise SealError("source block ranges are not contiguous")
            decode_range(block)
            stored_payload_bytes += len(block.timeline) + len(block.trades)
            keep(decompress(
                block.timeline, block.codec, block.timeline_raw_bytes,
            ))
            if block.trades:
                keep(decompress(
                    block.trades, block.codec, block.trades_raw_bytes,
                ))
            if common_codec is None:
                common_codec = block.codec
            elif block.codec != common_codec:
                raise ValueError("source database mixes block codecs")
            block_count += 1
            expected_first = block.last_sequence + 1
            previous_head = block.head_hash
    if block_count == 0 or common_codec is None:
        raise ValueError("source database has no sealed event blocks")
    return raw_payloads, common_codec, block_count, stored_payload_bytes


def _measure(
    raw_payloads: Sequence[bytes], encoder: Encoder, decoder: Decoder, repeats: int,
) -> dict[str, object]:
    encoded_sizes: list[int] = []
    encode_seconds: list[float] = []
    decode_seconds: list[float] = []
    for _ in range(repeats):
        started = time.perf_counter()
        encoded = [encoder(raw) for raw in raw_payloads]
        encode_seconds.append(time.perf_counter() - started)
        if any(
            decoder(stored, len(raw)) != raw
            for raw, stored in zip(raw_payloads, encoded, strict=True)
        ):
            raise ValueError("codec candidate changed a raw event payload")
        started = time.perf_counter()
        decoded = [
            decoder(stored, len(raw))
            for raw, stored in zip(raw_payloads, encoded, strict=True)
        ]
        decode_seconds.append(time.perf_counter() - started)
        if decoded != list(raw_payloads):
            raise ValueError("codec candidate failed exact round-trip")
        encoded_sizes.append(sum(map(len, encoded)))
    return {
        "payload_bytes": min(encoded_sizes),
        "repeat_payload_bytes": encoded_sizes,
        "median_encode_seconds": sorted(encode_seconds)[repeats // 2],
        "median_decode_seconds": sorted(decode_seconds)[repeats // 2],
        "exact_round_trip": True,
    }


def run_codec_screen(database: Path, repeats: int = 3) -> dict[str, object]:
    if type(repeats) is not int or not 1 <= repeats <= 9:
        raise ValueError("repeats must be between 1 and 9")
    source = database.resolve(strict=True)
    source_hash = _file_sha256(source)
    payloads, source_codec, blocks, source_stored_payload_bytes = _payloads(source)
    raw_bytes = sum(map(len, payloads))
    source_bytes = source.stat().st_size
    methods: dict[str, tuple[Encoder, Decoder]] = {
        "zstd19": _zstd(19),
        "zstd22": _zstd(22),
        "xz9_extreme": _xz(),
    }
    brotli = _brotli()
    if brotli is not None:
        methods["brotli11"] = brotli

    results = {
        name: _measure(payloads, encoder, decoder, repeats)
        for name, (encoder, decoder) in methods.items()
    }
    baseline_bytes = cast(int, results["zstd19"]["payload_bytes"])
    for result in results.values():
        payload_bytes = cast(int, result["payload_bytes"])
        result["payload_saving_vs_zstd19"] = (
            (baseline_bytes - payload_bytes) / baseline_bytes
        )
        # A projection only: SQLite page reflow and freelist effects are not
        # measured by recompressing the existing immutable payloads.
        result["projected_database_bytes_at_fixed_overhead"] = (
            source_bytes - source_stored_payload_bytes + payload_bytes
        )
    if _file_sha256(source) != source_hash:
        raise RuntimeError("source database changed during codec screen")
    versions = {"zstandard": importlib.metadata.version("zstandard")}
    if brotli is not None:
        try:
            versions["brotli"] = importlib.metadata.version("Brotli")
        except importlib.metadata.PackageNotFoundError:
            versions["brotli"] = "installed; distribution version unavailable"
    return {
        "schema": "marketworld-sealed-codec-screen-v1",
        "source": "caller-specified synthetic V13 research database",
        "source_sha256": source_hash,
        "source_database_bytes": source_bytes,
        "source_block_codec": source_codec,
        "sealed_blocks": blocks,
        "compressed_payloads": len(payloads),
        "raw_payload_bytes": raw_bytes,
        "raw_payload_memory_budget_bytes": MAX_SCREEN_RAW_BYTES,
        "source_compressed_payload_bytes": source_stored_payload_bytes,
        "zstd19_recompressed_payload_bytes": baseline_bytes,
        "repeats": repeats,
        "software_versions": versions,
        "methods": results,
        "source_unchanged": True,
        "scope": (
            "Bounded lossless codec screen over validated V13 sealed payloads; "
            "not a persisted database rebuild or end-to-end recovery benchmark."
        ),
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--json-output", required=True, type=Path)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    report = run_codec_screen(args.database, args.repeats)
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8",
    )


if __name__ == "__main__":
    main()
