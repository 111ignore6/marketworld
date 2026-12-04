"""Locator insertion uses exact verified source rows without a second SQL scan."""

from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.market.models import Side
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid


@pytest.mark.parametrize("compact", [False, True])
def test_seal_reuses_verified_action_rows(tmp_path: Path, compact: bool) -> None:
    path, buyer, seller = candidate(tmp_path, compact)
    commands = (
        Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
        Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
    )
    with open_group_writer(path, RUN) as writer:
        receipts = writer.commit(commands)
        head = writer.checkpoint()
        before = recover_hybrid(path)
        statements = []
        db = writer._store._connection
        db.set_trace_callback(statements.append)
        try:
            writer.seal(through_sequence=head, block_rows=2, hot_preflight=True)
        finally:
            db.set_trace_callback(None)
        assert not any(
            "SELECT run_id,participant_id,action_id,sequence FROM timeline" in sql
            for sql in statements
        )
        assert writer.commit(commands) == receipts
    assert recover_hybrid(path) == before
