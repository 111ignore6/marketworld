"""Immutable binary-carry locator segments; research only, not storage authority."""

from __future__ import annotations

import heapq
import io
from collections.abc import Iterable, Iterator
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
) -> LocatorSegment:
    if not 1 <= first <= last <= MAX_SEQUENCE or not 0 <= level <= MAX_LEVEL:
        raise ValueError("invalid segment range or level")

    def relative() -> Iterator[tuple[bytes, int]]:
        for fp, seq in rows:
            if type(seq) is not int or not first <= seq <= last:
                raise ValueError("locator sequence outside segment")
            yield fp, seq - first + 1

    target = io.BytesIO()
    write_locator(target, relative(), count=count, maximum=last - first + 1)
    return LocatorSegment(first, last, level, PackedLocator.open(target.getvalue()))


@dataclass(frozen=True, slots=True)
class SegmentedLocator:
    """Binary-carry compaction over contiguous append batches, not individual rows."""

    segments: tuple[LocatorSegment, ...] = ()

    def __post_init__(self) -> None:
        first, level, count = 1, MAX_LEVEL + 1, 0
        for segment in self.segments:
            if (
                segment.first != first or not first <= segment.last <= MAX_SEQUENCE
                or not 0 <= segment.level < level
                or segment.packed.maximum != segment.last - first + 1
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
        self, last: int, rows: Iterable[tuple[bytes, int]], *, count: int,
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
        current = _build(self.through + 1, last, 0, rows, count)
        written = len(current.packed.data)
        remaining = list(self.segments)
        while remaining and remaining[-1].level == current.level:
            left = remaining.pop()
            current = _build(
                left.first, current.last, current.level + 1,
                heapq.merge(left.rows(), current.rows()), left.packed.count + current.packed.count,
            )
            written += len(current.packed.data)
        return SegmentedLocator((*remaining, current)), written

    def rows(self) -> Iterator[tuple[bytes, int]]:
        yield from heapq.merge(*(segment.rows() for segment in self.segments))

    def candidates(self, fp: bytes, *, limit: int = 64) -> tuple[int, ...]:
        if (
            type(fp) is not bytes or len(fp) != 8
            or type(limit) is not int or not 1 <= limit <= 4096
        ):
            raise ValueError("invalid segmented locator query")
        result: list[int] = []
        for segment in self.segments:
            result.extend(segment.candidates(fp, limit=max(1, limit - len(result))))
            if len(result) > limit:
                raise ValueError("segmented locator collision budget exceeded")
        return tuple(result)
