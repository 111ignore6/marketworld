"""Exact trade projection and bounded event-range regressions."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.storage.event_blocks import Row
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import _project_trade, recover_hybrid
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.wire_schema import TIMELINE, TRADES

RUN = "profile-persisted"


def test_trade_projection_matches_frozen_schema() -> None:
    row: Row = (
        "run", 12, 0, "成交", "ACME", "buyer", "seller", 101, 3, "b", "s", 8,
    )
    expected = SQLiteStore._trade_record(dict(zip(
        (name for name, _ in TRADES), row, strict=True,
    )))
    actual = _project_trade(row)
    assert actual == expected
    assert tuple(actual) == tuple(expected)
    assert tuple(map(type, actual.values())) == tuple(map(type, expected.values()))
    for malformed in (row[:-1], (*row, None)):
        with pytest.raises(ValueError):
            _project_trade(malformed)


@pytest.mark.parametrize("compact", [False, True])
def test_events_complete_and_boundary_blocks_match_source(
    tmp_path: Path, compact: bool,
) -> None:
    source, candidate = tmp_path / "source.db", tmp_path / "candidate.db"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN, through_sequence=28, block_rows=4,
                        compact=compact)
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(candidate)) as dst:
        dst.execute("BEGIN")
        reader = EvidenceReader(dst, RUN)
        timeline_cols = ",".join(name for name, _ in TIMELINE)
        trade_cols = ",".join(name for name, _ in TRADES)
        for first, last in ((1, 4), (2, 3), (2, 8), (5, 28), (27, 32), (29, 35),
                            (1, reader.head)):
            timeline = src.execute(
                f"SELECT {timeline_cols} FROM timeline WHERE run_id=? "
                "AND sequence BETWEEN ? AND ? ORDER BY sequence", (RUN, first, last),
            ).fetchall()
            trades = src.execute(
                f"SELECT {trade_cols} FROM action_trades WHERE run_id=? "
                "AND sequence BETWEEN ? AND ? ORDER BY sequence,trade_index", (RUN, first, last),
            ).fetchall()
            expected = [(row, tuple(trade for trade in trades if trade[1] == row[1]))
                        for row in timeline]
            assert list(reader.events(first, last)) == expected
    assert recover_hybrid(candidate)["verified"] is True
