"""Append a committed V8 suffix to an isolated V9/V10 replica.

This is snapshot synchronization, not an authoritative online hybrid writer.
The source is never modified and the candidate retains every original block.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from itertools import zip_longest
from pathlib import Path

from marketworld.storage.archive_next import _check_schema
from marketworld.storage.event_blocks import table_rows
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.hybrid_candidate import _insert_sql, _verify
from marketworld.storage.sealed_range import SealError, _select_range
from marketworld.storage.wire_schema import ARCHIVE_TABLES, TABLES, TableSpec


def _same_rows(
    source: sqlite3.Connection, target: sqlite3.Connection, spec: TableSpec,
) -> None:
    for left, right in zip_longest(table_rows(source, spec), table_rows(target, spec)):
        if (
            left is None or right is None or left != right
            or tuple(map(type, left)) != tuple(map(type, right))
        ):
            raise SealError(f"replica metadata differs: {spec[0]}")


def sync_hybrid_suffix(
    source_path: Path, candidate_path: Path, run_id: str,
) -> dict[str, int | str | bool]:
    """Copy only a newer committed suffix and validate all evidence before commit.

    One source run, one offline replica, unchanged participant and archive
    catalog. Checkpoint retention may change as the source advances. Existing
    blocks and hot history are not rewritten. A stale or divergent replica
    fails rather than being silently rebuilt.
    """
    source_path = source_path.resolve(strict=True)
    candidate_path = candidate_path.resolve(strict=True)
    if source_path.samefile(candidate_path):
        raise SealError("source and replica must be different files")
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
            raise SealError("suffix sync requires an offline rollback-journal replica")
        target.execute("BEGIN IMMEDIATE")
        try:
            reader = EvidenceReader(target, run_id)
            reader.verify_range_catalog()
            if not reader.prefix:
                raise SealError("suffix sync requires a sealed prefix")
            if (
                source.execute("SELECT run_id FROM runs LIMIT 2").fetchall() != [(run_id,)]
                or target.execute("SELECT run_id FROM runs LIMIT 2").fetchall() != [(run_id,)]
            ):
                raise SealError("suffix sync requires exactly one source and replica run")
            sql = (
                "SELECT config_json,created_at,status,current_tick,updated_at,"
                "head_sequence,head_hash FROM runs WHERE run_id=?"
            )
            old = target.execute(sql, (run_id,)).fetchone()
            new = source.execute(sql, (run_id,)).fetchone()
            if old is None or new is None or old[:2] != new[:2]:
                raise SealError("replica run identity differs")
            if new[5] < reader.head:
                raise SealError("authoritative source is behind replica")
            anchor = source.execute(
                "SELECT event_hash FROM timeline WHERE run_id=? AND sequence=?",
                (run_id, reader.head),
            ).fetchone()
            if anchor != (reader.head_hash,):
                raise SealError("replica head is not a source ancestor")
            for spec in ARCHIVE_TABLES:
                if spec[0] in ("participants", "archived_runs"):
                    _same_rows(source, target, spec)
            appended_rows = 0
            appended_fills = 0
            # The canonical V8 anchor trigger updates head_sequence/head_hash
            # on each timeline INSERT, and all rows are checked against source.
            for range_spec in TABLES:
                count = target.executemany(
                    _insert_sql(range_spec),
                    _select_range(source, range_spec, run_id, reader.head + 1, new[5]),
                ).rowcount
                if range_spec[0] == "timeline":
                    appended_rows = count
                else:
                    appended_fills = count
            if appended_rows != new[5] - reader.head:
                raise SealError("source suffix is incomplete")
            # Existing retained checkpoints in both snapshots must agree.
            # A source checkpoint newer than the old head may be copied;
            # older checkpoints can have been pruned by normal retention.
            checkpoint_spec: TableSpec = next(
                spec for spec in ARCHIVE_TABLES if spec[0] == "checkpoints"
            )
            checkpoint_sql = (
                "SELECT run_id,sequence,tick,compression,state_blob,state_hash,created_at "
                "FROM checkpoints WHERE run_id=? AND sequence=?"
            )
            for row in table_rows(source, checkpoint_spec):
                sequence = row[1]
                if type(sequence) is not int:
                    raise SealError("invalid checkpoint sequence")
                if sequence <= reader.head:
                    prior = target.execute(checkpoint_sql, (run_id, sequence)).fetchone()
                    if (
                        prior is None or prior != row
                        or tuple(map(type, prior)) != tuple(map(type, row))
                    ):
                        raise SealError("retained historical checkpoint differs")
            target.execute("DELETE FROM checkpoints WHERE run_id=?", (run_id,))
            target.executemany(_insert_sql(checkpoint_spec), table_rows(source, checkpoint_spec))
            target.execute(
                "UPDATE runs SET status=?,current_tick=?,updated_at=? WHERE run_id=?",
                (new[2], new[3], new[4], run_id),
            )
            if target.execute(sql, (run_id,)).fetchone() != new:
                raise SealError("replica run head or metadata differs after append")
            locators = _verify(source, target, run_id, within_transaction=True)
            for metadata_spec in ARCHIVE_TABLES:
                if metadata_spec not in TABLES:
                    _same_rows(source, target, metadata_spec)
            target.commit()
        except BaseException:
            target.rollback()
            raise
        finally:
            source.rollback()
    return {
        "run_id": run_id, "version": reader.version, "sealed_through": reader.prefix,
        "old_head": reader.head, "new_head": int(new[5]),
        "appended_timeline_rows": appended_rows, "appended_fills": appended_fills,
        "action_locators": locators, "exact_raw_evidence_match": True,
        "exact_metadata_match": True, "source_retained": True,
        "production_compatible": False,
    }
