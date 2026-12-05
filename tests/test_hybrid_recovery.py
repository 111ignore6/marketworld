"""Direct V9 semantic recovery differential tests against authoritative V8."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any, cast

import pytest

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.benchmarks.profile import run_profile
from marketworld.market.journal_digest import JournalDigest
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import CheckpointError
from marketworld.storage.event_blocks import Row
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.hybrid_candidate import build_hybrid
from marketworld.storage.hybrid_recovery import _HybridReadStore, recover_hybrid
from marketworld.storage.sqlite import SQLiteStore, StorageError
from marketworld.storage.wire_schema import TRADES

RUN_ID = "profile-persisted"


@pytest.mark.parametrize("workload", ["matched", "resting", "cancel", "multi"])
@pytest.mark.parametrize("checkpoint", [False, True])
def test_direct_recovery_matches_v8(
    tmp_path: Path, workload: str, checkpoint: bool,
) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "hybrid.sqlite3"
    run_profile(source, pairs=24, workload=workload)
    original = SQLiteStore(source)
    try:
        manager = RunManager(original)
        if checkpoint:
            manager.checkpoint_run(RUN_ID)
        run = manager.get_run(RUN_ID)
        expected = _state_fingerprint(run.export_state(include_journal=False))
        head = original.timeline_head_sequence(RUN_ID)
        events = list(original.iter_timeline(RUN_ID, include_trades=True))
        registrations = list(original.iter_participant_registration_ids(RUN_ID, head))
        fills = list(original.iter_trade_records(RUN_ID, head))
        marker = original.latest_checkpoint_marker_sequence(RUN_ID)
        receipts = {
            (str(row["participant_id"]), str(row["action_id"])): original.action_record(
                RUN_ID, str(row["participant_id"]), str(row["action_id"]),
            )
            for row in events if row["action_id"] is not None
        }
    finally:
        original.close()
    before = source.read_bytes()
    through = head if checkpoint else head // 2
    build_hybrid(source, candidate, RUN_ID, through_sequence=through, block_rows=7)
    candidate_before = candidate.read_bytes()
    result = recover_hybrid(candidate)
    assert result["verified"] is True
    assert result["direct_recovery"] is True
    assert result["runs"][RUN_ID]["state_fingerprint"] == expected
    assert result["runs"][RUN_ID]["head_sequence"] == head
    reader = _HybridReadStore(candidate)
    try:
        assert reader.verify_hash_chain(RUN_ID)
        assert list(reader.iter_timeline(RUN_ID, include_trades=True)) == events
        assert list(reader.iter_participant_registration_ids(RUN_ID, head)) == registrations
        assert list(reader.iter_trade_records(RUN_ID, head)) == fills
        assert reader.latest_checkpoint_marker_sequence(RUN_ID) == marker
        for (pid, action_id), receipt in receipts.items():
            assert reader.action_record(RUN_ID, pid, action_id) == receipt
        for event in events:
            assert reader.timeline_record(RUN_ID, int(str(event["sequence"]))) == event
        assert reader.action_record(RUN_ID, "unknown", "unknown") is None
        with pytest.raises(sqlite3.Error):
            reader._connection.execute("DELETE FROM runs")
    finally:
        reader.close()
    assert source.read_bytes() == before
    assert candidate.read_bytes() == candidate_before


@pytest.mark.parametrize("corruption", ["block", "locator", "hot_hash", "extra_locator"])
def test_direct_recovery_rejects_corrupt_evidence(tmp_path: Path, corruption: str) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "hybrid.sqlite3"
    run_profile(source, pairs=12)
    build_hybrid(source, candidate, RUN_ID, through_sequence=12, block_rows=4)
    with closing(sqlite3.connect(candidate)) as db:
        if corruption == "block":
            db.execute("UPDATE sealed_blocks SET digest=zeroblob(32) WHERE first_sequence=1")
        elif corruption == "locator":
            db.execute("DELETE FROM sealed_actions WHERE sequence=(SELECT MIN(sequence) "
                       "FROM sealed_actions)")
        elif corruption == "hot_hash":
            db.execute("UPDATE timeline SET event_hash=zeroblob(32) "
                       "WHERE sequence=(SELECT MIN(sequence) FROM timeline)")
        else:
            db.execute("INSERT INTO sealed_actions VALUES (?,?,?,?)",
                       (RUN_ID, "unknown", "extra", 1))
        db.commit()
    with pytest.raises(StorageError, match="hash chain"):
        recover_hybrid(candidate)


def test_recovery_adapter_refuses_v8(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    run_profile(source, pairs=2)
    with pytest.raises(StorageError, match="isolated supported hybrid schema"):
        recover_hybrid(source)


def test_verified_hybrid_scan_visits_only_requested_prefix(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "hybrid.sqlite3"
    run_profile(source, pairs=12)
    build_hybrid(source, candidate, RUN_ID, through_sequence=12, block_rows=4)

    reader = _HybridReadStore(candidate)
    try:
        observed: list[dict[str, object]] = []
        assert reader.verify_hash_chain_with_events(
            RUN_ID, observed.append, through_sequence=12,
        )
        expected = list(reader.iter_timeline(RUN_ID))[:12]
        assert observed == expected
    finally:
        reader.close()


def test_hash_visitor_reuses_event_projection_without_changing_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "hybrid.sqlite3"
    run_profile(source, pairs=24, workload="matched")
    original = SQLiteStore(source)
    try:
        expected_events = list(original.iter_timeline(RUN_ID, include_trades=True))
        head = original.timeline_head_sequence(RUN_ID)
    finally:
        original.close()
    build_hybrid(source, candidate, RUN_ID, through_sequence=head, block_rows=7)

    reader = _HybridReadStore(candidate)
    try:
        raw_events = list(reader._reader(RUN_ID).events())
        previous: bytes | None = None
        compared_fill_paths: set[bool] = set()
        for raw, fills in raw_events:
            has_trades = bool(fills)
            if has_trades not in compared_fill_paths:
                default_record = reader._record(raw, fills, previous, True)
                fields = reader._event_fields(raw)

                def unexpected_projection(_raw: Row) -> dict[str, object]:
                    pytest.fail("_record rebuilt fields supplied by the hash visitor")

                with monkeypatch.context() as scoped_patch:
                    scoped_patch.setattr(reader, "_event_fields", unexpected_projection)
                    reused_record = reader._record(
                        raw, fills, previous, True, event_fields=fields,
                    )

                expected_record = expected_events[cast(int, raw[1]) - 1]
                assert default_record == reused_record == expected_record
                assert reused_record["event_hash"] == cast(bytes, raw[12])
                compared_fill_paths.add(has_trades)
            previous = cast(bytes, raw[12])
        assert compared_fill_paths == {False, True}

        projection_count = 0
        empty_fill_projection_count = 0
        nonempty_fill_projection_count = 0
        original_event_fields = reader._event_fields
        original_fill_fields = reader._fill_fields

        def count_event_fields(raw: Row) -> dict[str, object]:
            nonlocal projection_count
            projection_count += 1
            return original_event_fields(raw)

        def count_fill_fields(fills: tuple[Row, ...]) -> list[dict[str, object]]:
            nonlocal empty_fill_projection_count, nonempty_fill_projection_count
            if fills:
                nonempty_fill_projection_count += 1
            else:
                empty_fill_projection_count += 1
            return original_fill_fields(fills)

        monkeypatch.setattr(reader, "_event_fields", count_event_fields)
        monkeypatch.setattr(reader, "_fill_fields", count_fill_fields)
        visited: list[dict[str, object]] = []
        assert reader.verify_hash_chain_with_events(RUN_ID, visited.append)

        expected_visitor_events = [
            {key: value for key, value in event.items() if key != "trades"}
            for event in expected_events
        ]
        assert visited == expected_visitor_events
        assert projection_count == head
        assert empty_fill_projection_count == 0
        assert nonempty_fill_projection_count > 0
    finally:
        reader.close()


def test_checkpoint_journal_compact_trade_rows_match_sqlite_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "checkpoint-source.sqlite3"
    candidate = tmp_path / "checkpoint-hybrid.sqlite3"
    run_profile(source, pairs=24, workload="multi")

    original = SQLiteStore(source)
    try:
        source_manager = RunManager(original)
        head = source_manager.checkpoint_run(RUN_ID)
        expected_run = source_manager.get_run(RUN_ID)
        expected_state = expected_run.export_state()
        expected_journal = tuple(expected_run._market.journal)
        expected_fields = [
            tuple(
                trade[name]
                for name in (
                    "trade_id", "instrument_id", "buyer_id", "seller_id",
                    "price_ticks", "quantity",
                )
            )
            for trade in original.iter_trade_records(RUN_ID, head)
        ]
    finally:
        original.close()

    build_hybrid(source, candidate, RUN_ID, through_sequence=head, block_rows=7)
    reader = _HybridReadStore(candidate)
    try:
        original_trades = EvidenceReader.trades
        yielded_rows: list[Row] = []

        def capture_trade_rows(
            self: EvidenceReader, first: int = 1, last: int | None = None,
        ) -> Iterator[Row]:
            for raw_row in original_trades(self, first, last):
                yielded_rows.append(raw_row)
                yield raw_row

        with monkeypatch.context() as scoped_patch:
            scoped_patch.setattr(EvidenceReader, "trades", capture_trade_rows)
            compact_rows = list(
                reader.iter_checkpoint_journal_trade_rows(RUN_ID, head)
            )
        assert compact_rows
        assert all(
            actual is original
            for actual, original in zip(compact_rows, yielded_rows, strict=True)
        )
        assert [tuple(row[3:9]) for row in compact_rows] == expected_fields

        def unexpected_mapping_projection(
            _run_id: str, _through_sequence: int,
        ) -> object:
            pytest.fail("checkpoint recovery used the per-trade mapping projection")

        monkeypatch.setattr(reader, "iter_trade_records", unexpected_mapping_projection)
        recovered_run = RunManager(reader).get_run(RUN_ID)
        assert recovered_run.export_state() == expected_state
        assert tuple(recovered_run._market.journal) == expected_journal

        expected_digest = JournalDigest()
        actual_digest = JournalDigest()
        for entry in expected_journal:
            expected_digest.append(entry)
        for entry in recovered_run._market.journal:
            actual_digest.append(entry)
        assert actual_digest.count == expected_digest.count
        assert actual_digest.hexdigest() == expected_digest.hexdigest()
    finally:
        reader.close()


def test_checkpoint_journal_compact_trade_rows_reject_invalid_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "invalid-checkpoint-source.sqlite3"
    candidate = tmp_path / "invalid-checkpoint-hybrid.sqlite3"
    run_profile(source, pairs=4, workload="matched")
    original = SQLiteStore(source)
    try:
        head = RunManager(original).checkpoint_run(RUN_ID)
        participant_records: dict[str, dict[str, Any]] = {}
        for record in original.participants_for_run(RUN_ID):
            participant_records[str(record["participant_id"])] = cast(
                dict[str, Any], record,
            )
    finally:
        original.close()
    build_hybrid(source, candidate, RUN_ID, through_sequence=head, block_rows=5)

    reader = _HybridReadStore(candidate)
    manager = RunManager.__new__(RunManager)
    manager._store = reader
    valid_row_values: dict[str, object] = {
        "run_id": RUN_ID,
        "sequence": 1,
        "trade_index": 0,
        "trade_id": "trade-1",
        "instrument_id": "ACME",
        "buyer_id": "buyer",
        "seller_id": "seller",
        "price_ticks": 100,
        "quantity": 1,
        "buy_order_id": "buy-1",
        "sell_order_id": "sell-1",
        "executed_at": 0,
    }
    valid_row = tuple(valid_row_values[name] for name, _ in TRADES)
    assert len(valid_row) == len(TRADES)
    trade_columns = tuple(name for name, _ in TRADES)

    def with_field(name: str, value: object) -> tuple[object, ...]:
        values = list(valid_row)
        values[trade_columns.index(name)] = value
        return tuple(values)

    invalid_rows: tuple[tuple[object, ...], ...] = (
        with_field("trade_id", None),
        with_field("trade_id", 123),
        with_field("instrument_id", ""),
        with_field("instrument_id", 123),
        with_field("buyer_id", ""),
        with_field("buyer_id", 123),
        with_field("seller_id", ""),
        with_field("seller_id", 123),
        with_field("price_ticks", True),
        with_field("price_ticks", 0),
        with_field("quantity", False),
        with_field("quantity", 0),
        with_field("seller_id", "buyer"),
        valid_row[:-1],
        valid_row + ("extra",),
    )
    try:
        for invalid_row in invalid_rows:
            def invalid_fields(
                _run_id: str,
                _through_sequence: int,
                row: tuple[object, ...] = invalid_row,
            ) -> Iterator[tuple[object, ...]]:
                yield row

            with monkeypatch.context() as scoped_patch:
                scoped_patch.setattr(
                    reader, "iter_checkpoint_journal_trade_rows", invalid_fields,
                )
                with pytest.raises(
                    CheckpointError,
                    match="normalized trade row is invalid for journal reconstruction",
                ):
                    list(manager._checkpoint_journal_source(
                        RUN_ID, head, participant_records, 0,
                    ))
    finally:
        reader.close()
