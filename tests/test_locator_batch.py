"""Batched locator probes retain the scalar verifier's exact contract."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.storage import action_locator
from marketworld.storage.compact_locator import build_compact_locator
from marketworld.storage.evidence_reader import LOCATOR_BATCH_ROWS, EvidenceReader
from marketworld.storage.hybrid_candidate import build_hybrid
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sealed_range import SealError
from marketworld.storage.sqlite import StorageError

RUN_ID = "profile-persisted"


@pytest.mark.parametrize("compact", [False, True])
def test_locator_batch_exactness_across_multiple_batches(
    tmp_path: Path, compact: bool,
) -> None:
    source = tmp_path / "source.sqlite3"
    v9 = tmp_path / "v9.sqlite3"
    v10 = tmp_path / "v10.sqlite3"
    run_profile(source, pairs=160, workload="multi")
    build_hybrid(source, v9, RUN_ID, through_sequence=160, block_rows=64)
    if compact:
        build_compact_locator(v9, v10)
    candidate = v10 if compact else v9
    assert recover_hybrid(candidate)["verified"] is True
    with closing(sqlite3.connect(candidate)) as db:
        db.execute("BEGIN")
        reader = EvidenceReader(db, RUN_ID)
        sealed = [
            (row[4], row[5], row[1]) for row in reader.timeline(1, reader.prefix)
            if row[4] is not None and row[5] is not None
        ]
        hot = [
            (row[4], row[5], row[1]) for row in reader.timeline(reader.prefix + 1)
            if row[4] is not None and row[5] is not None
        ]
        assert len(sealed) > LOCATOR_BATCH_ROWS and len(hot) > LOCATOR_BATCH_ROWS
        for keys, is_sealed in ((sealed, True), (hot, False)):
            for index in range(0, len(keys), LOCATOR_BATCH_ROWS):
                assert reader.verify_locator_batch(
                    keys[index:index + LOCATOR_BATCH_ROWS], sealed=is_sealed,
                )
        pid, aid, seq = sealed[0]
        assert not reader.verify_locator_batch([(pid, aid + "-bad", seq)], sealed=True)
        assert not reader.verify_locator_batch([(pid, aid, hot[0][2])], sealed=False)
        with pytest.raises(SealError, match="budget"):
            reader.verify_locator_batch(sealed, sealed=True)
        if compact:
            db.execute(
                "DELETE FROM sealed_action_fingerprints WHERE sequence=?", (seq,),
            )
        else:
            db.execute(
                "DELETE FROM sealed_actions WHERE sequence=?", (seq,),
            )
        db.commit()
    with pytest.raises(StorageError, match="hash chain"):
        recover_hybrid(candidate)


def test_hot_fingerprint_collision_is_not_duplicate_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source.sqlite3"
    v9 = tmp_path / "v9.sqlite3"
    v10 = tmp_path / "v10.sqlite3"
    run_profile(source, pairs=8)
    build_hybrid(source, v9, RUN_ID, through_sequence=10)
    monkeypatch.setattr(action_locator, "action_fingerprint", lambda *_: b"\0" * 8)
    build_compact_locator(v9, v10)
    assert recover_hybrid(v10)["verified"] is True

@pytest.mark.parametrize("compact", [False, True])
def test_batch_plan_never_scans_entire_run_index(tmp_path: Path, compact: bool) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    from marketworld.storage.hybrid_direct import build_hybrid_direct

    run_profile(source, pairs=160, workload="multi")
    build_hybrid_direct(source, candidate, RUN_ID, through_sequence=160, compact=compact)
    with closing(sqlite3.connect(candidate)) as db:
        db.execute("BEGIN")
        reader = EvidenceReader(db, RUN_ID)
        statements = []
        db.set_trace_callback(statements.append)
        for sealed in (True, False):
            keys = [
                (row[4], row[5], row[1]) for row in reader.timeline(
                    1 if sealed else reader.prefix + 1,
                    reader.prefix if sealed else reader.head,
                ) if row[4] is not None and row[5] is not None
            ][:LOCATOR_BATCH_ROWS]
            assert len(keys) == LOCATOR_BATCH_ROWS
            assert reader.verify_locator_batch(keys, sealed=sealed)
        db.set_trace_callback(None)
        probes = [sql for sql in statements if sql.startswith("WITH wanted")]
        assert len(probes) == 2
        for sql in probes:
            plan = [row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql)]
            lookup = [step for step in plan if "SEARCH a " in step]
            assert len(lookup) == 1, plan
            assert "run_id=?" in lookup[0], plan
            assert ("fingerprint=?" if compact else "action_id=?") in lookup[0], plan
