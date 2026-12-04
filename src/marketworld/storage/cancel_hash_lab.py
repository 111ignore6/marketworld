"""Isolated reversible cancel-hash compaction; not a persisted range format."""

from __future__ import annotations

from typing import cast

from marketworld.storage.event_blocks import Row
from marketworld.storage.sealed_range import SealError, _request_hash_for_compact_payload

# The existing compact-submit range uses b"\x02" for reconstructed hashes.
# Keep a distinct marker so both transforms can compose without ambiguity.
_MARKER = b"\x03"


def compact_cancel_hashes(rows: list[Row]) -> tuple[list[Row], int]:
    """Omit only hashes that exactly match the hash of their original payload."""
    output: list[Row] = []
    count = 0
    for row in rows:
        if row[6] == _MARKER:
            raise SealError("source request hash collides with cancel hash marker")
        if (
            row[3] == "cancel_order" and type(row[13]) is int and row[13] == 4
            and isinstance(row[6], bytes) and isinstance(row[7], str)
            and isinstance(row[8], bytes)
            and row[6] == _request_hash_for_compact_payload(row[3], row[7], row[8], row[13])
        ):
            values = list(row)
            values[6] = _MARKER
            row = cast(Row, tuple(values))
            count += 1
        output.append(row)
    return output, count


def expand_cancel_hashes(rows: list[Row]) -> list[Row]:
    """Reconstruct marked hashes, rejecting markers on unsupported events."""
    output: list[Row] = []
    for row in rows:
        if row[6] == _MARKER:
            if (
                row[3] != "cancel_order" or type(row[13]) is not int or row[13] != 4
                or not isinstance(row[7], str) or not isinstance(row[8], bytes)
            ):
                raise SealError("invalid cancel hash marker")
            values = list(row)
            values[6] = _request_hash_for_compact_payload(row[3], row[7], row[8], row[13])
            row = cast(Row, tuple(values))
        output.append(row)
    return output
