"""External-anchor incremental verification and crash recovery boundaries."""

import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage import action_locator
from marketworld.storage.hybrid_anchored import (
    _verify_new_locators,
    extend_sealed_prefix_anchored,
    sync_hybrid_suffix_anchored,
)
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.incremental_anchor import (
    audit_incremental_anchor,
    create_incremental_anchor,
    decode_anchor,
)
from marketworld.storage.locator_migration import migrate_v10_to_v11
from marketworld.storage.sealed_range import SealError
from marketworld.storage.segmented_locator import SegmentedLocator
from marketworld.storage.sqlite import SQLiteStore

RUN_ID = "profile-persisted"
KEY = b"anchored-test-key-32-bytes-or-more!!"


def test_incremental_locator_verification_enforces_collision_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fingerprint = b"\x91" * 4
    locator, _ = SegmentedLocator(fingerprint_bytes=4).append(
        65,
        ((fingerprint, sequence) for sequence in range(1, 66)),
        count=65,
    )

    class Source:
        @staticmethod
        def execute(_sql: str, _params: tuple[str, int, int]) -> list[tuple[str, str, int]]:
            return [("seller", "action-1", 1)]

    class Reader:
        _segmented_locator = locator

    monkeypatch.setattr(
        action_locator,
        "action_fingerprint",
        lambda *_args, digest_size=8: fingerprint[:digest_size],
    )
    monkeypatch.setattr(
        "marketworld.storage.hybrid_anchored.EvidenceReader",
        lambda _candidate, _run_id: Reader(),
    )
    with pytest.raises(SealError, match="exceeds collision safety budget"):
        _verify_new_locators(
            Source(), object(), "run", 1, 1,
            action_locator.SEGMENTED_SINGLE_RUN_VERSION,
        )


def _snapshot(path: Path) -> tuple[object, ...]:
    with closing(sqlite3.connect(path)) as db:
        return (
            db.execute("SELECT * FROM sealed_prefix").fetchall(),
            db.execute("SELECT * FROM sealed_blocks ORDER BY first_sequence").fetchall(),
            db.execute("SELECT * FROM timeline ORDER BY sequence").fetchall(),
            db.execute("SELECT * FROM action_trades ORDER BY sequence,trade_index").fetchall(),
            db.execute("SELECT * FROM sealed_actions ORDER BY sequence").fetchall()
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='sealed_actions'"
            ).fetchone() else db.execute(
                "SELECT * FROM sealed_action_fingerprints ORDER BY sequence"
            ).fetchall(),
        )


def _start_sync_run(
    path: Path,
) -> tuple[SQLiteStore, RunManager, ParticipantPrincipal]:
    store = SQLiteStore(path)
    manager = RunManager(store, checkpoint_interval_events=None)
    manager.create_run(ExperimentConfig(
        RUN_ID, 42, (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),), 10,
    ))
    buyer = manager.authenticate(RUN_ID, manager.register_participant(
        RUN_ID, "buyer", cash_minor=10000,
    ))
    seller = manager.authenticate(RUN_ID, manager.register_participant(
        RUN_ID, "seller", positions={"ACME": 10},
    ))
    manager.start_run(RUN_ID)
    assert manager.submit_order(
        seller, "ask", "ask", "ACME", Side.SELL, 100, 2,
    ).accepted
    manager.checkpoint_run(RUN_ID)
    return store, manager, buyer


@pytest.mark.parametrize("compact", [False, True])
def test_anchor_incremental_extension_and_lost_token_recovery(
    tmp_path: Path, compact: bool,
) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    run_profile(source, pairs=20)
    build_hybrid_direct(
        source, candidate, RUN_ID, through_sequence=8, block_rows=4, compact=compact,
    )
    before_state = recover_hybrid(candidate)
    original_anchor = create_incremental_anchor(source, candidate, RUN_ID, key=KEY)
    parsed = decode_anchor(original_anchor, KEY)
    assert parsed.through_sequence == 8
    assert parsed.block_count == 2
    assert parsed.source_head_sequence >= parsed.through_sequence
    assert "hmac_sha256" in json.loads(original_anchor)
    assert KEY.decode("ascii") not in original_anchor.decode("ascii")
    assert audit_incremental_anchor(
        source, candidate, RUN_ID, original_anchor, key=KEY,
    )["verified"] is True

    extended = extend_sealed_prefix_anchored(
        source, candidate, RUN_ID, through_sequence=20,
        anchor_token=original_anchor, key=KEY, block_rows=4,
    )
    next_anchor = extended["anchor_token"]
    assert isinstance(next_anchor, bytes)
    assert extended["incremental_suffix_exact_match"] is True
    assert extended["full_historical_audit"] is False
    assert extended["verified_suffix_rows"] == 12
    assert decode_anchor(next_anchor, KEY).through_sequence == 20
    assert recover_hybrid(candidate) == before_state

    # Simulate a process that committed SQLite and lost the returned token.
    recovered = extend_sealed_prefix_anchored(
        source, candidate, RUN_ID, through_sequence=20,
        anchor_token=original_anchor, key=KEY, block_rows=4,
    )
    assert recovered["new_blocks"] == 0
    assert recovered["anchor_token"] == next_anchor
    assert audit_incremental_anchor(
        source, candidate, RUN_ID, next_anchor, key=KEY,
    )["verified"] is True


def test_anchor_rejects_wrong_key_and_corrupt_source_suffix(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN_ID, through_sequence=8, block_rows=4)
    token = create_incremental_anchor(source, candidate, RUN_ID, key=KEY)

    with pytest.raises(SealError, match="authentication"):
        extend_sealed_prefix_anchored(
            source, candidate, RUN_ID, through_sequence=20,
            anchor_token=token, key=b"wrong-key-that-is-long-enough-to-test",
        )

    with closing(sqlite3.connect(source)) as db:
        db.execute("UPDATE timeline SET event_hash=zeroblob(32) WHERE sequence=12")
        db.commit()
    before = _snapshot(candidate)
    with pytest.raises(SealError, match="source suffix event hash"):
        extend_sealed_prefix_anchored(
            source, candidate, RUN_ID, through_sequence=20,
            anchor_token=token, key=KEY, block_rows=4,
        )
    assert _snapshot(candidate) == before


def test_anchor_rejects_candidate_rollback(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    stale_candidate = tmp_path / "stale-candidate.sqlite3"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN_ID, through_sequence=8, block_rows=4)
    token = create_incremental_anchor(source, candidate, RUN_ID, key=KEY)
    shutil.copy2(candidate, stale_candidate)
    updated = extend_sealed_prefix_anchored(
        source, candidate, RUN_ID, through_sequence=20,
        anchor_token=token, key=KEY, block_rows=4,
    )["anchor_token"]
    assert isinstance(updated, bytes)
    with pytest.raises(SealError, match="behind the external evidence anchor"):
        extend_sealed_prefix_anchored(
            source, stale_candidate, RUN_ID, through_sequence=20,
            anchor_token=updated, key=KEY, block_rows=4,
        )


def test_anchor_fast_path_rejects_candidate_hot_corruption(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN_ID, through_sequence=8, block_rows=4)
    token = create_incremental_anchor(source, candidate, RUN_ID, key=KEY)
    with closing(sqlite3.connect(candidate)) as db:
        db.execute("UPDATE timeline SET payload_json='{}' WHERE sequence=12")
        db.commit()
    before = _snapshot(candidate)
    with pytest.raises(SealError, match="hot evidence"):
        extend_sealed_prefix_anchored(
            source, candidate, RUN_ID, through_sequence=20,
            anchor_token=token, key=KEY, block_rows=4,
        )
    assert _snapshot(candidate) == before


def test_anchor_full_audit_detects_post_anchor_block_corruption(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN_ID, through_sequence=8, block_rows=4)
    token = create_incremental_anchor(source, candidate, RUN_ID, key=KEY)
    with closing(sqlite3.connect(candidate)) as db:
        payload = bytearray(db.execute(
            "SELECT timeline FROM sealed_blocks WHERE first_sequence=1"
        ).fetchone()[0])
        payload[-1] ^= 1
        db.execute(
            "UPDATE sealed_blocks SET timeline=? WHERE first_sequence=1", (bytes(payload),),
        )
        db.commit()
    with pytest.raises(SealError):
        audit_incremental_anchor(source, candidate, RUN_ID, token, key=KEY)


def test_lost_anchor_recovery_revalidates_unacknowledged_blocks(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN_ID, through_sequence=8, block_rows=4)
    old_anchor = create_incremental_anchor(source, candidate, RUN_ID, key=KEY)
    new_anchor = extend_sealed_prefix_anchored(
        source, candidate, RUN_ID, through_sequence=20,
        anchor_token=old_anchor, key=KEY, block_rows=4,
    )["anchor_token"]
    assert isinstance(new_anchor, bytes)
    with closing(sqlite3.connect(candidate)) as db:
        payload = bytearray(db.execute(
            "SELECT timeline FROM sealed_blocks WHERE first_sequence=9"
        ).fetchone()[0])
        payload[-1] ^= 1
        db.execute(
            "UPDATE sealed_blocks SET timeline=? WHERE first_sequence=9", (bytes(payload),),
        )
        db.commit()
    with pytest.raises(SealError):
        extend_sealed_prefix_anchored(
            source, candidate, RUN_ID, through_sequence=20,
            anchor_token=old_anchor, key=KEY, block_rows=4,
        )


def test_anchor_extension_rolls_back_partial_range_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage import hybrid_anchored

    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN_ID, through_sequence=8, block_rows=4)
    token = create_incremental_anchor(source, candidate, RUN_ID, key=KEY)
    before = _snapshot(candidate)
    original = hybrid_anchored.__dict__["build_range"]

    def fail_second(
        db: sqlite3.Connection, run_id: str, first: int, last: int, **kwargs: Any,
    ) -> Any:
        if first > 9:
            raise SealError("injected anchored range failure")
        return original(db, run_id, first, last, **kwargs)

    monkeypatch.setattr(hybrid_anchored, "build_range", fail_second)
    with pytest.raises(SealError, match="injected anchored range failure"):
        extend_sealed_prefix_anchored(
            source, candidate, RUN_ID, through_sequence=20,
            anchor_token=token, key=KEY, block_rows=4,
        )
    assert _snapshot(candidate) == before
    assert recover_hybrid(candidate)["verified"] is True


@pytest.mark.parametrize("compact", [False, True])
def test_anchor_syncs_new_authoritative_suffix_then_seals(
    tmp_path: Path, compact: bool,
) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    rebuilt = tmp_path / "rebuilt.sqlite3"
    store, manager, buyer = _start_sync_run(source)
    try:
        initial_head = store.timeline_head_sequence(RUN_ID)
        build_hybrid_direct(
            source, candidate, RUN_ID, through_sequence=initial_head,
            compact=compact, block_rows=4,
        )
        anchor = create_incremental_anchor(source, candidate, RUN_ID, key=KEY)
        initial = decode_anchor(anchor, KEY)

        assert manager.submit_order(
            buyer, "bid-1", "bid-1", "ACME", Side.BUY, 100, 1,
        ).accepted
        manager.advance_run(RUN_ID, 2)
        manager.checkpoint_run(RUN_ID)
        assert manager.submit_order(
            buyer, "bid-2", "bid-2", "ACME", Side.BUY, 100, 1,
        ).accepted
        manager.advance_run(RUN_ID, 10)
        manager.checkpoint_run(RUN_ID)
        head = store.timeline_head_sequence(RUN_ID)

        synced = sync_hybrid_suffix_anchored(
            source, candidate, RUN_ID, anchor_token=anchor, key=KEY,
        )
        next_anchor = synced["anchor_token"]
        assert isinstance(next_anchor, bytes)
        assert synced["old_head"] == initial.source_head_sequence
        assert synced["new_head"] == head
        assert synced["appended_fills"] == 2
        assert synced["incremental_suffix_exact_match"] is True

        # Replaying the old token models a lost response after the DB commit.
        recovered = sync_hybrid_suffix_anchored(
            source, candidate, RUN_ID, anchor_token=anchor, key=KEY,
        )
        assert recovered["appended_timeline_rows"] == 0
        assert recovered["anchor_token"] == next_anchor

        extended = extend_sealed_prefix_anchored(
            source, candidate, RUN_ID, through_sequence=head,
            anchor_token=next_anchor, key=KEY, block_rows=4,
        )
        final_anchor = extended["anchor_token"]
        assert isinstance(final_anchor, bytes)
        # The caller can still have the pre-sync token after both DB commits.
        retry = sync_hybrid_suffix_anchored(
            source, candidate, RUN_ID, anchor_token=anchor, key=KEY,
        )
        assert retry["appended_timeline_rows"] == 0
        assert retry["anchor_token"] == final_anchor

        build_hybrid_direct(
            source, rebuilt, RUN_ID, through_sequence=head,
            compact=compact, block_rows=4,
        )
        assert recover_hybrid(candidate) == recover_hybrid(rebuilt)
        assert audit_incremental_anchor(
            source, candidate, RUN_ID, final_anchor, key=KEY,
        )["verified"] is True
    finally:
        store.close()


def test_v11_anchor_syncs_and_seals_runless_locator_rows(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    initial_v10 = tmp_path / "initial-v10.sqlite3"
    candidate = tmp_path / "candidate-v11.sqlite3"
    baseline_v10 = tmp_path / "baseline-v10.sqlite3"
    baseline_v11 = tmp_path / "baseline-v11.sqlite3"
    store, manager, buyer = _start_sync_run(source)
    try:
        initial_head = store.timeline_head_sequence(RUN_ID)
        build_hybrid_direct(
            source, initial_v10, RUN_ID, through_sequence=initial_head,
            compact=True, block_rows=4,
        )
        migrate_v10_to_v11(initial_v10, candidate)
        anchor = create_incremental_anchor(source, candidate, RUN_ID, key=KEY)
        assert decode_anchor(anchor, KEY).version == 11

        assert manager.submit_order(
            buyer, "bid-v11-1", "bid-v11-1", "ACME", Side.BUY, 100, 1,
        ).accepted
        assert manager.submit_order(
            buyer, "bid-v11-2", "bid-v11-2", "ACME", Side.BUY, 100, 1,
        ).accepted
        head = store.timeline_head_sequence(RUN_ID)

        synced = sync_hybrid_suffix_anchored(
            source, candidate, RUN_ID, anchor_token=anchor, key=KEY,
        )
        synced_anchor = synced["anchor_token"]
        assert isinstance(synced_anchor, bytes)
        assert synced["appended_fills"] == 2
        assert synced["incremental_suffix_exact_match"] is True

        sealed = extend_sealed_prefix_anchored(
            source, candidate, RUN_ID, through_sequence=head,
            anchor_token=synced_anchor, key=KEY, block_rows=4,
        )
        final_anchor = sealed["anchor_token"]
        assert isinstance(final_anchor, bytes)
        assert decode_anchor(final_anchor, KEY).version == 11
        assert sealed["action_locators"] == 2

        retry = sync_hybrid_suffix_anchored(
            source, candidate, RUN_ID, anchor_token=anchor, key=KEY,
        )
        assert retry["appended_timeline_rows"] == 0
        assert retry["anchor_token"] == final_anchor

        build_hybrid_direct(
            source, baseline_v10, RUN_ID, through_sequence=head,
            compact=True, block_rows=4,
        )
        migrate_v10_to_v11(baseline_v10, baseline_v11)
        assert recover_hybrid(candidate) == recover_hybrid(baseline_v11)
        assert audit_incremental_anchor(
            source, candidate, RUN_ID, final_anchor, key=KEY,
        )["verified"] is True
    finally:
        store.close()

def test_anchor_audit_uses_pinned_candidate_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage import incremental_anchor

    source, candidate = tmp_path / "source.db", tmp_path / "candidate.db"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN_ID, through_sequence=8, block_rows=4, compact=True)
    with closing(sqlite3.connect(candidate)) as db:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    original = incremental_anchor._verify

    def compare_then_mutate(*args: Any, **kwargs: Any) -> int:
        result = original(*args, **kwargs)
        with closing(sqlite3.connect(candidate)) as writer, writer:
            writer.execute("UPDATE sealed_blocks SET digest=zeroblob(32) WHERE first_sequence=1")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(incremental_anchor, "_verify", compare_then_mutate)
        token = create_incremental_anchor(source, candidate, RUN_ID, key=KEY)

    with pytest.raises(ValueError):
        audit_incremental_anchor(source, candidate, RUN_ID, token, key=KEY)
