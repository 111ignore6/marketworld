"""Immutable binary-carry locator segments; research only, not storage authority."""

from __future__ import annotations

import builtins
import heapq
import io
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from hashlib import sha256

from marketworld.storage.locator_kernel import native_locator_kernel
from marketworld.storage.packed_locator import PackedLocator, write_locator
from marketworld.storage.stage_profile import profile_stage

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


def _merge_segments(
    segments: Sequence[LocatorSegment], level: int, fingerprint_bytes: int,
) -> LocatorSegment:
    first, last = segments[0].first, segments[-1].last
    kernel = native_locator_kernel()
    if kernel is not None:
        data = kernel.merge_locator_segments(
            [(segment.packed.data, segment.first, segment.last) for segment in segments],
            fingerprint_bytes,
        )
        return LocatorSegment(first, last, level, PackedLocator.open(data))
    return _build(
        first, last, level, heapq.merge(*(segment.rows() for segment in segments)),
        sum(segment.packed.count for segment in segments), fingerprint_bytes,
    )


def _contains_batch(
    segments: tuple[LocatorSegment, ...], queries: Sequence[tuple[bytes, int]],
    limit: int, fingerprint_bytes: int,
) -> tuple[bool, ...]:
    if len(queries) > 4096 or type(limit) is not int or not 1 <= limit <= 4096:
        raise ValueError("invalid segmented locator membership batch")
    probes = tuple(queries)
    if any(
        type(query) is not tuple or len(query) != 2
        or type(query[0]) is not bytes or len(query[0]) != fingerprint_bytes
        or type(query[1]) is not int or query[1] < 1
        for query in probes
    ):
        raise ValueError("invalid segmented locator membership query")
    results = [False] * len(probes)
    owners: dict[int, list[tuple[int, bytes, int]]] = {}
    through = segments[-1].last if segments else 0
    for index, (fingerprint, sequence) in enumerate(probes):
        if sequence > through:
            continue
        low, high = 0, len(segments)
        while low < high:
            middle = (low + high) // 2
            if segments[middle].last < sequence:
                low = middle + 1
            else:
                high = middle
        if low == len(segments) or segments[low].first > sequence:
            raise ValueError("segmented locator has a sequence coverage gap")
        owners.setdefault(low, []).append((index, fingerprint, sequence - segments[low].first + 1))
    for owner, group in owners.items():
        matches = segments[owner].packed.contains_many(
            [(fingerprint, sequence) for _, fingerprint, sequence in group], limit=limit,
        )
        for (index, _, _), match in zip(group, matches, strict=True):
            results[index] = match
    return tuple(results)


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
        with profile_stage("locator_build") as sample:
            current = _build(
                self.through + 1, last, 0, rows, count, self.fingerprint_bytes,
            )
            if sample is not None:
                sample.input_bytes = count * (self.fingerprint_bytes + 8)
                sample.output_bytes = len(current.packed.data)
        written = len(current.packed.data)
        remaining = list(self.segments)
        while remaining and remaining[-1].level == current.level:
            left = remaining.pop()
            with profile_stage("locator_merge") as sample:
                merged = _merge_segments(
                    (left, current), current.level + 1, self.fingerprint_bytes,
                )
                if sample is not None:
                    sample.input_bytes = len(left.packed.data) + len(current.packed.data)
                    sample.output_bytes = len(merged.packed.data)
                current = merged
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
        return segment.packed.contains_many(
            [(fp, sequence - segment.first + 1)], limit=limit,
        )[0]

    def contains_many(
        self, queries: Sequence[tuple[builtins.bytes, int]], *, limit: int = 4096,
    ) -> tuple[bool, ...]:
        return _contains_batch(self.segments, queries, limit, self.fingerprint_bytes)


    def candidates_many(
        self, fingerprints: Sequence[builtins.bytes], *, limit: int = 64,
    ) -> tuple[tuple[int, ...], ...]:
        return _candidate_batch(
            self.segments, fingerprints, limit, self.fingerprint_bytes,
        )


@dataclass(frozen=True, slots=True)
class KWaySegmentedLocator:
    """Isolated fixed-fanout compaction candidate; V13 remains binary carry."""

    segments: tuple[LocatorSegment, ...] = ()
    fingerprint_bytes: int = 8
    fanout: int = 8

    def __post_init__(self) -> None:
        if type(self.fingerprint_bytes) is not int or self.fingerprint_bytes not in (4, 8):
            raise ValueError("unsupported segmented locator fingerprint width")
        if type(self.fanout) is not int or self.fanout not in (4, 8, 16):
            raise ValueError("unsupported locator compaction fanout")
        first, previous_level, count = 1, MAX_LEVEL + 1, 0
        level_counts: dict[int, int] = {}
        for segment in self.segments:
            level_counts[segment.level] = level_counts.get(segment.level, 0) + 1
            if (
                segment.first != first or not first <= segment.last <= MAX_SEQUENCE
                or not 0 <= segment.level <= previous_level
                or level_counts[segment.level] >= self.fanout
                or segment.packed.maximum != segment.last - first + 1
                or segment.packed.fingerprint_bytes != self.fingerprint_bytes
            ):
                raise ValueError("invalid k-way segment directory")
            first, previous_level = segment.last + 1, segment.level
            count += segment.packed.count
        if count > MAX_ROWS:
            raise ValueError("segmented locator row budget exceeded")

    @property
    def through(self) -> int:
        return self.segments[-1].last if self.segments else 0

    @property
    def count(self) -> int:
        return sum(segment.packed.count for segment in self.segments)

    @property
    def bytes(self) -> int:
        return sum(len(segment.packed.data) for segment in self.segments)

    def append(
        self, last: int, rows: Iterable[tuple[builtins.bytes, int]], *, count: int,
    ) -> tuple[KWaySegmentedLocator, int]:
        """Append one immutable batch and merge a full fanout of equal-tier segments."""
        if (
            type(last) is not int or not self.through < last <= MAX_SEQUENCE
            or type(count) is not int or not 0 <= count <= MAX_ROWS - self.count
        ):
            raise ValueError("invalid segment append dimensions")
        with profile_stage("locator_build") as sample:
            current = _build(
                self.through + 1, last, 0, rows, count, self.fingerprint_bytes,
            )
            if sample is not None:
                sample.input_bytes = count * (self.fingerprint_bytes + 8)
                sample.output_bytes = len(current.packed.data)
        written = len(current.packed.data)
        remaining = list(self.segments)
        while True:
            trailing = 1
            for segment in reversed(remaining):
                if segment.level != current.level:
                    break
                trailing += 1
            if trailing < self.fanout:
                break
            popped = [remaining.pop() for _ in range(self.fanout - 1)]
            inputs = [*reversed(popped), current]
            with profile_stage("locator_merge") as sample:
                merged = _merge_segments(
                    inputs, current.level + 1, self.fingerprint_bytes,
                )
                if sample is not None:
                    sample.input_bytes = sum(
                        len(segment.packed.data) for segment in inputs
                    )
                    sample.output_bytes = len(merged.packed.data)
                current = merged
            written += len(current.packed.data)
        snapshot = KWaySegmentedLocator(
            (*remaining, current), self.fingerprint_bytes, self.fanout,
        )
        return snapshot, written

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
        return segment.packed.contains_many(
            [(fp, sequence - segment.first + 1)], limit=limit,
        )[0]

    def contains_many(
        self, queries: Sequence[tuple[builtins.bytes, int]], *, limit: int = 4096,
    ) -> tuple[bool, ...]:
        return _contains_batch(self.segments, queries, limit, self.fingerprint_bytes)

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
