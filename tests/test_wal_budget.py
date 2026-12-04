"""Real V10 WAL experiments: reader pinning and abrupt process exit."""

import json
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from test_group_commit import RUN, candidate

from marketworld.benchmarks.wal_budget_compare import lab_writer
from marketworld.market.models import Side
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid


def test_pinned_reader_blocks_full_checkpoint(tmp_path: Path) -> None:
    path, buyer, seller = candidate(tmp_path)
    ask = Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1)
    bid = Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
    with lab_writer(path, RUN, 1) as writer:
        with closing(sqlite3.connect(path, isolation_level=None)) as reader:
            reader.execute("BEGIN")
            head = reader.execute("SELECT head_sequence FROM runs").fetchone()[0]
            receipts = writer.commit((ask, bid))
            assert all(receipt.accepted for receipt in receipts)
            assert reader.execute("SELECT head_sequence FROM runs").fetchone()[0] == head
            checkpoint = writer._store._connection.execute(
                "PRAGMA wal_checkpoint(PASSIVE)"
            ).fetchone()
            # A checkpoint threshold is a trigger, not a hard size cap.
            assert checkpoint[1] > checkpoint[2]
            reader.rollback()
        assert writer.commit((bid,)) == (receipts[1],)
    assert recover_hybrid(path)["runs"][RUN]["head_sequence"] == head + 2


def test_abrupt_wal_exit_preserves_only_committed_group(tmp_path: Path) -> None:
    path, buyer, seller = candidate(tmp_path)
    reference = tmp_path / "reference.db"
    shutil.copyfile(path, reference)
    ask = Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1)
    bid = Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
    with open_group_writer(reference, RUN) as writer:
        receipts = writer.commit((ask, bid))
    expected = recover_hybrid(reference)
    child = """
import json
import os
import sys
from pathlib import Path
from marketworld.benchmarks.wal_budget_compare import lab_writer
from marketworld.market.models import Side
from marketworld.storage.group_commit import Submit

data = json.load(sys.stdin)
with lab_writer(Path(data["path"]), data["run"], 256) as writer:
    receipts = writer.commit((
        Submit(data["seller"], "ask", "ask", "ACME", Side.SELL, 100, 1),
        Submit(data["buyer"], "bid", "bid", "ACME", Side.BUY, 100, 1),
    ))
    assert all(receipt.accepted for receipt in receipts)
    with writer._store.action_group():
        principal = writer._manager.authenticate(data["run"], data["buyer"])
        receipt = writer._manager.submit_order(
            principal, "uncommitted", "uncommitted", "ACME", Side.BUY, 100, 1,
        )
        assert receipt.accepted
        os._exit(73)
"""
    result = subprocess.run(
        [sys.executable, "-c", child],
        input=json.dumps({"path": str(path), "run": RUN, "buyer": buyer, "seller": seller}),
        text=True, capture_output=True, timeout=60, check=False,
    )
    assert result.returncode == 73, result.stderr
    assert path.with_name(path.name + "-wal").exists()
    assert recover_hybrid(path) == expected
    # Explicit cleanup of a disposable lab file, after the only child has exited.
    # Do not auto-remove lock directories or WAL sidecars in the normal service.
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        assert db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
        assert db.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
    path.with_name(path.name + ".writer-lock").rmdir()
    with open_group_writer(path, RUN) as writer:
        assert writer.commit((ask, bid)) == receipts
        assert writer._store.action_record(RUN, "buyer", "uncommitted") is None
    assert recover_hybrid(path) == expected
