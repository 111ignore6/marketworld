"""Opt-in V10 sealed lookup through a fully admitted segmented locator."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path

from marketworld.storage.action_locator import FINGERPRINT_VERSION, action_fingerprint
from marketworld.storage.evidence_reader import (
    MAX_COLLISION_BUCKET,
    EvidenceReader,
    _locator_query_error,
)
from marketworld.storage.filtered_locator import FilteredLocator
from marketworld.storage.hybrid_recovery import _recover_hybrid
from marketworld.storage.incremental_anchor import _scan_verified_frontier, decode_anchor
from marketworld.storage.sealed_range import SealError
from marketworld.storage.segmented_locator import SegmentedLocator

_SQL = (
    "SELECT fingerprint,sequence FROM sealed_action_fingerprints "
    "WHERE run_id=? ORDER BY fingerprint,sequence"
)


@dataclass(frozen=True, slots=True)
class VerifiedLocator:
    """Session-scoped sealed lookup; never a hot-action lookup or writer."""

    snapshot: SegmentedLocator
    _reader: EvidenceReader
    _filtered: FilteredLocator | None = None

    @property
    def filter_bytes(self) -> int:
        return self._filtered.filter_bytes if self._filtered is not None else 0

    def sealed_action_sequence(self, participant_id: str, action_id: str) -> int | None:
        if not self._reader.db.in_transaction:
            raise SealError("verified locator requires its original snapshot")
        fp = action_fingerprint(participant_id, action_id)
        match = None
        locator = self._filtered if self._filtered is not None else self.snapshot
        try:
            candidates = locator.candidates(fp, limit=MAX_COLLISION_BUCKET)
        except ValueError as exc:
            raise _locator_query_error(exc) from exc
        for sequence in candidates:
            row = self._reader.timeline_at(sequence)
            if (
                row is None or not isinstance(row[4], str) or not isinstance(row[5], str)
                or action_fingerprint(row[4], row[5]) != fp
            ):
                raise SealError("packed locator candidate differs from original evidence")
            if row[4:6] == (participant_id, action_id):
                if match is not None:
                    raise SealError("duplicate exact packed locator identity")
                match = sequence
        return match


    def sealed_action_sequences(
        self, keys: Sequence[tuple[str, str]],
    ) -> tuple[int | None, ...]:
        """Exact sealed-only identity batch; decode candidate blocks in sequence order."""
        if not self._reader.db.in_transaction:
            raise SealError("verified locator requires its original snapshot")
        if len(keys) > 512:
            raise SealError("verified lookup batch exceeds key budget")
        ordered = tuple(keys)
        if len(ordered) > 512 or any(
            type(key) is not tuple or len(key) != 2 or any(
                type(value) is not str or len(value.encode("utf-8")) > 4096 for value in key
            ) for key in ordered
        ):
            raise SealError("invalid verified lookup batch key")
        # Deduplicate fingerprints, but retain all original IDs for exact checks.
        wanted: dict[bytes, set[tuple[str, str]]] = {}
        for key in ordered:
            wanted.setdefault(action_fingerprint(*key), set()).add(key)
        fingerprints = tuple(wanted)
        locator = self._filtered if self._filtered is not None else self.snapshot
        try:
            candidates = locator.candidates_many(fingerprints, limit=MAX_COLLISION_BUCKET)
        except ValueError as exc:
            raise _locator_query_error(exc) from exc
        positions = sorted(
            (sequence, fp)
            for fp, sequences in zip(fingerprints, candidates, strict=True)
            for sequence in sequences
        )
        found: dict[tuple[str, str], int] = {}
        for sequence, fp in positions:
            row = self._reader.timeline_at(sequence)
            if (
                row is None or not isinstance(row[4], str) or not isinstance(row[5], str)
                or action_fingerprint(row[4], row[5]) != fp
            ):
                raise SealError("packed locator candidate differs from original evidence")
            identity = (row[4], row[5])
            if identity in wanted[fp]:
                if identity in found:
                    raise SealError("duplicate exact packed locator identity")
                found[identity] = sequence
        return tuple(found.get(key) for key in ordered)


@contextmanager
def open_verified_locator(
    candidate: Path, token: bytes, *, key: bytes,
    previous: SegmentedLocator | None = None, filtered: bool = False,
) -> Iterator[VerifiedLocator]:
    """Admit in one pinned read transaction, with SQLite still authoritative.

    Requires an externally authenticated token for the exact candidate head.
    A previous snapshot may be extended, but its complete rows are checked
    again. This is deliberately not a delta-only audit or a schema migration.
    """
    if type(filtered) is not bool:
        raise ValueError("filtered must be boolean")
    anchor = decode_anchor(token, key)
    if anchor.version != FINGERPRINT_VERSION:
        raise SealError("segmented locator requires V10")
    candidate = candidate.resolve(strict=True)
    with closing(sqlite3.connect(candidate.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if db.execute("SELECT run_id FROM runs LIMIT 2").fetchall() != [(anchor.run_id,)]:
            raise SealError("locator admission requires exactly one matching run")
        try:
            recovered = _recover_hybrid(candidate, db)
        finally:
            db.row_factory = None
        if not recovered["verified"]:
            raise SealError("candidate recovery failed")
        reader = EvidenceReader(db, anchor.run_id)
        if (
            reader.version != anchor.version or reader.prefix != anchor.through_sequence
            or reader.prefix_hash != anchor.head_hash
            or reader.head != anchor.source_head_sequence
            or reader.head_hash != anchor.source_head_hash
        ):
            raise SealError("locator anchor does not match candidate")
        frontier, count = _scan_verified_frontier(
            db, anchor.run_id, anchor.version, anchor.through_sequence, anchor.head_hash,
            old=anchor,
        )
        if tuple(frontier) != anchor.frontier or count != anchor.block_count:
            raise SealError("locator anchor frontier differs")
        snapshot = previous if previous is not None else SegmentedLocator()
        if snapshot.through > reader.prefix:
            raise SealError("locator snapshot exceeds sealed prefix")
        if snapshot.through < reader.prefix:
            params = (anchor.run_id, snapshot.through, reader.prefix)
            rows = db.execute(
                "SELECT COUNT(*) FROM sealed_action_fingerprints "
                "WHERE run_id=? AND sequence>? AND sequence<=?", params,
            ).fetchone()[0]
            snapshot, _ = snapshot.append(
                reader.prefix,
                db.execute(
                    "SELECT fingerprint,sequence FROM sealed_action_fingerprints "
                    "WHERE run_id=? AND sequence>? AND sequence<=? ORDER BY fingerprint,sequence",
                    params,
                ),
                count=rows,
            )
        for packed, authoritative in zip_longest(
            snapshot.rows(), db.execute(_SQL, (anchor.run_id,)),
        ):
            if packed is None or packed != authoritative:
                raise SealError("packed locator differs from complete authoritative index")
        reader.admit_indexed_ranges()
        accelerator = FilteredLocator(snapshot) if filtered else None
        yield VerifiedLocator(snapshot, reader, accelerator)
