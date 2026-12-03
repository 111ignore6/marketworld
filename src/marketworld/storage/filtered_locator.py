"""Opt-in ephemeral query accelerator; filters are rebuilt, never trusted from disk."""

from __future__ import annotations

from collections.abc import Sequence

from marketworld.storage.locator_filter import BlockedBloom
from marketworld.storage.segmented_locator import SegmentedLocator, _candidate_batch


class FilteredLocator:
    """Build filters directly from an admitted snapshot; positives remain exact probes."""

    __slots__ = ("_snapshot", "_filters")

    def __init__(self, snapshot: SegmentedLocator) -> None:
        self._snapshot = snapshot
        self._filters = tuple(
            BlockedBloom.build(segment.rows(), count=segment.packed.count)
            if segment.packed.count >= 128 else None
            for segment in snapshot.segments
        )

    @property
    def filter_bytes(self) -> int:
        return sum(len(f.bits) for f in self._filters if f is not None)

    def candidates(self, fp: bytes, *, limit: int = 64) -> tuple[int, ...]:
        if (
            type(fp) is not bytes or len(fp) != 8
            or type(limit) is not int or not 1 <= limit <= 4096
        ):
            raise ValueError("invalid filtered locator query")
        result: list[int] = []
        for segment, bloom in zip(self._snapshot.segments, self._filters, strict=True):
            if bloom is not None and not bloom.may_contain(fp):
                continue
            result.extend(segment.candidates(fp, limit=max(1, limit - len(result))))
            if len(result) > limit:
                raise ValueError("filtered locator collision budget exceeded")
        return tuple(result)


    def candidates_many(
        self, fingerprints: Sequence[bytes], *, limit: int = 64,
    ) -> tuple[tuple[int, ...], ...]:
        def include(index: int, fp: bytes) -> bool:
            bloom = self._filters[index]
            return bloom is None or bloom.may_contain(fp)

        return _candidate_batch(
            self._snapshot.segments, fingerprints, limit,
            self._snapshot.fingerprint_bytes, include,
        )
