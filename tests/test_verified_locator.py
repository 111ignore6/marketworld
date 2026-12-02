"""V10 admission binds a derived locator to original action identities."""

from pathlib import Path

import pytest

from marketworld.market.models import Side
from marketworld.storage.group_commit import Cancel, Submit, open_group_writer
from marketworld.storage.incremental_anchor import create_incremental_anchor
from marketworld.storage.locator_snapshot import load_snapshot, publish_snapshot
from marketworld.storage.sealed_range import SealError
from marketworld.storage.segmented_locator import SegmentedLocator
from marketworld.storage.verified_locator import open_verified_locator

from test_group_commit import RUN, candidate


@pytest.mark.parametrize("filtered", [False, True])
def test_verified_locator_extension(tmp_path: Path, filtered: bool) -> None:
    path, buyer, seller = candidate(tmp_path)
    key = b"k" * 32
    token = create_incremental_anchor(tmp_path / "initial.sqlite3", path, RUN, key=key)
    with open_verified_locator(path, token, key=key) as admitted:
        first = admitted.snapshot
        assert admitted.sealed_action_sequence("buyer", "bid") is None
    with open_group_writer(path, RUN) as writer:
        writer.commit((
            Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
            Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
        ))
        head = writer.checkpoint()
        report = writer.seal(through_sequence=head, anchor_token=token, key=key)
    updated = report["anchor_token"]
    assert isinstance(updated, bytes)
    with pytest.raises(SealError, match="anchor"):
        with open_verified_locator(path, token, key=key):
            pass
    with open_verified_locator(path, updated, key=key, previous=first,
                               filtered=filtered) as admitted:
        assert admitted.sealed_action_sequence("buyer", "bid") is not None
        assert admitted.sealed_action_sequence("seller", "ask") is not None
        assert admitted.sealed_action_sequence("seller", "bid") is None
        assert admitted.sealed_action_sequence("buyer", "missing") is None
        snapshot = admitted.snapshot
    sidecar = tmp_path / "locator.db"
    tag = publish_snapshot(sidecar, snapshot, run_id=RUN, anchor=updated, key=key,
                           expected=None)
    loaded = load_snapshot(sidecar, run_id=RUN, anchor=updated, key=key, expected=tag)
    with open_verified_locator(path, updated, key=key, previous=loaded) as admitted:
        assert admitted.snapshot == snapshot
    incomplete, _ = SegmentedLocator().append(head, [], count=0)
    with pytest.raises(SealError, match="authoritative index"):
        with open_verified_locator(path, updated, key=key, previous=incomplete):
            pass


def test_verified_locator_filter_is_active(tmp_path: Path) -> None:
    path, _, seller = candidate(tmp_path)
    key = b"f" * 32
    token = create_incremental_anchor(tmp_path / "initial.sqlite3", path, RUN, key=key)
    with open_group_writer(path, RUN) as writer:
        commands: list[Submit | Cancel] = []
        for i in range(80):
            order = f"order-{i}"
            commands.extend((
                Submit(seller, f"ask-{i}", order, "ACME", Side.SELL, 100, 1),
                Cancel(seller, f"cancel-{i}", order),
            ))
        receipts = writer.commit(commands)
        assert all(receipt.accepted for receipt in receipts)
        head = writer.checkpoint()
        report = writer.seal(through_sequence=head, anchor_token=token, key=key)
    token = report["anchor_token"]
    assert isinstance(token, bytes)
    with open_verified_locator(path, token, key=key) as plain:
        expected = [
            plain.sealed_action_sequence("seller", command.action_id) for command in commands
        ]
        assert all(sequence is not None for sequence in expected)
        snapshot = plain.snapshot
    with open_verified_locator(path, token, key=key, previous=snapshot,
                               filtered=True) as accelerated:
        assert accelerated.filter_bytes >= 160
        assert [
            accelerated.sealed_action_sequence("seller", command.action_id)
            for command in commands
        ] == expected
        assert accelerated.sealed_action_sequence("buyer", "ask-0") is None
        assert accelerated.sealed_action_sequence("seller", "missing") is None
        keys = [("seller", command.action_id) for command in reversed(commands)]
        keys.extend([("buyer", "ask-0"), ("seller", "missing"), keys[0]])
        assert accelerated.sealed_action_sequences(keys) == tuple(
            accelerated.sealed_action_sequence(*key) for key in keys
        )
        assert accelerated.sealed_action_sequences([]) == ()
        with pytest.raises(SealError):
            accelerated.sealed_action_sequences([keys[0]] * 513)
