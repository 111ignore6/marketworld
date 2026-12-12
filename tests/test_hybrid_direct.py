"""Direct construction retains all raw evidence and metadata, without cloning."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.storage.hybrid_candidate import build_hybrid, rehydrate_hybrid
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sealed_range import (
    RUN_ID_ELIDED_VERSION,
    SealError,
    build_range,
    decode_range,
)
from marketworld.storage.sqlite import SQLiteStore

RUN_ID = "profile-persisted"


@pytest.mark.parametrize("workload", ["matched", "resting", "cancel", "multi"])
@pytest.mark.parametrize("full", [False, True])
@pytest.mark.parametrize("omit_chain_hashes", [False, True])
def test_direct_build_exact_roundtrip(
    tmp_path: Path, workload: str, full: bool, omit_chain_hashes: bool,
) -> None:
    source = tmp_path / "source.sqlite3"
    old = tmp_path / "old.sqlite3"
    direct = tmp_path / "direct.sqlite3"
    run_profile(source, pairs=16, workload=workload)
    with closing(sqlite3.connect(source)) as db:
        db.execute(
            "UPDATE timeline SET previous_hash=(SELECT prior.event_hash FROM timeline AS prior "
            "WHERE prior.run_id=timeline.run_id AND prior.sequence=timeline.sequence-1) "
            "WHERE sequence>1"
        )
        db.commit()
    store = SQLiteStore(source)
    try:
        head = store.timeline_head_sequence(RUN_ID)
    finally:
        store.close()
    before = source.read_bytes()
    through = head if full else head // 2
    build_hybrid(source, old, RUN_ID, through_sequence=through, block_rows=4)
    result = build_hybrid_direct(
        source, direct, RUN_ID, through_sequence=through, block_rows=4,
        compact=True, omit_chain_hashes=omit_chain_hashes,
    )
    assert result["exact_raw_evidence_match"] is True
    assert result["exact_metadata_match"] is True
    assert recover_hybrid(direct) == recover_hybrid(old)
    first = rehydrate_hybrid(old, tmp_path / "old-restored.sqlite3")
    second = rehydrate_hybrid(direct, tmp_path / "direct-restored.sqlite3")
    assert first["tables"] == second["tables"]
    assert source.read_bytes() == before
    with pytest.raises(FileExistsError):
        build_hybrid_direct(source, direct, RUN_ID, through_sequence=through)


def test_direct_invalid_boundary_has_no_output(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    direct = tmp_path / "direct.sqlite3"
    run_profile(source, pairs=4)
    with pytest.raises(SealError, match="committed source head"):
        build_hybrid_direct(source, direct, RUN_ID, through_sequence=1000)
    assert not direct.exists()


@pytest.mark.parametrize("reference_trade_order_ids", [False, True])
def test_run_id_elided_range_v6_roundtrips_trades(
    tmp_path: Path, reference_trade_order_ids: bool,
) -> None:
    source = tmp_path / "source.sqlite3"
    run_profile(source, pairs=16, workload="multi")
    store = SQLiteStore(source)
    try:
        head = store.timeline_head_sequence(RUN_ID)
    finally:
        store.close()
    with closing(sqlite3.connect(source)) as db:
        db.execute("BEGIN")
        block = build_range(
            db, RUN_ID, 1, min(32, head), omit_chain_hashes=True,
            compact_hex_identifiers=True,
            reference_trade_order_ids=reference_trade_order_ids,
            omit_run_id=True,
        )
        timeline, trades = decode_range(block)
        assert block.version == RUN_ID_ELIDED_VERSION
        assert all(row[0] == RUN_ID for row in timeline)
        assert all(row[0] == RUN_ID for row in trades)
        assert block.trade_count > 0
        assert block.trades_raw_bytes > 1
        source_rows = db.execute(
            "SELECT * FROM timeline WHERE run_id=? AND sequence BETWEEN ? AND ? "
            "ORDER BY sequence", (RUN_ID, block.first_sequence, block.last_sequence),
        ).fetchall()
        assert [tuple(row) for row in source_rows] == timeline
        source_trades = db.execute(
            "SELECT * FROM action_trades WHERE run_id=? AND sequence BETWEEN ? AND ? "
            "ORDER BY sequence,trade_index", (RUN_ID, block.first_sequence, block.last_sequence),
        ).fetchall()
        assert [tuple(row) for row in source_trades] == trades

@pytest.mark.parametrize("forced_collision", [False, True])
def test_direct_compact_build_without_intermediate_v9(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, forced_collision: bool,
) -> None:
    from marketworld.storage import action_locator

    source = tmp_path / "source.sqlite3"
    text = tmp_path / "text.sqlite3"
    compact = tmp_path / "compact.sqlite3"
    run_profile(source, pairs=16, workload="multi")
    before = source.read_bytes()
    if forced_collision:
        monkeypatch.setattr(action_locator, "action_fingerprint", lambda *_: b"\0" * 8)
    build_hybrid_direct(source, text, RUN_ID, through_sequence=20, block_rows=4)
    result = build_hybrid_direct(
        source, compact, RUN_ID, through_sequence=20, block_rows=4, compact=True,
    )
    assert result["version"] == 10
    assert result["exact_raw_evidence_match"] is True
    assert recover_hybrid(compact) == recover_hybrid(text)
    assert rehydrate_hybrid(compact, tmp_path / "restored.sqlite3")["verified"] is True
    assert source.read_bytes() == before


@pytest.mark.parametrize("forced_collision", [False, True])
@pytest.mark.parametrize("vacuum_candidate", [False, True])
def test_direct_single_run_locator_elides_repeated_run_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, forced_collision: bool,
    vacuum_candidate: bool,
) -> None:
    from marketworld.storage import action_locator

    source = tmp_path / "source.sqlite3"
    baseline = tmp_path / "baseline.sqlite3"
    compact = tmp_path / "single-run.sqlite3"
    run_profile(source, pairs=16, workload="multi")
    store = SQLiteStore(source)
    try:
        head = store.timeline_head_sequence(RUN_ID)
    finally:
        store.close()
    if forced_collision:
        def collide(*_args: object, digest_size: int = 8) -> bytes:
            return bytes(digest_size)

        monkeypatch.setattr(action_locator, "action_fingerprint", collide)
    build_hybrid_direct(source, baseline, RUN_ID, through_sequence=head, block_rows=4)
    result = build_hybrid_direct(
        source, compact, RUN_ID, through_sequence=head, block_rows=4,
        compact=True, omit_chain_hashes=True, omit_locator_run_id=True,
        vacuum_candidate=vacuum_candidate,
    )
    assert result["version"] == action_locator.SINGLE_RUN_FINGERPRINT_VERSION
    assert result["omitted_locator_run_id"] is True
    assert result["vacuum_candidate"] is vacuum_candidate
    assert result["exact_raw_evidence_match"] is True
    assert result["exact_metadata_match"] is True
    assert recover_hybrid(compact) == recover_hybrid(baseline)
    assert rehydrate_hybrid(compact, tmp_path / "restored.sqlite3")["verified"] is True


@pytest.mark.parametrize("forced_collision", [False, True])
def test_direct_segmented_locator_exact_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, forced_collision: bool,
) -> None:
    from marketworld.storage import action_locator

    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "segmented.sqlite3"
    baseline = tmp_path / "single-run.sqlite3"
    run_profile(source, pairs=16, workload="multi")
    store = SQLiteStore(source)
    try:
        head = store.timeline_head_sequence(RUN_ID)
    finally:
        store.close()
    if forced_collision:
        def collide(*_args: object, digest_size: int = 8) -> bytes:
            return bytes(digest_size)

        monkeypatch.setattr(action_locator, "action_fingerprint", collide)
    result = build_hybrid_direct(
        source, candidate, RUN_ID, through_sequence=head, block_rows=4,
        compact=True, omit_chain_hashes=True, compact_hex_identifiers=True,
        segmented_locator=True, vacuum_candidate=True,
    )
    build_hybrid_direct(
        source, baseline, RUN_ID, through_sequence=head, block_rows=4,
        compact=True, omit_chain_hashes=True, compact_hex_identifiers=True,
        omit_locator_run_id=True, vacuum_candidate=True,
    )

    assert result["version"] == action_locator.SEGMENTED_SINGLE_RUN_VERSION
    assert result["segmented_locator"] is True
    assert result["locator_fingerprint_bits"] == 32
    assert result["exact_raw_evidence_match"] is True
    assert result["exact_metadata_match"] is True
    assert recover_hybrid(candidate) == recover_hybrid(baseline)
    assert rehydrate_hybrid(candidate, tmp_path / "restored.sqlite3")["verified"] is True


@pytest.mark.parametrize("damage", ["digest", "missing"])
def test_segmented_locator_reader_rejects_incomplete_or_changed_segment(
    tmp_path: Path, damage: str,
) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "segmented.sqlite3"
    run_profile(source, pairs=8, workload="multi")
    store = SQLiteStore(source)
    try:
        head = store.timeline_head_sequence(RUN_ID)
    finally:
        store.close()
    build_hybrid_direct(
        source, candidate, RUN_ID, through_sequence=head, block_rows=4,
        compact=True, omit_chain_hashes=True, compact_hex_identifiers=True,
        segmented_locator=True,
    )
    with closing(sqlite3.connect(candidate)) as db:
        if damage == "digest":
            db.execute("UPDATE sealed_locator_segments SET digest=zeroblob(32)")
        else:
            db.execute(
                "DELETE FROM sealed_locator_segments WHERE first_sequence="
                "(SELECT MAX(first_sequence) FROM sealed_locator_segments)"
            )
        db.commit()
    with closing(sqlite3.connect(candidate)) as db:
        db.execute("BEGIN")
        from marketworld.storage.evidence_reader import EvidenceReader

        with pytest.raises(SealError, match="invalid segmented locator"):
            EvidenceReader(db, RUN_ID)


@pytest.mark.parametrize("full_prefix", [False, True])
def test_hashless_recovery_reuses_verified_sealed_chain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, full_prefix: bool,
) -> None:
    source = tmp_path / "source.sqlite3"
    candidate = tmp_path / "hashless.sqlite3"
    run_profile(source, pairs=12, workload="multi")
    store = SQLiteStore(source)
    try:
        head = store.timeline_head_sequence(RUN_ID)
    finally:
        store.close()
    through = head if full_prefix else head // 2
    build_hybrid_direct(
        source, candidate, RUN_ID, through_sequence=through, block_rows=5,
        compact=True, omit_chain_hashes=True,
    )

    calls = 0
    original = SQLiteStore._matches_event_hash

    def count_hash_checks(self, *args, **kwargs):
        nonlocal calls
        calls += 1
        return original(self, *args, **kwargs)

    monkeypatch.setattr(SQLiteStore, "_matches_event_hash", count_hash_checks)
    from marketworld.storage.hybrid_recovery import _HybridReadStore

    reader = _HybridReadStore(candidate)
    try:
        assert reader.verify_hash_chain(RUN_ID)
    finally:
        reader.close()
    assert calls == head - through


def test_v3_compact_hex_range_recovers_long_action_ids(tmp_path: Path) -> None:
    from marketworld.benchmarks.hybrid_advanced import _generate

    source = tmp_path / "long-identifiers.sqlite3"
    v2 = tmp_path / "hashless-v2.sqlite3"
    v3 = tmp_path / "compact-hex-v3.sqlite3"
    head = _generate(source, 12, "long")

    baseline = build_hybrid_direct(
        source, v2, "advanced-hybrid", through_sequence=head, block_rows=8,
        codec="zstd", compact=True, omit_chain_hashes=True,
    )
    compacted = build_hybrid_direct(
        source, v3, "advanced-hybrid", through_sequence=head, block_rows=8,
        codec="zstd", compact=True, omit_chain_hashes=True,
        compact_hex_identifiers=True,
    )

    assert baseline["range_block_version"] == 2
    assert compacted["range_block_version"] == 3
    assert compacted["exact_raw_evidence_match"] is True
    assert compacted["exact_metadata_match"] is True
    with sqlite3.connect(v2) as db:
        v2_payload = db.execute(
            "SELECT SUM(length(timeline)+length(trades)) FROM sealed_blocks",
        ).fetchone()[0]
    with sqlite3.connect(v3) as db:
        v3_payload = db.execute(
            "SELECT SUM(length(timeline)+length(trades)) FROM sealed_blocks",
        ).fetchone()[0]
    assert v3_payload < v2_payload
    assert recover_hybrid(v3) == recover_hybrid(v2)


def test_v4_trade_order_references_are_exact_and_smaller(tmp_path: Path) -> None:
    from marketworld.benchmarks.hybrid_advanced import _generate

    source = tmp_path / "long-identifiers.sqlite3"
    v3 = tmp_path / "compact-hex-v3.sqlite3"
    v4 = tmp_path / "trade-references-v4.sqlite3"
    head = _generate(source, 24, "long")

    build_hybrid_direct(
        source, v3, "advanced-hybrid", through_sequence=head, block_rows=7,
        codec="zstd", compact=True, omit_chain_hashes=True,
        compact_hex_identifiers=True,
    )
    referenced = build_hybrid_direct(
        source, v4, "advanced-hybrid", through_sequence=head, block_rows=7,
        codec="zstd", compact=True, omit_chain_hashes=True,
        compact_hex_identifiers=True, reference_trade_order_ids=True,
    )

    assert referenced["range_block_version"] == 4
    assert referenced["range_block_version_counts"]["4"] > 0
    assert referenced["exact_raw_evidence_match"] is True
    assert referenced["exact_metadata_match"] is True
    assert recover_hybrid(v4) == recover_hybrid(v3)
    with sqlite3.connect(v3) as db:
        v3_payload = db.execute(
            "SELECT SUM(length(timeline)+length(trades)) FROM sealed_blocks",
        ).fetchone()[0]
    with sqlite3.connect(v4) as db:
        v4_payload = db.execute(
            "SELECT SUM(length(timeline)+length(trades)) FROM sealed_blocks",
        ).fetchone()[0]
        assert db.execute(
            "SELECT COUNT(*) FROM sealed_blocks WHERE version=4",
        ).fetchone()[0] == referenced["range_block_version_counts"]["4"]
    assert v4_payload < v3_payload


def test_hybrid_recovery_hashes_without_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.benchmarks.checkpoints import _state_fingerprint
    from marketworld.participants.service import RunManager
    from marketworld.runs.experiment import ExperimentRun

    source = tmp_path / "reference.sqlite3"
    direct = tmp_path / "direct.sqlite3"
    run_profile(source, pairs=32, workload="resting")
    with closing(SQLiteStore(source)) as store:
        run = RunManager(store).get_run(RUN_ID)
        expected = _state_fingerprint(run.export_state(include_journal=False))
        head = store.timeline_head_sequence(RUN_ID)
    build_hybrid_direct(source, direct, RUN_ID, through_sequence=head, block_rows=4)

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("independent recovery must not duplicate the entire state")

    monkeypatch.setattr(ExperimentRun, "export_state", forbidden)
    assert recover_hybrid(direct)["runs"][RUN_ID]["state_fingerprint"] == expected
