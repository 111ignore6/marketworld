"""Reclaim free pages from completed, fully sealed, standalone hybrid trials.

This is physical storage maintenance, not a scoring or evidence-verification
substitute. The caller must independently replay the compacted database before
publishing a score. The existing online seal remains unchanged.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from marketworld.storage.hybrid_writer import _operator_store
from marketworld.storage.sqlite import StorageError
from marketworld.storage.stage_profile import profile_stage

# Each iteration is its own SQLite FULL-synchronous transaction. Bound the
# cumulative operation by pages, not wall-clock estimates or free-space guesses.
COMPACTION_CHUNK_PAGES = 2000
MAX_COMPACTION_PAGES = 262_144


@dataclass(frozen=True, slots=True)
class TerminalCompaction:
    page_size: int
    before_pages: int
    after_pages: int
    before_free_pages: int
    after_free_pages: int
    reclaimed_bytes: int
    remaining_free_bytes: int
    chunks: int
    page_budget: int
    fully_reclaimed: bool


def compact_completed_hybrid(
    path: Path, run_id: str, *, expected_head: int,
    max_pages: int = MAX_COMPACTION_PAGES,
    check_budget: Callable[[], None] | None = None,
) -> TerminalCompaction:
    """Reclaim at most max_pages, refusing open or incompletely sealed markets.

    Requires a quiescent database and holds the same cooperative operator lock
    as the writer and sealer. SQLite journal and synchronous settings remain
    unchanged (DELETE/FULL). Each successful chunk is independently crash-safe;
    an interruption leaves a valid, partially compacted database, not a score.
    """
    if (
        type(expected_head) is not int or expected_head < 1
        or type(max_pages) is not int or not 1 <= max_pages <= MAX_COMPACTION_PAGES
    ):
        raise ValueError("invalid terminal compaction bounds")
    with _operator_store(path) as store:
        db = store._connection
        if db.execute("PRAGMA auto_vacuum").fetchone()[0] != 2:
            raise StorageError("terminal compaction requires incremental auto vacuum")

        def identity() -> tuple[int, bytes]:
            runs = db.execute(
                "SELECT run_id, status, head_sequence, head_hash FROM runs LIMIT 2"
            ).fetchall()
            prefix = db.execute(
                "SELECT last_sequence, head_hash FROM sealed_prefix WHERE run_id=?", (run_id,),
            ).fetchone()
            if (
                len(runs) != 1 or runs[0][0] != run_id or runs[0][1] != "completed"
                or runs[0][2] != expected_head or prefix is None or prefix[0] != expected_head
                or prefix[1] != runs[0][3]
                or db.execute("SELECT 1 FROM timeline LIMIT 1").fetchone() is not None
                or db.execute("SELECT 1 FROM action_trades LIMIT 1").fetchone() is not None
            ):
                raise StorageError("terminal compaction requires one completed fully sealed head")
            return int(prefix[0]), bytes(prefix[1])

        def counts() -> tuple[int, int]:
            return (
                int(db.execute("PRAGMA page_count").fetchone()[0]),
                int(db.execute("PRAGMA freelist_count").fetchone()[0]),
            )

        before_identity = identity()
        page_size = int(db.execute("PRAGMA page_size").fetchone()[0])
        before_pages, before_free = counts()
        pages, free = before_pages, before_free
        remaining = min(max_pages, before_free)
        chunks = 0
        if check_budget is not None:
            check_budget()
        with profile_stage("terminal_incremental_vacuum") as sample:
            while free and remaining:
                chunk = min(COMPACTION_CHUNK_PAGES, remaining, free)
                # Drain pragma results: a driver may otherwise stop after one
                # moved page. Do not wrap in a giant outer write transaction.
                db.execute(f"PRAGMA incremental_vacuum({chunk})").fetchall()
                after_pages, after_free = counts()
                reclaimed = free - after_free
                if not 0 < reclaimed <= chunk or after_pages >= pages:
                    raise StorageError("terminal compaction did not reclaim bounded free pages")
                pages, free = after_pages, after_free
                remaining -= reclaimed
                chunks += 1
                if check_budget is not None:
                    check_budget()
            if sample is not None:
                sample.input_bytes = before_pages * page_size
                sample.output_bytes = pages * page_size
        if identity() != before_identity:
            raise StorageError("terminal compaction changed the sealed head")
        with profile_stage("terminal_compaction_integrity_check"):
            if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise StorageError("terminal compaction foreign key violation")
            if [tuple(row) for row in db.execute("PRAGMA integrity_check")] != [("ok",)]:
                raise StorageError("terminal compaction integrity violation")
        if check_budget is not None:
            check_budget()
        return TerminalCompaction(
            page_size, before_pages, pages, before_free, free,
            (before_pages - pages) * page_size, free * page_size,
            chunks, max_pages, free == 0,
        )
