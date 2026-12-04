"""Native range decoding is byte-exact and retains corruption checks."""

from dataclasses import replace
from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.market.models import Side
from marketworld.storage import sealed_range
from marketworld.storage.block_kernel import use_kernel
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sealed_range import SealError, decode_range


def test_native_range_budget_and_exact_recovery(tmp_path: Path, monkeypatch) -> None:
    pytest.importorskip("marketworld_block_kernel")
    path, buyer, seller = candidate(tmp_path)
    with use_kernel("python"), open_group_writer(path, RUN) as writer:
        assert all(r.accepted for r in writer.commit((
            Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
            Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
        )))
        head = writer.checkpoint()
        writer.seal(through_sequence=head, block_rows=2)
        with writer._store.snapshot():
            reader = EvidenceReader(writer._store._connection, RUN)
            blocks = list(reader._blocks(1, head))
        expected = [decode_range(block) for block in blocks]
    with use_kernel("python"):
        state = recover_hybrid(path)
    with use_kernel("rust"):
        assert recover_hybrid(path) == state
        # Native decoding already accounts for every scalar before row construction.
        def unexpected_scan(_row):
            raise AssertionError("redundant Python scalar budget scan")

        monkeypatch.setattr(sealed_range, "row_input_bytes", unexpected_scan)
        assert [decode_range(block) for block in blocks] == expected
        corrupted = replace(blocks[-1], digest=b"x" * 32)
        with pytest.raises(SealError, match="digest"):
            decode_range(corrupted)
