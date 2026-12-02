"""Single-statement reader admission retains current schema and boundary checks."""

from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.group_commit import open_group_writer
from marketworld.storage.sealed_range import SealError


@pytest.mark.parametrize("compact", [False, True])
def test_current_reader_layout_and_head_use_one_statement(tmp_path: Path, compact: bool) -> None:
    path, _, _ = candidate(tmp_path, compact)
    with open_group_writer(path, RUN) as writer:
        store = writer._store
        with store.snapshot():
            db = store._connection
            statements = []
            db.set_trace_callback(statements.append)
            try:
                reader = EvidenceReader(db, RUN)
            finally:
                db.set_trace_callback(None)
            # SQLite's table-valued pragma may emit an internal trace entry.
            outer = [s for s in statements if not s.startswith("--")]
            assert len(outer) == 1
            assert reader.version == (10 if compact else 9)
            assert reader.head == reader.prefix
        with pytest.raises(SealError, match="layout mismatch"):
            with store.action_group():
                db = store._connection
                unexpected = "sealed_actions" if compact else "sealed_action_fingerprints"
                db.execute(f"CREATE TABLE {unexpected}(x)")
                EvidenceReader(db, RUN)
        with store.snapshot():
            assert EvidenceReader(store._connection, RUN).version == (10 if compact else 9)
