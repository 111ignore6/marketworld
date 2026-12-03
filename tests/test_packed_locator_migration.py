"""V12 is an offline, read-only packed locator candidate."""

import sqlite3
from argparse import ArgumentParser
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.benchmarks.v11_migration_certification import _require_scale_gates
from marketworld.market.models import Side
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.group_commit import Cancel, Submit, open_group_writer
from marketworld.storage.hybrid_candidate import rehydrate_hybrid
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.incremental_anchor import (
    audit_incremental_anchor,
    create_incremental_anchor,
    decode_anchor,
)
from marketworld.storage.locator_migration import migrate_v10_to_v11
from marketworld.storage.packed_locator_migration import migrate_v11_to_v12
from marketworld.storage.sealed_range import SealError
from marketworld.storage.sqlite import StorageError
from marketworld.storage.wire_schema import ARCHIVE_TABLES


def _v11_with_actions(tmp_path: Path) -> Path:
    v10, buyer, seller = candidate(tmp_path)
    with open_group_writer(v10, RUN, required_version=10) as writer:
        writer.commit((
            Submit(seller, "ask-v12", "ask-v12", "ACME", Side.SELL, 100, 2),
            Submit(buyer, "bid-v12", "bid-v12", "ACME", Side.BUY, 100, 1),
            Cancel(seller, "cancel-v12", "ask-v12"),
        ))
        head = writer.checkpoint()
        writer.seal(
            through_sequence=head, block_rows=2, codec="zstd", omit_chain_hashes=True,
        )
        writer.commit((
            Submit(buyer, "hot-v12", "hot-v12", "ACME", Side.BUY, 90, 1),
        ))
    v11 = tmp_path / "source-v11.sqlite3"
    migrate_v10_to_v11(v10, v11)
    return v11


@pytest.mark.parametrize("forced_collision", [False, True])
def test_v11_to_v12_migration_preserves_evidence_and_exact_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, forced_collision: bool,
) -> None:
    if forced_collision:
        from marketworld.storage import action_locator

        monkeypatch.setattr(action_locator, "action_fingerprint", lambda *_: bytes(8))
    v11 = _v11_with_actions(tmp_path)
    v12 = tmp_path / "candidate-v12.sqlite3"
    original = v11.read_bytes()
    expected = recover_hybrid(v11)

    report = migrate_v11_to_v12(v11, v12)

    assert report["source_retained"] is True
    assert report["source_bytes_identical"] is True
    assert report["read_only_candidate"] is True
    assert report["exact_independent_recovery_match"] is True
    assert report["external_anchor_supported_for_output_version"] is True
    assert report["packed_locator_bytes"] > 0
    assert v11.read_bytes() == original
    assert recover_hybrid(v12) == expected
    with closing(sqlite3.connect(v12.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (12,)
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        reader = EvidenceReader(db, RUN)
        reader.admit_indexed_ranges()
        action_rows = [row for row in reader.timeline() if row[5] is not None]
        assert len(action_rows) == 4
        for row in action_rows:
            assert reader.action(row[4], row[5]) == row
        assert reader.action("buyer", "absent-v12") is None
        reader.verify_locator_collisions()
    with pytest.raises(StorageError):
        with open_group_writer(v12, RUN, required_version=12):
            pytest.fail("V12 must stay read-only")


def test_v12_external_anchor_authenticates_exact_migrated_snapshot(
    tmp_path: Path,
) -> None:
    from marketworld.storage.hybrid_anchored import (
        extend_sealed_prefix_anchored,
        sync_hybrid_suffix_anchored,
    )

    v11 = _v11_with_actions(tmp_path)
    v12 = tmp_path / "candidate-v12.sqlite3"
    source_v8 = tmp_path / "anchoring-source-v8.sqlite3"
    key = b"v12-external-anchor-test-key-32bytes"
    migrate_v11_to_v12(v11, v12)
    rehydrate_hybrid(v11, source_v8)

    v11_token = create_incremental_anchor(source_v8, v11, RUN, key=key)
    assert decode_anchor(v11_token, key).version == 11
    assert audit_incremental_anchor(source_v8, v11, RUN, v11_token, key=key)["verified"] is True

    token = create_incremental_anchor(source_v8, v12, RUN, key=key)
    anchor = decode_anchor(token, key)
    assert anchor.version == 12
    assert audit_incremental_anchor(source_v8, v12, RUN, token, key=key)["verified"] is True

    with pytest.raises(SealError, match="incremental sealing currently"):
        extend_sealed_prefix_anchored(
            source_v8, v12, RUN, through_sequence=anchor.through_sequence,
            anchor_token=token, key=key,
        )
    with pytest.raises(SealError, match="incremental suffix sync currently"):
        sync_hybrid_suffix_anchored(
            source_v8, v12, RUN, anchor_token=token, key=key,
        )

    with closing(sqlite3.connect(v12)) as db:
        payload = db.execute(
            "SELECT timeline FROM sealed_blocks WHERE first_sequence=1",
        ).fetchone()[0]
        db.execute(
            "UPDATE sealed_blocks SET timeline=? WHERE first_sequence=1",
            (bytes([payload[0] ^ 1]) + payload[1:],),
        )
        db.commit()
    with pytest.raises((SealError, ValueError)):
        audit_incremental_anchor(source_v8, v12, RUN, token, key=key)


def test_v12_rehydrates_to_exact_v8_evidence(tmp_path: Path) -> None:
    v11 = _v11_with_actions(tmp_path)
    v12 = tmp_path / "candidate-v12.sqlite3"
    restored = tmp_path / "restored-v8.sqlite3"
    migrate_v11_to_v12(v11, v12)
    baseline_v8 = tmp_path / "baseline-v8.sqlite3"
    rehydrate_hybrid(v11, baseline_v8)

    report = rehydrate_hybrid(v12, restored)

    assert report["verified"] is True
    with (
        closing(sqlite3.connect(baseline_v8)) as source,
        closing(sqlite3.connect(restored)) as target,
    ):
        assert recover_hybrid(v11) == recover_hybrid(v12)
        for table, columns, keys in ARCHIVE_TABLES:
            fields = ", ".join(name for name, _ in columns)
            sql = f"SELECT {fields} FROM {table} ORDER BY {', '.join(keys)}"
            assert source.execute(sql).fetchall() == target.execute(sql).fetchall()


def test_v12_rejects_bad_payload_digest(tmp_path: Path) -> None:
    v11 = _v11_with_actions(tmp_path)
    v12 = tmp_path / "candidate-v12.sqlite3"
    migrate_v11_to_v12(v11, v12)
    with closing(sqlite3.connect(v12)) as db:
        db.execute(
            "UPDATE sealed_locator_pack SET payload=zeroblob(length(payload)) WHERE slot=0",
        )
        db.commit()
        db.execute("BEGIN")
        with pytest.raises(SealError, match="digest or length"):
            EvidenceReader(db, RUN)


def test_v12_failed_recovery_does_not_publish_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage import packed_locator_migration

    v11 = _v11_with_actions(tmp_path)
    v12 = tmp_path / "failed-v12.sqlite3"
    original = v11.read_bytes()
    recover = packed_locator_migration.recover_hybrid
    calls = 0

    def reject_migrated(path: Path) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return recover(path) if calls == 1 else {"verified": False}

    monkeypatch.setattr(packed_locator_migration, "recover_hybrid", reject_migrated)
    with pytest.raises(StorageError, match="recovery differs"):
        migrate_v11_to_v12(v11, v12)
    assert calls == 2
    assert not v12.exists()
    assert v11.read_bytes() == original


def test_v12_metadata_digest_is_sha256_of_stored_payload(tmp_path: Path) -> None:
    v11 = _v11_with_actions(tmp_path)
    v12 = tmp_path / "candidate-v12.sqlite3"
    migrate_v11_to_v12(v11, v12)
    with closing(sqlite3.connect(v12)) as db:
        payload, digest = db.execute(
            "SELECT payload,payload_sha256 FROM sealed_locator_pack WHERE slot=0",
        ).fetchone()
    assert sha256(payload).digest() == digest


def test_v12_operator_exposes_migration_and_read_only_inspection(tmp_path: Path) -> None:
    from marketworld.storage.v10_operator import add_v10_commands, execute_v10

    v11 = _v11_with_actions(tmp_path)
    v12 = tmp_path / "operator-v12.sqlite3"
    parser = ArgumentParser()
    add_v10_commands(parser)

    migration = parser.parse_args([
        "migrate-v12", "--database", str(v11), "--output", str(v12),
    ])
    assert execute_v10(migration)["read_only_candidate"] is True
    inspection = parser.parse_args(["inspect", "--database", str(v12)])
    assert execute_v10(inspection)["version"] == 12
    verification = parser.parse_args(["verify", "--database", str(v12)])
    assert execute_v10(verification)["recovery"]["verified"] is True
    checkpoint = parser.parse_args(["checkpoint", "--database", str(v12)])
    with pytest.raises(StorageError, match="read-only migration candidate"):
        execute_v10(checkpoint)


def test_million_certification_enforces_workspace_limit() -> None:
    with pytest.raises(RuntimeError, match="workspace exceeded 1 GB"):
        _require_scale_gates(
            500_000, v8_size=1000, v11_size=150, v12_size=120,
            peak_workspace=1_000_000_001,
            v11_anchor_verified=True, v12_anchor_verified=True,
        )
    _require_scale_gates(
        500_000, v8_size=1000, v11_size=150, v12_size=120,
        peak_workspace=1_000_000_000,
        v11_anchor_verified=True, v12_anchor_verified=True,
    )


def test_million_certification_requires_both_external_anchor_audits() -> None:
    with pytest.raises(RuntimeError, match="external anchor audit gate failed"):
        _require_scale_gates(
            500_000, v8_size=1000, v11_size=150, v12_size=120,
            peak_workspace=1_000_000_000,
            v11_anchor_verified=True, v12_anchor_verified=False,
        )
