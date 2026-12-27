"""Completed hybrid page reclamation preserves exact evidence and recovery."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from test_decision_windows import _small
from test_v10_init import manifest

from marketworld.scenarios.windows import PROTOCOL, replay_scores, run_windows
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager
from marketworld.storage.operator_lock import OperatorLockError, operator_lock
from marketworld.storage.sqlite import StorageError
from marketworld.storage.terminal_compaction import compact_completed_hybrid
from marketworld.storage.v10_init import InitManifest, initialize_v10


def _finished(tmp_path: Path) -> tuple[Path, int]:
    root = tmp_path / "world"
    def decide(req):
        return json.dumps({
            "protocol": PROTOCOL, "round": req["round"],
            "observed_revision": req["observation"]["market_revision"], "actions": [],
        })
    run_windows(_small(), root, decide, storage_engine="v14-lab")
    path = root / "market.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        # Synthetic free-page allocation fixture; do not mutate any evidence.
        # Produces the same physical free-list condition as a large sealed run.
        db.execute("CREATE TABLE compaction_test_fixture (payload BLOB)")
        db.execute("INSERT INTO compaction_test_fixture VALUES (zeroblob(512*1024))")
        db.commit()
        db.execute("DROP TABLE compaction_test_fixture")
        db.commit()
        assert db.execute("PRAGMA freelist_count").fetchone()[0] > 100
        head = db.execute("SELECT head_sequence FROM runs").fetchone()[0]
    return path, head


def _logical_snapshot(path: Path) -> dict:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        schemas = db.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name"
        ).fetchall()
        return {
            "schema": schemas,
            "tables": {
                name: sorted(db.execute(f'SELECT * FROM "{name}"').fetchall(), key=repr)
                for kind, name, _, _ in schemas if kind == "table"
            },
        }


def test_compaction_preserves_all_table_bytes_and_replay(tmp_path: Path) -> None:
    path, head = _finished(tmp_path)
    before = _logical_snapshot(path)
    recovered = recover_hybrid(path)
    scores = replay_scores(path, _small(), storage_engine="v14-lab")
    old_bytes = path.stat().st_size
    partial = compact_completed_hybrid(path, "interactive", expected_head=head, max_pages=7)
    assert partial.before_free_pages - partial.after_free_pages == 7
    assert partial.chunks == 1 and not partial.fully_reclaimed
    assert old_bytes - path.stat().st_size == partial.reclaimed_bytes
    assert _logical_snapshot(path) == before
    complete = compact_completed_hybrid(path, "interactive", expected_head=head)
    assert complete.fully_reclaimed and complete.after_free_pages == 0
    assert complete.reclaimed_bytes + partial.reclaimed_bytes == old_bytes - path.stat().st_size
    assert _logical_snapshot(path) == before
    assert recover_hybrid(path) == recovered
    assert replay_scores(path, _small(), storage_engine="v14-lab") == scores
    noop = compact_completed_hybrid(path, "interactive", expected_head=head)
    assert noop.reclaimed_bytes == 0 and noop.chunks == 0 and noop.fully_reclaimed


def test_interrupted_budget_keeps_evidence_and_releases_lock(tmp_path: Path) -> None:
    path, head = _finished(tmp_path)
    before = _logical_snapshot(path)
    recovered = recover_hybrid(path)
    calls = 0
    def check():
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("injected budget stop")
    with pytest.raises(RuntimeError, match="budget stop"):
        compact_completed_hybrid(
            path, "interactive", expected_head=head, max_pages=10, check_budget=check,
        )
    assert _logical_snapshot(path) == before
    assert recover_hybrid(path) == recovered
    # The completed trial remains reopenable after an interruption and lock
    # ownership was released; no stale in-memory scoring result is reused.
    result = compact_completed_hybrid(path, "interactive", expected_head=head)
    assert result.fully_reclaimed


def test_refuses_live_hot_or_wrong_head_and_owned_workspace(tmp_path: Path) -> None:
    path = tmp_path / "live.db"
    initialize_v10(path, InitManifest.model_validate(manifest()), engine="v14-lab")
    with open_hybrid_manager(path) as manager:
        head = manager._store.timeline_head_sequence("single")
    with pytest.raises(StorageError, match="completed fully sealed head"):
        compact_completed_hybrid(path, "single", expected_head=head)
    with open_hybrid_manager(path) as manager:
        manager.advance_run("single", 10)
        head = manager._store.timeline_head_sequence("single")
    # Completed but still has a mutable hot suffix.
    with pytest.raises(StorageError, match="completed fully sealed head"):
        compact_completed_hybrid(path, "single", expected_head=head)
    finished, head = _finished(tmp_path)
    with pytest.raises(StorageError, match="completed fully sealed head"):
        compact_completed_hybrid(finished, "interactive", expected_head=head + 1)
    with operator_lock(finished), pytest.raises(OperatorLockError):
        compact_completed_hybrid(finished, "interactive", expected_head=head)
