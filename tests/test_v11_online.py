"""Schema 11's single-run locator supports the same online V10 writer path."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.api.v10_gateway import open_v10_gateway
from marketworld.market.models import Side
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.locator_migration import migrate_v10_to_v11
from marketworld.storage.v10_operator import inspect_v10


@pytest.mark.parametrize("prepared", [False, True])
@pytest.mark.parametrize("forced_collision", [False, True])
def test_v11_runless_locator_online_append_and_seal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prepared: bool,
    forced_collision: bool,
) -> None:
    source = tmp_path / "initial.sqlite3"
    _, buyer, seller = candidate(tmp_path)
    v11 = tmp_path / "v11.sqlite3"
    if forced_collision:
        from marketworld.storage import action_locator

        def collide(participant_id: str, action_id: str) -> bytes:
            del participant_id, action_id
            return bytes(8)

        monkeypatch.setattr(action_locator, "action_fingerprint", collide)
    built = build_hybrid_direct(
        source, v11, RUN, through_sequence=1, compact=True,
        omit_locator_run_id=True, omit_chain_hashes=True,
    )
    assert built["version"] == 11
    assert inspect_v10(v11)["version"] == 11

    ask = Submit(seller, "ask-v11", "ask-v11", "ACME", Side.SELL, 100, 2)
    bid = Submit(buyer, "bid-v11", "bid-v11", "ACME", Side.BUY, 100, 1)
    with open_v10_gateway(v11) as gateway:
        assert gateway._run_id == RUN
    with open_group_writer(v11, RUN, required_version=11) as writer:
        receipts = writer.commit((ask, bid, bid))
        assert receipts[1] == receipts[2]
        assert len(receipts[1].trades) == 1
        head = writer.checkpoint()
        expected = recover_hybrid(v11)
        if prepared:
            plan = writer.prepare_seal(
                through_sequence=head, block_rows=2, codec="zstd",
                omit_chain_hashes=True,
            )
            result = writer.publish_prepared(plan)
        else:
            result = writer.seal(
                through_sequence=head, block_rows=2, codec="zstd",
                omit_chain_hashes=True,
            )
        assert result["verified"] is True
        assert result["omitted_chain_hashes"] is True
        assert writer.commit((ask, bid)) == receipts[:2]

    with closing(sqlite3.connect(v11)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (11,)
        assert db.execute(
            "SELECT COUNT(*) FROM sealed_action_fingerprint_rows",
        ).fetchone()[0] > 0
    assert recover_hybrid(v11) == expected


def test_v10_to_v11_migration_retains_source_and_recovers_exactly(
    tmp_path: Path,
) -> None:
    source, _, _ = candidate(tmp_path)
    output = tmp_path / "migrated-v11.sqlite3"
    original = source.read_bytes()
    expected = recover_hybrid(source)

    report = migrate_v10_to_v11(source, output)

    assert report["source_retained"] is True
    assert report["exact_independent_recovery_match"] is True
    assert report["external_v10_anchor_reissue_required"] is True
    assert source.read_bytes() == original
    assert inspect_v10(output)["version"] == 11
    assert recover_hybrid(output) == expected


def test_v10_to_v11_migration_does_not_publish_failed_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage import locator_migration
    from marketworld.storage.sqlite import StorageError

    source, _, _ = candidate(tmp_path)
    output = tmp_path / "failed-v11.sqlite3"
    original = source.read_bytes()
    recover = locator_migration.recover_hybrid
    calls = 0

    def reject_migrated(path: Path) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return recover(path) if calls == 1 else {"verified": False}

    monkeypatch.setattr(locator_migration, "recover_hybrid", reject_migrated)
    with pytest.raises(StorageError, match="changed independently recovered state"):
        migrate_v10_to_v11(source, output)
    assert calls == 2
    assert not output.exists()
    assert source.read_bytes() == original
