"""Explicit, externally anchored incremental sealing for isolated V9/V10/V11/V13 files.

The normal seal path still performs a full historical verification. This path
requires a separately retained, HMAC-authenticated anchor and checks every row
and hash from that anchor through the newly sealed prefix. A complete audit is
still required to detect changes to older anchored bytes.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import astuple
from itertools import zip_longest
from pathlib import Path
from typing import cast

from marketworld.storage import action_locator
from marketworld.storage.action_locator import (
    SEGMENTED_SINGLE_RUN_VERSION,
    SINGLE_RUN_FINGERPRINT_VERSION,
)
from marketworld.storage.archive_next import _check_schema
from marketworld.storage.compact_locator import RANGE_LOCATOR_SQL
from marketworld.storage.event_blocks import Row, table_rows
from marketworld.storage.evidence_reader import (
    MAX_COLLISION_BUCKET,
    VERSION,
    EvidenceReader,
)
from marketworld.storage.hybrid_candidate import _insert_sql
from marketworld.storage.incremental_anchor import (
    PrefixAnchor,
    _append_block,
    _frontier_root,
    decode_anchor,
    encode_anchor,
)
from marketworld.storage.sealed_catalog import FIELDS
from marketworld.storage.sealed_range import (
    TIMELINE_SPEC,
    TRADE_SPEC,
    RangeBlock,
    SealError,
    _select_range,
    build_range,
    decode_range,
)
from marketworld.storage.segmented_locator import SegmentedLocator
from marketworld.storage.segmented_locator_store import persist_segments
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.wire_schema import ARCHIVE_TABLES, TABLES, TIMELINE, TableSpec


def _exact(left: object, right: Row) -> bool:
    return (
        isinstance(left, tuple) and left == right
        and tuple(map(type, left)) == tuple(map(type, right))
    )


def _verify_source_hash_suffix(
    source: sqlite3.Connection, run_id: str, first: int, last: int,
    previous_hash: bytes,
) -> bytes:
    """Recompute the authoritative V8 hash chain for one bounded suffix."""
    if first > last:
        return previous_hash
    source.row_factory = sqlite3.Row
    timeline_columns = ", ".join(name for name, _ in TIMELINE)
    timeline = source.execute(
        f"SELECT {timeline_columns} FROM timeline WHERE run_id=? AND sequence BETWEEN ? AND ? "
        "ORDER BY sequence",
        (run_id, first, last),
    )
    trades = source.execute(
        "SELECT run_id,sequence,trade_index,trade_id,instrument_id,buyer_id,seller_id,"
        "price_ticks,quantity,buy_order_id,sell_order_id,executed_at FROM action_trades "
        "WHERE run_id=? AND sequence BETWEEN ? AND ? ORDER BY sequence,trade_index",
        (run_id, first, last),
    )
    next_trade = trades.fetchone()
    checker = object.__new__(SQLiteStore)
    expected = first
    previous = previous_hash
    for row in timeline:
        sequence = int(row["sequence"])
        if sequence != expected:
            raise SealError("source timeline suffix has a gap or overlap")
        fills: list[dict[str, object]] = []
        while next_trade is not None and int(next_trade["sequence"]) < sequence:
            raise SealError("source suffix contains an orphan trade")
        while next_trade is not None and int(next_trade["sequence"]) == sequence:
            fills.append(SQLiteStore._trade_record(next_trade))
            next_trade = trades.fetchone()
        if not SQLiteStore._matches_event_hash(checker, row, run_id, previous, fills):
            raise SealError("source suffix event hash mismatch")
        previous = bytes(row["event_hash"])
        expected += 1
    if expected != last + 1 or next_trade is not None:
        raise SealError("source suffix evidence is incomplete")
    return previous


def _compare_range_to_source(
    source: sqlite3.Connection, run_id: str, block: RangeBlock,
) -> None:
    timeline, trades = decode_range(block)
    for spec, decoded in zip((TIMELINE_SPEC, TRADE_SPEC), (timeline, trades), strict=True):
        source_rows = _select_range(
            source, spec, run_id, block.first_sequence, block.last_sequence,
        )
        for left, right in zip_longest(source_rows, decoded):
            if left is None or right is None or not _exact(tuple(left), right):
                raise SealError("anchored sealed range differs from authoritative source")


def _same_metadata(
    source: sqlite3.Connection, candidate: sqlite3.Connection, spec: TableSpec,
) -> None:
    for left, right in zip_longest(table_rows(source, spec), table_rows(candidate, spec)):
        if (
            left is None or right is None or tuple(left) != tuple(right)
            or tuple(map(type, left)) != tuple(map(type, right))
        ):
            raise SealError(f"anchored suffix metadata differs: {spec[0]}")


def _sync_participants(source: sqlite3.Connection, candidate: sqlite3.Connection) -> None:
    spec = next(spec for spec in ARCHIVE_TABLES if spec[0] == "participants")
    columns = ",".join(name for name, _ in spec[1])
    for row in table_rows(source, spec):
        prior = candidate.execute(
            f"SELECT {columns} FROM participants WHERE run_id=? AND participant_id=?",
            (row[0], row[1]),
        ).fetchone()
        if prior is None:
            candidate.execute(_insert_sql(spec), tuple(row))
        elif tuple(prior) != tuple(row) or tuple(map(type, prior)) != tuple(map(type, row)):
            raise SealError("anchored suffix changed retained participant metadata")
    source_count = int(source.execute("SELECT COUNT(*) FROM participants").fetchone()[0])
    candidate_count = int(candidate.execute("SELECT COUNT(*) FROM participants").fetchone()[0])
    if candidate_count != source_count:
        raise SealError("anchored suffix participant catalog differs")


def _sync_checkpoints(
    source: sqlite3.Connection, candidate: sqlite3.Connection, run_id: str,
    old_head: int,
) -> None:
    spec = next(spec for spec in ARCHIVE_TABLES if spec[0] == "checkpoints")
    sql = (
        "SELECT run_id,sequence,tick,compression,state_blob,state_hash,created_at "
        "FROM checkpoints WHERE run_id=? AND sequence=?"
    )
    retained_sequences: set[int] = set()
    for row in table_rows(source, spec):
        sequence = row[1]
        if type(sequence) is not int:
            raise SealError("invalid checkpoint sequence")
        retained_sequences.add(sequence)
        prior = candidate.execute(sql, (run_id, sequence)).fetchone()
        if prior is None:
            if sequence <= old_head:
                raise SealError("anchored sync lost a retained checkpoint")
            candidate.execute(_insert_sql(spec), tuple(row))
        elif tuple(prior) != tuple(row) or tuple(map(type, prior)) != tuple(map(type, row)):
            raise SealError("anchored sync changed a retained checkpoint")
    candidate_sequences = {
        int(row[0]) for row in candidate.execute(
            "SELECT sequence FROM checkpoints WHERE run_id=?", (run_id,),
        )
    }
    for sequence in candidate_sequences - retained_sequences:
        candidate.execute(
            "DELETE FROM checkpoints WHERE run_id=? AND sequence=?",
            (run_id, sequence),
        )


def _verify_new_locators(
    source: sqlite3.Connection, candidate: sqlite3.Connection, run_id: str,
    first: int, last: int, version: int,
) -> int:
    """Compare only locator rows admitted after the trusted prefix."""
    expected = source.execute(
        "SELECT participant_id,action_id,sequence FROM timeline WHERE run_id=? "
        "AND sequence BETWEEN ? AND ? AND participant_id IS NOT NULL AND action_id IS NOT NULL "
        "ORDER BY sequence",
        (run_id, first, last),
    )
    if version == VERSION:
        actual = candidate.execute(
            "SELECT participant_id,action_id,sequence FROM sealed_actions WHERE run_id=? "
            "AND sequence BETWEEN ? AND ? ORDER BY sequence",
            (run_id, first, last),
        )
        count = 0
        for left, right in zip_longest(expected, actual):
            if left is None or right is None or tuple(left) != tuple(right):
                raise SealError("new sealed action locator differs from source")
            count += 1
        return count
    if version == SEGMENTED_SINGLE_RUN_VERSION:
        reader = EvidenceReader(candidate, run_id)
        locator = reader._segmented_locator
        if locator is None:
            raise SealError("segmented action locator is missing")
        count = 0
        for participant_id, action_id, sequence in expected:
            fingerprint = action_locator.action_fingerprint(
                participant_id, action_id, digest_size=locator.fingerprint_bytes,
            )
            try:
                contains = locator.contains(
                    fingerprint, sequence, limit=MAX_COLLISION_BUCKET,
                )
            except ValueError as exc:
                raise SealError(
                    "new segmented action locator exceeds collision safety budget",
                ) from exc
            if not contains:
                raise SealError("new segmented action locator differs from source")
            count += 1
        return count
    actual = candidate.execute(
        RANGE_LOCATOR_SQL,
        (run_id, first, last),
    )
    count = 0
    for left, right in zip_longest(expected, actual):
        if left is None or right is None:
            raise SealError("new compact action locator differs from source")
        participant_id, action_id, sequence = left
        fingerprint = action_locator.action_fingerprint(participant_id, action_id)
        if tuple(right) != (fingerprint, sequence):
            raise SealError("new compact action locator differs from source")
        count += 1
    return count


def _read_unanchored_blocks(
    source: sqlite3.Connection, candidate: sqlite3.Connection, anchor: PrefixAnchor,
    prefix: int, prefix_hash: bytes,
) -> tuple[list[bytes | None], int]:
    """Validate a committed but not externally acknowledged suffix after a crash."""
    if prefix == anchor.through_sequence:
        if prefix_hash != anchor.head_hash:
            raise SealError("candidate prefix differs from external anchor")
        return list(anchor.frontier), anchor.block_count
    if prefix < anchor.through_sequence:
        raise SealError("candidate is behind the external evidence anchor")
    frontier = list(anchor.frontier)
    count = anchor.block_count
    expected = anchor.through_sequence + 1
    previous = anchor.head_hash
    for row in candidate.execute(
        f"SELECT {FIELDS} FROM sealed_blocks WHERE run_id=? AND first_sequence>? "
        "AND first_sequence<=? ORDER BY first_sequence",
        (anchor.run_id, anchor.through_sequence, prefix),
    ):
        block = RangeBlock(*row)
        if block.first_sequence != expected or block.previous_hash != previous:
            raise SealError("unanchored block coverage differs")
        _compare_range_to_source(source, anchor.run_id, block)
        frontier, count = _append_block(frontier, count, anchor.run_id, anchor.version, block)
        expected = block.last_sequence + 1
        previous = block.head_hash
    if expected != prefix + 1 or previous != prefix_hash:
        raise SealError("unanchored sealed prefix is incomplete")
    return frontier, count


def extend_sealed_prefix_anchored(
    source_path: Path, candidate_path: Path, run_id: str, *,
    through_sequence: int, anchor_token: bytes, key: bytes,
    block_rows: int = 1024, codec: str = "deflate", reuse_pages: bool = True,
) -> dict[str, int | str | bool | bytes]:
    """Seal new ranges using a separately retained authenticated prefix anchor.

    The V8 source and isolated V9/V10/V11/V13 candidate must describe the same committed
    run head. Rows after the external anchor are hash-checked and compared exactly
    with the source. Old anchored payloads are trusted based on the caller's token;
    use :func:`audit_incremental_anchor` to detect later changes to that prefix.

    The candidate transaction commits before the returned replacement token is
    handed to the caller. If that token is lost, retry with the prior token and a
    target at or beyond the committed prefix; the unacknowledged suffix is checked
    against the source and incorporated into a replacement token.
    """
    if (
        type(through_sequence) is not int or through_sequence < 1
        or type(block_rows) is not int or not 1 <= block_rows <= 16384
        or type(reuse_pages) is not bool
    ):
        raise ValueError("invalid incremental seal range")
    anchor = decode_anchor(anchor_token, key)
    if anchor.run_id != run_id:
        raise SealError("evidence anchor run identity differs")
    if anchor.version not in (9, 10, SINGLE_RUN_FINGERPRINT_VERSION,
                              SEGMENTED_SINGLE_RUN_VERSION):
        raise SealError("incremental sealing currently does not support this schema version")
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
            raise SealError(
                "anchored incremental seal requires an offline rollback-journal candidate"
            )
        target.execute("BEGIN IMMEDIATE")
        try:
            reader = EvidenceReader(target, run_id)
            if reader.version != anchor.version:
                raise SealError("candidate version differs from external evidence anchor")
            if (
                source.execute("SELECT run_id FROM runs LIMIT 2").fetchall() != [(run_id,)]
                or target.execute("SELECT run_id FROM runs LIMIT 2").fetchall() != [(run_id,)]
            ):
                raise SealError("anchored incremental seal requires one matching run")
            if reader.prefix < anchor.through_sequence:
                raise SealError("candidate is behind the external evidence anchor")
            if through_sequence < reader.prefix or through_sequence > reader.head:
                raise SealError("requested prefix must cover the candidate prefix and fit its head")
            if through_sequence == reader.prefix == anchor.through_sequence:
                raise SealError("anchored incremental seal does not advance the prefix")
            source_head = source.execute(
                "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (run_id,),
            ).fetchone()
            if source_head != (reader.head, reader.head_hash):
                raise SealError("source and candidate committed heads differ")
            if source_head != (anchor.source_head_sequence, anchor.source_head_hash):
                raise SealError(
                    "source head advanced; synchronize with the anchored suffix path first"
                )
            source_anchor = source.execute(
                "SELECT event_hash FROM timeline WHERE run_id=? AND sequence=?",
                (run_id, anchor.through_sequence),
            ).fetchone()
            if source_anchor != (anchor.head_hash,):
                raise SealError("source does not contain the anchored prefix head")

            # Reconstruct any suffix committed by a prior process whose returned
            # token was lost. No already acknowledged block payload is decoded.
            frontier, block_count = _read_unanchored_blocks(
                source, target, anchor, reader.prefix, cast(bytes, reader.prefix_hash),
            )
            verified_through = max(reader.prefix, through_sequence)
            previous_hash = _verify_source_hash_suffix(
                source, run_id, anchor.through_sequence + 1, verified_through,
                anchor.head_hash,
            )
            if verified_through == reader.prefix and previous_hash != reader.prefix_hash:
                raise SealError("source hash suffix differs from candidate prefix")

            expected_total_blocks = block_count
            removed = 0
            new_blocks = 0
            last_hash = cast(bytes, reader.prefix_hash)
            locator_count = 0
            previous_locator = reader._segmented_locator
            if previous_locator is not None and not isinstance(
                previous_locator, SegmentedLocator,
            ):
                raise SealError("anchored incremental seal requires the V13 locator")
            locator_snapshot: SegmentedLocator | None = previous_locator

            def reclaim(first: int, last: int) -> int:
                nonlocal locator_snapshot
                keys = target.execute(
                    "SELECT run_id,participant_id,action_id,sequence FROM timeline "
                    "WHERE run_id=? AND sequence>=? AND sequence<=? "
                    "AND participant_id IS NOT NULL AND action_id IS NOT NULL ORDER BY sequence",
                    (run_id, first, last),
                )
                if reader.version == VERSION:
                    target.executemany("INSERT INTO sealed_actions VALUES (?,?,?,?)", keys)
                elif reader.version == SINGLE_RUN_FINGERPRINT_VERSION:
                    target.executemany(
                        "INSERT INTO sealed_action_fingerprint_rows VALUES (?,?)",
                        ((action_locator.action_fingerprint(pid, aid), seq)
                         for _, pid, aid, seq in keys),
                    )
                elif reader.version == SEGMENTED_SINGLE_RUN_VERSION:
                    if locator_snapshot is None:
                        raise SealError("segmented action locator is missing")
                    rows = sorted(
                        (action_locator.action_fingerprint(
                            pid, aid, digest_size=locator_snapshot.fingerprint_bytes,
                        ), seq)
                        for _, pid, aid, seq in keys
                    )
                    locator_snapshot, _ = locator_snapshot.append(
                        last, rows, count=len(rows),
                    )
                else:
                    target.executemany(
                        "INSERT INTO sealed_action_fingerprints VALUES (?,?,?)",
                        ((rid, action_locator.action_fingerprint(pid, aid), seq)
                         for rid, pid, aid, seq in keys),
                    )
                return target.execute(
                    "DELETE FROM timeline WHERE run_id=? AND sequence BETWEEN ? AND ?",
                    (run_id, first, last),
                ).rowcount

            for first in range(reader.prefix + 1, through_sequence + 1, block_rows):
                last = min(first + block_rows - 1, through_sequence)
                block = build_range(source, run_id, first, last, codec=codec)
                if block.previous_hash != last_hash:
                    raise SealError("new range does not extend the verified predecessor")
                for spec, decoded in zip(
                    (TIMELINE_SPEC, TRADE_SPEC), decode_range(block), strict=True,
                ):
                    hot = _select_range(target, spec, run_id, first, last)
                    for left, right in zip_longest(hot, decoded):
                        if left is None or right is None or not _exact(tuple(left), right):
                            raise SealError("candidate hot evidence differs from source")
                target.execute(
                    f"INSERT INTO sealed_blocks ({FIELDS}) VALUES ({','.join('?' * 14)})",
                    astuple(block),
                )
                frontier, block_count = _append_block(
                    frontier, block_count, run_id, reader.version, block,
                )
                expected_total_blocks += 1
                new_blocks += 1
                last_hash = block.head_hash
                if reuse_pages:
                    removed += reclaim(first, last)
            if not reuse_pages and through_sequence > reader.prefix:
                removed = reclaim(reader.prefix + 1, through_sequence)
            if reader.version == SEGMENTED_SINGLE_RUN_VERSION:
                if previous_locator is None or locator_snapshot is None:
                    raise SealError("segmented action locator is missing")
                try:
                    persist_segments(target, previous_locator, locator_snapshot)
                except ValueError as exc:
                    raise SealError("could not publish segmented action locator") from exc
            expected_removed = through_sequence - reader.prefix
            if removed != expected_removed:
                raise SealError("unexpected candidate rows removed by anchored seal")
            if target.execute(
                "SELECT 1 FROM action_trades WHERE run_id=? AND sequence<=?",
                (run_id, through_sequence),
            ).fetchone() is not None:
                raise SealError("sealed trade rows were not removed")
            if through_sequence > reader.prefix:
                target.execute(
                    "UPDATE sealed_prefix SET last_sequence=?,head_hash=? WHERE run_id=?",
                    (through_sequence, last_hash, run_id),
                )
            if through_sequence > anchor.through_sequence:
                locator_count = _verify_new_locators(
                    source, target, run_id, anchor.through_sequence + 1,
                    through_sequence, reader.version,
                )
            actual_block_count = int(target.execute(
                "SELECT COUNT(*) FROM sealed_blocks WHERE run_id=?", (run_id,),
            ).fetchone()[0])
            if actual_block_count != expected_total_blocks:
                raise SealError("candidate sealed block count differs from anchored history")
            final_prefix_hash = last_hash if new_blocks else cast(bytes, reader.prefix_hash)
            if through_sequence == anchor.through_sequence and (
                final_prefix_hash != anchor.head_hash
            ):
                raise SealError("candidate prefix does not match the external anchor")
            updated = PrefixAnchor(
                run_id, reader.version, through_sequence, final_prefix_hash,
                block_count, tuple(frontier), _frontier_root(frontier, block_count),
                reader.head, reader.head_hash,
            )
            next_token = encode_anchor(updated, key)
            free_pages = int(target.execute("PRAGMA freelist_count").fetchone()[0])
            page_size = int(target.execute("PRAGMA page_size").fetchone()[0])
            target.commit()
        except BaseException:
            target.rollback()
            raise
        finally:
            source.rollback()
    return {
        "verification_mode": "external-anchor-incremental",
        "run_id": run_id,
        "version": reader.version,
        "previous_prefix": anchor.through_sequence,
        "sealed_from": anchor.through_sequence + 1,
        "sealed_through": through_sequence,
        "new_blocks": new_blocks,
        "verified_suffix_rows": max(0, verified_through - anchor.through_sequence),
        "removed_candidate_timeline_rows": removed,
        "action_locators": locator_count,
        "candidate_bytes_before": before,
        "candidate_bytes_after": candidate_path.stat().st_size,
        "reusable_free_page_bytes": free_pages * page_size,
        "reclaim_per_block": reuse_pages,
        "incremental_suffix_exact_match": True,
        "full_historical_audit": False,
        "source_retained": True,
        "production_compatible": False,
        "anchor_token": next_token,
    }

def sync_hybrid_suffix_anchored(
    source_path: Path, candidate_path: Path, run_id: str, *,
    anchor_token: bytes, key: bytes,
) -> dict[str, int | str | bool | bytes]:
    """Append a newer V8 suffix using an external anchor instead of full replay.

    Only source rows after the previously anchored source head are hash-checked.
    An already committed but unacknowledged suffix is rechecked and adopted,
    which makes retry safe after interruption between SQLite commit and token
    persistence. The returned token must replace the caller's external token.
    """
    anchor = decode_anchor(anchor_token, key)
    if anchor.run_id != run_id:
        raise SealError("evidence anchor run identity differs")
    if anchor.version not in (9, 10, SINGLE_RUN_FINGERPRINT_VERSION,
                              SEGMENTED_SINGLE_RUN_VERSION):
        raise SealError("incremental suffix sync currently does not support this schema version")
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
            raise SealError("anchored suffix sync requires an offline rollback-journal candidate")
        target.execute("BEGIN IMMEDIATE")
        try:
            reader = EvidenceReader(target, run_id)
            if reader.version != anchor.version:
                raise SealError("candidate version differs from external evidence anchor")
            if (
                source.execute("SELECT run_id FROM runs LIMIT 2").fetchall() != [(run_id,)]
                or target.execute("SELECT run_id FROM runs LIMIT 2").fetchall() != [(run_id,)]
            ):
                raise SealError("anchored suffix sync requires one matching run")
            if reader.prefix < anchor.through_sequence:
                raise SealError("candidate is behind the external evidence anchor")
            old_sql = (
                "SELECT config_json,created_at,status,current_tick,updated_at,"
                "head_sequence,head_hash FROM runs WHERE run_id=?"
            )
            old = target.execute(old_sql, (run_id,)).fetchone()
            new = source.execute(old_sql, (run_id,)).fetchone()
            if (
                old is None or new is None or old[:2] != new[:2]
                or old[5] < anchor.source_head_sequence
                or new[5] < old[5]
            ):
                raise SealError("source/candidate run identity or head is stale")
            source_anchor = source.execute(
                "SELECT event_hash FROM timeline WHERE run_id=? AND sequence=?",
                (run_id, anchor.source_head_sequence),
            ).fetchone()
            if source_anchor != (anchor.source_head_hash,):
                raise SealError("source does not contain the anchored run head")

            # Validate a committed but not yet trusted sealed suffix, then check
            # any committed hot suffix that has not received its replacement token.
            frontier, block_count = _read_unanchored_blocks(
                source, target, anchor, reader.prefix, cast(bytes, reader.prefix_hash),
            )
            if reader.prefix > anchor.through_sequence:
                _verify_new_locators(
                    source, target, run_id, anchor.through_sequence + 1, reader.prefix,
                    reader.version,
                )
            candidate_head = int(old[5])
            new_head = int(new[5])
            verified_hash = _verify_source_hash_suffix(
                source, run_id, anchor.source_head_sequence + 1, new_head,
                anchor.source_head_hash,
            )
            if verified_hash != new[6]:
                raise SealError("new source suffix does not reach its committed head")
            for metadata_spec in ARCHIVE_TABLES:
                if metadata_spec[0] == "archived_runs":
                    _same_metadata(source, target, metadata_spec)
            _sync_participants(source, target)

            appended_rows = 0
            appended_fills = 0
            first_new = candidate_head + 1
            for table_spec in TABLES:
                count = target.executemany(
                    _insert_sql(table_spec),
                    (tuple(row) for row in _select_range(
                        source, table_spec, run_id, first_new, new_head,
                    )),
                ).rowcount
                if table_spec[0] == "timeline":
                    appended_rows = count
                else:
                    appended_fills = count
            if appended_rows != new_head - candidate_head:
                raise SealError("new authoritative source suffix is incomplete")
            # Sealed rows were already compared by _read_unanchored_blocks.
            # Compare only the outstanding hot interval, including newly inserted rows.
            hot_first = max(reader.prefix + 1, anchor.source_head_sequence + 1)
            if hot_first <= new_head:
                for table_spec in TABLES:
                    left = _select_range(
                        source, table_spec, run_id,
                        hot_first, new_head,
                    )
                    right = _select_range(
                        target, table_spec, run_id,
                        hot_first, new_head,
                    )
                    for source_row, candidate_row in zip_longest(left, right):
                        if (
                            source_row is None or candidate_row is None
                            or tuple(source_row) != tuple(candidate_row)
                            or tuple(map(type, source_row)) != tuple(map(type, candidate_row))
                        ):
                            raise SealError("new candidate suffix differs from source")
            _sync_checkpoints(source, target, run_id, candidate_head)
            target.execute(
                "UPDATE runs SET status=?,current_tick=?,updated_at=? WHERE run_id=?",
                (new[2], new[3], new[4], run_id),
            )
            if target.execute(old_sql, (run_id,)).fetchone() != new:
                raise SealError("candidate run metadata differs after anchored sync")
            actual_blocks = int(target.execute(
                "SELECT COUNT(*) FROM sealed_blocks WHERE run_id=?", (run_id,),
            ).fetchone()[0])
            if actual_blocks != block_count:
                raise SealError("candidate sealed block count differs from anchored history")
            final_prefix_hash = cast(bytes, reader.prefix_hash)
            updated = PrefixAnchor(
                run_id, reader.version, reader.prefix, final_prefix_hash,
                block_count, tuple(frontier), _frontier_root(frontier, block_count),
                new_head, cast(bytes, new[6]),
            )
            next_token = encode_anchor(updated, key)
            target.commit()
        except BaseException:
            target.rollback()
            raise
        finally:
            source.rollback()
    return {
        "verification_mode": "external-anchor-suffix-sync",
        "run_id": run_id,
        "version": reader.version,
        "old_head": anchor.source_head_sequence,
        "candidate_head_before": candidate_head,
        "new_head": new_head,
        "appended_timeline_rows": appended_rows,
        "appended_fills": appended_fills,
        "verified_suffix_rows": new_head - anchor.source_head_sequence,
        "sealed_through": reader.prefix,
        "action_locators": 0,
        "candidate_bytes_before": before,
        "candidate_bytes_after": candidate_path.stat().st_size,
        "incremental_suffix_exact_match": True,
        "full_historical_audit": False,
        "source_retained": True,
        "production_compatible": False,
        "anchor_token": next_token,
    }
