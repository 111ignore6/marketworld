"""Bounded session-local semantic audit summaries for sealed evidence.

A hit requires rehashing ALL current compressed bytes and metadata. This is
not an external rollback anchor, nor an O(delta) disk audit. Locator mappings
and collisions must be checked anew by the caller. No persisted certificate.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import cast

from marketworld.storage.event_blocks import Row
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.sealed_range import RangeBlock, SealError, _digest, decode_range

MAX_SUMMARIES = 256
MAX_SUMMARY_ROWS = 65536
MAX_SUMMARY_BYTES = 8 * 1024 * 1024

type EventCheck = Callable[[Row, tuple[Row, ...], bytes | None], bool]


@dataclass(frozen=True, slots=True)
class AuditSummary:
    first: int
    last: int
    digest: bytes
    head: bytes
    keys: tuple[tuple[str, str, int], ...]
    registrations: tuple[tuple[int, str], ...]
    marker: int | None
    weight: int

    @property
    def rows(self) -> int:
        return self.last - self.first + 1


class SealAuditCache:
    """Admission-bounded prefix cache; sequential scans do not evict the prefix."""

    def __init__(self) -> None:
        self._entries: dict[tuple[str, int, int], AuditSummary] = {}
        self.rows = 0
        self.bytes = 0
        self.hits = 0
        self.misses = 0
        self.reused_rows = 0
        self.verified_rows = 0
        self.digest_bytes = 0
        self.budget_rejections = 0

    def _summarize(
        self, reader: EvidenceReader, block: RangeBlock, check: EventCheck,
    ) -> AuditSummary:
        key = (reader.run_id, reader.version, block.first_sequence)
        old = self._entries.get(key)
        if old is not None:
            # The stored digest is untrusted. Hash the actual current bytes.
            # Equality to the independently verified digest binds every field.
            if block.digest == old.digest:
                self.digest_bytes += len(block.timeline) + len(block.trades)
            if block.digest == old.digest and _digest(block) == old.digest:
                self.hits += 1
                self.reused_rows += old.rows
                return old
            del self._entries[key]
            self.rows -= old.rows
            self.bytes -= old.weight
        timeline, trades = decode_range(block)
        previous = block.previous_hash
        keys: list[tuple[str, str, int]] = []
        registrations: list[tuple[int, str]] = []
        marker = None
        weight = 128
        for raw, fills in reader._join(timeline, trades):
            sequence = cast(int, raw[1])
            if not check(raw, fills, previous):
                raise SealError("invalid sealed semantic event hash")
            if raw[3] == "checkpoint_created":
                marker = sequence
            if raw[3] == "participant_registered":
                if not isinstance(raw[4], str) or not raw[4]:
                    raise SealError("invalid registration identity")
                registrations.append((sequence, raw[4]))
                weight += 16 + len(raw[4].encode("utf-8"))
            if raw[4] is not None and raw[5] is not None:
                if not isinstance(raw[4], str) or not isinstance(raw[5], str):
                    raise SealError("invalid sealed identity")
                keys.append((raw[4], raw[5], sequence))
                weight += 24 + len(raw[4].encode("utf-8")) + len(raw[5].encode("utf-8"))
            previous = cast(bytes, raw[12])
        if previous != block.head_hash:
            raise SealError("sealed semantic head differs")
        summary = AuditSummary(
            block.first_sequence, block.last_sequence, block.digest, block.head_hash,
            tuple(keys), tuple(registrations), marker, weight,
        )
        self.misses += 1
        self.verified_rows += summary.rows
        # Budget is logical identity bytes/rows, not an RSS estimate.
        if (
            len(self._entries) < MAX_SUMMARIES
            and self.rows + summary.rows <= MAX_SUMMARY_ROWS
            and self.bytes + summary.weight <= MAX_SUMMARY_BYTES
        ):
            self._entries[key] = summary
            self.rows += summary.rows
            self.bytes += summary.weight
        else:
            self.budget_rejections += 1
        return summary

    def summaries(self, reader: EvidenceReader, check: EventCheck) -> Iterator[AuditSummary]:
        expected = 1
        previous: bytes | None = None
        if reader.prefix:
            for block in reader._blocks(1, reader.prefix):
                if (
                    block.run_id != reader.run_id or block.first_sequence != expected
                    or not expected <= block.last_sequence <= reader.prefix
                    or block.previous_hash != previous
                ):
                    raise SealError("invalid sealed audit coverage")
                summary = self._summarize(reader, block, check)
                yield summary
                expected = summary.last + 1
                previous = summary.head
        if expected != reader.prefix + 1 or previous != reader.prefix_hash:
            raise SealError("sealed audit prefix differs")
