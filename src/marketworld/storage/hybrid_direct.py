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
    SINGLE_RUN_DDL as SINGLE_RUN_FINGERPRINT_DDL,
)
from marketworld.storage.compact_locator import (
    SINGLE_RUN_VIEW_DDL,
)
from marketworld.storage.event_blocks import table_rows
from marketworld.storage.hybrid_candidate import DDL, _insert_sql, _verify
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
from marketworld.storage.segmented_locator import SegmentedLocator
from marketworld.storage.segmented_locator_store import DDL as SEGMENTED_LOCATOR_DDL
from marketworld.storage.segmented_locator_store import persist_segments
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.wire_schema import ARCHIVE_TABLES, TABLES


def build_hybrid_direct(
    source_path: Path, output: Path, run_id: str, *, through_sequence: int,
    block_rows: int = 1024, codec: str = "deflate", compact: bool = False,
    omit_chain_hashes: bool = False, omit_locator_run_id: bool = False,
    compact_hex_identifiers: bool = False,
    reference_trade_order_ids: bool = False,
    segmented_locator: bool = False,
    vacuum_candidate: bool = False,
) -> dict[str, object]:
    """Write a fresh V9 or V10 candidate from a consistent single-run V8 snapshot.

    Explicitly limited to one active run; archived-run catalog is preserved.
    The original source is never modified. The old clone/seal path stays available.
    """
    if (
        type(through_sequence) is not int or through_sequence < 1
        or type(block_rows) is not int or not 1 <= block_rows <= 16384
        or type(omit_chain_hashes) is not bool
        or type(compact_hex_identifiers) is not bool
        or type(reference_trade_order_ids) is not bool
        or type(segmented_locator) is not bool
        or (compact_hex_identifiers and not omit_chain_hashes)
        or (reference_trade_order_ids and not compact_hex_identifiers)
        or (segmented_locator and (not compact or omit_locator_run_id))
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
                elif segmented_locator:
                    target.execute(SEGMENTED_LOCATOR_DDL)
                else:
                    target.execute(FINGERPRINT_DDL if compact else DDL[2])
                target.execute(
                    "INSERT INTO sealed_prefix VALUES (?,?,?)",
                    (run_id, through_sequence, anchor[0]),
                )
                blocks = 0
                range_block_version_counts: dict[str, int] = {}
                locator_snapshot = SegmentedLocator(
                    fingerprint_bytes=4 if segmented_locator else 8,
                )
                for first in range(1, through_sequence + 1, block_rows):
                    locator_keys: list[tuple[str, str, str, int]] = []
                    block = build_range(
                        source, run_id, first, min(first + block_rows - 1, through_sequence),
                        codec=codec, omit_chain_hashes=omit_chain_hashes,
                        compact_hex_identifiers=compact_hex_identifiers,
                        reference_trade_order_ids=reference_trade_order_ids,
                        identity_sink=locator_keys if segmented_locator else None,
                    )
                    target.execute(
                        f"INSERT INTO sealed_blocks ({FIELDS}) VALUES ({','.join('?' * 14)})",
                        astuple(block),
                    )
                    blocks += 1
                    version_key = str(block.version)
                    range_block_version_counts[version_key] = (
                        range_block_version_counts.get(version_key, 0) + 1
                    )
                    if segmented_locator:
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
                    persist_segments(target, SegmentedLocator(), locator_snapshot)
                if not segmented_locator:
                    keys = source.execute(
                        "SELECT run_id,participant_id,action_id,sequence FROM timeline "
                        "WHERE run_id=? AND sequence<=? AND participant_id IS NOT NULL "
                        "AND action_id IS NOT NULL ORDER BY participant_id,action_id",
                        (run_id, through_sequence),
                    )
                    if omit_locator_run_id:
                        target.executemany(
                            "INSERT INTO sealed_action_fingerprint_rows VALUES (?,?)",
                            ((action_locator.action_fingerprint(pid, aid), seq)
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
                    action_locator.SINGLE_RUN_FINGERPRINT_VERSION if omit_locator_run_id
                    else action_locator.FINGERPRINT_VERSION if compact else 9
                )
                target.execute(f"PRAGMA user_version={version}")
                target.commit()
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
        "omitted_locator_run_id": omit_locator_run_id,
        "segmented_locator": segmented_locator,
        "locator_fingerprint_bits": (
            locator_snapshot.fingerprint_bytes * 8 if segmented_locator else 0
        ),
        "vacuum_candidate": vacuum_candidate,
    }
