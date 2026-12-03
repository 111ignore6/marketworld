"""V15's direct run-slot locator and run-id-elided online range candidate."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.benchmarks.profile import run_profile
from marketworld.market.models import Side
from marketworld.storage.action_locator import RUN_SLOT_LOCATOR_VERSION
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.hybrid_candidate import rehydrate_hybrid
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sqlite import SQLiteStore


def test_v15_reader_uses_the_requested_run_slot(
    tmp_path: Path,
) -> None:
    source = tmp_path / "profile.sqlite3"
    candidate_path = tmp_path / "v15.sqlite3"
    run_profile(source, pairs=8, workload="multi")
    with closing(sqlite3.connect(source)) as db:
        pid, aid, sequence = db.execute(
            "SELECT participant_id,action_id,sequence FROM timeline "
            "WHERE participant_id IS NOT NULL AND action_id IS NOT NULL LIMIT 1",
        ).fetchone()
    source_store = SQLiteStore(source)
    try:
        head = source_store.timeline_head_sequence("profile-persisted")
    finally:
        source_store.close()
    build_hybrid_direct(
        source, candidate_path, "profile-persisted", through_sequence=head,
        compact=True, run_slot_locator=True,
    )
    shadow_run = "profile-shadow"
    with closing(sqlite3.connect(candidate_path)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        original = db.execute(
            "SELECT run_id,config_json,status,current_tick,created_at,updated_at,"
            "head_sequence,head_hash FROM runs WHERE run_id=?",
            ("profile-persisted",),
        ).fetchone()
        config = json.loads(original[1])
        config["run_id"] = shadow_run
        db.execute(
            "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?)",
            (shadow_run, json.dumps(config, sort_keys=True, separators=(",", ":")), *original[2:]),
        )
        db.execute(
            "INSERT INTO sealed_prefix VALUES (?,?,?)",
            (shadow_run, head, original[7]),
        )
        db.execute(
            "INSERT INTO sealed_action_fingerprint_runs VALUES (?,?)",
            (2, shadow_run),
        )
        db.execute(
            "INSERT INTO sealed_action_fingerprint_rows VALUES (?,?,?)",
            (2, bytes.fromhex("fedcba9876543210"), 1),
        )
        db.commit()
    with closing(sqlite3.connect(candidate_path)) as db:
        db.execute("BEGIN")
        reader = EvidenceReader(db, "profile-persisted")
        shadow = EvidenceReader(db, shadow_run)
        assert reader._locator_owner == 1
        assert shadow._locator_owner == 2
        assert reader.locator_contains(pid, aid, sequence) is True
        assert shadow.locator_contains(pid, aid, sequence) is False
        assert shadow.locator_count() == 1
        db.rollback()


@pytest.mark.parametrize("prepared", [False, True])
@pytest.mark.parametrize("forced_collision", [False, True])
def test_v15_run_slot_locator_online_append_seal_and_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prepared: bool,
    forced_collision: bool,
) -> None:
    source = tmp_path / "initial.sqlite3"
    baseline, buyer, seller = candidate(tmp_path)
    v15 = tmp_path / "v15.sqlite3"
    original_source = source.read_bytes()
    if forced_collision:
        from marketworld.storage import action_locator

        monkeypatch.setattr(
            action_locator, "action_fingerprint",
            lambda *_args, digest_size=8: bytes(digest_size),
        )
    built = build_hybrid_direct(
        source, v15, RUN, through_sequence=1, compact=True,
        run_slot_locator=True, omit_chain_hashes=True,
        compact_hex_identifiers=True, reference_trade_order_ids=True,
    )
    assert built["version"] == RUN_SLOT_LOCATOR_VERSION
    assert built["range_block_version"] == 6
    assert built["run_slot_locator"] is True
    assert recover_hybrid(v15) == recover_hybrid(baseline)
    assert source.read_bytes() == original_source

    ask = Submit(seller, "ask-v15", "ask-v15", "ACME", Side.SELL, 100, 2)
    bid = Submit(buyer, "bid-v15", "bid-v15", "ACME", Side.BUY, 100, 1)
    with open_group_writer(v15, RUN, required_version=RUN_SLOT_LOCATOR_VERSION) as writer:
        receipts = writer.commit((ask, bid, bid))
        assert receipts[1] == receipts[2]
        assert len(receipts[1].trades) == 1
        head = writer.checkpoint()
        before_seal = recover_hybrid(v15)
        if prepared:
            plan = writer.prepare_seal(
                through_sequence=head, block_rows=2, codec="zstd",
                reference_trade_order_ids=True,
            )
            report = writer.publish_prepared(plan)
        else:
            report = writer.seal(
                through_sequence=head, block_rows=2, codec="zstd",
                reference_trade_order_ids=True,
            )
        assert report["verified"] is True
        assert report["omitted_chain_hashes"] is True
        assert report["range_block_version_6_count"] > 0
        assert writer.commit((ask, bid)) == receipts[:2]

    assert recover_hybrid(v15) == before_seal
    assert rehydrate_hybrid(v15, tmp_path / "restored.sqlite3")["verified"] is True
    with closing(sqlite3.connect(v15)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (RUN_SLOT_LOCATOR_VERSION,)
        assert db.execute(
            "SELECT run_slot,run_id FROM sealed_action_fingerprint_runs",
        ).fetchall() == [(1, RUN)]
        assert db.execute(
            "SELECT COUNT(*) FROM sealed_action_fingerprint_rows",
        ).fetchone()[0] > 0
        assert db.execute(
            "SELECT COUNT(*) FROM timeline WHERE sequence <= "
            "(SELECT last_sequence FROM sealed_prefix WHERE run_id=?)", (RUN,),
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type IN ('view','trigger') "
            "AND name LIKE '%fingerprint%'",
        ).fetchone()[0] == 0
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        db.execute("BEGIN")
        reader = EvidenceReader(db, RUN)
        assert reader.action("buyer", "bid-v15") is not None
        assert reader.action("buyer", "missing-v15") is None
        assert reader.locator_count() > 0
        reader.verify_locator_collisions()
        db.rollback()
