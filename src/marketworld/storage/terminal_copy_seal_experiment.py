"""Opt-in construction of a compact, separately published terminal V14 candidate.

The original source remains authoritative and untouched. No atomic replacement
of the source is attempted by this experiment. Only the exact standalone V14
schema is admitted; additional tables/metadata are deliberately refused.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable
from contextlib import closing
from dataclasses import astuple
from hashlib import file_digest
from itertools import zip_longest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.participants.service import RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.storage import action_locator
from marketworld.storage.archive import _destination, _publish
from marketworld.storage.event_blocks import DEFAULT_BLOCK_BYTES, table_rows
from marketworld.storage.hybrid_candidate import DDL, _insert_sql
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.kway_locator_store import initialize_kway_locator, persist_kway_locator
from marketworld.storage.operator_lock import operator_lock
from marketworld.storage.sealed_catalog import FIELDS
from marketworld.storage.sealed_range import SealError, _encode_range
from marketworld.storage.segmented_locator import KWaySegmentedLocator
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.stage_profile import profile_stage
from marketworld.storage.wire_schema import ARCHIVE_TABLES, TABLES


def _same_rows(left: Iterable[Any], right: Iterable[Any], label: str) -> None:
    for a, b in zip_longest(left, right):
        if a is None or b is None:
            raise SealError(f"terminal candidate changed {label} cardinality")
        aa, bb = tuple(a), tuple(b)
        if aa != bb or tuple(map(type, aa)) != tuple(map(type, bb)):
            raise SealError(f"terminal candidate changed {label}")


def _schema(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return [
        tuple(row) for row in db.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
        )
    ]


def _verify_compact_source_or_target(
    store: _HybridReadStore, run_id: str, *,
    prepare_recovery: Callable[[_HybridReadStore], None] | None = None,
    audit_recovered: Callable[[_HybridReadStore, RunManager], None] | None = None,
) -> tuple[int, bytes, str, str, int]:
    db = store._connection
    if db.execute("PRAGMA user_version").fetchone()[0] != 14:
        raise SealError("terminal copy requires schema V14")
    if [tuple(row) for row in db.execute("SELECT run_id FROM runs LIMIT 2")] != [(run_id,)]:
        raise SealError("terminal copy requires exactly one run")
    if db.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
        raise SealError("terminal copy requires DELETE journal")
    if db.execute("PRAGMA auto_vacuum").fetchone()[0] != 2:
        raise SealError("terminal copy requires incremental auto vacuum")
    if prepare_recovery is not None:
        prepare_recovery(store)
    manager = RunManager(store)
    run = manager.get_run(run_id)
    if run.status.value != "completed":
        raise SealError("terminal copy requires completed market")
    reader = store._reader(run_id)
    if reader.head_hash is None:
        raise SealError("terminal copy source head missing")
    journal = run._market._exchange._ledger._journal
    proof = (
        reader.head, reader.head_hash, stream_state_fingerprint(run),
        journal.fingerprint(), len(journal),
    )
    if audit_recovered is not None:
        # Additional caller-specific admission on the same fully restored
        # independent snapshot. It cannot replace the core recovery above.
        audit_recovered(store, manager)
    return proof


def build_terminal_copy_candidate(
    source_path: Path, output: Path, run_id: str, *,
    block_rows: int = 1024, codec: str = "zstd-9",
    check_budget: Callable[[], None] | None = None,
    prepare_candidate_recovery: Callable[[_HybridReadStore], None] | None = None,
    audit_candidate_recovered: Callable[[_HybridReadStore, RunManager], None] | None = None,
    phase_progress: Callable[..., None] | None = None,
) -> dict[str, object]:
    """Build a fresh sealed database; publish only after independent exact replay.

    A failed/crashed construction can leave an unpublished private staging
    directory but must never mutate the original market. The new file is a
    *candidate*, not an in-place compaction or formal score.
    """
    if type(block_rows) is not int or not 1 <= block_rows <= 16384:
        raise ValueError("invalid terminal copy block size")
    if source_path.is_symlink() or not source_path.is_file():
        raise SealError("terminal copy source must be a regular non-symlink file")
    source_path = source_path.resolve(strict=True)
    output = _destination(output)

    def budget() -> None:
        if check_budget is not None:
            check_budget()

    def progress(phase: str, **details: object) -> None:
        if phase_progress is not None:
            phase_progress(phase, **details)

    def raw_digest(path: Path) -> str:
        with path.open("rb") as stream:
            return file_digest(stream, "sha256").hexdigest()

    def clean_sidecars(path: Path) -> None:
        for suffix in ("-journal", "-wal", "-shm"):
            sidecar = path.with_name(path.name + suffix)
            if sidecar.exists() or sidecar.is_symlink():
                raise SealError("terminal copy requires no external SQLite sidecars")

    metadata = tuple(spec for spec in ARCHIVE_TABLES if spec not in TABLES)
    budget()
    with operator_lock(source_path), TemporaryDirectory(
        prefix=".mw-terminal-copy-", dir=output.parent,
    ) as directory:
        clean_sidecars(source_path)
        clean_sidecars(output)
        source_sha256 = raw_digest(source_path)
        staged = Path(directory) / "candidate.sqlite3"
        with closing(_HybridReadStore(source_path)) as source:
            original = source._connection
            # Complete semantic validation on the pinned source snapshot, just
            # as in the ordinary in-place seal before mutation.
            progress("copy_source_recovery_started")
            with profile_stage("terminal_copy_source_recovery"):
                expected = _verify_compact_source_or_target(source, run_id)
            progress("copy_source_recovery_matched")
            budget()
            reader = source._reader(run_id)
            prefix = reader.prefix
            head = reader.head
            old_locator = reader._segmented_locator
            if not isinstance(old_locator, KWaySegmentedLocator):
                raise SealError("terminal copy requires k-way locator")
            if not 0 < prefix < head:
                raise SealError("terminal copy requires a nonempty hot suffix")
            # Never discard even malformed rows outside the declared head.
            for table in ("timeline", "action_trades"):
                if original.execute(
                    f"SELECT 1 FROM {table} WHERE run_id!=? OR sequence<=? OR sequence>? LIMIT 1",
                    (run_id, prefix, head),
                ).fetchone() is not None:
                    raise SealError("terminal copy source contains out-of-range evidence")
            if reader.prefix_hash is None:
                raise SealError("terminal copy source prefix missing")
            anchor = reader.prefix_hash
            locator = old_locator
            hot_actions = original.execute(
                "SELECT COUNT(*) FROM timeline WHERE event_type IN ('submit_order','cancel_order')"
            ).fetchone()[0]
            if original.execute(
                "SELECT 1 FROM timeline WHERE "
                "(event_type IN ('submit_order','cancel_order')) != "
                "(participant_id IS NOT NULL AND action_id IS NOT NULL) LIMIT 1"
            ).fetchone() is not None:
                raise SealError("terminal copy hot action identity scope differs")
            source_fills = original.execute(
                "SELECT COALESCE(SUM(trade_count),0) FROM sealed_blocks"
            ).fetchone()[0] + original.execute("SELECT COUNT(*) FROM action_trades").fetchone()[0]
            # Empty bootstrap schema only. The actual authoritative evidence
            # is copied exclusively after switching to FULL DELETE below.
            progress("copy_construct_started")
            with closing(SQLiteStore(staged)):
                pass
            with closing(sqlite3.connect(staged, isolation_level=None)) as target:
                if target.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                    raise SealError("terminal copy target requires DELETE journal")
                target.execute("PRAGMA synchronous=FULL")
                target.execute("PRAGMA foreign_keys=ON")
                if target.execute("PRAGMA synchronous").fetchone()[0] != 2:
                    raise SealError("terminal copy target requires FULL durability")
                target.execute("BEGIN IMMEDIATE")
                try:
                    for statement in DDL[:2]:
                        target.execute(statement)
                    initialize_kway_locator(target, old_locator.fanout)
                    target.execute("PRAGMA user_version=14")
                    if _schema(original) != _schema(target):
                        raise SealError("unsupported extra or different V14 schema")
                    for pragma in ("auto_vacuum", "encoding", "page_size", "application_id"):
                        if tuple(original.execute(f"PRAGMA {pragma}").fetchone()) != tuple(
                            target.execute(f"PRAGMA {pragma}").fetchone()
                        ):
                            raise SealError("terminal copy structural settings differ")
                    for spec in metadata:
                        target.executemany(_insert_sql(spec), table_rows(original, spec))
                    target.execute(
                        "INSERT INTO sealed_prefix VALUES (?,?,?)", (run_id, head, expected[1]),
                    )
                    insert_block = (
                        f"INSERT INTO sealed_blocks ({FIELDS}) VALUES ({','.join('?' * 14)})"
                    )
                    target.executemany(insert_block, original.execute(
                        f"SELECT {FIELDS} FROM sealed_blocks WHERE run_id=? "
                        "ORDER BY first_sequence", (run_id,),
                    ))
                    blocks = 0
                    for first in range(prefix + 1, head + 1, block_rows):
                        last = min(first + block_rows - 1, head)
                        keys: list[tuple[str, str, str, int]] = []
                        # Source is not advanced/deleted; use the actual next
                        # durable anchor from the exact typed block roundtrip.
                        block = _encode_range(
                            original, run_id, first, last, anchor, codec, DEFAULT_BLOCK_BYTES,
                            identity_sink=keys, omit_chain_hashes=True,
                            compact_hex_identifiers=True, reference_trade_order_ids=True,
                        )
                        target.execute(insert_block, astuple(block))
                        anchor = block.head_hash
                        locator_rows = sorted(
                            (action_locator.action_fingerprint(
                                pid, aid, digest_size=locator.fingerprint_bytes,
                            ), sequence)
                            for _, pid, aid, sequence in keys
                        )
                        locator, _ = locator.append(last, locator_rows, count=len(locator_rows))
                        blocks += 1
                        if blocks % 64 == 0:
                            progress(
                                "copy_construction_milestone",
                                private_uncommitted_blocks=blocks,
                                private_uncommitted_through_sequence=last,
                            )
                        budget()
                    if (anchor != expected[1] or locator.through != head
                            or locator.count != old_locator.count + hot_actions):
                        raise SealError("terminal copy changed committed head")
                    persist_kway_locator(
                        target, KWaySegmentedLocator(
                            fingerprint_bytes=locator.fingerprint_bytes, fanout=locator.fanout,
                        ), locator,
                    )
                    budget()
                    with profile_stage("terminal_copy_commit"):
                        target.commit()
                except BaseException:
                    target.rollback()
                    raise
                target.execute("BEGIN")
                for spec in metadata:
                    _same_rows(table_rows(original, spec), table_rows(target, spec), spec[0])
                _same_rows(
                    original.execute(
                        f"SELECT {FIELDS} FROM sealed_blocks WHERE run_id=? "
                        "ORDER BY first_sequence",
                        (run_id,),
                    ),
                    target.execute(
                        f"SELECT {FIELDS} FROM sealed_blocks WHERE run_id=? AND last_sequence<=? "
                        "ORDER BY first_sequence", (run_id, prefix),
                    ),
                    "existing sealed blocks",
                )
                if (
                    target.execute("SELECT COUNT(*) FROM timeline").fetchone()[0] != 0
                    or target.execute("SELECT COUNT(*) FROM action_trades").fetchone()[0] != 0
                    or target.execute("PRAGMA freelist_count").fetchone()[0] != 0
                ):
                    raise SealError("terminal copy did not construct a compact sealed database")
                target.rollback()
            # Independent full read-only recovery verifies chain, catalog, locator,
            # collisions, checkpoint, journal, balances and semantic state before
            # publication. Never reuse the original snapshot's verification cache.
            progress("copy_constructed")
            budget()
            progress("copy_independent_replay_started")
            with profile_stage("terminal_copy_candidate_recovery"):
                with closing(_HybridReadStore(staged)) as copied:
                    if _verify_compact_source_or_target(
                        copied, run_id, prepare_recovery=prepare_candidate_recovery,
                        audit_recovered=audit_candidate_recovered,
                    ) != expected:
                        raise SealError("terminal candidate independent recovery differs")
                    verified_locator_count = copied._reader(run_id).locator_count()
                    verified_fills = copied._connection.execute(
                        "SELECT COALESCE(SUM(trade_count),0) FROM sealed_blocks"
                    ).fetchone()[0]
                    if (verified_locator_count != old_locator.count + hot_actions
                            or verified_fills != source_fills):
                        raise SealError("terminal candidate verified action or fill count differs")
            progress("copy_independent_replay_matched")
            budget()
            # Under the same operator lock, compare original physical bytes;
            # source remains authoritative and no write/rename is attempted.
            if raw_digest(source_path) != source_sha256:
                raise SealError("terminal copy source changed")
            clean_sidecars(source_path)
            clean_sidecars(staged)
            clean_sidecars(output)
            candidate_sha256 = raw_digest(staged)
            budget()
            _publish(staged, output)
            progress("copy_candidate_published")
            return {
                "verified": True, "candidate_only": True, "source_retained": True,
                "source_unchanged": True, "source_sha256": source_sha256,
                "candidate_sha256": candidate_sha256,
                "candidate_compact": True, "authoritative_source": source_path.name,
                "candidate_database": output.name,
                "head_sequence": head, "previous_prefix": prefix,
                "new_blocks": blocks, "state_fingerprint": expected[2],
                "journal_digest": expected[3], "journal_entry_count": expected[4],
                "source_database_bytes": source_path.stat().st_size,
                "candidate_database_bytes": output.stat().st_size,
                "durability": {"journal_mode": "delete", "synchronous": "FULL"},
                "exact_metadata_match": True, "exact_existing_blocks_match": True,
                "source_hot_submit_cancel_actions": hot_actions,
                "verified_locator_identities": verified_locator_count,
                "verified_sealed_fill_count": verified_fills,
            }


def verify_retained_terminal_copy(
    source_path: Path, candidate_path: Path, run_id: str, *,
    source_sha256: str, candidate_sha256: str,
    prepare_candidate_recovery: Callable[[_HybridReadStore], None],
    audit_candidate_recovered: Callable[[_HybridReadStore, RunManager], None],
) -> dict[str, object]:
    """Read-only post-publication re-verification of the explicit file pair."""

    def physical_digest(path: Path) -> str:
        with path.open("rb") as stream:
            return file_digest(stream, "sha256").hexdigest()

    def no_sidecars(path: Path) -> None:
        for suffix in ("-journal", "-wal", "-shm"):
            sidecar = path.with_name(path.name + suffix)
            if sidecar.exists() or sidecar.is_symlink():
                raise SealError("terminal copy verification requires no sidecars")

    for path in (source_path, candidate_path):
        if path.is_symlink() or not path.is_file():
            raise SealError("terminal copy verification requires two regular non-symlink files")
    source_path = source_path.resolve(strict=True)
    candidate_path = candidate_path.resolve(strict=True)
    if source_path.samefile(candidate_path):
        raise SealError("terminal copy verification requires distinct files")
    with operator_lock(source_path), operator_lock(candidate_path):
        no_sidecars(source_path)
        no_sidecars(candidate_path)
        if (
            physical_digest(source_path) != source_sha256
            or physical_digest(candidate_path) != candidate_sha256
        ):
            raise SealError("retained terminal copy database digest differs")
        with (
            closing(_HybridReadStore(source_path)) as original,
            closing(_HybridReadStore(candidate_path)) as copied,
        ):
            source_db, target_db = original._connection, copied._connection
            source_proof = _verify_compact_source_or_target(original, run_id)
            source_reader = original._reader(run_id)
            prefix, head = source_reader.prefix, source_reader.head
            source_locator = source_reader._segmented_locator
            if (
                not 0 < prefix < head or not isinstance(source_locator, KWaySegmentedLocator)
            ):
                raise SealError("retained terminal authority must contain a genuine hot suffix")
            # Independently reject unsupported schema even if both files were
            # altered to the same nonstandard schema.
            with closing(SQLiteStore(":memory:")) as schema_store:
                with schema_store.transaction() as schema_db:
                    for statement in DDL[:2]:
                        schema_db.execute(statement)
                    initialize_kway_locator(schema_db, source_locator.fanout)
                    if _schema(source_db) != _schema(schema_db) or (
                        _schema(target_db) != _schema(schema_db)
                    ):
                        raise SealError("retained terminal copy schema differs")
            for pragma in ("auto_vacuum", "encoding", "page_size", "application_id"):
                if tuple(source_db.execute(f"PRAGMA {pragma}").fetchone()) != tuple(
                    target_db.execute(f"PRAGMA {pragma}").fetchone()
                ):
                    raise SealError("retained terminal copy structural settings differ")
            for table in ("timeline", "action_trades"):
                if source_db.execute(
                    f"SELECT 1 FROM {table} WHERE run_id!=? OR sequence<=? OR sequence>? LIMIT 1",
                    (run_id, prefix, head),
                ).fetchone() is not None:
                    raise SealError("retained source contains out-of-range evidence")
                if target_db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() is not None:
                    raise SealError("retained candidate contains hot evidence")
            if source_db.execute(
                "SELECT 1 FROM timeline WHERE "
                "(event_type IN ('submit_order','cancel_order')) != "
                "(participant_id IS NOT NULL AND action_id IS NOT NULL) LIMIT 1"
            ).fetchone() is not None:
                raise SealError("retained source hot action identity scope differs")
            hot_actions = source_db.execute(
                "SELECT COUNT(*) FROM timeline WHERE event_type IN ('submit_order','cancel_order')"
            ).fetchone()[0]
            source_fills = source_db.execute(
                "SELECT COALESCE(SUM(trade_count),0) FROM sealed_blocks"
            ).fetchone()[0] + source_db.execute("SELECT COUNT(*) FROM action_trades").fetchone()[0]
            for spec in ARCHIVE_TABLES:
                if spec not in TABLES:
                    _same_rows(table_rows(source_db, spec), table_rows(target_db, spec), spec[0])
            _same_rows(
                source_db.execute(
                    f"SELECT {FIELDS} FROM sealed_blocks WHERE run_id=? ORDER BY first_sequence",
                    (run_id,),
                ),
                target_db.execute(
                    f"SELECT {FIELDS} FROM sealed_blocks WHERE run_id=? AND last_sequence<=? "
                    "ORDER BY first_sequence", (run_id, prefix),
                ),
                "original sealed blocks",
            )
            if target_db.execute("PRAGMA freelist_count").fetchone()[0] != 0:
                raise SealError("retained candidate is not compact")
            proof = _verify_compact_source_or_target(
                copied, run_id, prepare_recovery=prepare_candidate_recovery,
                audit_recovered=audit_candidate_recovered,
            )
            reader = copied._reader(run_id)
            locator_count = reader.locator_count()
            fills = target_db.execute(
                "SELECT COALESCE(SUM(trade_count),0) FROM sealed_blocks"
            ).fetchone()[0]
            if (
                proof != source_proof or reader.prefix != head
                or locator_count != source_locator.count + hot_actions or fills != source_fills
            ):
                raise SealError("retained terminal copy independent recovery differs")
            # Explicit post-publication audit is also lossless evidence
            # comparison (including fields outside business state). This is
            # one bounded streaming decode, not another semantic RunManager
            # replay. The creation path already verifies the typed roundtrip.
            for left, right in zip_longest(
                source_reader.events(prefix + 1, head), reader.events(prefix + 1, head),
            ):
                if left is None or right is None:
                    raise SealError("retained terminal copy hot event cardinality differs")
                _same_rows((left[0],), (right[0],), "original hot event")
                _same_rows(left[1], right[1], "original hot fills")
        no_sidecars(source_path)
        no_sidecars(candidate_path)
        if (
            physical_digest(source_path) != source_sha256
            or physical_digest(candidate_path) != candidate_sha256
        ):
            raise SealError("retained terminal copy changed during verification")
        return {
            "verified": True, "source_unchanged": True, "candidate_unchanged": True,
            "exact_hot_rows_match": True,
            "authoritative_source": source_path.name, "candidate_database": candidate_path.name,
            "source_database_bytes": source_path.stat().st_size,
            "candidate_database_bytes": candidate_path.stat().st_size,
            "head_sequence": head, "state_fingerprint": source_proof[2],
            "journal_digest": source_proof[3], "journal_entry_count": source_proof[4],
            "source_hot_submit_cancel_actions": hot_actions,
            "verified_locator_identities": locator_count, "verified_sealed_fill_count": fills,
        }
