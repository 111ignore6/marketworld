"""Sealed retry locality without stale readers crossing mutations."""

from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.market.models import Side
from marketworld.storage import evidence_reader
from marketworld.storage.group_commit import Cancel, Submit, open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid


def test_sealed_retry_group_reuses_decode_and_invalidates_on_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, buyer, _ = candidate(tmp_path)
    commands = tuple(
        Submit(buyer, f"bid-{i}", f"bid-{i}", "ACME", Side.BUY, 100, 1)
        for i in range(32)
    )
    with open_group_writer(path, RUN) as writer:
        receipts = writer.commit(commands)
        assert all(receipt.accepted for receipt in receipts)
        head = writer.checkpoint()
        writer.seal(through_sequence=head)
    before = recover_hybrid(path)
    original = evidence_reader.decode_range
    calls = []

    def counted(block):
        calls.append(block.first_sequence)
        return original(block)

    with open_group_writer(path, RUN) as writer:
        monkeypatch.setattr(evidence_reader, "decode_range", counted)
        assert writer.commit(commands) == receipts
        # All new receipts and the checkpoint share one sealed block.
        # The first predecessor belongs to the genesis block and may be decoded.
        assert len(calls) <= 4
        assert writer._store._group_action_reader is None
        assert writer.commit(commands) == receipts
        assert writer._store._group_action_reader is None
        with writer._store.action_group():
            assert writer._store.action_record(RUN, "buyer", "bid-0") is not None
            cached = writer._store._group_action_reader
            assert cached is not None
            principal = writer._manager.authenticate(RUN, buyer)
            new = writer._manager.cancel_order(principal, "cancel", "bid-0")
            assert new.accepted
            assert writer._store._group_action_reader is None
            assert writer._store.action_record(RUN, "buyer", "cancel") is not None
            assert writer._store._group_action_reader is not cached
    assert recover_hybrid(path)["runs"][RUN]["head_sequence"] == (
        before["runs"][RUN]["head_sequence"] + 1
    )
    with open_group_writer(path, RUN) as writer:
        assert writer.commit((Cancel(buyer, "cancel", "bid-0"),))[0] == new
