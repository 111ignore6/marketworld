import json
import shutil
from pathlib import Path
from zipfile import ZipFile

import pytest

from marketworld.benchmarks.storage_dictionary import run_dictionary_profile
from marketworld.benchmarks.storage_layout import run_layout_profile
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.archive import archive_database, reclaim_run, restore_database
from marketworld.storage.archive_next import archive_next, restore_next
from marketworld.storage.sqlite import SQLiteStore, StorageConflictError, StorageError


def _sample(path: Path) -> tuple[str, str]:
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        manager.create_run(ExperimentConfig(
            run_id="archive-run",
            seed=42,
            instruments=(InstrumentSpec("ACME", "Acme", initial_price_ticks=100),),
            duration_ticks=10,
        ))
        buyer_token = manager.register_participant("archive-run", "buyer", cash_minor=1000)
        seller_token = manager.register_participant(
            "archive-run", "seller", positions={"ACME": 2}
        )
        manager.start_run("archive-run")
        seller = manager.authenticate("archive-run", seller_token)
        buyer = manager.authenticate("archive-run", buyer_token)
        manager.submit_order(seller, "ask", "ask", "ACME", Side.SELL, 100, 1)
        manager.submit_order(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1)
        manager.checkpoint_run("archive-run")
        manager.advance_run("archive-run", 10)
        return buyer_token, seller_token
    finally:
        store.close()


def test_archive_restore_preserves_source_and_idempotent_receipts(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "archive.zip"
    restored = tmp_path / "restored.sqlite3"
    buyer_token, _ = _sample(source)
    original = source.read_bytes()
    result = archive_database(source, archive)
    assert result["source_retained"] is True
    assert source.read_bytes() == original
    assert archive.is_file()
    assert restore_database(archive, restored)["verified"] is True
    store = SQLiteStore(restored)
    try:
        manager = RunManager(store)
        buyer = manager.authenticate("archive-run", buyer_token)
        receipt = manager.receipt(buyer, "bid")
        assert receipt.accepted
        assert len(receipt.trades) == 1
        assert manager.get_run("archive-run").account("buyer").positions["ACME"] == 1
        assert store.verify_hash_chain("archive-run")
    finally:
        store.close()
    with pytest.raises(FileExistsError):
        archive_database(source, archive)
    with pytest.raises(FileExistsError):
        restore_database(archive, restored)


def test_archive_rejects_checksum_mismatch_and_size_limit(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "archive.zip"
    tampered = tmp_path / "tampered.zip"
    output = tmp_path / "out.sqlite3"
    _sample(source)
    archive_database(source, archive)
    with pytest.raises(StorageError, match="manifest"):
        restore_database(archive, output, max_bytes=1)
    assert not output.exists()
    with ZipFile(archive) as original, ZipFile(tampered, "w") as changed:
        manifest = json.loads(original.read("manifest.json"))
        manifest["database_sha256"] = "0" * 64
        changed.writestr("database.sqlite3", original.read("database.sqlite3"))
        changed.writestr("manifest.json", json.dumps(manifest))
    with pytest.raises(StorageError, match="checksum"):
        restore_database(tampered, output)
    assert not output.exists()


def test_archive_rejects_invalid_source(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    _sample(source)
    store = SQLiteStore(source)
    try:
        with store.transaction() as connection:
            connection.execute("UPDATE timeline SET event_hash = ?", (b"x" * 32,))
    finally:
        store.close()
    output = tmp_path / "invalid.zip"
    with pytest.raises(StorageError, match="hash chain"):
        archive_database(source, output)
    assert not output.exists()


def test_single_run_archive_isolated_and_exact(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "run.zip"
    restored = tmp_path / "restored.sqlite3"
    buyer_token, _ = _sample(source)
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.create_run(ExperimentConfig(
            run_id="other-run",
            seed=99,
            instruments=(InstrumentSpec("OTHER", "Other", initial_price_ticks=10),),
            duration_ticks=10,
        ))
        other_token = manager.register_participant("other-run", "other", cash_minor=100)
        original_timeline = store.timeline("archive-run")
        original_head = store.timeline_head_sequence("archive-run")
    finally:
        store.close()
    original = source.read_bytes()
    result = archive_database(source, archive, run_id="archive-run")
    assert result["selected_run_id"] == "archive-run"
    assert source.read_bytes() == original
    restore_database(archive, restored)
    store = SQLiteStore(restored)
    try:
        assert [row["run_id"] for row in store.list_runs()] == ["archive-run"]
        assert store.timeline("archive-run") == original_timeline
        assert store.timeline_head_sequence("archive-run") == original_head
        assert store.verify_hash_chain("archive-run")
        manager = RunManager(store)
        buyer = manager.authenticate("archive-run", buyer_token)
        assert len(manager.receipt(buyer, "bid").trades) == 1
        assert all(row["participant_id"] != "other"
                   for row in store.participants_for_run("archive-run"))
        assert other_token != buyer_token
    finally:
        store.close()
    store = SQLiteStore(source)
    try:
        assert len(store.list_runs()) == 2
        assert store.verify_hash_chain("other-run")
    finally:
        store.close()


def test_single_run_archive_rejects_nonterminal_unknown_and_bad_head(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    output = tmp_path / "run.zip"
    _sample(source)
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.create_run(ExperimentConfig(
            run_id="active",
            seed=1,
            instruments=(InstrumentSpec("ACME", "Acme", initial_price_ticks=100),),
            duration_ticks=10,
        ))
    finally:
        store.close()
    with pytest.raises(StorageError, match="completed or failed"):
        archive_database(source, output, run_id="active")
    with pytest.raises(StorageError, match="unknown run"):
        archive_database(source, output, run_id="missing")
    store = SQLiteStore(source)
    try:
        with store.transaction() as connection:
            connection.execute(
                "UPDATE runs SET head_hash = ? WHERE run_id = ?",
                (b"x" * 32, "archive-run"),
            )
    finally:
        store.close()
    with pytest.raises(StorageError, match="head differs"):
        archive_database(source, output, run_id="archive-run")
    assert not output.exists()


def test_dictionary_profile_preserves_normalized_fills(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    _sample(source)
    original = source.read_bytes()
    result = run_dictionary_profile(source)
    assert result["text"]["rows"] == 1
    assert result["text"]["exact_rows_match"] is True
    assert result["dictionary"]["rows"] == 1
    assert result["dictionary"]["exact_rows_match"] is True
    assert result["dictionary"]["symbols"] == 4
    assert source.read_bytes() == original


def test_reclaim_run_requires_two_copies_and_previews_before_apply(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "run.zip"
    backup = tmp_path / "backup.zip"
    restored = tmp_path / "restored.sqlite3"
    token, _ = _sample(source)
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.create_run(ExperimentConfig(
            run_id="other", seed=1,
            instruments=(InstrumentSpec("ACME", "Acme", initial_price_ticks=100),),
            duration_ticks=10,
        ))
    finally:
        store.close()
    archive_database(source, archive, run_id="archive-run")
    shutil.copyfile(archive, backup)
    before = source.read_bytes()
    with pytest.raises(StorageError, match="distinct"):
        reclaim_run(source, archive, archive, "archive-run")
    with pytest.raises(StorageError, match="confirm"):
        reclaim_run(source, archive, backup, "archive-run", apply=True)
    assert reclaim_run(source, archive, backup, "archive-run")["applied"] is False
    assert source.read_bytes() == before
    assert reclaim_run(
        source, archive, backup, "archive-run", apply=True, confirm_run_id="archive-run"
    )["applied"] is True
    store = SQLiteStore(source)
    try:
        assert [row["run_id"] for row in store.list_runs()] == ["other"]
        assert store.verify_hash_chain("other")
        with store.transaction() as connection:
            assert connection.execute(
                "SELECT run_id FROM archived_runs"
            ).fetchone()[0] == "archive-run"
            for table in ("participants", "timeline", "action_trades", "checkpoints"):
                assert connection.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE run_id='archive-run'"
                ).fetchone()[0] == 0
        with pytest.raises(StorageConflictError):
            store.create_run("archive-run", {})
        store.optimize()
    finally:
        store.close()
    assert archive.read_bytes() == backup.read_bytes()
    restore_database(archive, restored)
    store = SQLiteStore(restored)
    try:
        manager = RunManager(store)
        buyer = manager.authenticate("archive-run", token)
        assert len(manager.receipt(buyer, "bid").trades) == 1
    finally:
        store.close()


def test_reclaim_refuses_mismatched_raw_evidence_or_backup(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "run.zip"
    backup = tmp_path / "backup.zip"
    _sample(source)
    archive_database(source, archive, run_id="archive-run")
    backup.write_bytes(b"bad backup")
    with pytest.raises(StorageError, match="backup checksum"):
        reclaim_run(source, archive, backup, "archive-run")
    shutil.copyfile(archive, backup)
    store = SQLiteStore(source)
    try:
        with store.transaction() as connection:
            connection.execute(
                "UPDATE timeline SET created_at = 'changed' WHERE sequence = 1"
            )
        assert store.verify_hash_chain("archive-run")
    finally:
        store.close()
    with pytest.raises(StorageError, match="differs from live evidence"):
        reclaim_run(
            source, archive, backup, "archive-run", apply=True, confirm_run_id="archive-run"
        )
    store = SQLiteStore(source)
    try:
        assert len(store.list_runs()) == 1
        with store.transaction() as connection:
            assert connection.execute("SELECT COUNT(*) FROM archived_runs").fetchone()[0] == 0
    finally:
        store.close()


def test_storage_layout_preserves_evidence_and_idempotency(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    _sample(source)
    original = source.read_bytes()
    result = run_layout_profile(source, repeats=2)
    assert result["repeats"] == 2
    baseline = result["summary"]["text"]
    for mode in ("text", "dictionary", "dictionary_timestamp"):
        item = result["summary"][mode]
        assert item["rows"] == baseline["rows"]
        assert item["rows"]["action_trades"] == 1
        assert item["exact_rows_match"] is True
        assert item["idempotency_uniqueness_checked"] is True
        assert item["lookups_per_sample"] == 2
    assert source.read_bytes() == original


def test_next_per_run_reclaim_roundtrip_and_isolation(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "run.mwn"
    backup = tmp_path / "backup.mwn"
    restored = tmp_path / "restored.sqlite3"
    token, _ = _sample(source)
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.create_run(ExperimentConfig(
            run_id="other", seed=1,
            instruments=(InstrumentSpec("ACME", "Acme", initial_price_ticks=100),),
            duration_ticks=10,
        ))
        original_state = manager.get_run("archive-run").export_state()
        original_timeline = store.timeline("archive-run")
    finally:
        store.close()
    original = source.read_bytes()
    result = archive_next(source, archive, codec="deflate", run_id="archive-run")
    assert result["selected_run_id"] == "archive-run"
    assert result["verified"] is True
    assert result["tables"]["runs"]["rows"] == 1
    assert result["tables"]["archived_runs"]["rows"] == 0
    assert source.read_bytes() == original
    shutil.copyfile(archive, backup)

    with pytest.raises(StorageError, match="distinct"):
        reclaim_run(source, archive, archive, "archive-run", archive_format="next")
    with pytest.raises(StorageError, match="confirm"):
        reclaim_run(source, archive, backup, "archive-run", apply=True, archive_format="next")
    preview = reclaim_run(source, archive, backup, "archive-run", archive_format="next")
    assert preview["applied"] is False
    assert preview["archive_format"] == "next"
    assert source.read_bytes() == original
    applied = reclaim_run(
        source, archive, backup, "archive-run", archive_format="next",
        apply=True, confirm_run_id="archive-run",
    )
    assert applied["applied"] is True
    assert applied["physical_compaction_required"] is True
    store = SQLiteStore(source)
    try:
        assert [row["run_id"] for row in store.list_runs()] == ["other"]
        assert store.verify_hash_chain("other")
        with store.transaction() as db:
            assert db.execute("SELECT run_id FROM archived_runs").fetchone()[0] == "archive-run"
            for table in ("participants", "timeline", "action_trades", "checkpoints"):
                assert db.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE run_id='archive-run'"
                ).fetchone()[0] == 0
        with pytest.raises(StorageConflictError):
            store.create_run("archive-run", {})
    finally:
        store.close()
    assert archive.read_bytes() == backup.read_bytes()
    restore_next(backup, restored)
    store = SQLiteStore(restored)
    try:
        manager = RunManager(store)
        principal = manager.authenticate("archive-run", token)
        assert len(manager.receipt(principal, "bid").trades) == 1
        assert store.timeline("archive-run") == original_timeline
        assert manager.get_run("archive-run").export_state() == original_state
    finally:
        store.close()


def test_next_reclaim_rejects_changed_metadata_and_backup(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "run.mwn"
    backup = tmp_path / "backup.mwn"
    _sample(source)
    archive_next(source, archive, codec="deflate", run_id="archive-run")
    backup.write_bytes(b"corrupt")
    with pytest.raises(StorageError, match="backup checksum"):
        reclaim_run(source, archive, backup, "archive-run", archive_format="next")
    shutil.copyfile(archive, backup)
    store = SQLiteStore(source)
    try:
        with store.transaction() as db:
            db.execute("UPDATE timeline SET created_at='changed' WHERE sequence=1")
        assert store.verify_hash_chain("archive-run")
    finally:
        store.close()
    with pytest.raises(StorageError, match="differs from live evidence"):
        reclaim_run(
            source, archive, backup, "archive-run", archive_format="next",
            apply=True, confirm_run_id="archive-run",
        )
    store = SQLiteStore(source)
    try:
        assert len(store.list_runs()) == 1
        with store.transaction() as db:
            assert db.execute("SELECT COUNT(*) FROM archived_runs").fetchone()[0] == 0
    finally:
        store.close()


def test_next_reclaim_rolls_back_directory_on_delete_failure(tmp_path: Path) -> None:
    import sqlite3

    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "run.mwn"
    backup = tmp_path / "backup.mwn"
    _sample(source)
    archive_next(source, archive, codec="deflate", run_id="archive-run")
    shutil.copyfile(archive, backup)
    store = SQLiteStore(source)
    try:
        with store.transaction() as db:
            db.execute(
                "CREATE TRIGGER injected_failure BEFORE DELETE ON runs "
                "BEGIN SELECT RAISE(ABORT, 'injected deletion failure'); END"
            )
    finally:
        store.close()
    with pytest.raises(sqlite3.IntegrityError, match="injected deletion failure"):
        reclaim_run(
            source, archive, backup, "archive-run", archive_format="next",
            apply=True, confirm_run_id="archive-run",
        )
    store = SQLiteStore(source)
    try:
        assert len(store.list_runs()) == 1
        assert store.verify_hash_chain("archive-run")
        with store.transaction() as db:
            assert db.execute("SELECT COUNT(*) FROM archived_runs").fetchone()[0] == 0
    finally:
        store.close()


def test_next_single_run_refuses_nonterminal_and_unknown_schema(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    output = tmp_path / "run.mwn"
    _sample(source)
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.create_run(ExperimentConfig(
            run_id="active", seed=1,
            instruments=(InstrumentSpec("ACME", "Acme", initial_price_ticks=100),),
            duration_ticks=10,
        ))
    finally:
        store.close()
    with pytest.raises(StorageError, match="completed or failed"):
        archive_next(source, output, codec="deflate", run_id="active")
    with pytest.raises(StorageError, match="unknown run"):
        archive_next(source, output, codec="deflate", run_id="missing")
    store = SQLiteStore(source)
    try:
        with store.transaction() as db:
            db.execute("ALTER TABLE runs ADD COLUMN unexpected TEXT")
    finally:
        store.close()
    with pytest.raises(StorageError, match="unrecognized source columns"):
        archive_next(source, output, codec="deflate", run_id="archive-run")
    assert not output.exists()

def test_next_restore_uses_private_rollback_journal(tmp_path: Path, monkeypatch) -> None:
    from marketworld.storage import archive_next as archive_module

    source = tmp_path / "source.sqlite3"
    cold = tmp_path / "sample.mwn"
    target = tmp_path / "restored.sqlite3"
    _sample(source)
    original = source.read_bytes()
    modes = []
    insert = archive_module._insert_batches

    def checked(rows, db, table, columns, budget):
        modes.append(db.execute("PRAGMA journal_mode").fetchone()[0])
        assert db.execute("PRAGMA synchronous").fetchone()[0] == 2
        return insert(rows, db, table, columns, budget)

    monkeypatch.setattr(archive_module, "_insert_batches", checked)
    assert archive_next(source, cold, codec="deflate")["verified"] is True
    assert restore_next(cold, target)["verified"] is True
    assert modes and set(modes) == {"delete"}
    assert source.read_bytes() == original
