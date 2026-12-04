"""Direct single-run hybrid construction without a full V8 clone or VACUUM."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import astuple
from itertools import zip_longest
from pathlib import Path
from tempfile import TemporaryDirectory

from marketworld.storage import action_locator
from marketworld.storage.archive import _destination, _publish
from marketworld.storage.archive_next import _check_schema
from marketworld.storage.compact_locator import (
    DDL as FINGERPRINT_DDL,
)
from marketworld.storage.compact_locator import (
    RUN_SLOT_DIRECTORY_DDL,
    RUN_SLOT_ROWS_DDL,
    SINGLE_RUN_ROW_LOCATOR_DDL,
    SINGLE_RUN_VIEW_DDL,
)
from marketworld.storage.compact_locator import (
    SINGLE_RUN_DDL as SINGLE_RUN_FINGERPRINT_DDL,
)
from marketworld.storage.event_blocks import row_input_bytes, table_rows
from marketworld.storage.hybrid_candidate import DDL, _insert_sql, _verify
from marketworld.storage.kway_locator_store import initialize_kway_locator, persist_kway_locator
from marketworld.storage.sealed_catalog import FIELDS
from marketworld.storage.sealed_range import (
    COMPACT_ACTION_HEX_VERSION,
    COMPACT_HEX_VERSION,
    HASHLESS_VERSION,
    TRADE_REFERENCE_VERSION,
    SealError,
    _select_range,
    build_range,
)
from marketworld.storage.sealed_range import (
    VERSION as RANGE_VERSION,
)
from marketworld.storage.segmented_locator import KWaySegmentedLocator, SegmentedLocator
from marketworld.storage.segmented_locator_store import DDL as SEGMENTED_LOCATOR_DDL
from marketworld.storage.segmented_locator_store import persist_segments
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.stage_profile import add_sql_transaction_bytes, profile_stage
from marketworld.storage.wire_schema import ARCHIVE_TABLES, TABLES


def build_hybrid_direct(
    source_path: Path, output: Path, run_id: str, *, through_sequence: int,
    block_rows: int = 1024, codec: str = "deflate", compact: bool = False,
    omit_chain_hashes: bool = False, omit_locator_run_id: bool = False,
    compact_hex_identifiers: bool = False,
    reference_trade_order_ids: bool = False,
    segmented_locator: bool = False,
    run_slot_locator: bool = False,
    single_run_row_locator: bool = False,
    kway_locator_fanout: int | None = None,
    vacuum_candidate: bool = False,
) -> dict[str, object]:
    """Write a fresh V9 or V10 candidate from a consistent single-run V8 snapshot.

    Explicitly limited to one active run; archived-run catalog is preserved.
    The original source is never modified. The old clone/seal path stays available.
    """
    run_id_elided_locator = run_slot_locator or single_run_row_locator
    if type(run_slot_locator) is bool and run_slot_locator:
        omit_chain_hashes = True
        compact_hex_identifiers = True
    if type(single_run_row_locator) is bool and single_run_row_locator:
        omit_chain_hashes = True
        compact_hex_identifiers = True
    if (
        type(through_sequence) is not int or through_sequence < 1
        or type(block_rows) is not int or not 1 <= block_rows <= 16384
        or type(omit_chain_hashes) is not bool
        or type(compact_hex_identifiers) is not bool
        or type(reference_trade_order_ids) is not bool
        or type(segmented_locator) is not bool
        or type(run_slot_locator) is not bool
        or type(single_run_row_locator) is not bool
        or (kway_locator_fanout is not None and (
            type(kway_locator_fanout) is not int or kway_locator_fanout not in (4, 8, 16)
        ))
        or (compact_hex_identifiers and not omit_chain_hashes)
        or (reference_trade_order_ids and not compact_hex_identifiers)
        or (segmented_locator and (not compact or omit_locator_run_id))
        or (kway_locator_fanout is not None and (
            not compact or omit_locator_run_id or segmented_locator or run_slot_locator
            or single_run_row_locator
        ))
        or (run_slot_locator and (
            not compact or omit_locator_run_id or segmented_locator or single_run_row_locator
            or not omit_chain_hashes or not compact_hex_identifiers
        ))
        or (single_run_row_locator and (
            not compact or omit_locator_run_id or segmented_locator or run_slot_locator
            or not omit_chain_hashes or not compact_hex_identifiers
        ))
    ):
        raise ValueError("invalid hybrid range")
    if omit_locator_run_id and not compact:
        raise ValueError("run-id-free locator requires compact fingerprints")
    source_path = source_path.resolve(strict=True)
    output = _destination(output)
    suffixes = ("-wal", "-shm", "-journal")

    def check_sidecars() -> None:
        for suffix in suffixes:
            path = Path(str(output) + suffix)
            if path.exists() or path.is_symlink():
                raise FileExistsError("existing output sidecar")

    check_sidecars()
    with TemporaryDirectory(prefix=".mw-direct-", dir=output.parent) as directory:
        staged = Path(directory) / "candidate.sqlite3"
        store = SQLiteStore(staged)
        store.close()
        with (
            closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(staged, isolation_level=None)) as target,
        ):
            source.execute("BEGIN")
            _check_schema(source)
            if source.execute("SELECT run_id FROM runs LIMIT 2").fetchall() != [(run_id,)]:
                raise SealError("direct hybrid construction requires exactly one source run")
            if source.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise SealError("source foreign key violation")
            head = source.execute(
                "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (run_id,),
            ).fetchone()
            if head is None or not 1 <= through_sequence <= head[0]:
                raise SealError("requested prefix exceeds committed source head")
            anchor = source.execute(
                "SELECT event_hash FROM timeline WHERE run_id=? AND sequence=?",
                (run_id, through_sequence),
            ).fetchone()
            if anchor is None:
                raise SealError("missing seal boundary")
            target.execute("PRAGMA journal_mode=DELETE")
            target.execute("PRAGMA synchronous=FULL")
            target.execute("PRAGMA foreign_keys=ON")
            target.execute("BEGIN IMMEDIATE")
            try:
                for spec in ARCHIVE_TABLES:
                    if spec not in TABLES:
                        target.executemany(_insert_sql(spec), table_rows(source, spec))
                for statement in DDL[:2]:
                    target.execute(statement)
                if omit_locator_run_id:
                    target.execute(SINGLE_RUN_FINGERPRINT_DDL)
                    target.execute(SINGLE_RUN_VIEW_DDL)
                elif run_slot_locator:
                    target.execute(RUN_SLOT_DIRECTORY_DDL)
                    target.execute(RUN_SLOT_ROWS_DDL)
                elif single_run_row_locator:
                    target.execute(SINGLE_RUN_ROW_LOCATOR_DDL)
                elif segmented_locator:
                    target.execute(SEGMENTED_LOCATOR_DDL)
                elif kway_locator_fanout is not None:
                    initialize_kway_locator(target, kway_locator_fanout)
                else:
                    target.execute(FINGERPRINT_DDL if compact else DDL[2])
                target.execute(
                    "INSERT INTO sealed_prefix VALUES (?,?,?)",
                    (run_id, through_sequence, anchor[0]),
                )
                if run_slot_locator:
                    target.execute(
                        "INSERT INTO sealed_action_fingerprint_runs VALUES (?,?)",
                        (1, run_id),
                    )
                blocks = 0
                range_block_version_counts: dict[str, int] = {}
                locator_snapshot: SegmentedLocator | KWaySegmentedLocator = (
                    KWaySegmentedLocator(
                        fingerprint_bytes=4, fanout=kway_locator_fanout,
                    )
                    if kway_locator_fanout is not None else
                    SegmentedLocator(fingerprint_bytes=4 if segmented_locator else 8)
                )
                sqlite_logical_bytes = 0
                for first in range(1, through_sequence + 1, block_rows):
                    locator_keys: list[tuple[str, str, str, int]] = []
                    block = build_range(
                        source, run_id, first, min(first + block_rows - 1, through_sequence),
                        codec=codec, omit_chain_hashes=omit_chain_hashes,
                        compact_hex_identifiers=compact_hex_identifiers,
                        reference_trade_order_ids=reference_trade_order_ids,
                        identity_sink=locator_keys
                        if segmented_locator or kway_locator_fanout is not None else None,
                        omit_run_id=run_id_elided_locator,
                    )
                    block_values = astuple(block)
                    with profile_stage("sqlite_write") as sample:
                        target.execute(
                            f"INSERT INTO sealed_blocks ({FIELDS}) "
                            f"VALUES ({','.join('?' * 14)})",
                            block_values,
                        )
                        written_bytes = row_input_bytes(block_values)
                        sqlite_logical_bytes += written_bytes
                        if sample is not None:
                            sample.input_bytes = written_bytes
                            sample.output_bytes = written_bytes
                        add_sql_transaction_bytes(written_bytes)
                    blocks += 1
                    version_key = str(block.version)
                    range_block_version_counts[version_key] = (
                        range_block_version_counts.get(version_key, 0) + 1
                    )
                    if segmented_locator or kway_locator_fanout is not None:
                        last = min(first + block_rows - 1, through_sequence)
                        locator_rows = sorted(
                            (action_locator.action_fingerprint(
                                pid, aid, digest_size=locator_snapshot.fingerprint_bytes,
                            ), sequence)
                            for _, pid, aid, sequence in locator_keys
                        )
                        locator_snapshot, _ = locator_snapshot.append(
                            last, locator_rows, count=len(locator_rows),
                        )
                if segmented_locator:
                    if not isinstance(locator_snapshot, SegmentedLocator):
                        raise SealError("binary-carry locator snapshot is invalid")
                    with profile_stage("sqlite_write") as sample:
                        persist_segments(target, SegmentedLocator(), locator_snapshot)
                        written_bytes = locator_snapshot.bytes
                        sqlite_logical_bytes += written_bytes
                        if sample is not None:
                            sample.input_bytes = written_bytes
                            sample.output_bytes = written_bytes
                        add_sql_transaction_bytes(written_bytes)
                elif kway_locator_fanout is not None:
                    if not isinstance(locator_snapshot, KWaySegmentedLocator):
                        raise SealError("k-way locator snapshot is invalid")
                    with profile_stage("sqlite_write") as sample:
                        persist_kway_locator(
                            target, KWaySegmentedLocator(
                                fingerprint_bytes=4, fanout=kway_locator_fanout,
                            ),
                            locator_snapshot,
                        )
                        written_bytes = locator_snapshot.bytes
                        sqlite_logical_bytes += written_bytes
                        if sample is not None:
                            sample.input_bytes = written_bytes
                            sample.output_bytes = written_bytes
                        add_sql_transaction_bytes(written_bytes)
                if not segmented_locator and kway_locator_fanout is None:
                    keys = source.execute(
                        "SELECT run_id,participant_id,action_id,sequence FROM timeline "
                        "WHERE run_id=? AND sequence<=? AND participant_id IS NOT NULL "
                        "AND action_id IS NOT NULL ORDER BY participant_id,action_id",
                        (run_id, through_sequence),
                    )
                    if run_slot_locator:
                        target.executemany(
                            "INSERT INTO sealed_action_fingerprint_rows VALUES (?,?,?)",
                            ((1, action_locator.action_fingerprint(pid, aid), seq)
                             for _, pid, aid, seq in keys),
                        )
                    elif omit_locator_run_id:
                        target.executemany(
                            "INSERT INTO sealed_action_fingerprint_rows VALUES (?,?)",
                            ((action_locator.action_fingerprint(pid, aid), seq)
                             for _, pid, aid, seq in keys),
                        )
                    elif single_run_row_locator:
                        target.executemany(
                            "INSERT INTO sealed_action_fingerprint_single VALUES (?,?)",
                            ((action_locator.action_fingerprint(
                                pid, aid,
                                digest_size=action_locator.SINGLE_RUN_ROW_FINGERPRINT_BYTES,
                            ), seq)
                             for _, pid, aid, seq in keys),
                        )
                    elif compact:
                        target.executemany(
                            "INSERT INTO sealed_action_fingerprints VALUES (?,?,?)",
                            ((rid, action_locator.action_fingerprint(pid, aid), seq)
                             for rid, pid, aid, seq in keys),
                        )
                    else:
                        target.executemany("INSERT INTO sealed_actions VALUES (?,?,?,?)", keys)
                # Preserve the original anchor trigger for all hot inserts.
                target.execute(
                    "UPDATE runs SET head_sequence=?,head_hash=? WHERE run_id=?",
                    (through_sequence, anchor[0], run_id),
                )
                for spec in TABLES:
                    target.executemany(
                        _insert_sql(spec),
                        _select_range(source, spec, run_id, through_sequence + 1, head[0]),
                    )
                actual = target.execute(
                    "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (run_id,),
                ).fetchone()
                if actual != head:
                    raise SealError("direct build changed committed head")
                version = (
                    action_locator.SEGMENTED_SINGLE_RUN_VERSION if segmented_locator else
                    action_locator.K_WAY_SINGLE_RUN_VERSION
                    if kway_locator_fanout is not None else
                    action_locator.RUN_SLOT_LOCATOR_VERSION if run_slot_locator else
                    action_locator.SINGLE_RUN_ROW_LOCATOR_VERSION if single_run_row_locator else
                    action_locator.SINGLE_RUN_FINGERPRINT_VERSION if omit_locator_run_id
                    else action_locator.FINGERPRINT_VERSION if compact else 9
                )
                target.execute(f"PRAGMA user_version={version}")
                with profile_stage("sqlite_commit_sync") as sample:
                    target.commit()
                    if sample is not None:
                        sample.input_bytes = sqlite_logical_bytes
                        sample.output_bytes = sqlite_logical_bytes
            except BaseException:
                target.rollback()
                raise
            locators = _verify(source, target, run_id)
            # Unlike a backup clone, all non-event tables were copied explicitly.
            # Compare every original field and SQLite type before publication.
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
                        raise SealError(f"direct build changed metadata: {spec[0]}")
            if vacuum_candidate:
                target.execute("VACUUM")
            source_bytes = int(source.execute("PRAGMA page_count").fetchone()[0]) * int(
                source.execute("PRAGMA page_size").fetchone()[0]
            )
            source.rollback()
        size = staged.stat().st_size
        check_sidecars()
        _publish(staged, output)
    return {
        "run_id": run_id, "sealed_through": through_sequence, "blocks": blocks,
        "action_locators": locators, "source_snapshot_bytes": source_bytes,
        "candidate_database_bytes": size, "candidate_bytes_saved": source_bytes - size,
        "exact_raw_evidence_match": True, "exact_metadata_match": True,
        "source_retained": True, "production_compatible": False,
        "construction": "direct-single-run", "version": version,
        "range_block_version": (
            6 if run_id_elided_locator and range_block_version_counts.get("6", 0)
            else
            COMPACT_ACTION_HEX_VERSION if reference_trade_order_ids and
            range_block_version_counts.get(str(COMPACT_ACTION_HEX_VERSION), 0) else
            TRADE_REFERENCE_VERSION if reference_trade_order_ids and
            range_block_version_counts.get(str(TRADE_REFERENCE_VERSION), 0) else
            COMPACT_HEX_VERSION if compact_hex_identifiers else
            HASHLESS_VERSION if omit_chain_hashes else RANGE_VERSION
        ),
        "range_block_version_counts": range_block_version_counts,
        "omitted_chain_hashes": omit_chain_hashes,
        "compact_hex_identifiers": compact_hex_identifiers,
        "reference_trade_order_ids": reference_trade_order_ids,
        "omitted_locator_run_id": (
            omit_locator_run_id or run_id_elided_locator
        ),
        "run_slot_locator": run_slot_locator,
        "single_run_row_locator": single_run_row_locator,
        "segmented_locator": segmented_locator,
        "kway_locator_fanout": kway_locator_fanout,
        "locator_fingerprint_bits": (
            locator_snapshot.fingerprint_bytes * 8
            if segmented_locator or kway_locator_fanout is not None else
            64 if run_slot_locator else
            action_locator.SINGLE_RUN_ROW_FINGERPRINT_BYTES * 8
            if single_run_row_locator else 0
        ),
        "vacuum_candidate": vacuum_candidate,
    }
