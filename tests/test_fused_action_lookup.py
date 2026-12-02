"""V10 fused cold/hot lookup retains exact collision resolution."""

from pathlib import Path

from test_group_commit import RUN, candidate

from marketworld.market.models import Side
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.group_commit import Submit, open_group_writer


def test_absent_probe_uses_one_compound_statement(tmp_path: Path) -> None:
    path, buyer, _ = candidate(tmp_path)
    with open_group_writer(path, RUN) as writer:
        command = Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
        receipt = writer.commit((command,))[0]
        assert receipt.accepted
        store = writer._store
        with store.snapshot():
            reader = EvidenceReader(store._connection, RUN)
            statements = []
            store._connection.set_trace_callback(statements.append)
            try:
                assert reader.action("buyer", "missing") is None
                assert len(statements) == 1
                assert "UNION ALL" in statements[0]
            finally:
                store._connection.set_trace_callback(None)
            raw = reader.action("buyer", "bid")
            assert raw is not None and raw[4:6] == ("buyer", "bid")
        head = writer.checkpoint()
        writer.seal(through_sequence=head)
        with store.snapshot():
            reader = EvidenceReader(store._connection, RUN)
            sealed = reader.action("buyer", "bid")
            assert sealed == raw
            assert reader.action("seller", "bid") is None
        assert writer.commit((command,))[0] == receipt
