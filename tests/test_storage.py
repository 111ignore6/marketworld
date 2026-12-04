import sqlite3

import pytest

from marketworld.storage.sqlite import SQLiteStore, StorageConflictError


def config() -> dict[str, object]:
    return {
        "run_id": "run-1",
        "seed": 42,
        "duration_ticks": 100,
        "fee_bps": 10,
        "instruments": [
            {
                "instrument_id": "ACME",
                "name": "Acme Corp",
                "lot_size": 1,
                "min_price_ticks": 1,
                "max_price_ticks": 100_000,
                "initial_price_ticks": 100,
            }
        ],
    }


def make_store(tmp_path) -> SQLiteStore:
    store = SQLiteStore(tmp_path / "marketworld.sqlite3")
    store.create_run("run-1", config())
    return store


def test_run_and_participant_metadata_survive_reopen(tmp_path) -> None:
    path = tmp_path / "marketworld.sqlite3"
    store = SQLiteStore(path)
    store.create_run("run-1", config())
    token_hash = b"\x01" * 32
    store.register_participant(
        "run-1", "buyer", token_hash, ("observation:read", "market:trade"),
        10_000, {"ACME": 3}
    )
    store.close()

    reopened = SQLiteStore(path)
    run = reopened.run_record("run-1")
    participant = reopened.participant_by_token_hash(token_hash)

    assert run is not None
    assert run["status"] == "created"
    assert run["config"]["seed"] == 42
    assert participant is not None
    assert participant["participant_id"] == "buyer"
    assert participant["initial_cash_minor"] == 10_000
    assert participant["initial_positions"] == {"ACME": 3}
    reopened.close()


def test_action_idempotency_and_normalized_trades(tmp_path) -> None:
    store = make_store(tmp_path)
    payload = {
        "order_id": "bid-1",
        "instrument_id": "ACME",
        "side": "buy",
        "price_ticks": 105,
        "quantity": 2,
    }
    response = {
        "action_id": "action-1",
        "accepted": True,
        "accepted_tick": 4,
        "market_revision": 2,
        "error_code": None,
    }
    trades = [
        {
            "trade_id": "ACME-0",
            "instrument_id": "ACME",
            "buyer_id": "buyer",
            "seller_id": "seller",
            "price_ticks": 100,
            "quantity": 2,
            "buy_order_id": "bid-1",
            "sell_order_id": "ask-1",
            "executed_at": 4,
        }
    ]

    sequence = store.record_action(
        "run-1", "buyer", "action-1", "submit_order", 4,
        "fingerprint-1", payload, True, response, trades
    )
    retry_sequence = store.record_action(
        "run-1", "buyer", "action-1", "submit_order", 4,
        "fingerprint-1", payload, True, response, trades
    )
    record = store.action_record("run-1", "buyer", "action-1")

    assert sequence == retry_sequence == 2
    assert record is not None
    assert record["accepted"] is True
    assert record["payload"] == payload
    assert record["trades"] == trades
    store.close()


def test_reusing_action_key_with_different_request_is_rejected(tmp_path) -> None:
    store = make_store(tmp_path)
    store.record_action(
        "run-1", "buyer", "action-1", "submit_order", 0,
        "hash-a", {"order_id": "a"}, False, {"accepted": False}
    )

    with pytest.raises(StorageConflictError):
        store.record_action(
            "run-1", "buyer", "action-1", "submit_order", 0,
            "hash-b", {"order_id": "b"}, False, {"accepted": False}
        )
    store.close()


def test_timeline_hash_chain_covers_actions_and_advance_events(tmp_path) -> None:
    store = make_store(tmp_path)
    store.record_event("run-1", 0, "advance", {"until_tick": 10}, {"current_tick": 10})
    store.record_action(
        "run-1", "buyer", "action-1", "submit_order", 10,
        "hash-a", {"order_id": "bid-1"}, True, {"accepted": True}
    )

    timeline = store.timeline("run-1")
    assert [item["sequence"] for item in timeline] == [1, 2, 3]
    assert timeline[2]["previous_hash"] == timeline[1]["event_hash"]
    assert store.verify_hash_chain("run-1") is True
    store.close()


def test_checkpoint_is_content_verified(tmp_path) -> None:
    store = make_store(tmp_path)
    state = b"compressed-state-snapshot"
    store.save_checkpoint("run-1", 12, 50, "zstd", state)

    checkpoint = store.latest_checkpoint("run-1")

    assert checkpoint is not None
    assert checkpoint["sequence"] == 12
    assert checkpoint["tick"] == 50
    assert checkpoint["compression"] == "zstd"
    assert checkpoint["state_blob"] == state
    assert checkpoint["valid"] is True
    store.close()


def test_foreign_keys_prevent_orphan_timeline_records(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "marketworld.sqlite3")

    with pytest.raises(sqlite3.IntegrityError):
        store.record_event("missing-run", 0, "advance", {"until_tick": 1})

    assert store.timeline("missing-run") == ()
    store.close()


def test_storage_uses_wal_and_reports_allocated_size(tmp_path) -> None:
    store = make_store(tmp_path)
    stats = store.database_stats()

    assert stats["journal_mode"] == "wal"
    assert stats["schema_version"] == 8
    assert int(stats["allocated_bytes"]) > 0
    assert int(stats["database_file_bytes"]) > 0
    assert int(stats["total_file_bytes"]) >= int(stats["database_file_bytes"])
    assert int(stats["freelist_bytes"]) == (
        int(stats["freelist_count"]) * int(stats["page_size"])
    )
    assert int(stats["cache_size_pages"]) == -32_000
    assert int(stats["mmap_size_bytes"]) == 0
    assert int(stats["temp_store"]) == 2
    store.close()


def test_memory_database_stats_report_zero_mmap_size() -> None:
    store = SQLiteStore(":memory:")
    try:
        stats = store.database_stats()
        assert int(stats["mmap_size_bytes"]) == 0
    finally:
        store.close()


def test_trade_rows_are_covered_by_timeline_hash(tmp_path) -> None:
    path = tmp_path / "marketworld.sqlite3"
    store = SQLiteStore(path)
    store.create_run("run-1", config())
    store.record_action(
        "run-1",
        "buyer",
        "trade-action",
        "submit_order",
        1,
        "trade-fingerprint",
        {"order_id": "bid-1"},
        True,
        {"accepted": True},
        [
            {
                "trade_id": "ACME-1",
                "instrument_id": "ACME",
                "buyer_id": "buyer",
                "seller_id": "seller",
                "price_ticks": 100,
                "quantity": 1,
                "buy_order_id": "bid-1",
                "sell_order_id": "ask-1",
                "executed_at": 1,
            }
        ],
    )
    assert store.verify_hash_chain("run-1") is True
    store.close()

    connection = sqlite3.connect(path)
    connection.execute(
        "UPDATE action_trades SET price_ticks = 101 WHERE run_id = ?",
        ("run-1",),
    )
    connection.commit()
    connection.close()

    reopened = SQLiteStore(path)
    assert reopened.verify_hash_chain("run-1") is False
    reopened.close()



def test_iter_timeline_batches_and_includes_normalized_trades_when_requested(tmp_path) -> None:
    store = make_store(tmp_path)
    trades = [
        {
            "trade_id": "ACME-iter-1",
            "instrument_id": "ACME",
            "buyer_id": "buyer",
            "seller_id": "seller",
            "price_ticks": 100,
            "quantity": 2,
            "buy_order_id": "bid-1",
            "sell_order_id": "ask-1",
            "executed_at": 4,
        }
    ]
    store.record_action(
        "run-1",
        "buyer",
        "action-1",
        "submit_order",
        4,
        "fingerprint-1",
        {"order_id": "bid-1"},
        True,
        {
            "action_id": "action-1",
            "run_id": "run-1",
            "participant_id": "buyer",
            "action_type": "submit_order",
            "accepted": True,
            "accepted_tick": 4,
            "market_revision": 1,
        },
        trades,
    )

    streamed = tuple(store.iter_timeline("run-1", batch_size=1, include_trades=True))

    assert len(streamed) == 2
    assert streamed[0]["trades"] == []
    assert streamed[1]["trades"] == trades
    assert tuple(store.iter_timeline("run-1", batch_size=1)) == store.timeline("run-1")
    assert store.verify_hash_chain("run-1") is True
    store.close()


def test_iter_timeline_rejects_non_positive_batch_size(tmp_path) -> None:
    store = make_store(tmp_path)

    with pytest.raises(ValueError, match="batch_size must be positive"):
        tuple(store.iter_timeline("run-1", batch_size=0))

    store.close()



def test_schema_v3_omits_duplicate_action_index_and_migrates_v2(tmp_path) -> None:
    path = tmp_path / "marketworld.sqlite3"
    store = SQLiteStore(path)
    store.create_run("run-1", config())

    with store.transaction() as connection:
        connection.execute(
            "CREATE INDEX timeline_by_action "
            "ON timeline(run_id, participant_id, action_id)"
        )
        connection.execute("DROP TRIGGER timeline_anchor_after_insert")
        connection.execute("ALTER TABLE runs DROP COLUMN head_sequence")
        connection.execute("ALTER TABLE runs DROP COLUMN head_hash")
        connection.execute("ALTER TABLE timeline DROP COLUMN payload_blob")
        connection.execute("PRAGMA user_version = 2")
    store.close()

    migrated = SQLiteStore(path)
    with migrated._connection as connection:
        index_names = {
            str(row[1])
            for row in connection.execute("PRAGMA index_list('timeline')").fetchall()
        }

    assert migrated.database_stats()["schema_version"] == 8
    assert "timeline_by_action" not in index_names
    assert migrated.verify_hash_chain("run-1") is True
    migrated.close()



def test_in_memory_database_reports_no_filesystem_storage() -> None:
    store = SQLiteStore(":memory:")
    stats = store.database_stats()

    assert stats["database_file_bytes"] == 0
    assert stats["wal_file_bytes"] == 0
    assert stats["shm_file_bytes"] == 0
    assert stats["total_file_bytes"] == 0
    store.close()



def test_new_timeline_rows_omit_redundant_predecessor_hash_but_derive_it_for_readers(
    tmp_path,
) -> None:
    store = make_store(tmp_path)
    store.record_event("run-1", 1, "advance", {"until_tick": 1}, {"current_tick": 1})

    raw_predecessors = store._connection.execute(
        "SELECT previous_hash FROM timeline ORDER BY sequence"
    ).fetchall()
    timeline = store.timeline("run-1")

    assert all(row["previous_hash"] is None for row in raw_predecessors)
    assert timeline[1]["previous_hash"] == timeline[0]["event_hash"]
    assert store.verify_hash_chain("run-1") is True
    store.close()


def test_hash_chain_rejects_missing_timeline_sequence(tmp_path) -> None:
    store = make_store(tmp_path)
    store.record_event("run-1", 1, "advance", {"until_tick": 1}, {"current_tick": 1})
    store.record_event("run-1", 2, "advance", {"until_tick": 2}, {"current_tick": 2})

    with store.transaction() as connection:
        connection.execute(
            "DELETE FROM timeline WHERE run_id = ? AND sequence = 2", ("run-1",)
        )

    assert store.verify_hash_chain("run-1") is False
    store.close()



@pytest.mark.parametrize("column", ["participant_id", "action_id", "request_hash", "payload_blob"])
def test_v3_action_hash_binds_normalized_identity(tmp_path, column: str) -> None:
    store = make_store(tmp_path)
    store.record_action(
        "run-1", "buyer", "action-1", "submit_order", 0,
        "hash-a", {"order_id": "bid-1"}, False, {"accepted": False},
    )
    assert store.verify_hash_chain("run-1") is True
    with store.transaction() as connection:
        connection.execute(
            f"UPDATE timeline SET {column} = ? WHERE run_id = ? AND sequence = 2",
            ("changed", "run-1"),
        )
    assert store.verify_hash_chain("run-1") is False
    store.close()


@pytest.mark.parametrize("delete_from", [1, 2, 3])
def test_head_anchor_detects_suffix_truncation(tmp_path, delete_from: int) -> None:
    store = make_store(tmp_path)
    store.record_event("run-1", 1, "advance", {}, {})
    store.record_event("run-1", 2, "advance", {}, {})
    assert store.verify_hash_chain("run-1")
    with store.transaction() as connection:
        connection.execute(
            "DELETE FROM timeline WHERE run_id = ? AND sequence >= ?",
            ("run-1", delete_from),
        )
    assert not store.verify_hash_chain("run-1")
    with pytest.raises(sqlite3.IntegrityError, match="head sequence mismatch"):
        store.record_event("run-1", 3, "advance", {}, {})
    store.close()


def test_anchor_and_append_rollback_together(tmp_path) -> None:
    store = make_store(tmp_path)
    with pytest.raises(RuntimeError, match="injected"):
        with store.transaction() as connection:
            connection.execute(
                """
                INSERT INTO timeline(
                    run_id, sequence, tick, event_type, payload_json, event_hash, created_at
                ) VALUES ('run-1', 2, 0, 'test', '{}', ?, 'test')
                """,
                (b"x" * 32,),
            )
            raise RuntimeError("injected")
    assert len(store.timeline("run-1")) == 1
    assert store.verify_hash_chain("run-1")
    assert store.record_event("run-1", 1, "advance", {}, {}) == 2
    assert store.verify_hash_chain("run-1")
    store.close()


def test_v7_schema_omits_unused_secondary_indexes_and_reports_page_usage(tmp_path) -> None:
    store = make_store(tmp_path)
    version = int(store._connection.execute("PRAGMA user_version").fetchone()[0])
    timeline_indexes = {
        str(row["name"])
        for row in store._connection.execute("PRAGMA index_list('timeline')")
    }
    trade_indexes = {
        str(row["name"])
        for row in store._connection.execute("PRAGMA index_list('action_trades')")
    }

    assert version == 8
    assert "timeline_by_tick" not in timeline_indexes
    assert "trades_by_instrument" not in trade_indexes
    object_bytes = store.storage_object_bytes()
    dbstat = bool(store._connection.execute(
        "SELECT sqlite_compileoption_used('ENABLE_DBSTAT_VTAB')"
    ).fetchone()[0])
    if dbstat:
        assert "timeline" in object_bytes
        assert "action_trades" in object_bytes
    else:
        assert object_bytes == {}
    assert "timeline_by_tick" not in object_bytes
    assert "trades_by_instrument" not in object_bytes
    store.close()


def test_v4_migration_drops_unused_indexes_without_changing_evidence(tmp_path) -> None:
    path = tmp_path / "marketworld.sqlite3"
    store = SQLiteStore(path)
    store.create_run("run-1", config())
    trade = {
        "trade_id": "ACME-0",
        "instrument_id": "ACME",
        "buyer_id": "buyer",
        "seller_id": "seller",
        "price_ticks": 100,
        "quantity": 2,
        "buy_order_id": "bid-1",
        "sell_order_id": "ask-1",
        "executed_at": 4,
    }
    store.record_action(
        "run-1", "buyer", "action-1", "submit_order", 4,
        "fingerprint-1", {"order_id": "bid-1"}, True,
        {"market_revision": 2}, [trade]
    )
    assert store.verify_hash_chain("run-1")
    legacy_payload_json = store._canonical_json({"order_id": "bid-1"})
    legacy_response_json = store._canonical_json({"market_revision": 2})
    legacy_trades_json = store._canonical_json([trade])
    previous_hash = bytes(
        store._connection.execute(
            "SELECT event_hash FROM timeline WHERE run_id = ? AND sequence = 1",
            ("run-1",),
        ).fetchone()["event_hash"]
    )
    legacy_event_digest = store._event_hash_v2(
        previous_hash, 2, 4, "submit_order", legacy_payload_json,
        1, legacy_response_json, legacy_trades_json,
    )
    legacy_event_hash = store._action_hash_v3(
        legacy_event_digest, "run-1", "buyer", "action-1", "fingerprint-1"
    )
    store.close()

    legacy = sqlite3.connect(path)
    legacy.execute(
        "UPDATE timeline SET payload_json = ?, payload_blob = NULL, hash_version = 3, "
        "request_hash = ?, event_hash = ?, response_json = ? "
        "WHERE run_id = ? AND sequence = 2",
        (legacy_payload_json, "fingerprint-1", legacy_event_hash, legacy_response_json, "run-1"),
    )
    legacy.execute(
        "UPDATE runs SET head_hash = ? WHERE run_id = ?",
        (legacy_event_hash, "run-1"),
    )
    legacy.execute("ALTER TABLE timeline DROP COLUMN payload_blob")
    legacy.execute(
        "CREATE INDEX timeline_by_tick ON timeline(run_id, tick, sequence)"
    )
    legacy.execute(
        "CREATE INDEX trades_by_instrument "
        "ON action_trades(run_id, instrument_id, executed_at)"
    )
    legacy.execute("PRAGMA user_version = 4")
    legacy.commit()
    legacy.close()

    migrated = SQLiteStore(path)
    version = int(migrated._connection.execute("PRAGMA user_version").fetchone()[0])
    timeline_indexes = {
        str(row["name"])
        for row in migrated._connection.execute("PRAGMA index_list('timeline')")
    }
    trade_indexes = {
        str(row["name"])
        for row in migrated._connection.execute("PRAGMA index_list('action_trades')")
    }
    record = migrated.action_record("run-1", "buyer", "action-1")

    assert version == 8
    assert "timeline_by_tick" not in timeline_indexes
    assert "trades_by_instrument" not in trade_indexes
    assert migrated.verify_hash_chain("run-1")
    assert record is not None
    assert record["trades"] == [trade]
    migrated.close()


def test_compact_action_storage_round_trips_and_preserves_hash_evidence(tmp_path) -> None:
    store = make_store(tmp_path)
    payload = {
        "action_type": "submit_order",
        "order_id": "persisted-bid-000001",
        "instrument_id": "MW-PROFILE",
        "side": "buy",
        "price_ticks": 10_000,
        "quantity": 1,
        "expected_revision": None,
    }
    request_hash = "a" * 64
    store.record_action(
        "run-1", "buyer", "compact-action", "submit_order", 4,
        request_hash, payload, True, {"market_revision": 2}
    )
    raw = store._connection.execute(
        "SELECT payload_json, payload_blob, request_hash, created_at "
        "FROM timeline WHERE run_id = ? AND action_id = ?",
        ("run-1", "compact-action"),
    ).fetchone()
    record = store.action_record("run-1", "buyer", "compact-action")

    assert raw is not None
    assert raw["payload_json"] == ""
    assert isinstance(raw["payload_blob"], bytes)
    assert len(raw["payload_blob"]) < len(store._canonical_json(payload).encode("utf-8"))
    assert isinstance(raw["request_hash"], bytes)
    assert len(raw["request_hash"]) == 33
    assert len(raw["created_at"]) == 16
    assert record is not None
    assert record["payload"] == payload
    assert record["request_hash"] == request_hash
    assert store.verify_hash_chain("run-1") is True
    store.close()


def test_compact_receipts_preserve_v4_hashes_and_legacy_text(tmp_path) -> None:
    path = tmp_path / "receipts.sqlite3"
    store = SQLiteStore(path)
    store.create_run("run-1", config())
    for i in range(2):
        store.record_action(
            "run-1", "buyer", f"a{i}", "submit_order", 0,
            f"hash-{i}", {"order_id": f"bid-{i}"}, True, {"market_revision": i + 1},
        )
    raw = store._connection.execute(
        "SELECT response_json, event_hash FROM timeline WHERE sequence = 2"
    ).fetchone()
    assert raw["response_json"] == b"\x01\x01"
    head = bytes(raw["event_hash"])
    assert store.verify_hash_chain("run-1")
    with store.transaction() as connection:
        connection.execute(
            "UPDATE timeline SET response_json = ? WHERE sequence = 2",
            ('{"market_revision":1}',),
        )
        connection.execute("PRAGMA user_version = 6")
    store.close()

    migrated = SQLiteStore(path)
    assert migrated.database_stats()["schema_version"] == 8
    assert migrated.verify_hash_chain("run-1")
    record = migrated.action_record("run-1", "buyer", "a0")
    assert record is not None and record["response"] == {"market_revision": 1}
    assert bytes(migrated._connection.execute(
        "SELECT event_hash FROM timeline WHERE sequence = 2"
    ).fetchone()[0]) == head
    assert [row["response"] for row in migrated.iter_timeline("run-1")][1:] == [
        {"market_revision": 1}, {"market_revision": 2}
    ]
    with migrated.transaction() as connection:
        connection.execute(
            "UPDATE timeline SET response_json = ? WHERE sequence = 3", (b"\x01\x03",)
        )
    assert not migrated.verify_hash_chain("run-1")
    migrated.close()


@pytest.mark.parametrize("bad", [b"", b"\x02\x01", b"\x01", b"\x01\x81\x00", b"\x01\x01\x00"])
def test_invalid_compact_receipt_fails_closed(tmp_path, bad: bytes) -> None:
    store = make_store(tmp_path)
    store.record_action(
        "run-1", "buyer", "a", "submit_order", 0,
        "hash", {"order_id": "bid"}, True, {"market_revision": 1},
    )
    with store.transaction() as connection:
        connection.execute("UPDATE timeline SET response_json = ? WHERE sequence = 2", (bad,))
    assert not store.verify_hash_chain("run-1")
    store.close()


def test_legacy_semantic_v4_and_current_compact_chain(tmp_path) -> None:
    store = make_store(tmp_path)
    payload = {"order_id": "legacy-订单"}
    response = {"market_revision": 1}
    sequence = store.record_action(
        "run-1", "buyer", "legacy", "submit_order", 0,
        "fingerprint", payload, True, response,
    )
    previous = store._connection.execute(
        "SELECT event_hash FROM timeline WHERE sequence=1"
    ).fetchone()[0]
    # Formula verified against historical writer 20590925.
    canonical = store._canonical_json(response)
    digest = store._action_hash_v3(
        store._event_hash_v2(
            previous, sequence, 0, "submit_order", store._canonical_json(payload),
            1, canonical, "[]",
        ),
        "run-1", "buyer", "legacy", "fingerprint",
    )
    with store.transaction() as db:
        db.execute("UPDATE timeline SET response_json=?, event_hash=? WHERE sequence=?",
                   (canonical, digest, sequence))
        db.execute("UPDATE runs SET head_hash=? WHERE run_id='run-1'", (digest,))
    assert store.verify_hash_chain("run-1")
    store.record_action(
        "run-1", "buyer", "current", "cancel_order", 0,
        "new-fingerprint", {"order_id": "legacy-订单"}, True, {"market_revision": 2},
    )
    assert store.verify_hash_chain("run-1")
    assert store.action_record("run-1", "buyer", "legacy")["payload"] == payload
    with store.transaction() as db:
        db.execute("UPDATE timeline SET payload_blob=? WHERE sequence=?",
                   (store._encode_action_payload("submit_order", {"order_id": "changed"}),
                    sequence))
    assert not store.verify_hash_chain("run-1")
    store.close()


def test_large_integer_payload_falls_back_to_json() -> None:
    payload = {"price_ticks": 2**63, "quantity": 2**64}
    encoded = SQLiteStore._encode_action_payload("submit_order", payload)
    assert encoded[:1] == b"\x00"
    assert SQLiteStore._decode_action_payload("submit_order", encoded) == payload


@pytest.mark.parametrize("stored", [b"\x01", b"\x01\x80\x00", b"\x02\x01"])
def test_compact_receipt_decoder_rejects_invalid_bytes(stored: bytes) -> None:
    from marketworld.storage.sqlite import StorageError

    with pytest.raises(StorageError):
        SQLiteStore._decode_response_value(stored)
    with pytest.raises(StorageError):
        SQLiteStore._decode_response_json(stored)

def test_known_absent_append_preserves_unique_and_head_fences(tmp_path) -> None:
    from marketworld.storage.sqlite import StaleRunError

    store = make_store(tmp_path)
    try:
        args = (
            "run-1", "buyer", "action-1", "submit_order", 0,
            "hash-a", {"order_id": "a"}, True, {"market_revision": 1},
        )
        head = store.timeline_head_sequence("run-1")
        with pytest.raises(ValueError, match="expected head"):
            store.record_action(*args, known_absent=True)
        sequence = store.record_action(*args, expected_head=head, known_absent=True)
        assert sequence == head + 1
        before = store.timeline("run-1")
        with pytest.raises(StaleRunError):
            store.record_action(*args, expected_head=head, known_absent=True)
        with pytest.raises(sqlite3.IntegrityError):
            store.record_action(*args, expected_head=sequence, known_absent=True)
        assert store.timeline("run-1") == before
        assert store.record_action(*args) == sequence
        assert store.verify_hash_chain("run-1")
    finally:
        store.close()


def test_revision_receipt_hash_matches_canonical_json(tmp_path) -> None:
    store = make_store(tmp_path)
    try:
        for revision in (0, 127, 128, 2**31, 2**63 - 1):
            response = {"market_revision": revision}
            encoded = store._encode_action_response(response, "")
            assert isinstance(encoded, bytes)
            assert store._decode_response_json(encoded) == store._canonical_json(response)
        for revision in (True, -1, 2**63, "1"):
            assert store._encode_action_response({"market_revision": revision}, "") == ""
    finally:
        store.close()
