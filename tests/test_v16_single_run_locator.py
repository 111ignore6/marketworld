"""V16 stores a canonical single-run locator with no per-row owner or view."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.api.v10_gateway import open_v10_gateway
from marketworld.market.models import Side
from marketworld.storage.action_locator import SINGLE_RUN_ROW_LOCATOR_VERSION
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.group_commit import Cancel, Submit, open_group_writer
from marketworld.storage.hybrid_candidate import rehydrate_hybrid
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sealed_range import SealError
from marketworld.storage.v10_operator import inspect_v10


@pytest.mark.parametrize("prepared", [False, True])
@pytest.mark.parametrize("forced_collision", [False, True])
def test_v16_runless_locator_online_crud_recovery_and_rehydration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prepared: bool,
    forced_collision: bool,
) -> None:
    source = tmp_path / "initial.sqlite3"
    baseline, buyer, seller = candidate(tmp_path)
    target = tmp_path / "v16.sqlite3"
    source_before = source.read_bytes()
    if forced_collision:
        from marketworld.storage import action_locator

        monkeypatch.setattr(
            action_locator, "action_fingerprint",
            lambda *_args, digest_size=8: bytes(digest_size),
        )

    built = build_hybrid_direct(
        source, target, RUN, through_sequence=1, compact=True,
        single_run_row_locator=True, reference_trade_order_ids=True,
    )
    assert built["version"] == SINGLE_RUN_ROW_LOCATOR_VERSION
    assert built["locator_fingerprint_bits"] == 32
    assert built["range_block_version"] == 6
    assert inspect_v10(target)["version"] == SINGLE_RUN_ROW_LOCATOR_VERSION
    assert recover_hybrid(target) == recover_hybrid(baseline)
    assert source.read_bytes() == source_before

    with closing(sqlite3.connect(target)) as db:
        objects = db.execute(
            "SELECT type,name FROM sqlite_master "
            "WHERE name LIKE '%fingerprint%' ORDER BY type,name",
        ).fetchall()
        assert objects == [("table", "sealed_action_fingerprint_single")]
        assert db.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type IN ('view','trigger') "
            "AND (name LIKE '%fingerprint%' OR tbl_name='sealed_action_fingerprint_single')",
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT sql FROM sqlite_master WHERE name='sealed_action_fingerprint_single'",
        ).fetchone()[0].endswith("WITHOUT ROWID")
        assert "length(fingerprint)=4" in db.execute(
            "SELECT sql FROM sqlite_master WHERE name='sealed_action_fingerprint_single'",
        ).fetchone()[0]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]

    ask = Submit(seller, "ask-v16", "ask-v16", "ACME", Side.SELL, 100, 2)
    bid = Submit(buyer, "bid-v16", "bid-v16", "ACME", Side.BUY, 100, 1)
    cancel = Cancel(seller, "cancel-v16", "ask-v16")
    with open_v10_gateway(target) as gateway:
        assert gateway._run_id == RUN
    with open_group_writer(
        target, RUN, required_version=SINGLE_RUN_ROW_LOCATOR_VERSION,
    ) as writer:
        receipts = writer.commit((ask, bid, bid))
        assert receipts[1] == receipts[2]
        assert len(receipts[1].trades) == 1
        cancel_receipt = writer.commit((cancel,))[0]
        assert writer.commit((cancel,))[0] == cancel_receipt
        head = writer.checkpoint()
        before_seal = recover_hybrid(target)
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
        assert report["range_block_version_6_count"] > 0
        assert writer.commit((ask, bid)) == receipts[:2]

    assert recover_hybrid(target) == before_seal
    restored = tmp_path / "restored-v8.sqlite3"
    assert rehydrate_hybrid(target, restored)["verified"] is True
    with closing(sqlite3.connect(restored)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 8
        assert db.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' "
            "AND name='sealed_action_fingerprint_single'",
        ).fetchone()[0] == 0
    with closing(sqlite3.connect(target)) as db:
        db.execute("BEGIN")
        reader = EvidenceReader(db, RUN)
        assert reader.action("buyer", "bid-v16") is not None
        assert reader.action("seller", "ask-v16") is not None
        assert reader.action("seller", "cancel-v16") is not None
        assert reader.action("buyer", "missing-v16") is None
        assert reader.locator_count() > 0
        assert db.execute(
            "SELECT COUNT(*) FROM sealed_action_fingerprint_single "
            "WHERE length(fingerprint)<>4",
        ).fetchone()[0] == 0
        reader.verify_locator_collisions()
        db.rollback()


def test_v16_rejects_second_run_metadata_row(tmp_path: Path) -> None:
    source = tmp_path / "initial.sqlite3"
    candidate(tmp_path)
    v16 = tmp_path / "v16.sqlite3"
    build_hybrid_direct(
        source, v16, RUN, through_sequence=1, compact=True,
        single_run_row_locator=True,
    )
    with closing(sqlite3.connect(v16)) as db:
        original = db.execute(
            "SELECT run_id,config_json,status,current_tick,created_at,updated_at,"
            "head_sequence,head_hash FROM runs WHERE run_id=?", (RUN,),
        ).fetchone()
        config = json.loads(original[1])
        config["run_id"] = "shadow"
        db.execute(
            "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?)",
            ("shadow", json.dumps(config, sort_keys=True, separators=(",", ":")),
             *original[2:]),
        )
        db.commit()
    with closing(sqlite3.connect(v16)) as db:
        db.execute("BEGIN")
        with pytest.raises(SealError, match="single-run locator requires one run"):
            EvidenceReader(db, RUN)
        db.rollback()


def test_v16_rejects_rowid_locator_layout(tmp_path: Path) -> None:
    source = tmp_path / "initial.sqlite3"
    candidate(tmp_path)
    v16 = tmp_path / "v16.sqlite3"
    build_hybrid_direct(
        source, v16, RUN, through_sequence=1, compact=True,
        single_run_row_locator=True,
    )
    with closing(sqlite3.connect(v16)) as db:
        rows = db.execute(
            "SELECT fingerprint,sequence FROM sealed_action_fingerprint_single",
        ).fetchall()
        db.execute("DROP TABLE sealed_action_fingerprint_single")
        db.execute(
            "CREATE TABLE sealed_action_fingerprint_single ("
            "fingerprint BLOB NOT NULL CHECK(length(fingerprint)=4),"
            "sequence INTEGER NOT NULL CHECK(sequence>0),"
            "PRIMARY KEY(fingerprint,sequence))",
        )
        db.executemany(
            "INSERT INTO sealed_action_fingerprint_single VALUES (?,?)", rows,
        )
        db.commit()
    with closing(sqlite3.connect(v16)) as db:
        db.execute("BEGIN")
        with pytest.raises(SealError, match="WITHOUT ROWID table"):
            EvidenceReader(db, RUN)
        db.rollback()


def test_v16_seal_failure_rolls_back_and_reopens(tmp_path: Path) -> None:
    source = tmp_path / "initial.sqlite3"
    _baseline, _buyer, seller = candidate(tmp_path)
    v16 = tmp_path / "v16.sqlite3"
    build_hybrid_direct(
        source, v16, RUN, through_sequence=1, compact=True,
        single_run_row_locator=True,
    )
    ask = Submit(seller, "ask-fault", "ask-fault", "ACME", Side.SELL, 100, 1)
    with open_group_writer(
        v16, RUN, required_version=SINGLE_RUN_ROW_LOCATOR_VERSION,
    ) as writer:
        writer.commit((ask,))
        head = writer.checkpoint()
    state_before = recover_hybrid(v16)["runs"][RUN]["state_fingerprint"]
    with closing(sqlite3.connect(v16)) as db:
        before = (
            db.execute(
                "SELECT last_sequence,head_hash FROM sealed_prefix WHERE run_id=?",
                (RUN,),
            ).fetchone(),
            db.execute("SELECT COUNT(*) FROM sealed_blocks").fetchone(),
            db.execute(
                "SELECT COUNT(*) FROM sealed_action_fingerprint_single",
            ).fetchone(),
        )
        db.execute(
            "CREATE TRIGGER fail_v16_locator BEFORE INSERT "
            "ON sealed_action_fingerprint_single BEGIN "
            "SELECT RAISE(ABORT,'injected V16 locator failure'); END",
        )
        db.commit()

    with pytest.raises(sqlite3.IntegrityError, match="injected V16 locator failure"):
        with open_group_writer(
            v16, RUN, required_version=SINGLE_RUN_ROW_LOCATOR_VERSION,
        ) as writer:
            writer.seal(
                through_sequence=head, block_rows=2, codec="zstd",
                reference_trade_order_ids=True,
            )

    with closing(sqlite3.connect(v16)) as db:
        after = (
            db.execute(
                "SELECT last_sequence,head_hash FROM sealed_prefix WHERE run_id=?",
                (RUN,),
            ).fetchone(),
            db.execute("SELECT COUNT(*) FROM sealed_blocks").fetchone(),
            db.execute(
                "SELECT COUNT(*) FROM sealed_action_fingerprint_single",
            ).fetchone(),
        )
        assert after == before
        db.execute("DROP TRIGGER fail_v16_locator")
        db.commit()

    assert recover_hybrid(v16)["runs"][RUN]["state_fingerprint"] == state_before
    with open_group_writer(
        v16, RUN, required_version=SINGLE_RUN_ROW_LOCATOR_VERSION,
    ) as writer:
        report = writer.seal(
            through_sequence=head, block_rows=2, codec="zstd",
            reference_trade_order_ids=True,
        )
        assert report["verified"] is True
    assert recover_hybrid(v16)["verified"] is True
