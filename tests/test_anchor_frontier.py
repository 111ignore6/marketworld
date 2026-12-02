"""Projected MMR scans retain the exact audited commitment and full corruption gate."""

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from marketworld.benchmarks.anchor_frontier_compare import legacy_frontier
from marketworld.benchmarks.profile import run_profile
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.incremental_anchor import (
    _scan_verified_frontier,
    create_incremental_anchor,
    decode_anchor,
)
from marketworld.storage.sealed_range import SealError

RUN = "profile-persisted"
KEY = b"f" * 32


@pytest.mark.parametrize("compact", [False, True])
def test_verified_header_frontier_matches_full_rows(tmp_path: Path, compact: bool) -> None:
    source, candidate = tmp_path / "source.db", tmp_path / "candidate.db"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN, through_sequence=28, block_rows=4,
                        compact=compact)
    token = create_incremental_anchor(source, candidate, RUN, key=KEY)
    anchor = decode_anchor(token, KEY)
    args = (RUN, anchor.version, anchor.through_sequence, anchor.head_hash)
    with closing(sqlite3.connect(candidate)) as db:
        with pytest.raises(SealError, match="active transaction"):
            _scan_verified_frontier(db, *args)
        db.execute("BEGIN")
        statements: list[str] = []
        db.set_trace_callback(statements.append)
        projected = _scan_verified_frontier(db, *args, old=anchor)
        db.set_trace_callback(None)
        assert projected == legacy_frontier(db, *args, old=anchor)
        assert projected == (list(anchor.frontier), anchor.block_count)
        assert len(statements) == 1
        assert "timeline" not in statements[0] and "trades" not in statements[0]
        with pytest.raises(SealError, match="anchored sealed prefix"):
            _scan_verified_frontier(
                db, *args, old=replace(anchor, frontier=tuple(
                    b"x" * 32 if node is not None else None for node in anchor.frontier
                )),
            )
        db.rollback()
    # A payload-only mutation leaves all projected headers and the root intact.
    # It must still fail the public full-audit entry point.
    with closing(sqlite3.connect(candidate)) as db:
        payload = db.execute(
            "SELECT timeline FROM sealed_blocks WHERE first_sequence=1"
        ).fetchone()[0]
        db.execute("UPDATE sealed_blocks SET timeline=? WHERE first_sequence=1",
                   (bytes([payload[0] ^ 1]) + payload[1:],))
        db.commit()
        db.execute("BEGIN")
        assert _scan_verified_frontier(db, *args) == projected
        db.rollback()
    with pytest.raises((SealError, ValueError)):
        create_incremental_anchor(source, candidate, RUN, key=KEY)
