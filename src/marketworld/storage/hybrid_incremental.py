"""Transactional incremental sealing of an existing isolated hybrid candidate.

The V8 source is read-only. Only the explicitly selected, offline V9/V10
candidate changes, and only after exact evidence and metadata verification.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import astuple
from itertools import zip_longest
from pathlib import Path

from marketworld.storage import action_locator
from marketworld.storage.archive_next import _check_schema
from marketworld.storage.event_blocks import table_rows
from marketworld.storage.evidence_reader import VERSION, EvidenceReader
from marketworld.storage.hybrid_candidate import _verify
from marketworld.storage.sealed_catalog import FIELDS
from marketworld.storage.sealed_range import (
    TIMELINE_SPEC,
    TRADE_SPEC,
    SealError,
    _select_range,
    build_range,
    decode_range,
)
from marketworld.storage.wire_schema import ARCHIVE_TABLES, TABLES


def extend_sealed_prefix(
    source_path: Path, candidate_path: Path, run_id: str, *,
    through_sequence: int, block_rows: int = 1024, codec: str = "deflate",
    reuse_pages: bool = True,
) -> dict[str, int | str | bool]:
    """Seal only the newly requested prefix in one rollback-safe transaction.

    Requires a single-run candidate and the exact same committed V8 snapshot.
    Existing compressed blocks are never recompressed; no VACUUM or copy.
    Freed pages remain available for reuse. This is NOT an online writer.
    """
    if (
        type(through_sequence) is not int or through_sequence < 1
        or type(block_rows) is not int or not 1 <= block_rows <= 16384
        or type(reuse_pages) is not bool
    ):
        raise ValueError("invalid incremental seal range")
    source_path = source_path.resolve(strict=True)
    candidate_path = candidate_path.resolve(strict=True)
    if source_path.samefile(candidate_path):
        raise SealError("source and candidate must be different files")
    before = candidate_path.stat().st_size
    with (
        closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source,
        closing(sqlite3.connect(
            candidate_path.as_uri() + "?mode=rw", uri=True, isolation_level=None,
        )) as target,
    ):
        source.execute("BEGIN")
        _check_schema(source)
        target.execute("PRAGMA foreign_keys=ON")
        target.execute("PRAGMA synchronous=FULL")
        if target.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
            raise SealError("incremental seal requires an offline rollback-journal candidate")
        target.execute("BEGIN IMMEDIATE")
        try:
            reader = EvidenceReader(target, run_id)
            if (
                source.execute("SELECT run_id FROM runs LIMIT 2").fetchall() != [(run_id,)]
                or target.execute("SELECT run_id FROM runs LIMIT 2").fetchall() != [(run_id,)]
            ):
                raise SealError("incremental seal requires exactly one source and candidate run")
            reader.verify_range_catalog()
            if not 0 < reader.prefix < through_sequence <= reader.head:
                raise SealError("incremental seal must advance the existing prefix")
            previous_prefix = reader.prefix
            expected_head = source.execute(
                "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (run_id,),
            ).fetchone()
            if expected_head != (reader.head, reader.head_hash):
                raise SealError("source and candidate committed heads differ")
            # Ensure all non-event evidence (including checkpoints and archived
            # run catalog) matches. The source must not have advanced.
            for spec in ARCHIVE_TABLES:
                if spec in TABLES:
                    continue
                for left, right in zip_longest(
                    table_rows(source, spec), table_rows(target, spec),
                ):
                    if (
                        left is None or right is None or left != right
                        or tuple(map(type, left)) != tuple(map(type, right))
                    ):
                        raise SealError(f"incremental seal metadata differs: {spec[0]}")
            # Compare the original hot rows against each bounded source block
            # before deleting them; cannot silently repair corrupted hot data.
            def reclaim(first: int, last: int) -> int:
                keys = target.execute(
                    "SELECT run_id,participant_id,action_id,sequence FROM timeline "
                    "WHERE run_id=? AND sequence>? AND sequence<=? "
                    "AND participant_id IS NOT NULL AND action_id IS NOT NULL "
                    "ORDER BY participant_id,action_id",
                    (run_id, first - 1, last),
                )
                if reader.version == VERSION:
                    target.executemany("INSERT INTO sealed_actions VALUES (?,?,?,?)", keys)
                else:
                    target.executemany(
                        "INSERT INTO sealed_action_fingerprints VALUES (?,?,?)",
                        ((rid, action_locator.action_fingerprint(pid, aid), seq)
                         for rid, pid, aid, seq in keys),
                    )
                return target.execute(
                    "DELETE FROM timeline WHERE run_id=? AND sequence>? AND sequence<=?",
                    (run_id, previous_prefix, through_sequence),
                ).rowcount

            removed = 0
            blocks = 0
            anchor = reader.prefix_hash
            for first in range(previous_prefix + 1, through_sequence + 1, block_rows):
                last = min(first + block_rows - 1, through_sequence)
                block = build_range(source, run_id, first, last, codec=codec)
                if block.previous_hash != anchor:
                    raise SealError("incremental range anchor differs")
                # The first predecessor is sealed, not a hot timeline row.
                # Its hash was checked above against the existing prefix.
                for range_spec, decoded in zip(
                    (TIMELINE_SPEC, TRADE_SPEC), decode_range(block), strict=True,
                ):
                    hot = _select_range(target, range_spec, run_id, first, last)
                    for left, right in zip_longest(hot, decoded):
                        if (
                            left is None or right is None or left != right
                            or tuple(map(type, left)) != tuple(map(type, right))
                        ):
                            raise SealError("incremental hot evidence differs from source")
                target.execute(
                    f"INSERT INTO sealed_blocks ({FIELDS}) VALUES ({','.join('?' * 14)})",
                    astuple(block),
                )
                anchor = block.head_hash
                blocks += 1
                if reuse_pages:
                    removed += reclaim(first, last)
            if not reuse_pages:
                removed = reclaim(previous_prefix + 1, through_sequence)
            if removed != through_sequence - previous_prefix:
                raise SealError("unexpected removed candidate row count")
            if target.execute(
                "SELECT 1 FROM action_trades WHERE run_id=? AND sequence<=?",
                (run_id, through_sequence),
            ).fetchone() is not None:
                raise SealError("sealed trade rows were not removed")
            target.execute(
                "UPDATE sealed_prefix SET last_sequence=?,head_hash=? WHERE run_id=?",
                (through_sequence, anchor, run_id),
            )
            # Includes original retained blocks, newly sealed range, remaining
            # hot rows, complete locator mapping, integrity and FK constraints.
            locators = _verify(source, target, run_id, within_transaction=True)
            free_pages = int(target.execute("PRAGMA freelist_count").fetchone()[0])
            page_size = int(target.execute("PRAGMA page_size").fetchone()[0])
            target.commit()
        except BaseException:
            target.rollback()
            raise
        finally:
            source.rollback()
    return {
        "version": reader.version, "run_id": run_id, "previous_prefix": previous_prefix,
        "sealed_through": through_sequence, "new_blocks": blocks,
        "removed_candidate_timeline_rows": removed, "action_locators": locators,
        "candidate_bytes_before": before, "candidate_bytes_after": candidate_path.stat().st_size,
        "reusable_free_page_bytes": free_pages * page_size,
        "reclaim_per_block": reuse_pages,
        "exact_raw_evidence_match": True, "source_retained": True,
        "production_compatible": False,
    }
