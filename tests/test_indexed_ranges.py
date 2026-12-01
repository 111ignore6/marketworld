"""Metadata admission before indexed point reads in a stable read-only snapshot."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.hybrid_candidate import build_hybrid
from marketworld.storage.sealed_range import SealError

RUN_ID = "profile-persisted"


def test_admitted_indexed_ranges_match_general_reader(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    hybrid = tmp_path / "hybrid.sqlite3"
    run_profile(source, pairs=30, workload="multi")
    build_hybrid(source, hybrid, RUN_ID, through_sequence=40, block_rows=4)
    with closing(sqlite3.connect(hybrid)) as db:
        db.execute("BEGIN")
        general = EvidenceReader(db, RUN_ID)
        with pytest.raises(SealError, match="query-only"):
            general.admit_indexed_ranges()
        expected = list(general.events())
        db.execute("PRAGMA query_only=ON")
        reader = EvidenceReader(db, RUN_ID)
        reader.admit_indexed_ranges()
        assert list(reader.events()) == expected
        for sequence in (1, 4, 5, 39, 40, 41, reader.head):
            assert reader.timeline_at(sequence) == general.timeline_at(sequence)
        for first, last in ((2, 7), (37, 43), (40, reader.head)):
            assert list(reader.events(first, last)) == list(general.events(first, last))


def test_admission_rejects_overlapping_catalog(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    hybrid = tmp_path / "hybrid.sqlite3"
    run_profile(source, pairs=12)
    build_hybrid(source, hybrid, RUN_ID, through_sequence=12, block_rows=4)
    with closing(sqlite3.connect(hybrid)) as db:
        db.execute("UPDATE sealed_blocks SET last_sequence=5 WHERE first_sequence=1")
        db.commit()
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        reader = EvidenceReader(db, RUN_ID)
        with pytest.raises(SealError, match="coverage"):
            reader.admit_indexed_ranges()
