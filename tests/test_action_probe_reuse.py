"""Transaction-local absence evidence never authorizes a different action."""

from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.market.models import Side
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.group_commit import Cancel, Submit, open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import seal_hybrid_hot
from marketworld.storage.sqlite import StorageConflictError


def test_group_reuses_one_exact_probe_per_new_action(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, buyer, seller = candidate(tmp_path)
    original = EvidenceReader.action
    calls = []

    def counted(self, participant_id, action_id):
        calls.append((participant_id, action_id))
        return original(self, participant_id, action_id)

    with open_group_writer(path, RUN) as writer:
        monkeypatch.setattr(EvidenceReader, "action", counted)
        ask = Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 2)
        bid = Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
        cancel = Cancel(seller, "cancel", "ask")
        receipts = writer.commit((ask, bid, cancel, bid))
        assert all(receipt.accepted for receipt in receipts)
        assert receipts[1] == receipts[3]
        assert len(receipts[1].trades) == 1
        assert calls == [
            ("seller", "ask"), ("buyer", "bid"), ("seller", "cancel"), ("buyer", "bid"),
        ]
        assert writer._store._absent_probe is None
        head = writer.checkpoint()
    before = recover_hybrid(path)
    seal_hybrid_hot(path, RUN, through_sequence=head)
    with open_group_writer(path, RUN) as writer:
        assert writer.commit((bid, ask, cancel)) == (receipts[1], receipts[0], receipts[2])
    assert recover_hybrid(path) == before


@pytest.mark.parametrize("sealed", [False, True])
def test_absence_proof_is_not_a_general_uniqueness_bypass(tmp_path: Path, sealed: bool) -> None:
    path, buyer, _ = candidate(tmp_path)
    with open_group_writer(path, RUN) as writer:
        receipt = writer.commit((Submit(buyer, "existing", "existing",
                                        "ACME", Side.BUY, 100, 1),))[0]
        assert receipt.accepted
        head = writer.checkpoint()
    if sealed:
        seal_hybrid_hot(path, RUN, through_sequence=head)
    before = recover_hybrid(path)
    with open_group_writer(path, RUN) as writer:
        store = writer._store
        with store.action_group():
            assert store.action_record(RUN, "buyer", "absent") is None
            assert store._absent_probe == (RUN, "buyer", "absent", head)
        assert store._absent_probe is None
        with pytest.raises(StorageConflictError):
            with store.action_group():
                assert store.action_record(RUN, "buyer", "other") is None
                store.record_action(
                    RUN, "buyer", "existing", "submit_order", 0, "00" * 32,
                    {}, True, {}, expected_head=head, known_absent=True,
                )
    assert recover_hybrid(path) == before
