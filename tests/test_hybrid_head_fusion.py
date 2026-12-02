"""Fused head and anchor reads preserve original append fences."""

from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.market.models import Side
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.sqlite import StaleRunError, StorageError


@pytest.mark.parametrize("hot", [False, True])
def test_fused_head_and_actual_anchor(tmp_path: Path, hot: bool) -> None:
    path, buyer, _ = candidate(tmp_path)
    with open_group_writer(path, RUN) as writer:
        if hot:
            assert writer.commit((
                Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
            ))[0].accepted
        store = writer._store
        with store.snapshot():
            db = store._connection
            head, digest = db.execute(
                "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (RUN,),
            ).fetchone()
            reader = EvidenceReader(db, RUN)
            assert reader.head == head
            assert reader.head_hash == digest
            assert (reader.prefix < head) == hot
            assert store._next_timeline_position(db, RUN, head) == (head + 1, digest)
            with pytest.raises(StaleRunError):
                store._next_timeline_position(db, RUN, head - 1)
            with pytest.raises(StorageError, match="unknown hybrid run"):
                store._next_timeline_position(db, "missing")
        with pytest.raises(StorageError, match="append anchor"):
            with store.action_group():
                db = store._connection
                db.execute("UPDATE runs SET head_hash=? WHERE run_id=?", (b"x" * 32, RUN))
                store._next_timeline_position(db, RUN, head)
        with store.snapshot():
            assert store._next_timeline_position(store._connection, RUN, head) == (
                head + 1, digest,
            )
