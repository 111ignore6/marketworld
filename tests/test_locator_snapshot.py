"""Derived locator authentication and publication boundaries."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.storage.locator_snapshot import load_snapshot, publish_snapshot, snapshot_tag
from marketworld.storage.segmented_locator import SegmentedLocator

KEY = b"k" * 32


def test_cas(tmp_path: Path) -> None:
    path = tmp_path / "derived.db"
    snapshot, _ = SegmentedLocator().append(4, [(b"x" * 8, 2)], count=1)
    tag = publish_snapshot(path, snapshot, run_id="r", anchor=b"a", key=KEY, expected=None)
    assert tag == snapshot_tag(snapshot, run_id="r", anchor=b"a", key=KEY)
    assert load_snapshot(path, run_id="r", anchor=b"a", key=KEY, expected=tag) == snapshot
    new, _ = snapshot.append(8, [(b"x" * 8, 7)], count=1)
    with pytest.raises(ValueError, match="stale"):
        publish_snapshot(path, new, run_id="r", anchor=b"b", key=KEY, expected=None)
    updated = publish_snapshot(path, new, run_id="r", anchor=b"b", key=KEY, expected=tag)
    assert load_snapshot(path, run_id="r", anchor=b"b", key=KEY, expected=updated) == new
    assert publish_snapshot(path, new, run_id="r", anchor=b"b", key=KEY, expected=tag) == updated
    with pytest.raises(ValueError):
        load_snapshot(path, run_id="r", anchor=b"a", key=KEY, expected=tag)
    with pytest.raises(ValueError):
        publish_snapshot(path, snapshot, run_id="r", anchor=b"a", key=KEY, expected=updated)
    with pytest.raises(ValueError):
        load_snapshot(path, run_id="r", anchor=b"b", key=b"z" * 32, expected=updated)


@pytest.mark.parametrize("sql", [
    "UPDATE segments SET packed=zeroblob(length(packed))",
    "DELETE FROM segments",
    "UPDATE segments SET digest=zeroblob(32)",
])
def test_tamper(tmp_path: Path, sql: str) -> None:
    path = tmp_path / "derived.db"
    snapshot, _ = SegmentedLocator().append(4, [(b"x" * 8, 2)], count=1)
    tag = publish_snapshot(path, snapshot, run_id="r", anchor=b"a", key=KEY, expected=None)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(sql)
    with pytest.raises(ValueError):
        load_snapshot(path, run_id="r", anchor=b"a", key=KEY, expected=tag)
    with pytest.raises(ValueError):
        publish_snapshot(path, snapshot, run_id="r", anchor=b"a", key=KEY, expected=tag)


def test_unrelated(tmp_path: Path) -> None:
    path = tmp_path / "other.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE unrelated(x)")
    with pytest.raises(ValueError):
        publish_snapshot(path, SegmentedLocator(), run_id="r", anchor=b"a", key=KEY, expected=None)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT name FROM sqlite_schema").fetchall() == [("unrelated",)]
