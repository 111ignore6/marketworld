"""Immutable binary-carry locator segments; research only, not storage authority."""

from __future__ import annotations

import builtins
import heapq
import io
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from hashlib import sha256

from marketworld.storage.packed_locator import PackedLocator, write_locator

MAX_SEQUENCE = (1 << 63) - 1
MAX_ROWS = 10_000_000
MAX_LEVEL = 31


@dataclass(frozen=True, slots=True)
class LocatorSegment:
    first: int
    last: int
    level: int
    packed: PackedLocator

    def rows(self) -> Iterator[tuple[bytes, int]]:
        for fp, seq in self.packed.rows():
            yield fp, self.first + seq - 1

    def candidates(self, fp: bytes, *, limit: int) -> tuple[int, ...]:
        return tuple(self.first + seq - 1 for seq in self.packed.candidates(fp, limit=limit))

    def digest(self) -> bytes:
        h = sha256(b"marketworld-locator-segment-v1\0")
        for value in (self.first, self.last, self.level):
            h.update(value.to_bytes(8, "big"))
        h.update(self.packed.data)
        return h.digest()


def _build(
    first: int, last: int, level: int, rows: Iterable[tuple[bytes, int]], count: int,
    fingerprint_bytes: int,
) -> LocatorSegment:
    if not 1 <= first <= last <= MAX_SEQUENCE or not 0 <= level <= MAX_LEVEL:
        raise ValueError("invalid segment range or level")

    def relative() -> Iterator[tuple[bytes, int]]:
        for fp, seq in rows:
            if type(seq) is not int or not first <= seq <= last:
                raise ValueError("locator sequence outside segment")
            yield fp, seq - first + 1

    target = io.BytesIO()
    write_locator(
        target, relative(), count=count, maximum=last - first + 1,
        fingerprint_bytes=fingerprint_bytes,
    )
    return LocatorSegment(first, last, level, PackedLocator.open(target.getvalue()))


@dataclass(frozen=True, slots=True)
class SegmentedLocator:
    """Binary-carry compaction over contiguous append batches, not individual rows."""

    segments: tuple[LocatorSegment, ...] = ()
    fingerprint_bytes: int = 8

    def __post_init__(self) -> None:
        if type(self.fingerprint_bytes) is not int or self.fingerprint_bytes not in (4, 8):
            raise ValueError("unsupported segmented locator fingerprint width")
        first, level, count = 1, MAX_LEVEL + 1, 0
        for segment in self.segments:
            if (
                segment.first != first or not first <= segment.last <= MAX_SEQUENCE
                or not 0 <= segment.level < level
                or segment.packed.maximum != segment.last - first + 1
                or segment.packed.fingerprint_bytes != self.fingerprint_bytes
            ):
                raise ValueError("invalid segment directory")
            first, level = segment.last + 1, segment.level
            count += segment.packed.count
        if count > MAX_ROWS:
            raise ValueError("segmented locator row budget exceeded")

    @property
    def through(self) -> int:
        return self.segments[-1].last if self.segments else 0

    @property
    def count(self) -> int:
        return sum(s.packed.count for s in self.segments)

    @property
    def bytes(self) -> int:
        return sum(len(s.packed.data) for s in self.segments)

    def append(
        self, last: int, rows: Iterable[tuple[builtins.bytes, int]], *, count: int,
    ) -> tuple[SegmentedLocator, int]:
        """Return a new immutable snapshot and total encoded bytes written.

        Input is strictly sorted, covers exactly the caller's new range, and
        MUST be checked against authoritative evidence separately. Empty ranges
        are allowed. No persisted files are changed here.
        """
        if (
            type(last) is not int or not self.through < last <= MAX_SEQUENCE
            or type(count) is not int or not 0 <= count <= MAX_ROWS - self.count
        ):
            raise ValueError("invalid segment append dimensions")
        current = _build(
            self.through + 1, last, 0, rows, count, self.fingerprint_bytes,
        )
        written = len(current.packed.data)
        remaining = list(self.segments)
        while remaining and remaining[-1].level == current.level:
            left = remaining.pop()
            current = _build(
                left.first, current.last, current.level + 1,
                heapq.merge(left.rows(), current.rows()), left.packed.count + current.packed.count,
                self.fingerprint_bytes,
            )
            written += len(current.packed.data)
        return SegmentedLocator((*remaining, current), self.fingerprint_bytes), written

    def rows(self) -> Iterator[tuple[builtins.bytes, int]]:
        yield from heapq.merge(*(segment.rows() for segment in self.segments))

    def candidates(self, fp: builtins.bytes, *, limit: int = 64) -> tuple[int, ...]:
        if (
            type(fp) is not builtins.bytes or len(fp) != self.fingerprint_bytes
            or type(limit) is not int or not 1 <= limit <= 4096
        ):
            raise ValueError("invalid segmented locator query")
        result: list[int] = []
        for segment in self.segments:
            result.extend(segment.candidates(fp, limit=max(1, limit - len(result))))
            if len(result) > limit:
                raise ValueError("segmented locator collision budget exceeded")
        return tuple(result)

    def contains(self, fp: builtins.bytes, sequence: int, *, limit: int = 4096) -> bool:
        """Check a known key/sequence pair in only its owning immutable segment."""
        if (
            type(fp) is not builtins.bytes or len(fp) != self.fingerprint_bytes
            or type(sequence) is not int or type(limit) is not int
            or not 1 <= limit <= 4096
        ):
            raise ValueError("invalid segmented locator membership query")
        if sequence < 1 or sequence > self.through:
            return False
        low, high = 0, len(self.segments)
        while low < high:
            middle = (low + high) // 2
            if self.segments[middle].last < sequence:
                low = middle + 1
            else:
                high = middle
        if low == len(self.segments) or self.segments[low].first > sequence:
            raise ValueError("segmented locator has a sequence coverage gap")
        segment = self.segments[low]
        return sequence in segment.candidates(fp, limit=limit)


    def candidates_many(
        self, fingerprints: Sequence[builtins.bytes], *, limit: int = 64,
    ) -> tuple[tuple[int, ...], ...]:
        return _candidate_batch(
            self.segments, fingerprints, limit, self.fingerprint_bytes,
        )


def _candidate_batch(
    segments: tuple[LocatorSegment, ...], fingerprints: Sequence[builtins.bytes], limit: int,
    fingerprint_bytes: int,
    include: Callable[[int, builtins.bytes], bool] | None = None,
) -> tuple[tuple[int, ...], ...]:
    """Preserve order, collision limits and the aggregate bound across all segments."""
    if len(fingerprints) > 4096 or type(limit) is not int or not 1 <= limit <= 4096:
        raise ValueError("invalid segmented locator batch")
    probes = tuple(fingerprints)
    if len(probes) > 4096 or fingerprint_bytes not in (4, 8) or any(
        type(fp) is not builtins.bytes or len(fp) != fingerprint_bytes for fp in probes
    ):
        raise ValueError("invalid segmented batch fingerprint")
    results: list[list[int]] = [[] for _ in probes]
    total = 0
    for index, segment in enumerate(segments):
        selected = [
            i for i, fp in enumerate(probes) if include is None or include(index, fp)
        ]
        if not selected:
            continue
        matches = segment.packed.candidates_many([probes[i] for i in selected], limit=limit)
        for i, relative in zip(selected, matches, strict=True):
            if len(results[i]) + len(relative) > limit:
                raise ValueError("segmented locator collision budget exceeded")
            total += len(relative)
            if total > 65536:
                raise ValueError("segmented locator batch result budget exceeded")
            results[i].extend(segment.first + seq - 1 for seq in relative)
    return tuple(tuple(row) for row in results)
