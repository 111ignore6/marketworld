"""Versioned immutable equity checkpoint deltas.

The durable carrier is a checkpoint marker, not a disposable checkpoint blob.
A prefix commitment covers every sample exactly once, in tick-major order.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from marketworld.evaluation.metrics import EquityPoint
from marketworld.runs.checkpoint import CheckpointError
from marketworld.runs.experiment import MAX_EQUITY_SAMPLES, EquitySample

FORMAT = "marketworld-equity-history-v1"
EMPTY_HASH = sha256(FORMAT.encode()).hexdigest()
MAX_RAW = 16 * 1024 * 1024
# The normal sealed range has an 8 MiB input budget shared by all its rows.
# This explicit prototype rejects an overlarge delta, rather than writing
# a single marker which that storage layout may be unable to seal.
MAX_MARKER_TEXT = 512 * 1024
HEX = re.compile(r"[0-9a-f]{64}")


def canonical(data: object) -> bytes:
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def _int(value: object, name: str, minimum: int | None = None) -> int:
    if type(value) is not int or (minimum is not None and value < minimum):
        raise CheckpointError(f"invalid equity history {name}")
    return value


def _digest(value: object) -> str:
    if not isinstance(value, str) or HEX.fullmatch(value) is None:
        raise CheckpointError("invalid equity history digest")
    return value


@dataclass(frozen=True)
class EquityPrefix:
    ticks: int = 0
    digest: str = EMPTY_HASH

    def record(self) -> dict[str, object]:
        return {"format": FORMAT, "ticks": self.ticks, "digest": self.digest}


def expected_ticks(now: int, interval: int | None, completed: bool) -> int:
    if type(now) is not int or now < 0 or type(interval) is not int or interval <= 0:
        raise CheckpointError("external equity history requires active sampling")
    if completed:
        return now // interval + 1
    # Tick zero is sampled at start; other samples close strictly before now.
    return max(1, (now + interval - 1) // interval)


def _roster_hash(roster: tuple[str, ...]) -> str:
    if roster != tuple(sorted(set(roster))) or any(not p for p in roster):
        raise CheckpointError("invalid equity history roster")
    return sha256(canonical(roster)).hexdigest()


def _sample_rows(
    samples: dict[str, list[EquitySample]],
    roster: tuple[str, ...],
    first: int,
    interval: int | None,
) -> list[list[list[int]]]:
    if interval is None:
        if samples or first:
            raise CheckpointError("equity history exists while disabled")
        return []
    if not samples:
        if first:
            raise CheckpointError("equity history shrank")
        return []
    if set(samples) != set(roster) or not roster:
        raise CheckpointError("equity history roster differs")
    count = len(samples[roster[0]])
    if (
        first > count
        or count * len(roster) > MAX_EQUITY_SAMPLES
        or any(len(samples[p]) != count for p in roster)
    ):
        raise CheckpointError("equity history sample count differs")
    rows = []
    for index in range(first, count):
        row = []
        for participant in roster:
            sample = samples[participant][index]
            if sample.point.tick != index * interval:
                raise CheckpointError("equity history tick discontinuity")
            row.append(
                [
                    _int(sample.point.equity_minor, "equity"),
                    _int(sample.market_revision, "revision", 0),
                ]
            )
        rows.append(row)
    return rows


def _scope(
    prefix: EquityPrefix,
    roster: tuple[str, ...],
    interval: int | None,
    end: int,
    base_sequence: int,
    base_hash: str,
    raw_hash: str,
    raw_bytes: int,
) -> dict[str, object]:
    return {
        "format": FORMAT,
        "previous": prefix.digest,
        "first_tick_index": prefix.ticks,
        "end_tick_index": end,
        "roster_sha256": _roster_hash(roster),
        "interval": interval,
        "base_sequence": base_sequence,
        "base_hash": base_hash,
        "raw_sha256": raw_hash,
        "raw_bytes": raw_bytes,
    }


def create_delta(
    samples: dict[str, list[EquitySample]],
    prefix: EquityPrefix,
    roster: tuple[str, ...],
    interval: int | None,
    base_sequence: int,
    base_hash: str,
) -> tuple[dict[str, object], EquityPrefix]:
    import zstandard

    rows = _sample_rows(samples, roster, prefix.ticks, interval)
    raw = canonical(rows)
    if len(raw) > MAX_RAW:
        raise CheckpointError("equity history delta exceeds raw budget")
    end = prefix.ticks + len(rows)
    scope = _scope(
        prefix,
        roster,
        interval,
        end,
        base_sequence,
        _digest(base_hash),
        sha256(raw).hexdigest(),
        len(raw),
    )
    digest = sha256(canonical(scope)).hexdigest()
    compressed = zstandard.ZstdCompressor(level=3, write_checksum=True).compress(raw)
    text = base64.b64encode(compressed).decode("ascii")
    if len(text) > MAX_MARKER_TEXT:
        raise CheckpointError("equity history delta exceeds marker budget")
    return {**scope, "digest": digest, "zstd_base64": text}, EquityPrefix(end, digest)


def decode_delta(
    marker: object,
    prefix: EquityPrefix,
    roster: tuple[str, ...],
    interval: int | None,
    base_sequence: int,
    base_hash: str,
) -> tuple[list[list[list[int]]], EquityPrefix]:
    import zstandard

    if not isinstance(marker, dict):
        raise CheckpointError("missing equity history delta")
    end = _int(marker.get("end_tick_index"), "end index", prefix.ticks)
    raw_bytes = _int(marker.get("raw_bytes"), "raw bytes", 2)
    raw_hash = _digest(marker.get("raw_sha256"))
    scope = _scope(
        prefix, roster, interval, end, base_sequence, _digest(base_hash), raw_hash, raw_bytes
    )
    digest = sha256(canonical(scope)).hexdigest()
    text = marker.get("zstd_base64")
    if (
        set(marker) != set(scope) | {"digest", "zstd_base64"}
        or canonical({k: marker[k] for k in scope}) != canonical(scope)
        or marker.get("digest") != digest
        or raw_bytes > MAX_RAW
        or not isinstance(text, str)
        or len(text) > MAX_MARKER_TEXT
        or end * len(roster) > MAX_EQUITY_SAMPLES
        or (interval is None and end != 0)
        or (not roster and end != 0)
    ):
        raise CheckpointError("equity history delta scope differs")
    try:
        compressed = base64.b64decode(text, validate=True)
        if base64.b64encode(compressed).decode("ascii") != text:
            raise CheckpointError("noncanonical equity history encoding")
        parameters = zstandard.get_frame_parameters(compressed)
        if parameters.window_size > MAX_RAW or parameters.content_size != raw_bytes:
            raise CheckpointError("equity history window exceeds budget")
        raw = zstandard.ZstdDecompressor(max_window_size=MAX_RAW // 1024).decompress(
            compressed,
            max_output_size=raw_bytes,
            allow_extra_data=False,
        )
        if len(raw) != raw_bytes or sha256(raw).hexdigest() != raw_hash:
            raise CheckpointError("equity history delta digest differs")
        rows: Any = json.loads(raw)
        if canonical(rows) != raw:
            raise CheckpointError("noncanonical equity history payload")
    except (binascii.Error, ValueError, UnicodeError, zstandard.ZstdError) as exc:
        raise CheckpointError("invalid equity history compressed payload") from exc
    if not isinstance(rows, list) or len(rows) != end - prefix.ticks:
        raise CheckpointError("equity history delta row count differs")
    for row in rows:
        if not isinstance(row, list) or len(row) != len(roster):
            raise CheckpointError("equity history delta roster count differs")
        for cell in row:
            if not isinstance(cell, list) or len(cell) != 2:
                raise CheckpointError("invalid equity history sample")
            _int(cell[0], "equity")
            _int(cell[1], "revision", 0)
    return rows, EquityPrefix(end, digest)


def append_rows(
    samples: dict[str, list[EquitySample]],
    rows: list[list[list[int]]],
    roster: tuple[str, ...],
    interval: int | None,
    prefix: EquityPrefix,
) -> None:
    if not rows:
        return
    if interval is None or not roster:
        raise CheckpointError("equity history sampling disabled")
    if not samples:
        samples.update({p: [] for p in roster})
    if any(len(samples[p]) != prefix.ticks for p in roster):
        raise CheckpointError("equity history prefix length differs")
    for index, row in enumerate(rows, prefix.ticks):
        for participant, cell in zip(roster, row, strict=True):
            samples[participant].append(
                EquitySample(
                    EquityPoint(index * interval, cell[0]),
                    cell[1],
                )
            )


def verify_live_delta(
    marker: object,
    samples: dict[str, list[EquitySample]],
    prefix: EquityPrefix,
    roster: tuple[str, ...],
    interval: int | None,
    base_sequence: int,
    base_hash: str,
) -> EquityPrefix:
    rows, next_prefix = decode_delta(marker, prefix, roster, interval, base_sequence, base_hash)
    if rows != _sample_rows(samples, roster, prefix.ticks, interval):
        raise CheckpointError("equity history delta differs from replayed samples")
    return next_prefix
