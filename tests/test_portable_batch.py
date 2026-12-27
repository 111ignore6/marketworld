"""Exercise extracted application layout and external entrant scoring."""

from __future__ import annotations

import json
import runpy
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_portable_application_layout_runs_scored_batch(tmp_path: Path) -> None:
    app = tmp_path / "extracted app"
    (app / "entrants").mkdir(parents=True)
    (app / "scenarios").mkdir()
    for name in ("entrant_a.py", "entrant_b.py"):
        shutil.copyfile(ROOT / "examples/entrants" / name, app / "entrants" / name)
    for name in ("reference-liquidity-halt-v1.json", "information-shock-v1.json"):
        shutil.copyfile(ROOT / "scenarios" / name, app / "scenarios" / name)
    launch = runpy.run_path(str(ROOT / "tools/portable_batch.py"))["launch"]
    output = tmp_path / "独立 参赛"
    assert launch(app, output) == 0
    report = json.loads((output / "verified-scores.json").read_text(encoding="utf-8"))
    assert report["storage_engine"] == "v14-lab"
    assert report["planned_trials"] == report["scored_trials"] == 8
    assert report["independently_replayed_trials"] == 8
    assert report["commitment"] == (output / "commitment.txt").read_text().strip()
    dbs = list((output / "control/runs").rglob("market.sqlite3"))
    assert len(dbs) == 8
    for db in dbs:
        with closing(sqlite3.connect(db)) as sql:
            assert sql.execute("PRAGMA user_version").fetchone()[0] == 14
            assert sql.execute("SELECT DISTINCT compression FROM checkpoints").fetchall() == [
                ("lab-reservation-history-v1",),
            ]
            # Every completed world is sealed, not a V8 staging DB.
            assert sql.execute("SELECT COUNT(*) FROM timeline").fetchone()[0] == 0
    assert '"seed":' not in json.dumps(report)
    with pytest.raises(FileExistsError):
        launch(app, output)
