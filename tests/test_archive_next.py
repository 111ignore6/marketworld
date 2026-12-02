import io
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.benchmarks.profile import run_profile
from marketworld.participants.service import RunManager
from marketworld.storage.archive_next import archive_next, restore_next
from marketworld.storage.event_blocks import BlockError, read_events, row_input_bytes, write_events
from marketworld.storage.sqlite import SQLiteStore, StorageError
from marketworld.storage.wire_schema import ARCHIVE_TABLES


@pytest.mark.parametrize("codec", ["deflate", "zstd", "lz4"])
@pytest.mark.parametrize("omit_chain_hashes", [False, True])
def test_full_archive_exact_roundtrip(
    tmp_path: Path, codec: str, omit_chain_hashes: bool,
) -> None:
    if codec == "zstd":
        pytest.importorskip("zstandard")
    elif codec == "lz4":
        pytest.importorskip("lz4.block")
    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "full.mwn"
    restored = tmp_path / "restore.sqlite3"
    run_profile(source, pairs=10, workload="multi")
    store = SQLiteStore(source)
    try:
        manager = RunManager(store)
        manager.checkpoint_run("profile-persisted")
        manager.advance_run("profile-persisted", 10)
        with store.transaction() as db:
            db.execute("INSERT INTO archived_runs VALUES (?, ?, ?, ?, ?, ?, ?)",
                       ("old", 1, b"x"*32, "a"*64, "a.zip", "b.zip", "today"))
    finally:
        store.close()
    if omit_chain_hashes:
        # Older valid rows may persist the redundant predecessor value. V2 must
        # distinguish that from NULL and restore every original SQLite value.
        with closing(sqlite3.connect(source)) as db:
            db.execute(
                "UPDATE timeline SET previous_hash=(SELECT prior.event_hash FROM timeline AS prior "
                "WHERE prior.run_id=timeline.run_id AND prior.sequence=timeline.sequence-1) "
                "WHERE sequence>1"
            )
            db.commit()
    original = source.read_bytes()
    result = archive_next(
        source, archive, codec=codec, block_rows=3, block_bytes=65536,
        omit_chain_hashes=omit_chain_hashes,
    )
    assert result["verified"]
    with ZipFile(archive) as package:
        manifest = json.loads(package.read("manifest.json"))
        assert manifest["format"].endswith("v2" if omit_chain_hashes else "v1")
    assert result["tables"]["checkpoints"]["rows"] >= 1
    assert result["tables"]["archived_runs"]["rows"] == 1
    assert source.read_bytes() == original
    restored_result = restore_next(archive, restored)
    assert restored_result["verified"]
    assert set(restored_result["recovery_detail_seconds"]) == {
        "sqlite_integrity_fk", "hash_chain", "recovery_other",
    }
    assert set(restored_result["restore_stage_seconds"]) == {
        "manifest", "decode_insert_commit", "pre_recovery_evidence",
        "integrity_and_recovery", "post_recovery_evidence",
    }
    with closing(sqlite3.connect(source)) as a, closing(sqlite3.connect(restored)) as b:
        for table, columns, keys in ARCHIVE_TABLES:
            fields = ", ".join(name for name, _ in columns)
            sql = f"SELECT {fields} FROM {table} ORDER BY {', '.join(keys)}"
            assert a.execute(sql).fetchall() == b.execute(sql).fetchall()
    for path in (source, restored):
        state_store = SQLiteStore(path)
        try:
            state = RunManager(state_store).get_run("profile-persisted").export_state()
            if path == source:
                fingerprint = _state_fingerprint(state)
            else:
                assert _state_fingerprint(state) == fingerprint
        finally:
            state_store.close()
    with pytest.raises(FileExistsError):
        restore_next(archive, restored)
    with pytest.raises(FileExistsError):
        archive_next(source, archive, codec=codec)


def test_corruption_and_budget_fail_without_publication(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "full.mwn"
    output = tmp_path / "bad.sqlite3"
    bad = tmp_path / "bad.mwn"
    run_profile(source, pairs=2)
    archive_next(source, archive, codec="deflate")
    with ZipFile(archive) as a, ZipFile(bad, "w") as b:
        for name in a.namelist():
            data = a.read(name)
            if name == "evidence.mwa":
                data = data[:-1] + bytes([data[-1] ^ 1])
            b.writestr(name, data)
    with pytest.raises(StorageError, match="checksum"):
        restore_next(bad, output)
    with pytest.raises(StorageError, match="limit|manifest"):
        restore_next(archive, output, max_bytes=1)
    assert not output.exists()
    with pytest.raises((BlockError, sqlite3.DataError)):
        archive_next(source, bad.with_suffix(".small"), codec="deflate", block_bytes=32)
    assert not bad.with_suffix(".small").exists()


@pytest.mark.parametrize("omit_chain_hashes", [False, True])
def test_restore_decoded_budget_counts_reconstructed_chain(
    tmp_path: Path, omit_chain_hashes: bool,
) -> None:
    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "full.mwn"
    rejected = tmp_path / "rejected.sqlite3"
    restored = tmp_path / "restored.sqlite3"
    run_profile(source, pairs=3)
    if omit_chain_hashes:
        with closing(sqlite3.connect(source)) as db:
            db.execute(
                "UPDATE timeline SET previous_hash=(SELECT prior.event_hash FROM timeline AS prior "
                "WHERE prior.run_id=timeline.run_id AND prior.sequence=timeline.sequence-1) "
                "WHERE sequence>1"
            )
            db.commit()
    with closing(sqlite3.connect(source)) as db:
        evidence_bytes = 0
        for table, columns, keys in ARCHIVE_TABLES:
            fields = ",".join(name for name, _ in columns)
            order = ",".join(keys)
            evidence_bytes += sum(
                row_input_bytes(tuple(row))
                for row in db.execute(f"SELECT {fields} FROM {table} ORDER BY {order}")
            )
    archive_next(
        source, archive, codec="deflate", omit_chain_hashes=omit_chain_hashes,
    )
    with ZipFile(archive) as package:
        assert package.getinfo("evidence.mwa").file_size < evidence_bytes
    with pytest.raises(StorageError, match="decoded evidence exceeds"):
        restore_next(archive, rejected, max_bytes=evidence_bytes - 1)
    assert not rejected.exists()
    assert restore_next(archive, restored, max_bytes=evidence_bytes)["verified"] is True


def test_projection_splits_by_byte_budget(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    run_profile(source, pairs=10)
    with closing(sqlite3.connect(source)) as connection:
        connection.execute("BEGIN")
        stream = io.BytesIO()
        counts = write_events(connection, stream, "column", "deflate", block_bytes=4096)
    assert len(list(read_events(io.BytesIO(stream.getvalue())))) == sum(counts.values())


def test_source_schema_extension_refused(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    output = tmp_path / "full.mwn"
    run_profile(source, pairs=2)
    with closing(sqlite3.connect(source)) as db:
        db.execute("CREATE TABLE unexpected (x TEXT)")
        db.commit()
    with pytest.raises(StorageError, match="unrecognized source tables"):
        archive_next(source, output, codec="deflate")
    assert not output.exists()


def test_invalid_table_manifest_and_outer_codec_refused(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "full.mwn"
    bad = tmp_path / "bad.mwn"
    output = tmp_path / "bad.sqlite3"
    run_profile(source, pairs=2)
    archive_next(source, archive, codec="deflate")
    with ZipFile(archive) as original, ZipFile(bad, "w") as modified:
        manifest = json.loads(original.read("manifest.json"))
        manifest["tables"]["timeline"]["rows"] = True
        modified.writestr("manifest.json", json.dumps(manifest))
        modified.writestr("evidence.mwa", original.read("evidence.mwa"))
    with pytest.raises(StorageError, match="table manifest"):
        restore_next(bad, output)
    assert not output.exists()
    with ZipFile(archive) as original, ZipFile(bad, "w") as modified:
        manifest = json.loads(original.read("manifest.json"))
        manifest["format"] = []
        modified.writestr("manifest.json", json.dumps(manifest))
        modified.writestr("evidence.mwa", original.read("evidence.mwa"))
    with pytest.raises(StorageError, match="format"):
        restore_next(bad, output)
    assert not output.exists()
    with ZipFile(archive) as original, ZipFile(bad, "w", compression=ZIP_DEFLATED) as modified:
        for name in original.namelist():
            modified.writestr(name, original.read(name))
    with pytest.raises(StorageError, match="must be stored"):
        restore_next(bad, output)
    assert not output.exists()


def test_corrupt_source_checkpoint_refused(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    output = tmp_path / "full.mwn"
    run_profile(source, pairs=2)
    store = SQLiteStore(source)
    try:
        RunManager(store).checkpoint_run("profile-persisted")
        with store.transaction() as db:
            db.execute("UPDATE checkpoints SET state_blob = ?", (b"corrupt",))
    finally:
        store.close()
    with pytest.raises(StorageError, match="checkpoint digest mismatch"):
        archive_next(source, output, codec="deflate")
    assert not output.exists()


def test_failed_publication_preserves_source(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "source.sqlite3"
    output = tmp_path / "full.mwn"
    run_profile(source, pairs=2)
    original = source.read_bytes()

    def fail(*args):
        raise OSError("injected publication failure")

    monkeypatch.setattr("marketworld.storage.archive_next._publish", fail)
    with pytest.raises(OSError, match="injected"):
        archive_next(source, output, codec="deflate")
    assert not output.exists()
    assert source.read_bytes() == original
    assert not list(tmp_path.glob(".mw-next-*"))


def test_stream_digest_mismatch_and_sidecars_refused(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "full.mwn"
    bad = tmp_path / "bad.mwn"
    output = tmp_path / "restore.sqlite3"
    run_profile(source, pairs=4)
    archive_next(source, archive, codec="deflate", block_rows=3)
    with ZipFile(archive) as original, ZipFile(bad, "w") as modified:
        manifest = json.loads(original.read("manifest.json"))
        manifest["stream_sha256"] = "0" * 64
        modified.writestr("manifest.json", json.dumps(manifest))
        modified.writestr("evidence.mwa", original.read("evidence.mwa"))
    with pytest.raises(StorageError, match="stream checksum"):
        restore_next(bad, output)
    assert not output.exists()
    sidecar = Path(str(output) + "-wal")
    sidecar.write_bytes(b"existing")
    with pytest.raises(FileExistsError, match="sidecar"):
        restore_next(archive, output)
    assert sidecar.read_bytes() == b"existing"
    assert not output.exists()


def test_batched_restore_matches_source_across_flushes(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "full.mwn"
    output = tmp_path / "restore.sqlite3"
    run_profile(source, pairs=15, workload="multi")
    monkeypatch.setattr("marketworld.storage.archive_next.INSERT_BATCH_ROWS", 3)
    monkeypatch.setattr("marketworld.storage.archive_next.INSERT_BATCH_BYTES", 1024)
    created = archive_next(source, archive, codec="deflate", block_rows=7)
    restored = restore_next(archive, output)
    assert created["tables"] == restored["tables"]
    assert restored["verified"]
    assert restored["tables"]["timeline"]["rows"] > 3


def test_restore_late_batch_failure_never_publishes(tmp_path: Path, monkeypatch) -> None:
    import marketworld.storage.archive_next as implementation

    source = tmp_path / "source.sqlite3"
    archive = tmp_path / "full.mwn"
    output = tmp_path / "restore.sqlite3"
    run_profile(source, pairs=5)
    archive_next(source, archive, codec="deflate")
    original = implementation._insert_batches

    def fail_after_insert(*args, **kwargs):
        result = original(*args, **kwargs)
        if args[2] == "timeline":
            raise OSError("injected late insert failure")
        return result

    monkeypatch.setattr(implementation, "_insert_batches", fail_after_insert)
    with pytest.raises(OSError, match="late insert"):
        restore_next(archive, output)
    assert not output.exists()
    assert not list(tmp_path.glob(".mw-next-restore-*"))
