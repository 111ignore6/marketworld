"""Prepared seal is a bounded proposal, never a trusted snapshot."""

from dataclasses import replace
from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.market.models import Side
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sealed_range import SealError


def test_prepared_seal_allows_later_append(tmp_path: Path) -> None:
    path, buyer, seller = candidate(tmp_path)
    with open_group_writer(path, RUN) as writer:
        commands = (
            Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
            Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
        )
        receipts = writer.commit(commands)
        head = writer.checkpoint()
        plan = writer.prepare_seal(through_sequence=head, block_rows=2)
        later = Submit(buyer, "later", "later", "ACME", Side.BUY, 100, 1)
        extra = writer.commit((later,))
        assert extra[0].accepted
        before = recover_hybrid(path)
        result = writer.publish_prepared(plan)
        assert result["sealed_through"] == head
        assert result["head_sequence"] == head + 1
        assert writer.commit(commands) == receipts
        assert writer.commit((later,)) == extra
    assert recover_hybrid(path) == before


@pytest.mark.parametrize("kind", ["digest", "prefix", "source"])
def test_prepared_publish_rejects_stale_or_tampered(
    tmp_path: Path, kind: str,
) -> None:
    path, buyer, _ = candidate(tmp_path)
    with open_group_writer(path, RUN) as writer:
        writer.commit((Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),))
        head = writer.checkpoint()
        plan = writer.prepare_seal(through_sequence=head, block_rows=1)
        if kind == "digest":
            plan = replace(plan, blocks=plan.blocks[:-1] + (
                replace(plan.blocks[-1], digest=b"x" * 32),
            ))
        elif kind == "prefix":
            writer.seal(through_sequence=head)
        else:
            plan = replace(plan, source_hash=b"x" * 32)
        before = recover_hybrid(path)
        with pytest.raises(SealError):
            writer.publish_prepared(plan)
    assert recover_hybrid(path) == before
